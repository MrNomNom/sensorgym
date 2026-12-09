"""Training a smart sensor, with what the presence-goose bench learned:

* A window's label is what a person said about the moment it ends. The first and last
  seconds of a label (the sensor's edge, 10 s by default) teach nothing: nobody knows the exact second things changed.
* Test on time it did not learn from: windows are split into blocks, half an hour by default (never window by
  window, which shares minutes between train and test), with every state held out at
  least once. The score says how it does on another day, not on the minutes it saw.
* Sealed answers (the daily random question) are never learned from, nor is anything
  within EMBARGO_S of them: they only score.
* Learners, simplest first (LEARNERS): linear on window summaries, LightGBM trees on them,
  a CNN and a GRU on the window itself. A sensor can use one, or "auto": every one that can
  train is scored on the same held-out windows, and a more complex one is kept only when it
  is clearly better (MARGIN). A new model goes live only when it is at least as good as the
  one running, on the same windows.
* A person's labels count fully, a system's suggestions half (store.WEIGHT).
"""

import bisect
import datetime
import math
import os
import pickle
import random
from collections import Counter

import numpy as np

from . import features as F
from .store import LEARNERS, TIMING, WEIGHT

EMBARGO_S = 900
MIN_PER_CLASS = 20
NET_MIN = 200          # windows a network needs to learn from
MARGIN = 0.02
GRU_MAX_STEPS = 300    # a recurrent network reads step by step: longer windows train too slowly for auto
MAX_WINDOWS = 20000   # a day labelled on the timeline is 43,200 windows at 2 s


class TrainError(Exception):
    pass


class Model:
    def __init__(self, kind, classes, enc, steps, core):
        self.kind, self.classes, self.enc, self.steps, self.core = kind, list(classes), enc, steps, core

    def proba_x(self, X):
        if self.kind in ("cnn", "gru"):
            from . import cnn
            return cnn.proba(self.core, X)
        if self.kind == "linear":
            return self.core.proba(F.summary(X))
        p = np.asarray(self.core.predict(F.summary(X)))
        return np.stack([1 - p, p], 1) if p.ndim == 1 else p

    def proba(self, samples, ends):
        return self.proba_x(F.windows(self.enc.matrix(samples), ends, self.steps))


def load(path):
    with open(path, "rb") as f:
        return pickle.load(f)


def dataset(store, sensor):
    """(runs, items): runs are the samples around each finished label, items the windows
    they label: {run, i, t, cls, w, sealed, group}."""
    steps, window = F.steps_of(sensor), sensor["window"]
    runs, items, seen = [], [], {}
    edge, block = sensor.get("edge", TIMING["edge"]), sensor.get("block", TIMING["block"])
    for lab in sorted((l for l in store.labels(sensor["id"]) if l["end"] is not None), key=lambda l: l["start"]):
        samples = store.samples(sensor["id"], lab["start"] - window * F.GAP, lab["end"])
        runs.append(samples)
        for i, (t, _) in enumerate(samples):
            if not (lab["start"] + edge <= t <= lab["end"] - edge and F.whole(samples, i, steps, window)):
                continue
            if t in seen:                      # labels overlap here
                prev = items[seen[t]]
                if prev and prev["cls"] != lab["cls"]:
                    items[seen[t]] = None      # ...and disagree: nobody knows
                elif prev:
                    prev["sealed"] |= bool(lab["sealed"])
                continue
            seen[t] = len(items)
            items.append({"run": len(runs) - 1, "i": i, "t": t, "cls": lab["cls"], "w": WEIGHT[lab["how"]],
                          "sealed": bool(lab["sealed"]), "group": int(t // block)})
    items = [x for x in items if x]
    sealed = sorted(x["t"] for x in items if x["sealed"])
    near = lambda t: bisect.bisect_left(sealed, t - EMBARGO_S) < bisect.bisect_right(sealed, t + EMBARGO_S)
    return runs, [x for x in items if x["sealed"] or not near(x["t"])]


def split(items, block=TIMING["block"], test_fraction=0.25, seed=7):
    """(train, test) by block (items' group), every state with at least one block held out."""
    rng = random.Random(seed)
    by_class = {}
    for x in items:
        by_class.setdefault(x["cls"], set()).add(x["group"])
    test = set()
    for c in sorted(by_class):
        gs = sorted(by_class[c])
        if len(gs) < 2:
            raise TrainError(f"teach “{c}” at two different times, {duration(block)} or more apart: one of them "
                             "is kept back to test on. Shorter test blocks are in the sensor's settings")
        if not set(gs) & test:
            test.add(rng.choice(gs))
    rest = sorted({x["group"] for x in items} - test)
    rng.shuffle(rest)
    while rest and len(test) < round((len(test) + len(rest)) * test_fraction):
        test.add(rest.pop())
    train = [x for x in items if x["group"] not in test]
    held = [x for x in items if x["group"] in test]
    missing = set(by_class) - {x["cls"] for x in train}
    if missing:
        raise TrainError(f"nothing left to learn “{sorted(missing)[0]}” from once the test time is kept back: "
                         "teach it once more, at another time")
    return train, held


def duration(sec):
    return f"{sec / 3600:g} h" if sec >= 3600 and sec % 1800 == 0 else f"{sec / 60:g} min"


def score(p, y, classes):
    conf = {a: {b: 0 for b in classes} for a in classes}
    for yi, pi in zip(y, np.asarray(p).argmax(1) if len(y) else []):
        conf[classes[yi]][classes[pi]] += 1
    n = len(y)
    recall = {c: (round(conf[c][c] / sum(conf[c].values()), 3) if sum(conf[c].values()) else None) for c in classes}
    return {"accuracy": round(sum(conf[c][c] for c in classes) / n, 3) if n else None, "recall": recall,
            "confusion": conf, "n": n}


def proba_items(model, runs, xs):
    """A model's probabilities for items, encoding with its own encoder."""
    out = np.zeros((len(xs), len(model.classes)))
    by_run = {}
    for k, x in enumerate(xs):
        by_run.setdefault(x["run"], []).append(k)
    for r, ks in by_run.items():
        out[ks] = model.proba(runs[r], [xs[k]["i"] for k in ks])
    return out


def _trees(Xs, y, w, n):
    import lightgbm as lgb
    params = {"objective": "multiclass", "num_class": n, "learning_rate": 0.1, "num_leaves": 15,
              "min_data_in_leaf": 5, "feature_fraction": 0.9, "bagging_fraction": 0.9, "bagging_freq": 1,
              "verbose": -1, "seed": 7}
    if n == 2:
        params.update(objective="binary")
        params.pop("num_class")
    return lgb.train(params, lgb.Dataset(Xs, y, weight=w), num_boost_round=100)


class Linear:
    """Softmax regression on standardised window summaries, with an L2 penalty. Each hint
    just adds its evidence, so it needs the fewest labels and copes best with new days."""

    def __init__(self, Xs, y, w, n, iters=400, lr=0.5, l2=1e-3):
        self.mean, std = Xs.mean(0), Xs.std(0)
        self.std = np.where(std > 1e-6, std, 1.0)     # a hint that never moved in training adds nothing
        Z, Y = (Xs - self.mean) / self.std, np.eye(n)[y]
        w = w / w.sum()
        self.W, self.b = np.zeros((Z.shape[1], n)), np.zeros(n)
        for _ in range(iters):
            g = (self.proba(Xs) - Y) * w[:, None]
            self.W -= lr * (Z.T @ g + l2 * self.W)
            self.b -= lr * g.sum(0)

    def proba(self, Xs):
        z = ((Xs - self.mean) / self.std) @ self.W + self.b
        e = np.exp(z - z.max(1, keepdims=True))
        return e / e.sum(1, keepdims=True)


def _nets_available():
    try:
        import torch  # noqa: F401
        return True
    except ImportError:
        return False


def fit(kind, X, y, w, n):
    if kind in ("cnn", "gru"):
        from . import cnn
        return cnn.fit(X, y, w, n, kind)
    Xs = F.summary(X)
    return Linear(Xs, y, w, n) if kind == "linear" else _trees(Xs, y, w, n)


def usable(sensor, steps, n_train, log):
    """The learners to train, simplest first: the sensor's own choice, or every one that can (auto)."""
    choice = sensor.get("learner", "auto")
    why = {}
    if not _nets_available():
        why["cnn"] = why["gru"] = "it needs PyTorch"
    elif n_train < NET_MIN:
        why["cnn"] = why["gru"] = f"it needs {NET_MIN} windows to learn from, there are {n_train}"
    elif steps < 16:
        why["cnn"] = "it needs a look back of 16 samples or more"
    if choice != "auto":
        if choice in why:
            raise TrainError(f"{LEARNERS[choice]} cannot train: {why[choice]}. Pick another model in the sensor's settings")
        return [choice]
    if steps > GRU_MAX_STEPS and "gru" not in why:
        why["gru"] = f"its look back is over {GRU_MAX_STEPS} samples, too slow to try every time (pick it to use it)"
    for kind, reason in why.items():
        log(f"{LEARNERS[kind]} skipped: {reason}")
    return [k for k in LEARNERS if k not in why]


def train(store, sensor, models_dir, log=print, progress=lambda done, total, kind, scores: None):
    """progress(done, total, kind being trained or None, the scores so far) drives a progress bar."""
    classes, steps = sensor["classes"], F.steps_of(sensor)
    runs, items = dataset(store, sensor)
    pool = [x for x in items if not x["sealed"]]
    sealed = [x for x in items if x["sealed"]]
    counts = Counter(x["cls"] for x in pool)
    short = [c for c in classes if counts[c] < MIN_PER_CLASS]
    if short:
        raise TrainError("not enough labelled time yet: " + ", ".join(
            f"“{c}” has {counts[c]} windows of {MIN_PER_CLASS}" for c in short))
    if len(pool) > MAX_WINDOWS:   # neighbours 2 s apart teach almost the same thing
        k = math.ceil(len(pool) / MAX_WINDOWS)
        pool = pool[::k]
        log(f"long labels: learning from one window in {k}")
    tr, te = split(pool, sensor.get("block", TIMING["block"]))
    log(f"{len(tr)} windows to learn from, {len(te)} held out to test on, {len(sealed)} sealed")

    # shortcut: the encoder's states and scales come from every sample, held-out ones included (no labels
    # are used); fit it on training runs only if a score ever looks too good.
    enc = F.Encoder(sensor["hints"], [s for r in runs for s in r])
    mats = [enc.matrix(r) for r in runs]
    X = lambda xs: np.stack([mats[x["run"]][x["i"] - steps + 1:x["i"] + 1].T for x in xs]) if xs else \
        np.zeros((0, enc.channels, steps), dtype=np.float32)
    Y = lambda xs: np.array([classes.index(x["cls"]) for x in xs], dtype=np.int64)
    Xtr, ytr, wtr = X(tr), Y(tr), np.array([x["w"] for x in tr], dtype=np.float32)
    Xte, yte = X(te), Y(te)

    m = {"classes": classes, "counts": dict(counts), "train_windows": len(tr), "test_windows": len(te),
         "learner": sensor.get("learner", "auto"), "scores": {}}
    best, trained = None, []
    kinds = usable(sensor, steps, len(tr), log)
    for i, kind in enumerate(kinds):
        progress(i, len(kinds), kind, m["scores"])
        model = Model(kind, classes, enc, steps, fit(kind, Xtr, ytr, wtr, len(classes)))
        trained.append(model)
        m["scores"][kind] = score(model.proba_x(Xte), yte, classes)
        if best is None or m["scores"][kind]["accuracy"] >= m["scores"][best.kind]["accuracy"] + MARGIN:
            best = model
    progress(len(kinds), len(kinds), None, m["scores"])
    m["current"] = None
    cur = store.deployed(sensor["id"])
    if cur:
        try:
            old = load(cur["path"])
            if old.classes == classes and old.steps == steps:
                m["current"] = dict(score(proba_items(old, runs, te), yte, classes), version=cur["version"])
        except Exception as e:  # an unreadable old model just loses the comparison
            log(f"the running model could not be scored: {e}")

    # Every model trained is kept, so a person can run another one; the best goes live by itself only when it
    # is at least as good as the running one. Saved best last, so it heads the list.
    version = datetime.datetime.now().strftime("%Y%m%d-%H%M%S")
    os.makedirs(models_dir, exist_ok=True)
    for model in sorted(trained, key=lambda x: x is best):
        mk = dict(m, kind=model.kind, candidate=m["scores"][model.kind], best=model is best,
                  sealed=score(proba_items(model, runs, sealed), Y(sealed), classes) if sealed else None)
        mk["beats_current"] = m["current"] is None or mk["candidate"]["accuracy"] >= m["current"]["accuracy"]
        path = os.path.join(models_dir, f"{sensor['slug']}-{version}-{model.kind}.pkl")
        with open(path, "wb") as f:
            pickle.dump(model, f)
        store.add_model(sensor["id"], version, path, model.kind, mk, model is best and mk["beats_current"])
        if model is best:
            m = mk
    log(("now running: " if m["beats_current"] else "kept the running model, this one did worse: ")
        + f"{LEARNERS[best.kind]} {version}" + (": run another from the list of models" if len(trained) > 1 else ""))
    return m

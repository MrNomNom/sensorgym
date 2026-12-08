"""Questions: how a smart sensor improves and stays honest. A few times a day it asks
what was happening at a moment, next to what the hints did around it.

  random   one a day, at a time drawn from the date alone (START_H..END_H), whatever
           the sensor said. Sealed: never learned from, so its answers say how good the
           sensor really is (the "checked accuracy")
  unsure   up to two a day: the sensor was under UNSURE confident for UNSURE_S, or its
           answer flipped FLIPS times within FLIP_S. These find mistakes and are learned from

What the sensor said stays hidden until the day ends, so the answer is your own.
Unanswered, a question lapses at midnight. A moment within EMBARGO_S of a label is not
asked about: you already said what happened then.
"""

import random
import time

from .train import EMBARGO_S

START_H, END_H = 9, 21
WAIT_S = 5 * 60          # ask about a moment this long after it
APART_S = 30 * 60
UNSURE, UNSURE_S = 0.7, 10
FLIPS, FLIP_S = 3, 60
UNSURE_PER_DAY = 2
SIDE_S = 120             # of hint history shown on each side of the moment
ANSWER_S = 20            # an answer labels this long on each side of the moment
CANT_TELL = "cant_tell"


def day_of(t):
    return time.strftime("%Y-%m-%d", time.localtime(t))


def _at(day, hour):
    return time.mktime(time.strptime(f"{day} {hour:02d}", "%Y-%m-%d %H"))


def drawn(day, sid):
    return random.Random(f"{day}:{sid}").uniform(_at(day, START_H), _at(day, END_H))


def _guess(store, sid, t):
    p = store.predictions(sid, t - 10, t + 10)
    return min(p, key=lambda r: abs(r["ts"] - t))["cls"] if p else None


def _free(store, sid, t, asked):
    near_label = any(l["start"] - EMBARGO_S <= t <= (l["end"] or time.time()) + EMBARGO_S
                     for l in store.labels(sid))
    return not near_label and all(abs(t - a) >= APART_S for a in asked) and store.samples(sid, t - 5, t + 5)


def unsure_moments(preds):
    """Times where a run of predictions was unsure or flipping."""
    out, low = [], None
    for k, p in enumerate(preds):
        if p["conf"] < UNSURE:
            low = p["ts"] if low is None else low
            if p["ts"] - low >= UNSURE_S:
                out.append(low)
                low = None
        else:
            low = None
        j = k
        flips = 0
        while j > 0 and p["ts"] - preds[j - 1]["ts"] <= FLIP_S:
            flips += preds[j]["cls"] != preds[j - 1]["cls"]
            j -= 1
        if flips >= FLIPS:
            out.append(preds[j]["ts"])
    return sorted(set(out))


def scan(store, sensor, now=None):
    """Ask today's questions that are due. Returns how many were added."""
    now = now or time.time()
    sid, day = sensor["id"], day_of(now)
    qs = store.questions(sid, day)
    asked = [q["at"] for q in qs]
    added = 0
    t = drawn(day, sid)
    if not any(q["kind"] == "random" for q in qs) and now >= t + WAIT_S and _free(store, sid, t, asked):
        store.add_question(sid, t, "random", True, day, _guess(store, sid, t))
        asked.append(t)
        added += 1
    n = sum(q["kind"] == "unsure" for q in qs)
    if n < UNSURE_PER_DAY:
        start = max(_at(day, 0), now - 3600)
        for t in unsure_moments(store.predictions(sid, start, now - WAIT_S)):
            if n < UNSURE_PER_DAY and _free(store, sid, t, asked):
                store.add_question(sid, t, "unsure", False, day, _guess(store, sid, t))
                asked.append(t)
                n += 1
                added += 1
    return added


def answer(store, sensor, qid, ans):
    q = next((q for q in store.questions(sensor["id"]) if q["id"] == qid), None)
    if not q or q["day"] != day_of(time.time()) or q["answer"]:
        raise ValueError("this question is closed")
    if ans != CANT_TELL:
        store.add_label(sensor["id"], q["at"] - ANSWER_S, q["at"] + ANSWER_S, ans, "answered", q["sealed"])
    store.answer(sensor["id"], qid, ans)


def view(q, today):
    """A question as the page may see it: what the sensor said only once the day is over."""
    out = dict(q)
    if q["day"] == today:
        out.pop("guess")
        out.pop("kind")
        out.pop("sealed")
    return out


def checked(store, sid):
    """(accuracy, n) of the sensor's guesses on sealed answers."""
    qs = [q for q in store.questions(sid) if q["sealed"] and q["answer"] not in (None, CANT_TELL) and q["guess"]]
    return (round(sum(q["guess"] == q["answer"] for q in qs) / len(qs), 3) if qs else None), len(qs)


def context(store, sid, q):
    """Each hint's changes around a question's moment: {entity: [[t, state], ...]}."""
    out = {}
    for t, v in store.samples(sid, q["at"] - SIDE_S, q["at"] + SIDE_S):
        for e, (state, _) in v.items():
            seq = out.setdefault(e, [])
            if not seq or seq[-1][1] != state:
                seq.append([t, state])
    return out

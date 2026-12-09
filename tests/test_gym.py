import json
import threading
import time
import urllib.request
from http.server import ThreadingHTTPServer

import numpy as np
import pytest

from gym import features as F
from gym import history as H
from gym import questions as Q
from gym import train as T
from gym.store import Store

HINTS = ["binary_sensor.motion", "sensor.power", "media_player.tv"]
DAY = time.mktime(time.strptime("2026-12-01 08:00", "%Y-%m-%d %H:%M"))


def make_sensor(store, **kw):
    d = dict(slug="smart_occupancy", name="Smart occupancy", classes=["empty", "occupied"], hints=HINTS,
             interval=2, window=40)
    d.update(kw)
    return store.sensor(store.save_sensor(d))


def record(store, sensor, t0, cls, minutes, rng):
    """Samples for `minutes` of a room that is `cls`; returns the end time."""
    t, last = t0, {e: t0 - 600 for e in HINTS}
    motion = "off"
    while t < t0 + minutes * 60:
        if cls == "occupied" and rng.random() < 0.15:
            motion = "on" if motion == "off" else "off"
            last["binary_sensor.motion"] = t
        elif cls == "empty":
            motion = "off"
        power = (80 if cls == "occupied" else 5) + rng.normal(0, 4)
        tv = "playing" if cls == "occupied" and rng.random() < 0.7 else "off"
        store.add_sample(sensor["id"], t, {"binary_sensor.motion": [motion, last["binary_sensor.motion"]],
                                            "sensor.power": [f"{power:.1f}", t], "media_player.tv": [tv, last["media_player.tv"]]})
        t += 2
    return t


def teach(store, sensor, sessions, seed=1):
    rng = np.random.default_rng(seed)
    for t0, cls in sessions:
        end = record(store, sensor, t0, cls, 10, rng)
        store.add_label(sensor["id"], t0, end, cls, "taught")


SESSIONS = [(DAY + k * 2400, c) for k, c in enumerate(["empty", "occupied"] * 4)]


@pytest.fixture
def store(tmp_path):
    return Store(str(tmp_path / "db.sqlite"))


def test_encoder_numbers_and_states():
    samples = [(100.0, {"sensor.power": ["5.0", 90], "media_player.tv": ["off", 50]}),
               (102.0, {"sensor.power": ["15.0", 102], "media_player.tv": ["playing", 101]})]
    enc = F.Encoder(["sensor.power", "media_player.tv", "light.gone"], samples)
    assert enc.spec[0][0] == "num" and enc.spec[1] == ("cat", ["off", "playing"]) and enc.spec[2] == ("cat", [])
    m = enc.matrix(samples)
    assert m.shape == (2, enc.channels) == (2, 1 + 2 + 3 + 2)
    assert m[0, 0] == pytest.approx(-1) and m[1, 0] == pytest.approx(1)     # (x - mean) / std
    assert list(m[1, 1:3]) == [0, 1]


def test_save_sensor_checks_input(store):
    with pytest.raises(ValueError):
        store.save_sensor(dict(slug="Bad Id", classes=["a", "b"], hints=HINTS))
    with pytest.raises(ValueError):
        store.save_sensor(dict(slug="ok", classes=["a"], hints=HINTS))
    make_sensor(store)
    with pytest.raises(ValueError, match="already exists"):
        make_sensor(store)


def test_split_keeps_every_state_in_test_and_train(store):
    s = make_sensor(store)
    teach(store, s, SESSIONS)
    _, items = T.dataset(store, s)
    tr, te = T.split(items)
    assert {x["cls"] for x in tr} == {x["cls"] for x in te} == {"empty", "occupied"}
    assert not {x["group"] for x in tr} & {x["group"] for x in te}


def test_one_session_per_state_is_refused(store):
    s = make_sensor(store)
    teach(store, s, SESSIONS[:2])
    with pytest.raises(T.TrainError, match="two different times"):
        T.train(store, s, "/tmp/unused", log=lambda m: None)


def test_test_blocks_are_a_setting(store, tmp_path):
    s = make_sensor(store)
    rng = np.random.default_rng(3)
    for k, cls in enumerate(["empty", "occupied"] * 2):       # four 3-minute labels inside one half hour
        t0 = DAY + k * 240
        store.add_label(s["id"], t0, record(store, s, t0, cls, 3, rng), cls, "marked")
    with pytest.raises(T.TrainError, match="30 min or more apart"):
        T.train(store, s, str(tmp_path), log=lambda m: None)
    store.save_sensor({**s, "block": 300}, s["id"])
    s = store.sensor(s["id"])
    assert (s["block"], s["edge"], s["teach_max"]) == (300, 10, 1800)
    assert T.train(store, s, str(tmp_path), log=lambda m: None)["candidate"]["accuracy"] is not None
    with pytest.raises(ValueError, match="twice the look back"):
        store.save_sensor({**s, "window": 200}, s["id"])


def test_old_databases_get_the_old_timing(tmp_path):
    import sqlite3
    db = sqlite3.connect(tmp_path / "old.sqlite")
    db.execute("CREATE TABLE sensors (id INTEGER PRIMARY KEY, slug TEXT UNIQUE NOT NULL, name TEXT NOT NULL, classes TEXT"
               " NOT NULL, hints TEXT NOT NULL, interval REAL NOT NULL, window REAL NOT NULL, created REAL NOT NULL)")
    db.execute("INSERT INTO sensors VALUES (1, 'a', 'A', '[\"x\",\"y\"]', '[\"sensor.p\"]', 2, 120, 0)")
    db.commit()
    db.close()
    s = Store(str(tmp_path / "old.sqlite")).sensor(1)
    assert (s["block"], s["edge"], s["teach_max"]) == (1800, 10, 1800)


def test_label_margins_and_conflicts(store):
    s = make_sensor(store)
    teach(store, s, SESSIONS[:1])
    lab = store.labels(s["id"])[0]
    _, items = T.dataset(store, s)
    assert items and min(x["t"] for x in items) >= lab["start"] + s["edge"]
    store.add_label(s["id"], lab["start"], lab["end"], "occupied", "marked")     # says the opposite
    assert T.dataset(store, s)[1] == []


def test_train_deploys_then_compares(store, tmp_path):
    s = make_sensor(store)
    teach(store, s, SESSIONS)
    m = T.train(store, s, str(tmp_path), log=lambda x: None)
    assert m["candidate"]["accuracy"] >= 0.95 and m["beats_current"] and m["current"] is None
    dep = store.deployed(s["id"])
    model = T.load(dep["path"])
    samples = store.samples(s["id"], SESSIONS[1][0], SESSIONS[1][0] + 300)
    assert model.classes[model.proba(samples, [len(samples) - 1])[0].argmax()] == "occupied"
    m2 = T.train(store, s, str(tmp_path), log=lambda x: None)
    assert m2["current"]["version"] == dep["version"]
    assert store.delete_model(s["id"], store.deployed(s["id"])["id"]) is None   # the running one stays
    other = next(x for x in store.models(s["id"]) if not x["deployed"])
    assert store.delete_model(s["id"], other["id"]) == other["path"]
    assert other["id"] not in [x["id"] for x in store.models(s["id"])]


@pytest.mark.parametrize("learner", ["linear", "trees", "cnn", "gru"])
def test_every_learner_trains_and_answers(store, tmp_path, learner):
    s = make_sensor(store, learner=learner)
    teach(store, s, SESSIONS)
    m = T.train(store, s, str(tmp_path), log=lambda x: None)
    assert m["kind"] == learner and list(m["scores"]) == [learner] and m["candidate"]["accuracy"] >= 0.9
    model = T.load(store.deployed(s["id"])["path"])
    samples = store.samples(s["id"], SESSIONS[1][0], SESSIONS[1][0] + 300)
    assert model.classes[model.proba(samples, [len(samples) - 1])[0].argmax()] == "occupied"


def test_auto_tries_every_learner_and_a_net_needs_enough_windows(store, tmp_path):
    s = make_sensor(store)
    teach(store, s, SESSIONS)
    m = T.train(store, s, str(tmp_path), log=lambda x: None)
    assert m["learner"] == "auto" and list(m["scores"]) == ["linear", "trees", "cnn", "gru"]
    assert m["kind"] in m["scores"]
    models = store.models(s["id"])
    assert sorted(x["kind"] for x in models) == sorted(m["scores"]) and models[0]["kind"] == m["kind"]
    assert [x["kind"] for x in models if x["deployed"]] == [m["kind"]]
    other = next(x for x in models if not x["deployed"])
    assert store.deploy(s["id"], other["id"]) and store.deployed(s["id"])["id"] == other["id"]
    assert not store.deploy(s["id"] + 1, other["id"])
    assert T.usable(dict(s, learner="auto"), 20, 50, lambda x: None) == ["linear", "trees"]
    with pytest.raises(T.TrainError, match="CNN cannot train"):
        T.usable(dict(s, learner="cnn"), 20, 50, lambda x: None)
    with pytest.raises(ValueError, match="the model is"):
        store.save_sensor({**s, "learner": "magic"}, s["id"])


def test_sealed_answers_never_train(store, tmp_path):
    s = make_sensor(store)
    teach(store, s, SESSIONS)
    lab = store.labels(s["id"])[-1]                           # the first session, empty
    store.add_label(s["id"], lab["start"] + 200, lab["start"] + 240, "empty", "answered", sealed=True)
    _, items = T.dataset(store, s)
    sealed = [x for x in items if x["sealed"]]
    assert sealed
    near = [x for x in items if not x["sealed"] and abs(x["t"] - sealed[0]["t"]) < T.EMBARGO_S]
    assert near == []
    m = T.train(store, s, str(tmp_path), log=lambda x: None)
    assert m["sealed"]["n"] == len(sealed)


def test_unsure_moments():
    preds = [{"ts": 1000 + 2 * k, "cls": "a", "conf": 0.9} for k in range(10)]
    preds += [{"ts": 1020 + 2 * k, "cls": "a", "conf": 0.5} for k in range(8)]
    assert Q.unsure_moments(preds) == [1020]
    flips = [{"ts": 2000 + 5 * k, "cls": "ab"[k % 2], "conf": 0.9} for k in range(5)]
    assert Q.unsure_moments(flips)


def test_questions_ask_hide_and_answer(store, monkeypatch):
    s = make_sensor(store)
    day = "2026-12-01"
    t = Q.drawn(day, s["id"])
    rng = np.random.default_rng(3)
    record(store, s, t - 300, "occupied", 10, rng)
    store.add_prediction(s["id"], t, "empty", 0.8)
    assert Q.scan(store, s, now=t + Q.WAIT_S + 1) == 1
    q = store.questions(s["id"], day)[0]
    assert q["kind"] == "random" and q["sealed"] and q["guess"] == "empty"
    assert "guess" not in Q.view(q, day) and Q.view(q, "2026-12-02")["guess"] == "empty"
    assert Q.scan(store, s, now=t + Q.WAIT_S + 60) == 0
    monkeypatch.setattr(Q, "day_of", lambda _t: day)
    Q.answer(store, s, q["id"], "occupied")
    lab = store.labels(s["id"])[0]
    assert lab["how"] == "answered" and lab["sealed"] and lab["cls"] == "occupied"
    assert Q.checked(store, s["id"]) == (0.0, 1)
    with pytest.raises(ValueError):
        Q.answer(store, s, q["id"], "empty")


def test_api(tmp_path):
    from gym.main import App
    from gym.server import make_handler
    app = App({"ha_url": None, "ha_token": None, "data": str(tmp_path), "port": 0, "ingress": False, "mqtt": None})
    srv = ThreadingHTTPServer(("127.0.0.1", 0), make_handler(app))
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{srv.server_port}/"

    def call(path, method="GET", body=None):
        req = urllib.request.Request(base + path, method=method, data=None if body is None else json.dumps(body).encode())
        try:
            with urllib.request.urlopen(req) as r:
                return r.status, json.loads(r.read()) if path.startswith("api") else r.read()
        except urllib.error.HTTPError as e:
            return e.code, json.loads(e.read())

    assert call("")[0] == 200 and call("app.js")[0] == 200
    code, out = call("api/sensors", "POST", dict(slug="room", name="Room", classes=["empty", "occupied"], hints=HINTS))
    sid = out["id"]
    assert call("api/sensors", "POST", dict(slug="room", classes=["a", "b"], hints=HINTS))[0] == 400
    assert call(f"api/sensors/{sid}/teach", "POST", {"cls": "occupied"})[0] == 200
    assert call(f"api/sensors/{sid}")[1]["teaching"]["cls"] == "occupied"
    assert call(f"api/sensors/{sid}/teach", "POST", {"cls": None})[0] == 200
    assert call(f"api/sensors/{sid}/teach", "POST", {"cls": "nonsense"})[0] == 400
    assert call(f"api/sensors/{sid}/labels", "POST", {"start": time.time() - 600, "end": time.time(), "cls": "empty"})[0] == 200
    detail = call(f"api/sensors/{sid}")[1]
    assert sorted(l["how"] for l in detail["labels"]) == ["marked", "taught"]
    assert call(f"api/sensors/{sid}/train", "POST")[0] == 200
    for _ in range(50):
        job = call(f"api/sensors/{sid}")[1]["job"]
        if not job["running"]:
            break
        time.sleep(0.1)
    assert "not enough" in job["error"]
    tl = call(f"api/sensors/{sid}/timeline?start={time.time() - 3600}&end={time.time()}")[1]
    assert set(tl["hints"]) == set(HINTS) and len(tl["labels"]) == 2
    assert call(f"api/sensors/{sid}/timeline?start=10&end=5")[0] == 400
    assert call(f"api/sensors/{sid}", "DELETE")[0] == 200 and call(f"api/sensors/{sid}")[0] == 404
    srv.shutdown()


def test_recorder_answer_parsed():
    from gym.ha import changes
    got = changes([[{"entity_id": "binary_sensor.motion", "state": "off", "last_changed": "2026-12-01T06:00:00+00:00",
                     "attributes": {}}, {"state": "on", "last_changed": "2026-12-01T06:00:30+00:00"}], []])
    import datetime
    t0 = datetime.datetime(2026, 12, 1, 6, tzinfo=datetime.timezone.utc).timestamp()
    assert got == {"binary_sensor.motion": [(t0, "off"), (t0 + 30, "on")]}


class FakeRecorder:
    """Motion on for the first 100 s of every 1000 s from DAY - 3 days; power appears a day in."""
    error = None

    def __init__(self):
        self.calls = []

    def history(self, entities, a, b):
        self.calls.append((a, b))
        out, t0 = {}, DAY - 3 * 86400
        every = [(t0 + k * 1000 + d, st) for k in range(int((b - t0) // 1000) + 1) for d, st in ((0, "on"), (100, "off"))]
        before = [x for x in every if x[0] <= a]
        # like the recorder: the state at the start, dated to the start, then the changes
        out["binary_sensor.motion"] = [(a, before[-1][1])] + [x for x in every if a < x[0] < b]
        if b > DAY - 2 * 86400:
            out["sensor.power"] = [(max(a, DAY - 2 * 86400), "42")]
        return out


def test_history_fills_the_days_before_the_first_sample(store):
    s = make_sensor(store, interval=10, window=60)
    store.add_sample(s["id"], DAY, {"sensor.power": ["42", DAY - 5]})
    job = {"running": True, "done": 0, "days": 0, "samples": 0, "error": None}
    rec = FakeRecorder()
    H.load(rec, store, s["id"], 3, job)
    assert job["error"] is None and not job["running"] and job["done"] == 3 == len(rec.calls)
    rows = store.samples(s["id"], 0, DAY - 1)
    assert rows[0][0] == DAY - 3 * 86400 and rows[-1][0] == DAY - 10 and len(rows) == job["samples"] == 3 * 8640
    assert all(b - a == 10 for (a, _), (b, _) in zip(rows, rows[1:]))
    by_t = dict(rows)
    at = DAY - 3 * 86400 + 50 * 1000
    assert by_t[at + 50]["binary_sensor.motion"] == ["on", at] and by_t[at + 150]["binary_sensor.motion"] == ["off", at + 100]
    assert "sensor.power" not in by_t[DAY - 2 * 86400 - 10] and by_t[DAY - 2 * 86400]["sensor.power"][0] == "42"
    # a day's first state keeps when it really changed, not the start of the request
    assert by_t[DAY - 86400]["sensor.power"] == ["42", DAY - 2 * 86400]


def test_timeline_changes_and_holes(store):
    s = make_sensor(store, interval=2, window=8)
    for t in [0, 2, 4, 6, 20, 22]:
        store.add_sample(s["id"], DAY + t, {"binary_sensor.motion": ["on" if t in (4, 6) else "off", DAY]})
    d = H.timeline(store, s, DAY, DAY + 30)
    assert d["hints"]["binary_sensor.motion"] == [[DAY, "off"], [DAY + 4, "on"], [DAY + 8, None], [DAY + 20, "off"]]
    assert d["hints"]["sensor.power"] == [[DAY, None]] and d["until"] == DAY + 22


class Calls:
    """Stands in for MQTT and Home Assistant's actions: records what was sent."""
    connected, url, error = True, "fake", None

    def __init__(self):
        self.sent = []

    def publish(self, topic, payload, retain=False):
        self.sent.append((topic, payload))

    def call(self, domain, service, data):
        self.sent.append((f"{domain}.{service}", data))
        return True


class Fixed:
    """A model core that always says 'occupied'."""
    def predict(self, X):
        return np.full(len(X), 0.9)


def app_with(tmp_path, **kw):
    from gym.main import App
    app = App({"ha_url": None, "ha_token": None, "data": str(tmp_path), "port": 0, "ingress": False, "mqtt": None, **kw})
    app.mqtt = app.ha = Calls()
    return app


def test_options_are_kept_in_range():
    from gym.main import options
    o = options({"history_days": 90, "keep_days": "3", "notify_questions": False, "log_level": "LOUD"}.get)
    assert o == {"history_days": 30, "keep_days": 7, "notify_questions": False, "log_level": "info"}
    assert options(lambda k: None)["notify_questions"] is True
    assert options({"notify_questions": "false"}.get)["notify_questions"] is False


def test_unavailable_until_it_fits_and_after_settings_change(tmp_path):
    app = app_with(tmp_path)
    s = make_sensor(app.store, interval=2, window=8)
    teach(app.store, s, [(DAY, "occupied")])
    now = app.store.last_samples(s["id"], 1)[0][0]
    app.infer(s, now)
    assert ("sensorgym/smart_occupancy/available", "offline") in app.mqtt.sent and s["id"] not in app.live
    enc = F.Encoder(HINTS, app.store.samples(s["id"]))
    app.store.add_model(s["id"], "v1", "m.pkl", "trees", {"candidate": {"accuracy": 0.9}}, True)
    app.models[s["id"]] = ("m.pkl", T.Model("trees", s["classes"], enc, F.steps_of(s), Fixed()))
    app.infer(s, now)
    assert app.live[s["id"]]["cls"] == "occupied" and app.mqtt.sent[-3][1] == "online"
    app.store.save_sensor(dict(s, hints=HINTS[:2]), s["id"])
    app.infer(app.store.sensor(s["id"]), now)
    assert s["id"] not in app.live and "train again" in app.stale[s["id"]]
    assert app.mqtt.sent[-1] == ("sensorgym/smart_occupancy/available", "offline")


def test_questions_notification_comes_and_goes(tmp_path, monkeypatch):
    app = app_with(tmp_path)
    s = make_sensor(app.store)
    app.notify()
    assert app.ha.sent[-1][0] == "persistent_notification.dismiss" and app.asking == 0
    today = Q.day_of(time.time())
    qid = app.store.add_question(s["id"], time.time() - 600, "random", True, today, None)
    n = len(app.ha.sent)
    app.notify()
    app.notify()                                  # nothing new: nothing sent again
    assert len(app.ha.sent) == n + 1 and "1 question for you" in app.ha.sent[-1][1]["message"]
    app.store.answer(s["id"], qid, Q.CANT_TELL)
    app.notify()
    assert app.ha.sent[-1][0] == "persistent_notification.dismiss"
    app.s["notify_questions"] = False             # switched off: a new question raises nothing
    app.store.add_question(s["id"], time.time() - 300, "unsure", False, today, None)
    n = len(app.ha.sent)
    app.notify()
    assert len(app.ha.sent) == n and app.asking == 0


def test_delete_removes_model_files(tmp_path):
    app = app_with(tmp_path)
    s = make_sensor(app.store)
    path = tmp_path / "m.pkl"
    path.write_bytes(b"x")
    app.store.add_model(s["id"], "v1", str(path), "trees", {}, True)
    app.delete(s)
    assert not path.exists() and app.store.sensor(s["id"]) is None
    assert ("homeassistant/sensor/sensorgym_smart_occupancy/config", "") in app.mqtt.sent


def test_demo_room(tmp_path):
    from gym import demo
    from gym.ha import last_changed
    ha, now = demo.FakeHA(), time.time()
    states = ha.states()
    assert set(states) == set(demo.ENTITIES)
    for e, st in states.items():                 # the live states continue the recorder's story
        hist = ha.history([e], now - 7200, now)[e]
        assert hist[-1][1] == st["state"] and last_changed(st) <= now
    from gym.main import App
    app = App({"ha_url": None, "ha_token": None, "data": str(tmp_path), "port": 0, "ingress": False, "mqtt": None,
               "demo": True, "history_days": 1})
    s = app.store.sensors()[0]
    assert s["slug"] == "living_room_occupancy"
    for _ in range(100):
        if not app.loads[s["id"]]["running"]:
            break
        time.sleep(0.1)
    assert app.loads[s["id"]]["error"] is None and app.loads[s["id"]]["samples"] > 17000

"""SensorGym: smart sensors that learn from Home Assistant hints.

  python3 -m gym          # as a Home Assistant app, or standalone with the settings below

Inside Home Assistant (SUPERVISOR_TOKEN set) it reads states through the Supervisor,
publishes to the MQTT broker the Supervisor names, keeps its data in /data, reads its
options from /data/options.json and serves its page through ingress. Standalone it takes
HA_URL and HA_TOKEN (a long-lived access token), MQTT_HOST, MQTT_PORT, MQTT_USER,
MQTT_PASSWORD, DATA_DIR and PORT from the environment, and the options as HISTORY_DAYS,
KEEP_DAYS, NOTIFY_QUESTIONS and LOG_LEVEL. Without MQTT it still records, learns and shows
its answers on its page. DEMO=1 (or --demo) plays a made-up room instead of Home Assistant.

Every second it samples the hints of each smart sensor that is due, runs its model on
the latest window, publishes the answer, closes teach sessions that ran too long and,
every few minutes, asks the day's questions.
"""

import json
import logging
import os
import sys
import threading
import time
import traceback
import urllib.request

from . import features as F
from . import history as H
from . import questions as Q
from . import train as T
from .ha import HA, Mqtt, config_topic, discovery, last_changed
from .store import KEEP_DAYS, Store

log = logging.getLogger("sensorgym")
PUBLISH_EVERY_S = 60
SCAN_EVERY_S = 300


LOG_LEVELS = ("debug", "info", "warning", "error")


def options(get):
    """The user's options, from options.json or the environment, kept inside their ranges."""
    num = lambda k, d, lo, hi: max(lo, min(hi, int(float(get(k) or d))))
    level = str(get("log_level") or "info").lower()
    return {"history_days": num("history_days", H.DAYS, 1, 30), "keep_days": num("keep_days", KEEP_DAYS, 7, 60),
            "notify_questions": str(get("notify_questions") if get("notify_questions") is not None else True).lower()
            in ("true", "1", "yes", "on"),
            "log_level": level if level in LOG_LEVELS else "info"}


def settings():
    token = os.environ.get("SUPERVISOR_TOKEN")
    if os.environ.get("DEMO") or "--demo" in sys.argv:
        return {"ha_url": None, "ha_token": None, "data": os.environ.get("DATA_DIR", "demo-data"),
                "port": int(os.environ.get("PORT", "8099")), "ingress": False, "mqtt": None, "demo": True,
                **options(lambda k: os.environ.get(k.upper()))}
    if token:
        try:
            with open("/data/options.json") as f:
                opts = json.load(f)
        except (OSError, ValueError):
            opts = {}
        s = {"ha_url": "http://supervisor/core", "ha_token": token, "data": "/data", "port": 8099, "ingress": True,
             "mqtt": None, **options(opts.get)}
        try:
            req = urllib.request.Request("http://supervisor/services/mqtt", headers={"Authorization": "Bearer " + token})
            with urllib.request.urlopen(req, timeout=10) as r:
                m = json.loads(r.read())["data"]
            s["mqtt"] = {"host": m["host"], "port": m.get("port", 1883), "user": m.get("username"),
                         "password": m.get("password")}
        except Exception as e:
            log.warning("no MQTT broker from the Supervisor (%s): answers are not published", e)
        return s
    e = os.environ.get
    return {"ha_url": e("HA_URL"), "ha_token": e("HA_TOKEN"), "data": e("DATA_DIR", "data"),
            "port": int(e("PORT", "8099")), "ingress": False, **options(lambda k: e(k.upper())),
            "mqtt": {"host": e("MQTT_HOST"), "port": int(e("MQTT_PORT", "1883")), "user": e("MQTT_USER"),
                     "password": e("MQTT_PASSWORD")} if e("MQTT_HOST") else None}


class App:
    def __init__(self, s):
        os.makedirs(s["data"], exist_ok=True)
        s = {**options(lambda k: None), **s}
        self.s = s
        self.store = Store(os.path.join(s["data"], "sensorgym.db"))
        self.models_dir = os.path.join(s["data"], "models")
        if s.get("demo"):
            from .demo import FakeHA, example
            self.ha = FakeHA()
        else:
            self.ha = HA(s["ha_url"], s["ha_token"])
        self.live = {}          # sensor id -> {cls, conf, probs, ts, published}
        self.jobs = {}          # sensor id -> {running, log, error, metrics, done, total, now, scores}
        self.loads = {}         # sensor id -> {running, done, days, samples, error}: history being loaded
        self.models = {}        # sensor id -> (path, Model)
        self.due = {}
        self.entities = {}
        self.stale = {}         # sensor id -> why its model no longer fits its settings
        self.available = {}     # sensor id -> last availability published
        self.asking = None      # open questions the notification last said
        self.mqtt = Mqtt(**s["mqtt"], on_connect=self.announce_all) if s["mqtt"] else None
        for sensor in self.store.sensors():   # a teach session cut short by a restart ends here
            lab = self.store.open_label(sensor["id"])
            if lab:
                self.store.close_label(lab["id"], max(lab["start"] + 1, time.time()))
        if s.get("demo") and not self.store.sensors():
            self.start_history(self.store.save_sensor(example()))

    # ------------------------------------------------------------ MQTT
    def announce(self, sensor):
        if self.mqtt:
            self.mqtt.publish(config_topic(sensor["slug"]), discovery(sensor), retain=True)
            self.available.pop(sensor["id"], None)
            self.set_available(sensor, sensor["id"] in self.live)
            self.publish(sensor, force=True)

    def announce_all(self):
        for sensor in self.store.sensors():
            self.announce(sensor)

    def forget(self, slug):
        if self.mqtt:
            self.mqtt.publish(config_topic(slug), "", retain=True)
            self.mqtt.publish(f"sensorgym/{slug}/available", "", retain=True)

    def set_available(self, sensor, on):
        """A sensor is available while it has a model that fits it and a full, fresh window of hints."""
        if self.mqtt and self.available.get(sensor["id"]) != on:
            self.mqtt.publish(f"sensorgym/{sensor['slug']}/available", "online" if on else "offline", retain=True)
            self.available[sensor["id"]] = on

    def notify(self):
        """One Home Assistant notification while any sensor has a question open, gone when none has."""
        today = Q.day_of(time.time())
        n = sum(1 for s in self.store.sensors() for q in self.store.questions(s["id"], today) if not q["answer"])
        n = n if self.s["notify_questions"] else 0
        if n == self.asking:
            return
        ok = self.ha.call("persistent_notification", "create", {
            "notification_id": "sensorgym_questions", "title": "SensorGym",
            "message": f"SensorGym has {n} question{'s' if n > 1 else ''} for you: what was happening at a "
                       "moment today? Open SensorGym from the sidebar to answer. Answers teach your smart "
                       "sensors and check how accurate they really are."}) if n else \
            self.ha.call("persistent_notification", "dismiss", {"notification_id": "sensorgym_questions"})
        if ok:
            self.asking = n

    def attributes(self, sensor):
        sid = sensor["id"]
        live = self.live.get(sid) or {}
        dep = self.store.deployed(sid)
        acc, n = Q.checked(self.store, sid)
        lab = self.store.open_label(sid)
        today = Q.day_of(time.time())
        return {"confidence": live.get("conf"), "probabilities": live.get("probs"),
                "accuracy": dep["metrics"]["candidate"]["accuracy"] if dep else None,
                "checked_accuracy": acc, "checked_answers": n,
                "model": f"{dep['kind']} {dep['version']}" if dep else None,
                "teaching": lab["cls"] if lab else None, "retrain": self.stale.get(sid),
                "open_questions": sum(1 for q in self.store.questions(sid, today) if not q["answer"])}

    def publish(self, sensor, force=False):
        live = self.live.get(sensor["id"])
        if not self.mqtt or not live:
            return
        last = live.get("published")
        if force or not last or last[0] != live["cls"] or abs(last[1] - live["conf"]) >= 0.05 \
                or time.time() - last[2] >= PUBLISH_EVERY_S:
            self.mqtt.publish(f"sensorgym/{sensor['slug']}/state", live["cls"])
            self.mqtt.publish(f"sensorgym/{sensor['slug']}/attributes", self.attributes(sensor))
            live["published"] = (live["cls"], live["conf"], time.time())

    # ------------------------------------------------------------ the loop
    def model(self, sid):
        dep = self.store.deployed(sid)
        if not dep:
            self.models.pop(sid, None)
            return None
        if self.models.get(sid, (None,))[0] != dep["path"]:
            try:
                self.models[sid] = (dep["path"], T.load(dep["path"]))
            except Exception as e:
                log.error("cannot load %s: %s", dep["path"], e)
                self.models[sid] = (dep["path"], None)
        return self.models[sid][1]

    def infer(self, sensor, now):
        model, sid = self.model(sensor["id"]), sensor["id"]
        self.stale.pop(sid, None)
        if model and (model.enc.hints != sensor["hints"] or model.steps != F.steps_of(sensor)
                      or model.classes != sensor["classes"]):
            self.stale[sid] = "its hints, states or timing changed after the last training: train again"
            model = None
        samples = self.store.last_samples(sid, model.steps) if model else []
        if not model or len(samples) < model.steps or now - samples[-1][0] > 2 * sensor["interval"] \
                or not F.whole(samples, len(samples) - 1, model.steps, sensor["window"]):
            self.live.pop(sid, None)
            self.set_available(sensor, False)
            return
        p = model.proba(samples, [len(samples) - 1])[0]
        k = int(p.argmax())
        live = self.live.setdefault(sensor["id"], {})
        live.update(cls=model.classes[k], conf=round(float(p[k]), 3), ts=now,
                    probs={c: round(float(v), 3) for c, v in zip(model.classes, p)})
        self.store.add_prediction(sensor["id"], now, live["cls"], live["conf"])
        self.set_available(sensor, True)
        self.publish(sensor)

    def tick(self, now):
        sensors = [s for s in self.store.sensors() if now >= self.due.get(s["id"], 0)]
        if not sensors:
            return
        states = self.ha.states()
        if states is None:
            return
        self.entities = states
        for s in sensors:
            self.due[s["id"]] = now + s["interval"]
            self.store.add_sample(s["id"], now, {e: [states[e]["state"], last_changed(states[e])]
                                                 for e in s["hints"] if e in states})
            lab = self.store.open_label(s["id"])
            if lab and now - lab["start"] > s["teach_max"]:
                self.store.close_label(lab["id"], lab["start"] + s["teach_max"])
            try:
                self.infer(s, now)
            except Exception:
                log.error("%s: %s", s["slug"], traceback.format_exc())

    def run(self):
        last_scan = last_prune = 0
        while True:
            now = time.time()
            try:
                self.tick(now)
                if now - last_scan >= SCAN_EVERY_S:
                    last_scan = now
                    for s in self.store.sensors():
                        if Q.scan(self.store, s, now):
                            self.publish(s, force=True)
                    self.notify()
                if now - last_prune >= 3600:
                    last_prune = now
                    self.store.prune(now, self.s["keep_days"])
            except Exception:
                log.error(traceback.format_exc())
            time.sleep(max(0.05, 1 - (time.time() - now)))

    def delete(self, sensor):
        for m in self.store.models(sensor["id"]):
            try:
                os.remove(m["path"])
            except OSError:
                pass
        self.store.delete_sensor(sensor["id"])
        for d in (self.live, self.models, self.stale, self.available, self.due):
            d.pop(sensor["id"], None)
        self.forget(sensor["slug"])

    # ------------------------------------------------------------ history
    def start_history(self, sid, days=None):
        days = days or self.s["history_days"]
        job = self.loads.get(sid)
        if job and job["running"]:
            raise ValueError("already loading history")
        job = self.loads[sid] = {"running": True, "done": 0, "days": days, "samples": 0, "error": None}
        threading.Thread(target=H.load, args=(self.ha, self.store, sid, days, job), daemon=True).start()

    # ------------------------------------------------------------ training
    def start_training(self, sid):
        job = self.jobs.get(sid)
        if job and job["running"]:
            raise ValueError("already training")
        job = self.jobs[sid] = {"running": True, "log": [], "error": None, "metrics": None, "started": time.time()}

        def work():
            try:
                job["metrics"] = T.train(self.store, self.store.sensor(sid), self.models_dir, job["log"].append,
                                         lambda done, total, kind, scores: job.update(done=done, total=total, now=kind, scores=scores))
                s = self.store.sensor(sid)
                self.model(sid)
                self.announce(s)    # the options or accuracy may have changed
            except T.TrainError as e:
                job["error"] = str(e)
            except Exception as e:
                job["error"] = f"training failed: {e}"
                log.error(traceback.format_exc())
            finally:
                job["running"] = False
        threading.Thread(target=work, daemon=True).start()


def main():
    s = settings()
    logging.basicConfig(level=s["log_level"].upper(), format="%(asctime)s %(levelname)s %(message)s")
    from .server import serve
    app = App(s)
    log.info("SensorGym %s: %s, MQTT %s", os.environ.get("BUILD_VERSION", "dev"),
             "demo room" if s.get("demo") else s["ha_url"] or "no Home Assistant",
             "at " + s["mqtt"]["host"] if s["mqtt"] else "not set up")
    threading.Thread(target=app.run, daemon=True).start()
    serve(app)


if __name__ == "__main__":
    main()

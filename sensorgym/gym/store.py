"""SQLite under DATA_DIR: smart sensors, the hint states sampled for them, labels,
questions, predictions and models. One connection behind a lock: the sampler, the
web server and training all use it."""

import json
import re
import sqlite3
import threading
import time

KEEP_DAYS = 14          # unlabelled samples older than this are dropped (at 2 s, a day is ~15 MB a sensor)
PREDICTIONS_DAYS = 3

SCHEMA = """
CREATE TABLE IF NOT EXISTS sensors (id INTEGER PRIMARY KEY, slug TEXT UNIQUE NOT NULL, name TEXT NOT NULL,
  classes TEXT NOT NULL, hints TEXT NOT NULL, interval REAL NOT NULL, window REAL NOT NULL, created REAL NOT NULL);
CREATE TABLE IF NOT EXISTS samples (sensor INTEGER NOT NULL, ts REAL NOT NULL, v TEXT NOT NULL);
CREATE INDEX IF NOT EXISTS samples_by_time ON samples (sensor, ts);
CREATE TABLE IF NOT EXISTS labels (id INTEGER PRIMARY KEY, sensor INTEGER NOT NULL, start REAL NOT NULL, end REAL,
  cls TEXT NOT NULL, how TEXT NOT NULL, sealed INTEGER NOT NULL DEFAULT 0, created REAL NOT NULL);
CREATE TABLE IF NOT EXISTS predictions (sensor INTEGER NOT NULL, ts REAL NOT NULL, cls TEXT NOT NULL, conf REAL NOT NULL);
CREATE INDEX IF NOT EXISTS predictions_by_time ON predictions (sensor, ts);
CREATE TABLE IF NOT EXISTS questions (id INTEGER PRIMARY KEY, sensor INTEGER NOT NULL, at REAL NOT NULL,
  kind TEXT NOT NULL, sealed INTEGER NOT NULL, day TEXT NOT NULL, guess TEXT, answer TEXT, answered REAL);
CREATE TABLE IF NOT EXISTS models (id INTEGER PRIMARY KEY, sensor INTEGER NOT NULL, version TEXT NOT NULL,
  path TEXT NOT NULL, kind TEXT NOT NULL, metrics TEXT NOT NULL, deployed INTEGER NOT NULL DEFAULT 0,
  created REAL NOT NULL);
"""

# How much a label teaches: a person's word counts fully, a system's suggestion half (the bench's rule).
WEIGHT = {"taught": 1.0, "marked": 1.0, "answered": 1.0, "suggested": 0.5}
# A sensor's timing, in seconds: the length of the blocks held out to test on, how much of each label's
# start and end is left out, and how long "It is … now" teaches before it stops by itself.
TIMING = {"block": 1800, "edge": 10, "teach_max": 1800}
# What a sensor learns with, simplest first; "auto" tries every one that can train (train.usable).
LEARNERS = {"linear": "Linear", "trees": "Trees", "cnn": "CNN", "gru": "Sequence (GRU)"}
SLUG_RE = re.compile(r"^[a-z][a-z0-9_]{0,40}$")


class Store:
    def __init__(self, path):
        self.db = sqlite3.connect(path, check_same_thread=False)
        self.db.row_factory = sqlite3.Row
        self.lock = threading.RLock()
        with self.lock:
            self.db.execute("PRAGMA journal_mode=WAL")
            if self.db.execute("PRAGMA auto_vacuum").fetchone()[0] != 2:
                self.db.execute("PRAGMA auto_vacuum=INCREMENTAL")   # so pruning gives the space back
                self.db.execute("VACUUM")                            # once: it only takes effect after a vacuum
            self.db.executescript(SCHEMA)
            have = {r[1] for r in self.db.execute("PRAGMA table_info(sensors)")}
            added = {k: f"REAL NOT NULL DEFAULT {v}" for k, v in TIMING.items()}
            added["learner"] = "TEXT NOT NULL DEFAULT 'auto'"
            for col, ddl in added.items():        # sensors made before these settings get the old behaviour
                if col not in have:
                    self.db.execute(f"ALTER TABLE sensors ADD COLUMN {col} {ddl}")

    def _q(self, sql, args=()):
        with self.lock:
            return [dict(r) for r in self.db.execute(sql, args).fetchall()]

    def _x(self, sql, args=()):
        with self.lock, self.db:
            return self.db.execute(sql, args).lastrowid

    # ------------------------------------------------------------ sensors
    @staticmethod
    def _sensor(r):
        r["classes"], r["hints"] = json.loads(r["classes"]), json.loads(r["hints"])
        return r

    def sensors(self):
        return [self._sensor(r) for r in self._q("SELECT * FROM sensors ORDER BY id")]

    def sensor(self, sid):
        rows = self._q("SELECT * FROM sensors WHERE id=?", (sid,))
        return self._sensor(rows[0]) if rows else None

    def save_sensor(self, d, sid=None):
        """Create or update a sensor from user input; raises ValueError on bad input."""
        slug, name = str(d.get("slug", "")).strip(), str(d.get("name", "")).strip()
        classes = [str(c).strip() for c in d.get("classes", []) if str(c).strip()]
        hints = [str(h).strip() for h in d.get("hints", []) if str(h).strip()]
        interval, window = float(d.get("interval", 2)), float(d.get("window", 120))
        old = self.sensor(sid) if sid is not None else None
        block, edge, teach_max = (float(d.get(k) if d.get(k) is not None else (old or TIMING)[k]) for k in TIMING)
        learner = str(d.get("learner") or (old or {}).get("learner") or "auto")
        if not SLUG_RE.match(slug):
            raise ValueError("the id must be lower case letters, digits and _, starting with a letter")
        if len(set(classes)) < 2 or len(set(classes)) != len(classes):
            raise ValueError("give at least two different states")
        if not hints:
            raise ValueError("pick at least one hint entity")
        if not (1 <= interval <= 60 and interval * 4 <= window <= 3600):
            raise ValueError("interval 1-60 s, window at least 4 intervals and at most an hour")
        if not 300 <= block <= 86400 or block < 2 * window:
            raise ValueError("test blocks 5 min to a day, and at least twice the look back")
        if not 0 <= edge <= 600:
            raise ValueError("label edges left out: 0 to 600 s")
        if not 60 <= teach_max <= 12 * 3600:
            raise ValueError("teaching stops by itself after 1 min to 12 h")
        if learner != "auto" and learner not in LEARNERS:
            raise ValueError("the model is auto, " + ", ".join(LEARNERS))
        args = (slug, name or slug, json.dumps(classes), json.dumps(hints), interval, window, block, edge, teach_max,
                learner)
        try:
            if sid is None:
                return self._x("INSERT INTO sensors (slug, name, classes, hints, interval, window, block, edge, teach_max,"
                               " learner, created) VALUES (?,?,?,?,?,?,?,?,?,?,?)", args + (time.time(),))
            if old and set(old["classes"]) - set(classes) and self._q(
                    "SELECT 1 FROM labels WHERE sensor=? AND cls NOT IN (%s) LIMIT 1" % ",".join("?" * len(classes)),
                    (sid, *classes)):
                raise ValueError("a state that has labels cannot be removed: delete its labels first")
            self._x("UPDATE sensors SET slug=?, name=?, classes=?, hints=?, interval=?, window=?, block=?, edge=?,"
                    " teach_max=?, learner=? WHERE id=?",
                    args + (sid,))
            return sid
        except sqlite3.IntegrityError:
            raise ValueError(f"a sensor with the id {slug} already exists")

    def delete_sensor(self, sid):
        with self.lock, self.db:
            for t in ("samples", "labels", "predictions", "questions", "models"):
                self.db.execute(f"DELETE FROM {t} WHERE sensor=?", (sid,))
            self.db.execute("DELETE FROM sensors WHERE id=?", (sid,))

    # ------------------------------------------------------------ samples
    def add_sample(self, sid, ts, values):
        self._x("INSERT INTO samples VALUES (?,?,?)", (sid, ts, json.dumps(values)))

    def add_samples(self, sid, rows):
        with self.lock, self.db:
            self.db.executemany("INSERT INTO samples VALUES (?,?,?)", ((sid, t, json.dumps(v)) for t, v in rows))

    def first_sample(self, sid):
        with self.lock:
            return self.db.execute("SELECT MIN(ts) FROM samples WHERE sensor=?", (sid,)).fetchone()[0]

    def samples(self, sid, t0=0, t1=1e12):
        """[(ts, {entity: [state, last_changed]})] in time order."""
        with self.lock:
            rows = self.db.execute("SELECT ts, v FROM samples WHERE sensor=? AND ts>=? AND ts<=? ORDER BY ts",
                                   (sid, t0, t1)).fetchall()
        return [(r[0], json.loads(r[1])) for r in rows]

    def last_samples(self, sid, n):
        with self.lock:
            rows = self.db.execute("SELECT ts, v FROM samples WHERE sensor=? ORDER BY ts DESC LIMIT ?",
                                   (sid, n)).fetchall()
        return [(r[0], json.loads(r[1])) for r in reversed(rows)]

    def prune(self, now=None, keep_days=KEEP_DAYS):
        now = now or time.time()
        self._x("DELETE FROM samples WHERE ts<? AND NOT EXISTS (SELECT 1 FROM labels l JOIN sensors s ON s.id=l.sensor"
                " WHERE l.sensor=samples.sensor AND samples.ts BETWEEN l.start - s.window AND COALESCE(l.end, 1e12))",
                (now - keep_days * 86400,))
        self._x("DELETE FROM predictions WHERE ts<?", (now - PREDICTIONS_DAYS * 86400,))
        with self.lock:
            self.db.execute("PRAGMA incremental_vacuum")

    # ------------------------------------------------------------ labels
    def labels(self, sid):
        return self._q("SELECT * FROM labels WHERE sensor=? ORDER BY start DESC", (sid,))

    def add_label(self, sid, start, end, cls, how, sealed=False):
        s = self.sensor(sid)
        if not s or cls not in s["classes"]:
            raise ValueError("unknown sensor or state")
        if how not in WEIGHT or (end is not None and end <= start):
            raise ValueError("bad label")
        return self._x("INSERT INTO labels (sensor, start, end, cls, how, sealed, created) VALUES (?,?,?,?,?,?,?)",
                       (sid, start, end, cls, how, int(sealed), time.time()))

    def open_label(self, sid):
        rows = self._q("SELECT * FROM labels WHERE sensor=? AND end IS NULL", (sid,))
        return rows[0] if rows else None

    def close_label(self, lid, end):
        self._x("UPDATE labels SET end=? WHERE id=? AND end IS NULL", (end, lid))

    def delete_label(self, sid, lid):
        self._x("DELETE FROM labels WHERE id=? AND sensor=?", (lid, sid))

    # ------------------------------------------------------------ predictions
    def add_prediction(self, sid, ts, cls, conf):
        self._x("INSERT INTO predictions VALUES (?,?,?,?)", (sid, ts, cls, conf))

    def predictions(self, sid, t0, t1):
        return self._q("SELECT ts, cls, conf FROM predictions WHERE sensor=? AND ts>=? AND ts<=? ORDER BY ts",
                       (sid, t0, t1))

    # ------------------------------------------------------------ questions
    def questions(self, sid, day=None):
        if day:
            return self._q("SELECT * FROM questions WHERE sensor=? AND day=? ORDER BY at", (sid, day))
        return self._q("SELECT * FROM questions WHERE sensor=? ORDER BY at DESC", (sid,))

    def add_question(self, sid, at, kind, sealed, day, guess):
        return self._x("INSERT INTO questions (sensor, at, kind, sealed, day, guess) VALUES (?,?,?,?,?,?)",
                       (sid, at, kind, int(sealed), day, guess))

    def answer(self, sid, qid, answer):
        self._x("UPDATE questions SET answer=?, answered=? WHERE id=? AND sensor=?", (answer, time.time(), qid, sid))

    # ------------------------------------------------------------ models
    def add_model(self, sid, version, path, kind, metrics, deployed):
        with self.lock, self.db:
            if deployed:
                self.db.execute("UPDATE models SET deployed=0 WHERE sensor=?", (sid,))
            return self.db.execute("INSERT INTO models (sensor, version, path, kind, metrics, deployed, created)"
                                   " VALUES (?,?,?,?,?,?,?)",
                                   (sid, version, path, kind, json.dumps(metrics), int(deployed), time.time())).lastrowid

    def deploy(self, sid, mid):
        """Run model mid for sensor sid instead of the one running; False if it is not one of its models."""
        with self.lock, self.db:
            if not self.db.execute("SELECT 1 FROM models WHERE id=? AND sensor=?", (mid, sid)).fetchone():
                return False
            self.db.execute("UPDATE models SET deployed=(id=?) WHERE sensor=?", (mid, sid))
            return True

    def delete_model(self, sid, mid):
        """Forget model mid and give back its file's path; None if it is running or not one of the sensor's."""
        with self.lock, self.db:
            row = self.db.execute("SELECT path FROM models WHERE id=? AND sensor=? AND deployed=0", (mid, sid)).fetchone()
            if row:
                self.db.execute("DELETE FROM models WHERE id=?", (mid,))
            return row and row[0]

    def models(self, sid):
        rows = self._q("SELECT * FROM models WHERE sensor=? ORDER BY id DESC", (sid,))
        for r in rows:
            r["metrics"] = json.loads(r["metrics"])
        return rows

    def deployed(self, sid):
        return next((m for m in self.models(sid) if m["deployed"]), None)

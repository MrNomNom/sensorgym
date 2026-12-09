"""The page and its JSON API. Inside Home Assistant only the ingress proxy may connect."""

import json
import logging
import os
import re
import time
import urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from . import history as H
from . import questions as Q

WEB = os.path.join(os.path.dirname(os.path.abspath(__file__)), "web")
INGRESS_PROXY = "172.30.32.2"
STATIC = {"/": ("index.html", "text/html"), "/app.js": ("app.js", "text/javascript")}
log = logging.getLogger("sensorgym")


def sensor_view(app, s, full=False):
    sid = s["id"]
    acc, n = Q.checked(app.store, sid)
    dep = app.store.deployed(sid)
    today = Q.day_of(time.time())
    out = dict(s, live=app.live.get(sid), teaching=app.store.open_label(sid), checked_accuracy=acc,
               checked_answers=n, model=dep and {k: dep[k] for k in ("kind", "version", "metrics")},
               history=app.loads.get(sid), retrain=app.stale.get(sid), first_sample=app.store.first_sample(sid),
               open_questions=[Q.view(q, today) for q in app.store.questions(sid, today) if not q["answer"]])
    if full:
        out.update(labels=app.store.labels(sid)[:200], models=app.store.models(sid)[:20], job=app.jobs.get(sid),
                   answered=[Q.view(q, today) for q in app.store.questions(sid) if q["answer"]][:50])
    return out


def make_handler(app):
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *a):
            pass

        def _send(self, code, body, ctype="application/json"):
            body = body if isinstance(body, bytes) else json.dumps(body).encode()
            self.send_response(code)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(body)

        def _body(self):
            n = int(self.headers.get("Content-Length") or 0)
            return json.loads(self.rfile.read(n) or b"{}") if n <= 1 << 20 else {}

        def _route(self, method):
            if app.s["ingress"] and self.client_address[0] not in (INGRESS_PROXY, "127.0.0.1"):
                return self._send(403, {"error": "open SensorGym from Home Assistant"})
            path, _, query = self.path.partition("?")
            self.query = urllib.parse.parse_qs(query)
            if method == "GET" and path in STATIC:
                name, ctype = STATIC[path]
                with open(os.path.join(WEB, name), "rb") as f:
                    return self._send(200, f.read(), ctype + "; charset=utf-8")
            try:
                out = self.api(method, path)
            except (ValueError, KeyError, TypeError) as e:  # bad input from the page
                return self._send(400, {"error": str(e)})
            except Exception as e:
                log.exception("%s %s", method, path)
                return self._send(500, {"error": str(e)})
            self._send(404 if out is None else 200, {"error": "not found"} if out is None else out)

        def api(self, method, path):
            st = app.store
            if path == "/api/status":
                return {"ha_error": app.ha.error, "mqtt": None if not app.mqtt else app.mqtt.connected,
                        "demo": bool(app.s.get("demo")), "history_days": app.s["history_days"]}
            if path == "/api/entities" and method == "GET":
                states = app.ha.states() or {}
                if not states and app.ha.error:
                    raise ValueError(app.ha.error)
                return sorted(({"entity_id": e, "name": s.get("attributes", {}).get("friendly_name") or e,
                                "state": s.get("state")} for e, s in states.items()), key=lambda x: x["entity_id"])
            if path == "/api/sensors":
                if method == "GET":
                    return [sensor_view(app, s) for s in st.sensors()]
                if method == "POST":
                    sid = st.save_sensor(self._body())
                    app.announce(st.sensor(sid))
                    if app.ha.url or app.s.get("demo"):
                        app.start_history(sid)
                    return {"id": sid}
            m = re.match(r"^/api/sensors/(\d+)(/[a-z]+)?(?:/(\d+))?$", path)
            s = m and st.sensor(int(m.group(1)))
            if not s:
                return None
            sid, sub, item = s["id"], m.group(2), m.group(3) and int(m.group(3))
            if sub is None:
                if method == "GET":
                    return sensor_view(app, s, full=True)
                if method == "PUT":
                    st.save_sensor(self._body(), sid)
                    new = st.sensor(sid)
                    if new["slug"] != s["slug"]:
                        app.forget(s["slug"])
                    app.announce(new)
                    return {"ok": True}
                if method == "DELETE":
                    app.delete(s)
                    return {"ok": True}
            if sub == "/teach" and method == "POST":
                cls, now = self._body().get("cls"), time.time()
                lab = st.open_label(sid)
                if lab:
                    st.close_label(lab["id"], max(now, lab["start"] + 1))
                if cls:
                    st.add_label(sid, now, None, cls, "taught")
                app.publish(s, force=True)
                return {"ok": True}
            if sub == "/labels":
                if method == "POST":
                    b = self._body()
                    end = min(float(b["end"]), time.time())
                    return {"id": st.add_label(sid, float(b["start"]), end, b.get("cls"), "marked")}
                if method == "DELETE" and item:
                    st.delete_label(sid, item)
                    return {"ok": True}
            if sub == "/history" and method == "POST":
                days = self._body().get("days")
                app.start_history(sid, days and max(1, min(30, int(days))))
                return {"ok": True}
            if sub == "/timeline" and method == "GET":
                end = float(self.query.get("end", [time.time()])[0])
                start = float(self.query.get("start", [end - 86400])[0])
                if not 0 < end - start <= 7 * 86400:
                    raise ValueError("show between a moment and a week")
                return H.timeline(st, s, start, end)
            if sub == "/models" and item and method == "POST":
                if not st.deploy(sid, item):
                    return None
                app.publish(s, force=True)
                return {"ok": True}
            if sub == "/models" and item and method == "DELETE":
                path = st.delete_model(sid, item)
                if not path:
                    raise ValueError("the running model cannot be deleted: run another one first")
                try:
                    os.remove(path)
                except OSError:
                    pass
                return {"ok": True}
            if sub == "/train" and method == "POST":
                app.start_training(sid)
                return {"ok": True}
            if sub == "/questions" and item:
                q = next((q for q in st.questions(sid) if q["id"] == item), None)
                if not q:
                    return None
                if method == "GET":
                    return {"question": Q.view(q, Q.day_of(time.time())), "hints": Q.context(st, sid, q), "side": Q.SIDE_S}
                if method == "POST":
                    Q.answer(st, s, item, self._body().get("answer"))
                    app.publish(s, force=True)
                    return {"ok": True}
            return None

        def do_GET(self):
            self._route("GET")

        def do_POST(self):
            self._route("POST")

        def do_PUT(self):
            self._route("PUT")

        def do_DELETE(self):
            self._route("DELETE")

    return Handler


def serve(app):
    srv = ThreadingHTTPServer(("0.0.0.0", app.s["port"]), make_handler(app))
    log.info("SensorGym on port %s", app.s["port"])
    srv.serve_forever()

"""Home Assistant's REST API (inside the app through the Supervisor's proxy) and MQTT,
where the smart sensors are published with MQTT discovery."""

import datetime
import json
import urllib.error
import urllib.parse
import urllib.request

AVAIL = "sensorgym/status"


class HA:
    def __init__(self, url, token, timeout=8):
        self.url, self.token, self.timeout = (url or "").rstrip("/"), token or "", timeout
        self.error = None if self.url else "Home Assistant is not set up (HA_URL, HA_TOKEN)"

    def _get(self, path, timeout=None):
        req = urllib.request.Request(self.url + path, headers={"Authorization": "Bearer " + self.token})
        try:
            with urllib.request.urlopen(req, timeout=timeout or self.timeout) as r:
                out = json.loads(r.read())
            self.error = None
            return out
        except urllib.error.HTTPError as e:
            self.error = f"Home Assistant said {e.code}"
        except (OSError, ValueError) as e:
            self.error = f"cannot reach Home Assistant: {e}"
        return None

    def call(self, domain, service, data):
        """Call a Home Assistant action; True when it was accepted."""
        req = urllib.request.Request(f"{self.url}/api/services/{domain}/{service}", data=json.dumps(data).encode(),
                                     method="POST", headers={"Authorization": "Bearer " + self.token,
                                                             "Content-Type": "application/json"})
        try:
            with urllib.request.urlopen(req, timeout=self.timeout):
                return True
        except (OSError, ValueError):
            return False

    def states(self):
        """{entity_id: state object}, or None when Home Assistant cannot be reached."""
        v = self._get("/api/states") if self.url else None
        return None if v is None else {s["entity_id"]: s for s in v}

    def history(self, entities, start, end):
        """{entity: [(last_changed, state)]} from the recorder between start and end, oldest
        first, each starting with the state it was in at start; None when it cannot be read."""
        iso = lambda t: datetime.datetime.fromtimestamp(t, datetime.timezone.utc).isoformat()
        q = urllib.parse.urlencode({"filter_entity_id": ",".join(entities), "end_time": iso(end),
                                    "significant_changes_only": "0"})
        v = self._get(f"/api/history/period/{urllib.parse.quote(iso(start))}?{q}&minimal_response&no_attributes",
                      timeout=120) if self.url else None
        return None if v is None else changes(v)


def changes(history):
    """The recorder's answer as {entity: [(last_changed, state)]}: the first entry of each list
    names the entity, the rest (minimal_response) only carry state and last_changed."""
    out = {}
    for seq in history:
        if seq and seq[0].get("entity_id"):
            out[seq[0]["entity_id"]] = [(t, x.get("state")) for x in seq if (t := last_changed(x)) is not None]
    return out


def last_changed(s):
    try:
        return datetime.datetime.fromisoformat(s["last_changed"]).timestamp()
    except (KeyError, TypeError, ValueError):
        return None


class Mqtt:
    def __init__(self, host, port=1883, user=None, password=None, on_connect=None):
        import paho.mqtt.client as mqtt
        self.connected = False
        self.c = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2, client_id="sensorgym")
        if user:
            self.c.username_pw_set(user, password)
        self.c.will_set(AVAIL, "offline", retain=True)

        def connected(c, _u, _f, rc, _p=None):
            self.connected = not rc.is_failure
            if self.connected:
                c.publish(AVAIL, "online", retain=True)
                on_connect and on_connect()

        self.c.on_connect = connected
        self.c.on_disconnect = lambda *a: setattr(self, "connected", False)
        self.c.connect_async(host, int(port))
        self.c.loop_start()

    def publish(self, topic, payload, retain=False):
        self.c.publish(topic, payload if isinstance(payload, str) else json.dumps(payload), retain=retain)


def config_topic(slug):
    return f"homeassistant/sensor/sensorgym_{slug}/config"


def discovery(sensor):
    slug = sensor["slug"]
    return {"name": None, "unique_id": f"sensorgym_{slug}", "default_entity_id": f"sensor.{slug}",
            "state_topic": f"sensorgym/{slug}/state", "json_attributes_topic": f"sensorgym/{slug}/attributes",
            "availability": [{"topic": AVAIL}, {"topic": f"sensorgym/{slug}/available"}],
            "availability_mode": "all", "device_class": "enum", "options": sensor["classes"],
            "icon": "mdi:dumbbell",
            "device": {"identifiers": [f"sensorgym_{slug}"], "name": sensor["name"], "manufacturer": "SensorGym",
                       "model": "Smart sensor"},
            "origin": {"name": "SensorGym"}}

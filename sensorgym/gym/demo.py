"""A made-up living room in place of Home Assistant, to try SensorGym without one
(DEMO=1 or --demo). Someone is in on weekday mornings and evenings and on weekend
mornings and afternoons; the motion sensor fires while they are, the TV plays in the
evening, the power plug draws more and the hall door opens as they come and go. The
outdoor temperature knows nothing about it.

It answers like HA (states and the recorder's history) and keeps the same story for any
moment, so the history and the live states agree."""

import datetime
import math
import random
import time

ENTITIES = {"binary_sensor.living_room_motion": "Living room motion", "media_player.living_room_tv": "Living room TV",
            "sensor.living_room_plug_power": "Living room plug power", "binary_sensor.hall_door": "Hall door",
            "sensor.outdoor_temperature": "Outdoor temperature"}
STEP = 30


def occupied(t):
    lt = time.localtime(t)
    hours = (9, 10, 11, 14, 15, 16, 19, 20, 21, 22) if lt.tm_wday >= 5 else (7, 8, 18, 19, 20, 21, 22)
    return lt.tm_hour in hours


def hour_luck(t, salt):
    """A coin thrown once an hour, so a quirk lasts the whole hour."""
    return random.Random(int(t // 3600) * 7 + salt).random()


def state(e, t):
    t = t - t % STEP
    r = random.Random(int(t) * 31 + len(e))
    o = occupied(t)
    if e == "binary_sensor.living_room_motion":     # some hours they sit still and reading barely moves it
        return "on" if o and r.random() < (0.04 if hour_luck(t, 1) < 0.3 else 0.45) else "off"
    if e == "media_player.living_room_tv":          # ...and sometimes the TV is left playing to an empty room
        on = (o and time.localtime(t).tm_hour >= 18) or (not o and hour_luck(t, 2) < 0.08)
        return "playing" if on else "off"
    if e == "sensor.living_room_plug_power":        # the dehumidifier on the same plug runs now and then
        return f"{(70 if o else 6) + (45 if hour_luck(t, 3) < 0.2 else 0) + r.gauss(0, 6):.1f}"
    if e == "binary_sensor.hall_door":
        return "on" if occupied(t) != occupied(t - 600) and r.random() < 0.5 else "off"
    return f"{2 + 4 * math.sin(2 * math.pi * (t % 86400) / 86400) + r.gauss(0, 0.2):.1f}"


def changes(e, a, b):
    """[(t, state)] between a and b, the first dated a."""
    t, out = a - a % STEP, []
    while t < b:
        v = state(e, t)
        if not out or out[-1][1] != v:
            out.append((max(t, a), v))
        t += STEP
    return out


def since(e, t):
    v, k = state(e, t), t - t % STEP
    while k > t - 3600 and state(e, k - STEP) == v:
        k -= STEP
    return k


class FakeHA:
    url, error = "demo", None

    def states(self):
        now = time.time()
        iso = lambda x: datetime.datetime.fromtimestamp(x, datetime.timezone.utc).isoformat()
        return {e: {"entity_id": e, "state": state(e, now), "last_changed": iso(since(e, now)),
                    "attributes": {"friendly_name": n}} for e, n in ENTITIES.items()}

    def history(self, entities, a, b):
        return {e: changes(e, a, b) for e in entities if e in ENTITIES}

    def call(self, domain, service, data):
        return True


def example():
    return {"slug": "living_room_occupancy", "name": "Living room occupancy", "classes": ["empty", "occupied"],
            "hints": list(ENTITIES), "interval": 5, "window": 120}

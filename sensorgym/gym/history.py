"""The hints' past, from Home Assistant's recorder, so a new smart sensor can be taught
from what already happened instead of starting empty.

Loading turns the recorder's state changes into the samples the live sampler would have
taken: every `interval` seconds, each hint's last state and when it changed. It fills the
days before the sensor's first sample, one day per request.
"""

import math
import time

DAYS = 10            # the recorder keeps 10 days unless purge_keep_days says otherwise
CHUNK_S = 86400
MAX_POINTS = 3000    # per hint on the timeline


def resample(changes, t0, t1, step):
    """[(ts, {entity: [state, last_changed]})] every `step` s in [t0, t1). Times when no
    hint existed yet are left out, so they read as a hole, as they would live."""
    out, ptr, t = [], {e: -1 for e in changes}, t0
    while t < t1:
        v = {}
        for e, ch in changes.items():
            k = ptr[e]
            while k + 1 < len(ch) and ch[k + 1][0] <= t:
                k += 1
            ptr[e] = k
            if k >= 0:
                v[e] = [ch[k][1], ch[k][0]]
        if v:
            out.append((t, v))
        t += step
    return out


def load(ha, store, sid, days, job, now=None):
    """Fill the `days` before the sensor's first sample. `job` shows how far it got."""
    try:
        s = store.sensor(sid)
        end = store.first_sample(sid) or now or time.time()
        t, step, last = end - days * 86400, s["interval"], {}
        job["days"] = math.ceil((end - t) / CHUNK_S)
        while t < end:
            if not store.sensor(sid):
                return                          # deleted meanwhile
            b = min(end, t + CHUNK_S)
            got = ha.history(s["hints"], t, b)
            if got is None:
                raise RuntimeError(ha.error or "Home Assistant gave no history")
            for e, ch in got.items():           # the recorder dates a day's first state to that day's start
                if ch and e in last and ch[0][1] == last[e][1] and ch[0][0] >= last[e][0]:
                    ch[0] = last[e]
                if ch:
                    last[e] = ch[-1]
            rows = resample(got, t, b, step)
            store.add_samples(sid, rows)
            job["samples"] += len(rows)
            job["done"] += 1
            t = t + math.ceil((b - t) / step) * step
    except Exception as e:
        job["error"] = f"could not load history: {e}"
    finally:
        job["running"] = False


def timeline(store, sensor, t0, t1):
    """Each hint's changes between t0 and t1 as [[ts, state]], with None where nothing was
    sampled, plus the labels that overlap it."""
    sid, step = sensor["id"], sensor["interval"]
    hints, prev = {e: [] for e in sensor["hints"]}, None
    for t, v in store.samples(sid, t0, t1):
        hole = prev is not None and t - prev > 3 * step
        for e, seq in hints.items():
            st = v.get(e, [None])[0]
            if hole and seq and seq[-1][1] is not None:
                seq.append([prev + step, None])
            if not seq or seq[-1][1] != st:
                seq.append([t, st])
        prev = t
    for e, seq in hints.items():
        if len(seq) > MAX_POINTS:   # shortcut: drops short states on a busy day; bucket by pixel if that misleads
            hints[e] = seq[::math.ceil(len(seq) / MAX_POINTS)]
    return {"start": t0, "end": t1, "until": prev, "first": store.first_sample(sid), "hints": hints,
            "labels": [l for l in store.labels(sid) if (l["end"] or 1e12) > t0 and l["start"] < t1]}

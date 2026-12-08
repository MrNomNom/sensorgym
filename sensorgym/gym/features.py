"""Hint states as numbers.

A sample is {entity: [state, last_changed]} at one time. The encoder turns it into
channels learned from the training samples:

  numeric entity     (value - mean) / std, when at least 90 % of its states are numbers
  any other entity   one channel per state seen most often (on/off, home/not_home, ...)
  every entity       how long since it changed, log scale up to an hour: a motion sensor
                     that fired a minute ago says a lot
  time of day        sine and cosine

A window is the last `steps` samples as channels x steps (the CNN's input); the trees
get each channel's last, mean, min, max and spread over it.
"""

import math
import time
from collections import Counter

import numpy as np

MISSING = ("unavailable", "unknown", "", None)
MAX_STATES = 8
SINCE_CAP = 3600.0
GAP = 1.5            # a window whose samples span more than this times its length has a hole in it


def _num(s):
    try:
        f = float(s)
    except (TypeError, ValueError):
        return None
    return f if math.isfinite(f) else None


def steps_of(sensor):
    return max(2, round(sensor["window"] / sensor["interval"]))


class Encoder:
    def __init__(self, hints, samples):
        self.hints = list(hints)
        self.spec = []
        for e in self.hints:
            vals = [v[e][0] for _, v in samples if e in v and v[e][0] not in MISSING]
            nums = [f for f in map(_num, vals) if f is not None]
            if vals and len(nums) >= 0.9 * len(vals):
                a = np.array(nums)
                self.spec.append(("num", float(a.mean()), float(a.std()) or 1.0))
            else:
                self.spec.append(("cat", [s for s, _ in Counter(vals).most_common(MAX_STATES)]))
        self.channels = sum(1 if k[0] == "num" else len(k[1]) for k in self.spec) + len(self.hints) + 2

    def vector(self, ts, values):
        out = []
        for e, k in zip(self.hints, self.spec):
            state = values.get(e, [None, None])[0]
            if k[0] == "num":
                f = _num(state)
                out.append(0.0 if f is None else (f - k[1]) / k[2])
            else:
                out.extend(1.0 if state == s else 0.0 for s in k[1])
        for e in self.hints:
            lc = values.get(e, [None, None])[1]
            since = SINCE_CAP if lc is None else min(SINCE_CAP, max(0.0, ts - lc))
            out.append(math.log1p(since) / math.log1p(SINCE_CAP))
        day = time.localtime(ts)
        a = 2 * math.pi * (day.tm_hour * 3600 + day.tm_min * 60 + day.tm_sec) / 86400
        out += [math.sin(a), math.cos(a)]
        return out

    def matrix(self, samples):
        """[n samples, channels]"""
        return np.array([self.vector(t, v) for t, v in samples], dtype=np.float32).reshape(-1, self.channels)


def whole(samples, i, steps, window):
    """Does the window ending at sample i have all its samples, without a hole?"""
    return i >= steps - 1 and samples[i][0] - samples[i - steps + 1][0] <= window * GAP


def windows(matrix, ends, steps):
    """[n, channels, steps] for the windows ending at the given sample indices."""
    return np.stack([matrix[i - steps + 1:i + 1].T for i in ends]) if len(ends) else \
        np.zeros((0, matrix.shape[1], steps), dtype=np.float32)


def summary(win):
    """Tree features of [n, channels, steps] windows: [n, 5 * channels]."""
    return np.concatenate([win[:, :, -1], win.mean(2), win.min(2), win.max(2), win.std(2)], axis=1)

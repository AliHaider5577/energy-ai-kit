"""The checking engine: is this night or day normal for this building?

Works on arrays of shape (days, meters), one step per day, so one building or a thousand use the same code.
1. Expected use comes from a small model trained on 507 public buildings. It only sees the building's own past weeks,
   the weekday and, if known, the temperature.
2. How far off is normal differs per building, so the limit follows the building's own recent errors.
3. Waste that lasts would slowly look normal. So a third check looks at the last seven nights together and does not use
   last week's readings to decide what is normal.
"""

from __future__ import annotations

import warnings
from dataclasses import dataclass
from functools import cache
from importlib.resources import files

import numpy as np

HISTORY = 28  # days that define the usual level
ERRORS = 42  # days of past errors that define how much variation is usual
MIN_ERRORS = 14
MIN_SCALE = 0.01
FEATURES = ["weekday", "temp", "temp_vs_week", "temp_vs_yesterday", "temp_vs_month", "other", "other_week",
            "lag1", "lag2", "lag7", "lag14", "lag21", "lag28", "same_weekday", "last7"]
RECENT = [FEATURES.index(c) for c in ("lag1", "lag2", "last7")]
CHECKS = {"night": ("night", "day"), "day": ("day", "night"), "week": ("night", "day")}  # check: (own, other) readings


class Trees:
    """Gradient-boosted trees as plain arrays, so the kit needs only numpy."""

    def __init__(self, a: dict):
        self.feature, self.threshold = a["feature"].astype(np.int64), a["threshold"].astype(np.float64)
        self.left, self.right = a["left"].astype(np.int64), a["right"].astype(np.int64)
        self.nan_left, self.leaf, self.value = a["nan_left"].astype(bool), a["leaf"].astype(bool), a["value"]
        self.start, self.base = a["start"].astype(np.int64), float(a["base"])

    def predict(self, x: np.ndarray, chunk: int = 4000) -> np.ndarray:
        return np.concatenate([self._predict(x[i:i + chunk]) for i in range(0, len(x), chunk)] or [np.empty(0)])

    def _predict(self, x: np.ndarray) -> np.ndarray:
        node = np.repeat(self.start[None], len(x), axis=0)
        rows = np.arange(len(x))[:, None]
        while True:
            leaf = self.leaf[node]
            if leaf.all():
                return self.base + self.value[node].sum(axis=1)
            v = x[rows, self.feature[node]]
            go_left = np.where(np.isnan(v), self.nan_left[node], v <= self.threshold[node])
            node = np.where(leaf, node, np.where(go_left, self.left[node], self.right[node]))


@dataclass
class Model:
    night: Trees
    day: Trees
    week: Trees
    percents: np.ndarray  # false-alarm levels the limits were measured for
    limits: dict  # check name -> limit per level

    def limit(self, check: str, percent: float) -> float:
        p = self.percents
        if not p[0] <= percent <= p[-1]:
            raise ValueError(f"--false-alarms must be between {p[0]:g} and {p[-1]:g} percent.")
        return float(np.interp(np.log(percent), np.log(p), self.limits[check]))


@cache
def load_model() -> Model:
    with np.load(files("energy_kit") / "model.npz") as z:
        a = {k: z[k] for k in z.files}
    trees = {n: Trees({k[len(n) + 1:]: v for k, v in a.items() if k.startswith(n + "_")}) for n in CHECKS}
    return Model(**trees, percents=a["percents"],
                 limits={k[6:]: v for k, v in a.items() if k.startswith("limit_")})


def _stat(f, a: np.ndarray, need: int, *args) -> np.ndarray:
    with warnings.catch_warnings():
        warnings.simplefilter("ignore", RuntimeWarning)
        out = f(a, *args, axis=0)
    return np.where((~np.isnan(a)).sum(axis=0) >= need, out, np.nan)


def features(d: int, weekday: np.ndarray, own: np.ndarray, other: np.ndarray, temp: np.ndarray, check: str):
    """What the model may know on day d. Returns the features and the usual level of each meter."""
    usual = _stat(np.nanmedian, own[max(0, d - HISTORY):d], 20)
    usual = np.where(usual > 0, usual, np.nan)

    def past(a, k):
        return a[d - k] if d >= k else np.full(a.shape[1], np.nan)

    weeks = np.stack([past(own, k) for k in (7, 14, 21, 28)])
    same = _stat(np.nanmedian, weeks, 3)
    t = temp[d]
    # the night comes first: it can only look at the day before. A day can also look at the night before it.
    near, week = (past(other, 1), past(other, 8)) if check != "day" else (other[d], past(other, 7))
    x = np.column_stack([
        np.broadcast_to(weekday, own.shape[1]).astype(float), t, t - past(temp, 7), t - past(temp, 1),
        t - _stat(np.nanmean, temp[max(0, d - HISTORY):d], 15), near / usual, week / usual,
        past(own, 1) / usual, past(own, 2) / usual, *(weeks / usual), same / usual,
        _stat(np.nanmean, own[max(0, d - 7):d], 5) / usual])
    if check == "week":
        x[:, RECENT] = np.nan
    return x, np.where(np.isnan(same), np.nan, usual)


@dataclass
class Checked:
    """Arrays of shape (days, meters). NaN means: not judged. A score above the limit is an alert."""

    expected: dict  # night, day, week: the expected use
    score: dict
    limit: dict  # night, week, weekend

    def alerts(self, check: str, weekdays: np.ndarray | None = None) -> np.ndarray:
        """check: night, week or weekend. Working days are not checked: the first day after a holiday looks high."""
        score = np.nan_to_num(self.score["day" if check == "weekend" else check], nan=-np.inf)
        return (score > self.limit[check]) & ((np.asarray(weekdays) >= 5) if check == "weekend" else True)


def week_scores(nights: np.ndarray) -> np.ndarray:
    """Average of the last seven nights without the most unusual one: one wasteful night is not a wasteful week."""
    out = np.full(nights.shape, np.nan)
    for d in range(6, len(nights)):
        last = nights[d - 6:d + 1]
        known = (~np.isnan(last)).sum(axis=0)
        ok = known >= 6
        out[d, ok] = (np.nansum(last[:, ok], axis=0) - np.nanmax(last[:, ok], axis=0)) / (known[ok] - 1)
    return out


def check(night, day, temp_night, temp_day, weekdays, percent: float = 2.0, model: Model | None = None) -> Checked:
    """weekdays: 0 = first working day ... 5 and 6 = weekend, per day or per day and meter."""
    m = model or load_model()
    use = {"night": np.asarray(night, float), "day": np.asarray(day, float)}
    temp = {"night": temp_night, "day": temp_day}
    shape = use["night"].shape
    weekdays = np.asarray(weekdays)
    weekdays = np.broadcast_to(weekdays if weekdays.ndim == 2 else weekdays[:, None], shape)
    expected, score, error = ({c: np.full(shape, np.nan) for c in CHECKS} for _ in range(3))
    for d in range(20, shape[0]):
        for c, (own, other) in CHECKS.items():
            x, usual = features(d, weekdays[d], use[own], use[other], temp[own], c)
            known = np.flatnonzero(~np.isnan(usual))
            if not len(known):
                continue
            expected[c][d, known] = getattr(m, c).predict(x[known]) * usual[known]
            scale = _stat(np.nanquantile, error[c][max(0, d - ERRORS):d], MIN_ERRORS, 0.8)
            diff = (use[own][d] - expected[c][d]) / usual
            error[c][d] = np.abs(diff)
            score[c][d] = diff / np.maximum(scale, MIN_SCALE)
    score["week"] = week_scores(score["week"])
    return Checked(expected, score, {c: m.limit(c, percent) for c in ("night", "week", "weekend")})

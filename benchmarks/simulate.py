"""Add a known amount of waste to real readings, then see whether it is found.

Every case is one building and one random week. The engine sees the 85 days before it and then the week itself, day by
day, exactly as in real use. The waste is a share of the building's own gap between day use and night use.
"""

import numpy as np

from energy_kit import engine

BEFORE, DAYS = 85, 7


def cases(a: dict, weekdays: np.ndarray, per_building: int, seed: int = 0, start: int = BEFORE, weekend=False):
    """Random weeks in which every night (or day) was measured. Returns windows with one column per case."""
    rng = np.random.default_rng(seed)
    own = a["day" if weekend else "night"]
    good = ~np.isnan(own)
    picked = []
    for i in range(own.shape[1]):
        days = [d for d in range(start, len(own) - DAYS)
                if good[d:d + DAYS, i].all() and good[d - BEFORE:d, i].sum() >= 70
                and (not weekend or weekdays[d, i] == 5)]
        if days:
            picked += [(d, i) for d in rng.choice(days, min(per_building, len(days)), replace=False)]
    cut = {k: np.stack([v[d - BEFORE:d + DAYS, i] for d, i in picked], axis=1) for k, v in a.items()}
    wd = np.stack([weekdays[d - BEFORE:d + DAYS, i] for d, i in picked], axis=1)
    month = slice(BEFORE - 28, BEFORE)
    gap = np.nanquantile(cut["day"][month], 0.8, axis=0) - np.nanmedian(cut["night"][month], axis=0)
    level = np.nanmedian(cut["night"][month], axis=0)
    keep = (gap > 0.1 * level) & (level > 0)  # buildings that use the same day and night have nothing left on
    return {k: v[:, keep] for k, v in cut.items()}, wd[:, keep], gap[keep], np.array([i for _, i in picked])[keep]


def add(cut: dict, gap: np.ndarray, share: float, weekend=False) -> dict:
    out = {k: v.copy() for k, v in cut.items()}
    if weekend:
        out["day"][BEFORE:BEFORE + 2] += share * gap
    else:
        out["night"][BEFORE:] += share * gap
    return out


def run(cut: dict, wd: np.ndarray, percent: float = 2.0, model=None, weekend=False, temperature=True) -> dict:
    t = [cut[k] if temperature else cut[k] * np.nan for k in ("tn", "td")]
    r = engine.check(cut["night"], cut["day"], *t, wd, percent, model)
    if weekend:
        return {"saturday": r.alerts("weekend", wd)[BEFORE]}
    return {"one night": r.alerts("night")[BEFORE], "week": r.alerts("week")[BEFORE + DAYS - 1]}


def simple_scores(cut: dict, weekend=False) -> dict:
    """The best simple rule we know: compare with the middle of the last four same weekdays, own limit per building."""
    y = cut["day" if weekend else "night"]
    score, err = np.full(y.shape, np.nan), np.full(y.shape, np.nan)
    for d in range(28, len(y)):
        past = np.stack([y[d - k] for k in (7, 14, 21, 28)])
        same = np.where((~np.isnan(past)).sum(axis=0) >= 3, np.nanmedian(past, axis=0), np.nan)
        usual = np.nanmedian(y[d - 28:d], axis=0)
        scale = np.maximum(np.nanquantile(err[max(0, d - 42):d], 0.8, axis=0), 0.01)
        err[d] = np.abs(y[d] - same) / usual
        score[d] = (y[d] - same) / usual / scale
    if weekend:
        return {"saturday": score[BEFORE]}
    return {"one night": score[BEFORE], "week": engine.week_scores(score)[BEFORE + DAYS - 1]}


def last_week_rule(cut: dict, weekend=False) -> dict:
    """What people often do: how many percent more than the same day last week?"""
    y = cut["day" if weekend else "night"]
    if weekend:
        return {"saturday": y[BEFORE] / y[BEFORE - 7] - 1}
    return {"one night": y[BEFORE] / y[BEFORE - 7] - 1,
            "week": np.nanmean(y[BEFORE:], axis=0) / np.nanmean(y[BEFORE - 7:BEFORE], axis=0) - 1}

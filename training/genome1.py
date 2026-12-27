"""Train the small model that ships with the kit, on the Building Data Genome Project (507 buildings, MIT licence).

    git clone https://github.com/buds-lab/the-building-data-genome-project data/genome1
    python training/genome1.py data/genome1
"""

import sys
import warnings
from pathlib import Path

import numpy as np
import pandas as pd
from sklearn.ensemble import HistGradientBoostingRegressor

from energy_kit import engine

PERCENTS = np.array([0.5, 1, 2, 3, 5, 10])
OUT = Path(__file__).parents[1] / "src/energy_kit/model.npz"


def daily(s: pd.Series, first: int, last: int, need: int) -> pd.Series:
    s = s[(s.index.hour >= first) & (s.index.hour < last)].dropna()
    g = s.groupby(s.index.normalize()).agg(["mean", "count"])
    return g["mean"].where(g["count"] >= need)


def load(root: Path) -> list[dict]:
    meta = pd.read_csv(root / "data/raw/meta_open.csv").set_index("uid")
    use = pd.read_csv(root / "data/raw/temp_open_utc.csv", index_col=0)
    use.index = pd.to_datetime(use.index, utc=True)
    weather = {}
    for f in meta.newweatherfilename.unique():
        w = pd.read_csv(root / "data/external/weather" / f, usecols=["timestamp", "TemperatureC"])
        t = pd.to_numeric(w.TemperatureC, errors="coerce").where(lambda x: x.between(-45, 50))
        weather[f] = pd.Series(t.values, index=pd.to_datetime(w.timestamp))
    out = []
    for u, row in meta.iterrows():
        s = use[u].dropna().tz_convert(row.timezone).tz_localize(None)
        s = s[~s.index.duplicated()]
        t = weather[row.newweatherfilename]
        x = pd.DataFrame({"night": daily(s, 0, 5, 4), "day": daily(s, 9, 17, 7), "tn": daily(t, 0, 5, 2),
                          "td": daily(t, 9, 17, 4)}).loc[s.index[0].normalize():s.index[-1].normalize()].asfreq("D")
        out.append({"id": u, "site": row.newweatherfilename, "use": row.primaryspaceusage, "x": x})
    return out


def table(b: dict, check: str) -> pd.DataFrame:
    x = b["x"]
    own, other = (x[[c]].to_numpy() for c in engine.CHECKS[check])
    temp = x[["td" if check == "day" else "tn"]].to_numpy()
    rows = [engine.features(d, x.index[d].dayofweek, own, other, temp, check) for d in range(20, len(x))]
    f = pd.DataFrame(np.vstack([r[0] for r in rows]), columns=engine.FEATURES)
    f["target"] = own[20:, 0] / np.array([r[1][0] for r in rows])
    f["site"] = b["site"]
    return f[f.target.notna() & (f.target < 5)]


def fit(t: pd.DataFrame, seed: int = 0) -> engine.Trees:
    """Half of the rows are shown without temperature, so the model also works when it is unknown."""
    blind = t.copy()
    blind[[c for c in engine.FEATURES if c.startswith("temp")]] = np.nan
    both = pd.concat([t, blind])
    g = HistGradientBoostingRegressor(loss="absolute_error", max_iter=250, learning_rate=0.05, min_samples_leaf=80,
                                      early_stopping=False, random_state=seed)
    g.fit(both[engine.FEATURES].to_numpy(), both.target)
    nodes, start, size = [], [], 0
    for (p,) in g._predictors:
        n = p.nodes.copy()
        n["left"] += size
        n["right"] += size
        start.append(size)
        size += len(n)
        nodes.append(n)
    n = np.concatenate(nodes)
    trees = {"feature": n["feature_idx"].astype("u1"), "threshold": n["num_threshold"], "left": n["left"],
             "right": n["right"], "nan_left": n["missing_go_to_left"], "leaf": n["is_leaf"], "value": n["value"],
             "start": np.array(start), "base": np.array(g._baseline_prediction.item())}
    probe = both[engine.FEATURES].to_numpy()[::97]
    assert np.allclose(engine.Trees(trees).predict(probe), g.predict(probe)), "export differs from scikit-learn"
    return trees


def stack(buildings: list[dict]):
    """Buildings side by side: arrays of shape (days, buildings), and the weekday of every cell."""
    days = max(len(b["x"]) for b in buildings)
    a = {c: np.full((days, len(buildings)), np.nan) for c in ("night", "day", "tn", "td")}
    weekdays = np.zeros((days, len(buildings)), int)
    for i, b in enumerate(buildings):
        for c in a:
            a[c][:len(b["x"]), i] = b["x"][c]
        weekdays[:, i] = (b["x"].index[0].dayofweek + np.arange(days)) % 7
    return a, weekdays


def fold_models(buildings: list[dict], tables: dict, folds: int = 4) -> list[tuple[set, dict]]:
    """Models that never saw the sites they are tested on."""
    sites = sorted({b["site"] for b in buildings})
    return [(set(sites[i::folds]), {p: fit(t[~t.site.isin(sites[i::folds])]) for p, t in tables.items()})
            for i in range(folds)]


def measure_limits(buildings: list[dict], models: list[tuple[set, dict]]) -> dict:
    """The limits that flag 0.5 ... 10 percent of the nights and days in buildings on unseen sites."""
    none = {k: np.full(len(PERCENTS), 1e9) for k in ("night", "week", "weekend")}
    scores = {k: [] for k in none}
    for sites, trees in models:
        m = engine.Model(**{p: engine.Trees(t) for p, t in trees.items()}, percents=PERCENTS, limits=none)
        a, wd = stack([b for b in buildings if b["site"] in sites])
        for temps in ((a["tn"], a["td"]), (a["tn"] * np.nan, a["td"] * np.nan)):
            r = engine.check(a["night"], a["day"], *temps, wd, 2.0, m)
            scores["night"].append(r.score["night"].ravel())
            scores["week"].append(r.score["week"].ravel())
            scores["weekend"].append(r.score["day"][wd >= 5])
    return {k: np.nanquantile(np.concatenate(v), 1 - PERCENTS / 100) for k, v in scores.items()}


if __name__ == "__main__":
    warnings.filterwarnings("ignore")
    data = load(Path(sys.argv[1]))
    print(len(data), "buildings", flush=True)
    tabs = {p: pd.concat([table(b, p) for b in data]) for p in engine.CHECKS}
    print({k: len(v) for k, v in tabs.items()}, flush=True)
    lim = measure_limits(data, fold_models(data, tabs))
    print({k: v.round(2).tolist() for k, v in lim.items()}, flush=True)
    final = {f"{p}_{k}": v for p, t in tabs.items() for k, v in fit(t).items()}
    np.savez_compressed(OUT, percents=PERCENTS, **final, **{f"limit_{k}": v for k, v in lim.items()})
    print("saved", OUT, OUT.stat().st_size // 1024, "KB")

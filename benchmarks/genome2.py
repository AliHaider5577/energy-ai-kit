"""The fair test: Building Data Genome Project 2, buildings the kit was not trained or tuned on.

    python benchmarks/genome2.py data/genome2

The folder needs electricity_cleaned, weather and metadata (.csv or .txt) from
https://github.com/buds-lab/building-data-genome-project-2 (Miller et al. 2020, CC BY-SA 4.0).
"""

import json
import sys
import warnings
from multiprocessing import Pool
from pathlib import Path

import numpy as np
import pandas as pd
import simulate as sm

from energy_kit import __version__, engine

HERE = Path(__file__).parent
# These campuses are also in the training data (Genome 1): many of their buildings have exactly the same floor area.
# They are reported on their own and do not count for the fair test. The buildings listed here match one by one.
SHARED_SITES = ["Lamb", "Fox", "Cockatoo", "Hog", "Peacock", "Robin", "Shrew"]
SHARED_BUILDINGS = ["Bear_education_Gavin", "Bear_education_Rebecca", "Eagle_assembly_Noel", "Eagle_office_Elvis",
                    "Wolf_retail_Toshia"]


def read(root: Path, name: str, **kw) -> pd.DataFrame:
    return pd.read_csv(next(root.glob(name + ".*")), **kw)


def daily(x: pd.DataFrame, first: int, last: int, need: int) -> pd.DataFrame:
    x = x[(x.index.hour >= first) & (x.index.hour < last)]
    g = x.groupby(x.index.normalize())
    return g.mean().where(g.count() >= need)


def load(root: Path):
    meta = read(root, "metadata").set_index("building_id")
    use = read(root, "electricity_cleaned", index_col=0, parse_dates=True).astype("float32")
    w = read(root, "weather", usecols=["timestamp", "site_id", "airTemperature"], parse_dates=["timestamp"])
    w = w.pivot_table(index="timestamp", columns="site_id", values="airTemperature")
    a = {"night": daily(use, 0, 5, 4), "day": daily(use, 9, 17, 7)}
    days = a["night"].index.union(a["day"].index)
    sites = meta.site_id[use.columns]
    for k, t in (("tn", daily(w, 0, 5, 2)), ("td", daily(w, 9, 17, 4))):
        t = t.reindex(columns=sites.unique())[sites]
        a[k] = t
    a = {k: v.reindex(days).to_numpy(float) for k, v in a.items()}
    weekdays = np.repeat(days.dayofweek.to_numpy()[:, None], len(sites), axis=1)
    return meta.loc[use.columns], a, weekdays


def episodes(alert: np.ndarray) -> np.ndarray:
    """Alerts per meter. Alerts with at most one quiet day between them are one episode."""
    f = alert.copy()
    f[1:-1] |= f[:-2] & f[2:]
    return (f & ~np.vstack([np.zeros((1, f.shape[1]), bool), f[:-1]])).sum(axis=0)


def percent(x) -> float:
    return round(float(np.mean(x)) * 100, 1)


def one(job) -> tuple:
    """All rules on the same cases, for one share of waste."""
    weekend, share, c, w, limits = job
    warnings.filterwarnings("ignore")
    hit = {"kit": sm.run(c, w, weekend=weekend)}
    if share in (0, 0.25):
        hit["kit, no temperature"] = sm.run(c, w, weekend=weekend, temperature=False)
    for name, f in (("simple", sm.simple_scores), ("last_week", sm.last_week_rule)):
        hit[name] = {k: np.nan_to_num(v, nan=-9) > limits[name][k] for k, v in f(c, weekend).items()}
    return weekend, share, hit


def untouched(job) -> dict:
    """Two years of real readings, nothing added: alerts per year, and how far the expected use is off."""
    data, wd = job
    warnings.filterwarnings("ignore")
    r = engine.check(data["night"], data["day"], data["tn"], data["td"], wd)
    nights = (~np.isnan(r.score["night"])).sum(axis=0)
    enough = nights >= 180
    out = {"alerts": {c: episodes(r.alerts(c, wd))[enough] / (nights[enough] / 365)
                      for c in ("night", "week", "weekend")}, "error": {}}
    for c in ("night", "day"):
        y = data[c]
        level = np.nanmedian(y, axis=0)
        week = np.vstack([np.full((7, y.shape[1]), np.nan), y[:-7]])
        ok = ~np.isnan(r.score[c]) & ~np.isnan(week)
        out["error"][c] = {n: np.nanmean(np.where(ok, np.abs(y - e), np.nan), axis=0) / level
                           for n, e in (("kit", r.expected[c]), ("same day last week", week))}
    return out


if __name__ == "__main__":
    warnings.filterwarnings("ignore")
    meta, data, wd = load(Path(sys.argv[1]))
    limits = json.loads((HERE / "simple_limits.json").read_text())
    result = {"kit_version": __version__, "meters": len(meta), "sites": int(meta.site_id.nunique()), "found": {},
              "found_on_shared_campuses": {}}
    shared = (meta.site_id.isin(SHARED_SITES) | meta.index.isin(SHARED_BUILDINGS)).to_numpy()
    result["new_meters"], result["new_sites"] = int((~shared).sum()), int(meta.site_id[~shared].nunique())
    by_use, jobs, whose = {}, [], {}
    for weekend in (False, True):
        cut, w, gap, who = sm.cases(data, wd, 3, seed=2, weekend=weekend)
        whose[weekend] = who
        result["weekend_cases" if weekend else "night_cases"] = {
            "cases": int((~shared[who]).sum()), "buildings": len(set(who[~shared[who]].tolist())),
            "cases_on_shared_campuses": int(shared[who].sum())}
        jobs += [(weekend, share, sm.add(cut, gap, share, weekend), w, limits) for share in (0, 0.25, 0.1, 0.5)]
    with Pool(2) as pool:
        for weekend, share, hit in pool.imap(one, jobs):
            for name, h in hit.items():
                for check, x in h.items():
                    key = "false alarms" if share == 0 else f"+{share:.0%}"
                    new = ~shared[whose[weekend]]
                    result["found"].setdefault(check, {}).setdefault(name, {})[key] = percent(x[new])
                    if share in (0, 0.25) and name in ("kit", "simple"):
                        old = result["found_on_shared_campuses"].setdefault(check, {}).setdefault(name, {})
                        old[key] = percent(x[~new])
                    if share == 0.25 and name == "kit":
                        kind = meta.primaryspaceusage.to_numpy()[whose[weekend]][new]
                        site = meta.site_id.to_numpy()[whose[weekend]][new]
                        x = x[new]
                        by_use[check] = {str(u): [percent(x[kind == u]), int((kind == u).sum())]
                                         for u in pd.unique(kind) if (kind == u).sum() >= 30}
                        by_use[check + " by site"] = {str(u): percent(x[site == u]) for u in pd.unique(site)}
            print(weekend, share, json.dumps(result["found"]), flush=True)
    result["found_by_use_at_25"] = by_use
    new = np.flatnonzero(~shared)
    data, wd = {k: v[:, new] for k, v in data.items()}, wd[:, new]
    halves = [np.arange(len(new))[i::2] for i in range(2)]
    with Pool(2) as pool:
        parts = pool.map(untouched, [({k: v[:, h] for k, v in data.items()}, wd[:, h]) for h in halves])
    result["alerts_per_year_on_untouched_readings"] = {
        c: {"median": round(float(np.median(e)), 1), "mean": round(float(np.mean(e)), 1)}
        for c in ("night", "week", "weekend") for e in [np.concatenate([p["alerts"][c] for p in parts])]}
    result["typical_error_percent"] = {
        c: {n: round(float(np.nanmedian(np.concatenate([p["error"][c][n] for p in parts]))) * 100, 1)
            for n in ("kit", "same day last week")} for c in ("night", "day")}
    (HERE / "results").mkdir(exist_ok=True)
    (HERE / "results/genome2.json").write_text(json.dumps(result, indent=1))
    print(json.dumps(result, indent=1))

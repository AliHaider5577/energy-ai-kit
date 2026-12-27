"""From a file of readings to findings: what was unusual, when, how much energy and how much money."""

from __future__ import annotations

from datetime import date
from pathlib import Path

import numpy as np

from . import engine
from .readings import DAY, NIGHT, Readings, load

HOURS = {"night": NIGHT[1] - NIGHT[0], "week": NIGHT[1] - NIGHT[0], "day": DAY[1] - DAY[0]}
WEEKDAYS = ["mon", "tue", "wed", "thu", "fri", "sat", "sun"]
NAMES = {"night": "Night use higher than normal", "week": "Night use higher than normal for a week or more",
         "weekend": "Day use higher than normal on days off"}


def _weekend(text: str) -> int:
    """'fri,sat' -> how many days to shift, so that days off always count as the last two days of the week."""
    names = [t.strip()[:3].lower() for t in text.split(",")]
    if len(names) != 2 or any(n not in WEEKDAYS for n in names):
        raise ValueError("--weekend needs two days, for example --weekend fri,sat")
    a, b = (WEEKDAYS.index(n) for n in names)
    if (a + 1) % 7 != b:
        raise ValueError("--weekend needs two days in a row, in order, for example --weekend fri,sat")
    return (b + 1) % 7


def _runs(flags: np.ndarray, quiet: int = 1) -> list[tuple[int, int]]:
    """Alerts with at most `quiet` normal days between them belong together."""
    days, out = np.flatnonzero(flags), []
    for d in days.tolist():
        if out and d - out[-1][1] <= quiet + 1:
            out[-1][1] = d
        else:
            out.append([d, d])
    return [(a, b) for a, b in out]


def _stayed(night: np.ndarray, end: int, normal: float, new: float) -> int:
    """The last night of a change that stayed. Quiet weeks such as holidays do not end it."""
    last = end
    for d in range(end + 1, len(night)):
        ahead = night[d:d + 28]
        ahead = ahead[~np.isnan(ahead)]
        if len(ahead) >= 4:
            if np.median(ahead) < (normal + new) / 2:
                break
            last = min(d + 27, len(night) - 1)
    while last > end and not night[last] >= (normal + new) / 2:
        last -= 1
    return last


def check(path: str | Path, **options) -> dict:
    return analyse(path, **options)[0]


def analyse(path: str | Path, unit: str = "kwh", price: float | None = None, column: str | None = None,
            temperature: str | None = None, timezone: str | None = None, weekend: str = "sat,sun",
            false_alarms: float = 2.0, since: str | None = None) -> tuple[dict, Readings]:
    """The result of the check, and the hourly readings behind it."""
    if price is not None and price < 0:
        raise ValueError("--price cannot be negative.")
    shift = _weekend(weekend)
    r = load(path, unit, column, temperature, timezone)
    n = len(r.days)
    if since:
        try:
            first = int((np.datetime64(date.fromisoformat(since)) - r.days[0]).astype(int))
        except ValueError:
            raise ValueError("--since needs a date like 2026-12-01") from None
        if first >= n:
            raise ValueError(f"No readings since {since}. The last one is from {r.days[-1]}.")
        first = max(first, 0)
    else:
        first = 0
    use = {"night": r.mean(r.hourly, NIGHT, 4), "day": r.mean(r.hourly, DAY, 7)}
    temp = {"night": r.mean(r.temperature, NIGHT, 2), "day": r.mean(r.temperature, DAY, 4)}
    weekdays = ((r.days.astype("datetime64[D]").astype(int) + 3) % 7 - shift) % 7  # 1970-01-01 was a Thursday
    if (~np.isnan(use["night"])).sum() < engine.MIN_ERRORS + 20:
        raise ValueError(f"Only {int((~np.isnan(use['night'])).sum())} complete nights. "
                         "At least 6 weeks of readings are needed to learn what is normal.")
    c = engine.check(use["night"][:, None], use["day"][:, None], temp["night"][:, None], temp["day"][:, None],
                     weekdays, false_alarms)
    alert = {k: c.alerts(k, weekdays[:, None])[:, 0] for k in ("night", "week", "weekend")}
    expected = {k: v[:, 0] for k, v in c.expected.items()}
    score = {k: v[:, 0] for k, v in c.score.items()}

    def finding(kind: str, check: str, days: list[int], **more) -> dict:
        own = use["day" if check == "day" else "night"][days]
        exp = expected[check][days]
        extra = float(np.nansum(own - exp) * HOURS[check])
        return {"kind": kind, "what": NAMES[kind], "from": str(r.days[days[0]]), "to": str(r.days[days[-1]]),
                "days": len(days), "actual_kw": round(float(np.nanmean(own)), 2),
                "normal_kw": round(float(np.nanmean(exp)), 2), "extra_kwh": round(extra, 1),
                **({"extra_cost": round(extra * price, 2)} if price is not None else {}), **more}

    findings, covered = [], np.zeros(n, bool)
    for a, b in _runs(alert["week"], quiet=6):  # an alert looks back over seven nights
        extra = use["night"] - expected["week"]
        nights = [d for d in range(max(a - 6, 0), b + 1) if not np.isnan(extra[d])]
        usual_extra = np.median(extra[nights])
        while nights and extra[nights[0]] < usual_extra / 2:
            nights.pop(0)  # start where the extra use starts
        while nights and extra[nights[-1]] < usual_extra / 2:
            nights.pop()
        if nights and usual_extra > 0 and not covered[nights[0]]:  # otherwise it is part of a change that stayed
            covered[nights[0]:b + 1] = True
            f = finding("week", "week", nights)
            end = _stayed(use["night"], nights[-1], f["normal_kw"], f["actual_kw"])
            if end > nights[-1] + 6:  # the check has learned the new level by now, but the building still uses more
                covered[:end + 1] |= np.arange(end + 1) >= nights[0]
                later = use["night"][nights[-1] + 1:end + 1]
                more = float(np.nansum(later - f["normal_kw"]) * HOURS["week"])
                f["stayed_until"] = str(r.days[end])
                f["still_going"] = bool(end >= n - 8)
                f["stayed_extra_kwh"] = round(more, 1)
                if price is not None:
                    f["stayed_extra_cost"] = round(more * price, 2)
            if (end if "stayed_until" in f else b) >= first:
                findings.append(f)
    for a, b in _runs(alert["night"] & ~covered):
        days = [d for d in range(a, b + 1) if alert["night"][d]]
        if b >= first:
            findings.append(finding("night", "night", days))
    for a, b in _runs(alert["weekend"], quiet=0):
        if b >= first:
            findings.append(finding("weekend", "day", list(range(a, b + 1))))
    findings = [f for f in findings if f["extra_kwh"] > 0]
    findings.sort(key=lambda f: -(f["extra_kwh"] + f.get("stayed_extra_kwh", 0)))

    judged = ~np.isnan(score["night"])
    judged_off = ~np.isnan(score["day"]) & (weekdays >= 5)
    out = {
        "file": Path(path).name, "column": r.column, "from": str(r.days[max(first, 0)]), "to": str(r.days[-1]),
        "status": "look at this" if findings else ("normal" if judged[first:].any() else "not judged"),
        "nights": n - first, "nights_judged": int(judged[first:].sum()),
        "days_off_judged": int(judged_off[first:].sum()),
        "findings": findings, "extra_kwh": round(sum(f["extra_kwh"] for f in findings), 1),
        "stayed_extra_kwh": round(sum(f.get("stayed_extra_kwh", 0) for f in findings), 1),
        "always_on": _always_on(r.hourly, use["night"], price), "false_alarm_setting": false_alarms,
        "notes": list(r.notes),
    }
    if price is not None:
        out["extra_cost"] = round(sum(f["extra_cost"] for f in findings), 2)
        out["stayed_extra_cost"] = round(sum(f.get("stayed_extra_cost", 0) for f in findings), 2)
    missing = int(np.isnan(use["night"][first:]).sum())
    learning = int((~judged[first:]).sum()) - missing
    if missing:
        out["notes"].append(f"{missing} nights have missing readings and were not judged.")
    if learning > 0:
        out["notes"].append(f"{learning} nights were used only to learn what is normal, or had too little history.")
    out["series"] = {"days": [str(d) for d in r.days], **{
        k: [None if np.isnan(x) else round(float(x), 3) for x in v]
        for k, v in (("night", use["night"]), ("night_normal", expected["night"]), ("day", use["day"]),
                     ("day_normal", expected["day"]))}, "since": first}
    return out, r


def _always_on(hourly: np.ndarray, night: np.ndarray, price: float | None) -> dict:
    """Waste that is there every night is 'normal' for the engine, so it is shown on its own."""
    recent = slice(-90, None)
    level, mean = float(np.nanmedian(night[recent])), float(np.nanmean(hourly[recent]))
    out = {"night_kw": round(level, 2), "percent_of_all_use": round(min(100.0, 100 * level / mean)) if mean > 0 else 0,
           "kwh_per_year": round(level * 8760)}
    if price is not None:
        out["cost_per_year"] = round(level * 8760 * price)
    return out


def short(r: dict, top: int = 5) -> dict:
    """What a person or an AI assistant needs first. The full list is in the report."""
    out = {k: v for k, v in r.items() if k not in ("series", "findings")}
    out["findings_total"] = len(r["findings"])
    out["biggest_findings"] = r["findings"][:top]
    return out

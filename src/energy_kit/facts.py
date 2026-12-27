"""Measured facts about each finding, and the checks that fit them. No AI: the same file always gives the same facts."""

from __future__ import annotations

from datetime import date, timedelta

import numpy as np

from .readings import DAY, NIGHT, Readings

# title: what to check. General building knowledge, written once and shown word for word.
CHECKS = {
    "left on": ("Something left on by hand",
                "Ask who was last in the building. Look at lights, kitchen, workshop and lab equipment, portable "
                "heaters and air conditioners, screens and projectors."),
    "schedule": ("A timer or setting that changed",
                 "Compare the running times of heating, cooling and ventilation with the opening hours. Look for a "
                 "manual override, or for work on the system just before the first date."),
    "clock": ("Timers after the clock change",
              "The first date is just after many countries change to or from summer time. Check that every timer shows "
              "the right time."),
    "season": ("Heating or cooling in a new season",
               "Check whether heating or cooling now has to run at night. If yes, see if a lower night setting is "
               "enough. If no, set it to stop when the building closes."),
    "normal day": ("The building ran like a working day",
                   "Ask whether there was an event, overtime or a moved working day. If not, the days off may be "
                   "missing in the timer of heating, cooling, ventilation or lights."),
    "on and off": ("Something that switches on and off",
                   "Look at machines that start by themselves: fridges and freezers, compressors, pumps, frost "
                   "protection, electric water heaters, car chargers."),
    "growing": ("Use that grows a little every night",
                "Look for equipment that has to work harder: dirty filters, iced-up or badly closing fridges, leaks in "
                "compressed air, a pump that no longer stops."),
    "new": ("New equipment or new users",
            "List what was added around the first date: servers, chargers, machines, a new tenant or longer opening "
            "hours. If it is needed, this is the new normal."),
    "known": ("Planned use", "Ask whether there was an event, a late shift, cleaning or building work at that time."),
}
WEEKDAYS = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"]


def _clock_changes(year: int) -> list[date]:
    """Europe: last Sunday of March and October. North America: second Sunday of March, first Sunday of November."""
    def sunday(month: int, day: int) -> date:  # first Sunday on or after this day
        d = date(year, month, day)
        return d + timedelta(days=(6 - d.weekday()) % 7)
    return [sunday(3, 8), sunday(3, 25), sunday(10, 25), sunday(11, 1)]


def _hours(flags: np.ndarray) -> str:
    """[True, True, False ...] -> '00:00-02:00'. Runs over midnight are joined, single quiet hours ignored."""
    flags = flags | (np.roll(flags, 1) & np.roll(flags, -1))
    if flags.all():
        return "all day and night"
    if flags.sum() >= 20:
        return "almost all day and night"
    runs, h = [], 0
    while h < 24:
        if flags[h]:
            end = h
            while end < 24 and flags[end]:
                end += 1
            runs.append([h, end])
            h = end
        h += 1
    if len(runs) > 1 and runs[0][0] == 0 and runs[-1][1] == 24:
        runs[0][0] = runs.pop()[0]
    return ", ".join(f"{a:02d}:00-{b % 24:02d}:00" for a, b in runs)


def _usual_day(r: Readings, d: int) -> np.ndarray:
    """The middle of the same weekday in the four weeks before, hour by hour."""
    past = [r.hourly[d - k] for k in (7, 14, 21, 28) if d >= k]
    if len(past) < 3:
        return np.full(24, np.nan)
    a = np.array(past)
    middle = np.nanmedian(np.where(np.isnan(a).all(axis=0), 0, a), axis=0)
    return np.where((~np.isnan(a)).sum(axis=0) >= 3, middle, np.nan)


def _steps(r: Readings, days: list[int], hours: tuple[int, int]) -> float:
    """How much the use usually jumps from one hour to the next."""
    s = np.abs(np.diff(r.hourly[days][:, slice(*hours)], axis=1))
    return float(np.nanmedian(s)) if (~np.isnan(s)).any() else np.nan


def describe(finding: dict, r: Readings, off: tuple[int, int] = (5, 6)) -> dict:
    """What can be measured about one finding: which hours, how steady, how it developed."""
    first = int((np.datetime64(finding["from"]) - r.days[0]).astype(int))
    last = int((np.datetime64(finding["to"]) - r.days[0]).astype(int))
    start = date.fromisoformat(finding["from"])
    weekend = finding["kind"] == "weekend"
    # Only the first week is compared: after that the weeks before are part of the finding.
    days = list(range(first, min(last, first + 6) + 1))
    diff = np.array([r.hourly[d] - _usual_day(r, d) for d in days])
    if not weekend:  # a night starts the evening before
        before = np.array([r.hourly[d - 1] - _usual_day(r, d - 1) for d in days])
        diff[:, 12:] = before[:, 12:]
    known = (~np.isnan(diff)).sum(axis=0) >= max(1, len(days) / 2)
    extra = np.where(known, np.nansum(diff, axis=0) / np.maximum((~np.isnan(diff)).sum(axis=0), 1), np.nan)
    hours = DAY if weekend else NIGHT
    core = extra[slice(*hours)]
    size = finding["actual_kw"] - finding["normal_kw"]
    out = {"first_day": WEEKDAYS[start.weekday()], "percent_more": round(100 * size / finding["normal_kw"])
           if finding["normal_kw"] > 0 else None}
    if np.nanmax(np.nan_to_num(core, nan=-1)) > 0:
        out["extra_hours"] = _hours(np.nan_to_num(extra, nan=-1) > max(size, 0) / 2) or None

    now, usual = _steps(r, days, hours), _steps(r, list(range(max(0, first - 28), first)), hours)
    if size > 0 and not np.isnan(now):
        out["pattern"] = "on and off" if now > size / 2 and not now < 2 * usual else "steady"
    if finding["kind"] == "week":
        nights = r.mean(r.hourly, NIGHT, 1)[first:last + 1]
        third = max(2, len(nights) // 3)
        a, b = (np.nanmean(x) - finding["normal_kw"] if (~np.isnan(x)).any() else np.nan
                for x in (nights[:third], nights[-third:]))
        if size > 0 and not np.isnan(a + b):
            out["development"] = "growing" if b > 2 * max(a, size / 4) else "sudden"
    if weekend:
        work = [d for d in range(max(0, first - 28), first) if (int(r.days[d].astype(int)) + 3) % 7 not in off]
        level = r.hourly[work][:, slice(*DAY)]
        if (~np.isnan(level)).any() and np.nanmedian(level) > 0:
            out["percent_of_a_working_day"] = round(100 * finding["actual_kw"] / float(np.nanmedian(level)))
    t = r.temperature
    before = t[max(0, first - 28):first]
    if (~np.isnan(t[days])).any() and (~np.isnan(before)).any():
        out["temperature_c"] = round(float(np.nanmean(t[days])), 1)
        out["temperature_4_weeks_before_c"] = round(float(np.nanmean(before)), 1)
    return out


def matching(finding: dict, f: dict) -> list[str]:
    """Which checks fit the facts, best first. At most four."""
    start = date.fromisoformat(finding["from"])
    out = []
    if finding["kind"] == "week":
        if any(0 <= (start - c).days <= 8 for c in _clock_changes(start.year)):
            out.append("clock")
        if f.get("development") == "growing":
            out.append("growing")
        if f.get("pattern") == "on and off":
            out.append("on and off")
        season = ["season"] if start.month in (5, 6, 7, 10, 11, 12) else []
        if f.get("extra_hours", "").endswith("all day and night"):  # a night timer would not add use at noon
            out += [*season, "new", "schedule"]
        else:
            out += ["schedule", *season, "new" if "stayed_until" in finding else "known"]
    elif finding["kind"] == "weekend":
        out += ["normal day"] if f.get("percent_of_a_working_day", 0) >= 60 else ["left on", "schedule"]
        out.append("known")
    else:
        starts = [int(x[:2]) for x in f.get("extra_hours", "").split(", ") if x[:2].isdigit()]
        alone = bool(starts) and all(h < 5 for h in starts[:1])  # nobody switches things on by hand at 2 in the morning
        out += ["on and off"] if f.get("pattern") == "on and off" else []
        out += ["schedule", "left on"] if alone else ["left on"]
        out.append("known")
    return out[:4]


def add(result: dict, r: Readings, top: int = 3, weekend: str = "sat,sun") -> list[dict]:
    """The biggest findings with their facts and the checks that fit."""
    short = [d[:3].lower() for d in WEEKDAYS]
    off = tuple(short.index(d.strip()[:3].lower()) for d in weekend.split(","))
    out = []
    for i, f in enumerate(result["findings"][:top], 1):
        facts = {k: v for k, v in describe(f, r, off).items() if v is not None}
        out.append({"number": i, **f, "facts": facts, "check": matching(f, facts)})
    return out


def text_of(names: list[str]) -> list[dict]:
    return [{"title": CHECKS[n][0], "what": CHECKS[n][1]} for n in names]

"""Read meter files as people really have them: any delimiter, decimal commas, 15-minute or hourly steps."""

from __future__ import annotations

import csv
import re
import statistics
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

import numpy as np

UNITS = {"kwh": 1.0, "wh": 0.001, "kw": 1.0, "w": 0.001, "total": 1.0}
NIGHT, DAY = (0, 5), (9, 17)  # hours, start included, end not
TIME_NAMES = ("timestamp", "datetime", "date_time", "time", "date", "data", "ora", "zeit", "fecha")


@dataclass
class Readings:
    days: np.ndarray  # datetime64[D]
    hourly: np.ndarray  # kW, shape (days, 24)
    temperature: np.ndarray  # degrees Celsius, shape (days, 24)
    column: str
    notes: list[str]

    def mean(self, a: np.ndarray, hours: tuple[int, int], need: int) -> np.ndarray:
        part = a[:, hours[0]:hours[1]]
        known = (~np.isnan(part)).sum(axis=1)
        return np.where(known >= need, np.nansum(part, axis=1) / np.maximum(known, 1), np.nan)


def _rows(path: Path) -> tuple[list[str], list[list[str]]]:
    if path.suffix.lower() in (".xlsx", ".xls"):
        raise ValueError("Excel files cannot be read. Save the sheet as CSV first.")
    raw = path.read_bytes()
    for enc in ("utf-8-sig", "cp1252"):
        try:
            text = raw.decode(enc)
            break
        except UnicodeDecodeError:
            continue
    else:
        raise ValueError(f"{path.name} is not a text file. Save it as CSV first.")
    lines = [x for x in text.splitlines() if x.strip()]
    if len(lines) < 3:
        raise ValueError(f"{path.name} has no readings.")
    delimiter = max(";\t,|", key=lambda c: (min(x.count(c) for x in lines[:20]), c == ";"))
    rows = list(csv.reader(lines, delimiter=delimiter))
    if len(rows[0]) < 2:
        raise ValueError(f"{path.name} needs a time column and a readings column.")
    return [h.strip() for h in rows[0]], rows[1:]


def _numbers(cells: list[str]) -> np.ndarray:
    comma = any(re.search(r",\d+$", c.strip()) and not re.search(r"^\d{1,3}(,\d{3})+$", c.strip()) for c in cells)
    out = np.full(len(cells), np.nan)
    for i, c in enumerate(cells):
        c = c.strip().replace("\u00a0", "").replace(" ", "")
        c = c.replace(".", "").replace(",", ".") if comma else c.replace(",", "")
        try:
            out[i] = float(c)
        except ValueError:
            pass
    return np.where(np.isfinite(out), out, np.nan)


def _times(cells: list[str], zone: str | None) -> list[datetime | None]:
    cells = [c.strip() for c in cells]
    parts = [re.match(r"(\d{1,2})[/.\-](\d{1,2})[/.\-](\d{4})(.*)", c) for c in cells]
    if sum(p is not None for p in parts) > len(cells) / 2:
        first = max(int(p[1]) for p in parts if p)
        second = max(int(p[2]) for p in parts if p)
        if first > 12 and second > 12:
            raise ValueError("The dates are mixed: some look like day/month, some like month/day.")
        if first <= 12 and second <= 12:
            raise ValueError("Cannot tell day/month from month/day. Write the dates as 2026-12-31.")
        d, m = (1, 2) if first > 12 else (2, 1)
        cells = [f"{p[3]}-{int(p[m]):02d}-{int(p[d]):02d}{p[4]}" if p else c for p, c in zip(parts, cells, strict=True)]
    out: list[datetime | None] = []
    for c in cells:
        # Python 3.10 cannot read "Z", "+0100" or parts of a second with other than 3 or 6 digits
        c = re.sub(r"(?<=\d)( ?UTC|Z)$", "+00:00", re.sub(r"[ T](\d):", r" 0\1:", c))
        c = re.sub(r"(:\d\d(?:\.\d+)?) ?([+-]\d\d)(?::?(\d\d))?$", lambda m: f"{m[1]}{m[2]}:{m[3] or '00'}", c)
        c = re.sub(r"(?<=:\d\d)\.(\d+)", lambda m: f".{m[1][:6]:0<6}", c)
        try:
            out.append(datetime.fromisoformat(c))
        except ValueError:
            out.append(None)
    good = [t for t in out if t]
    if len(good) < len(out) * 0.9:
        bad = next((c for c, t in zip(cells, out, strict=True) if t is None), "")
        raise ValueError(f"Cannot read the times, for example '{bad}'. Write them as 2026-12-31 14:00.")
    if zone:
        try:
            z = ZoneInfo(zone)
        except (ZoneInfoNotFoundError, ValueError):
            raise ValueError(f"Unknown time zone '{zone}'. Example: Europe/Rome") from None
        out = [t and (t if t.tzinfo else t.replace(tzinfo=timezone.utc)).astimezone(z) for t in out]
    elif any(t.tzinfo and not t.utcoffset() for t in good) and all(t.tzinfo and not t.utcoffset() for t in good):
        raise ValueError("The times are in UTC. Add the building's time zone, for example --timezone Europe/Rome")
    return [t and t.replace(tzinfo=None) for t in out]


def _pick(header: list[str], rows: list[list[str]], column: str | None, temperature: str | None):
    def find(name: str) -> int:
        for i, h in enumerate(header):
            if h.lower() == name.lower():
                return i
        raise ValueError(f"No column '{name}'. The file has: {', '.join(header[:12])}")

    time = next((i for i, h in enumerate(header) if h.lower() in TIME_NAMES), 0)
    temp = find(temperature) if temperature else None
    if column:
        return time, find(column), temp
    sample = rows[:: max(1, len(rows) // 200)]
    numeric = [i for i in range(len(header)) if i not in (time, temp)
               and np.mean(~np.isnan(_numbers([r[i] if i < len(r) else "" for r in sample]))) > 0.5]
    if len(numeric) != 1:
        names = ", ".join(header[i] for i in numeric[:12]) or "none"
        raise ValueError(f"Choose the readings column with --column. Columns with numbers: {names}")
    return time, numeric[0], temp


def load(path: str | Path, unit: str = "kwh", column: str | None = None, temperature: str | None = None,
         zone: str | None = None) -> Readings:
    """unit: kwh or wh = energy per step, kw or w = power, total = a counter that only goes up (kWh)."""
    path = Path(path)
    if not path.is_file():
        raise FileNotFoundError(f"No such file: {path}")
    if unit not in UNITS:
        raise ValueError(f"Unknown unit '{unit}'. Choose from: {', '.join(UNITS)}")
    header, rows = _rows(path)
    i_time, i_use, i_temp = _pick(header, rows, column, temperature)

    def cells(i: int) -> list[str]:
        return [r[i] if i < len(r) else "" for r in rows]

    times = _times(cells(i_time), zone)
    use = _numbers(cells(i_use)) * UNITS[unit]
    temps = _numbers(cells(i_temp)) if i_temp is not None else np.full(len(rows), np.nan)
    order = sorted((i for i, t in enumerate(times) if t), key=lambda i: times[i])
    times, use, temps = [times[i] for i in order], use[order], temps[order]
    notes = []
    steps = [(b - a).total_seconds() / 60 for a, b in zip(times, times[1:], strict=False) if b > a]
    step = statistics.median(steps) if steps else 0
    if not 0 < step <= 60:
        raise ValueError(f"Readings must be hourly or more often. Here the usual step is {step / 60:.0f} hours."
                         if step else "No readings with a time.")
    known = use[~np.isnan(use)]
    if len(known) < 24:
        raise ValueError(f"The column '{header[i_use]}' has almost no numbers.")
    rising = np.mean(np.diff(known) >= 0) > 0.995 and known[-1] > known[0]
    if unit == "total":
        d = np.diff(use, prepend=np.nan)
        gap = np.array([np.nan] + [(b - a).total_seconds() / 60 for a, b in zip(times, times[1:], strict=False)])
        use = np.where((d >= 0) & (gap <= step * 1.5), d, np.nan)  # a reset or a gap is unknown, not zero
        times = [t - timedelta(minutes=step) for t in times[1:]]  # the first reading only starts the counter
        use, temps = use[1:], temps[1:]
    elif rising:
        raise ValueError("These readings only go up, like the counter on a meter. Add --unit total")
    if np.nanmin(use) < 0:
        n = int((use < 0).sum())
        use = np.where(use < 0, np.nan, use)
        notes.append(f"{n} negative readings were left out (solar panels feeding the grid, or errors).")

    start = times[0].date()
    days = np.arange(np.datetime64(start), np.datetime64(times[-1].date() + timedelta(days=1)))
    cell = np.array([(t.date() - start).days * 24 + t.hour for t in times])
    per_hour = round(60 / step)

    def hourly(v: np.ndarray, energy: bool) -> np.ndarray:
        ok = ~np.isnan(v)
        total = np.bincount(cell[ok], v[ok], len(days) * 24)
        count = np.bincount(cell[ok], minlength=len(days) * 24)
        mean = np.where(count >= max(1, per_hour * 0.75), total / np.maximum(count, 1), np.nan)
        return (mean * per_hour if energy else mean).reshape(-1, 24)

    return Readings(days, hourly(use, unit in ("kwh", "wh", "total")), hourly(temps, False), header[i_use], notes)

"""report.html for people, findings.csv for spreadsheets, results.json for programs."""

from __future__ import annotations

import csv
import json
from html import escape
from pathlib import Path

from .facts import text_of

COLUMNS = ["what", "from", "to", "days", "actual_kw", "normal_kw", "extra_kwh", "extra_cost",
           "stayed_until", "still_going", "stayed_extra_kwh", "stayed_extra_cost"]
CSS = """body{font:16px/1.5 system-ui,sans-serif;max-width:960px;margin:32px auto;
padding:0 16px;color:#1c1e24;background:#fff}
h1{font-size:28px;margin:0}h2{font-size:20px;margin:32px 0 8px}
h3{font-size:16px;margin:20px 0 4px}.big{font-size:20px;margin:16px 0}
table{border-collapse:collapse;width:100%}th,td{text-align:left;padding:8px;border-bottom:1px solid #d8dbe2}
td.d,td.n{white-space:nowrap}td.n,th.n{text-align:right;font-variant-numeric:tabular-nums}.scroll{overflow-x:auto}svg{width:100%;height:auto}
.small{color:#565b66;font-size:14px}text{font:12px system-ui,sans-serif;fill:#565b66}"""


def _path(xs: list[float], ys: list[float | None]) -> str:
    out, pen = [], False
    for x, y in zip(xs, ys, strict=True):
        out.append("" if y is None else f"{'L' if pen else 'M'}{x:.1f} {y:.1f}")
        pen = y is not None
    return "".join(out)


def _chart(days: list[str], actual: list, normal: list, marked: list[tuple[str, str]], title: str) -> str:
    known = [v for v in actual + normal if v is not None]
    if not known or len(days) < 2:
        return ""
    w, h, left, top, bottom = 920, 240, 56, 12, 28
    high = max(known) * 1.05 or 1
    x = [left + (w - left - 8) * i / (len(days) - 1) for i in range(len(days))]

    def y(v):
        return None if v is None else h - bottom - (h - top - bottom) * v / high

    place = {d: i for i, d in enumerate(days)}
    s = [f'<svg viewBox="0 0 {w} {h}" role="img" aria-label="{escape(title)}">']
    for a, b in marked:
        i, j = place.get(a, 0), place.get(b, len(days) - 1)
        s.append(f'<rect x="{x[i] - 2:.1f}" y="{top}" width="{max(x[j] - x[i], 0) + 4:.1f}" '
                 f'height="{h - top - bottom}" fill="#d9480f" fill-opacity=".18"/>')
    for k in range(5):
        v = high * k / 4
        s.append(f'<line x1="{left}" x2="{w - 8}" y1="{y(v):.1f}" y2="{y(v):.1f}" stroke="#e6e8ed"/>'
                 f'<text x="{left - 6}" y="{y(v) + 4:.1f}" text-anchor="end">{v:.3g}</text>')
    last = -99.0
    for i, d in enumerate(days):
        if d.endswith("-01") and x[i] - last > 62 and x[i] < w - 50:
            s.append(f'<text x="{x[i]:.1f}" y="{h - 8}">{d[:7]}</text>')
            last = x[i]
    s.append(f'<path d="{_path(x, [y(v) for v in normal])}" fill="none" stroke="#8a90a0" stroke-width="1.5" '
             'stroke-dasharray="4 3"/>')
    s.append(f'<path d="{_path(x, [y(v) for v in actual])}" fill="none" stroke="#1c5fb8" stroke-width="1.6"/></svg>')
    return "".join(s)


def headline(r: dict, currency: str = "") -> str:
    if not r["findings_total"]:
        return "Everything looks normal" if r["status"] == "normal" else "Not enough history to judge"

    def amount(kwh: str, cost: str) -> str:
        cur = f" {currency}" if currency else ""
        return f"{r[kwh]:,.0f} kWh" + (f" ({r[cost]:,.2f}{cur})" if cost in r else "")

    n = r["findings_total"]
    text = f"{n} finding{'' if n == 1 else 's'}: at least {amount('extra_kwh', 'extra_cost')} more than normal"
    if r["stayed_extra_kwh"] > 0:
        text += f", plus {amount('stayed_extra_kwh', 'stayed_extra_cost')} from changes that stayed"
    return text


def stayed(f: dict, currency: str = "") -> str:
    """One sentence about a change that did not go away. Empty if it did."""
    if "stayed_until" not in f:
        return ""
    cost = f", {f['stayed_extra_cost']:,.2f}{' ' + currency if currency else ''}" if "stayed_extra_cost" in f else ""
    when = "and still does" if f["still_going"] else f"until {f['stayed_until']}"
    return f"Stayed higher {when}: {f['stayed_extra_kwh']:,.0f} kWh more{cost}, if this was not planned"


def _checks(explained: list[dict]) -> str:
    """What to check first, for the biggest findings. With an AI key also one or two plain sentences."""
    out = []
    for f in explained:
        when = f["from"] if f["from"] == f["to"] else f"{f['from']} to {f['to']}"
        says = f"<p>{escape(f['says'])}</p>" if "says" in f else ""
        items = "".join(f"<li><b>{escape(c['title'])}.</b> {escape(c['what'])}</li>" for c in text_of(f["check"]))
        n = f.get("building_note")
        note = f"<p><b>Your note, {escape(n['title'])}:</b> {escape(n['text'])}</p>" if n else ""
        out.append(f"<h3>{escape(f['what'])}, {when}</h3><p class=small>{escape(facts_line(f['facts']))}</p>"
                   f"{says}<ul>{items}</ul>{note}")
    if not out:
        return ""
    ai = " The sentences were written by AI from the measured facts." if any("says" in f for f in explained) else ""
    return ("<h2>What to check first</h2><p class=small>These are suggestions that fit the measurements. They are not "
            f"proof of a cause.{ai}</p>" + "".join(out))


def facts_line(f: dict) -> str:
    """The measured facts in one line."""
    parts = [f"first day: {f['first_day']}"]
    if "percent_more" in f:
        parts.append(f"{f['percent_more']}% more than normal")
    if "extra_hours" in f:
        parts.append(f"extra use: {f['extra_hours']}")
    if "pattern" in f:
        parts.append(f["pattern"])
    if "development" in f:
        parts.append({"sudden": "started suddenly", "growing": "grew from night to night"}[f["development"]])
    if "percent_of_a_working_day" in f:
        parts.append(f"{f['percent_of_a_working_day']}% of a working day")
    if "temperature_c" in f:
        parts.append(f"{f['temperature_c']:g} C outside, {f['temperature_4_weeks_before_c']:g} C in the weeks before")
    return ", ".join(parts)


def write(result: dict, folder: str | Path, currency: str = "", explained: list[dict] | None = None) -> Path:
    folder = Path(folder)
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "results.json").write_text(json.dumps(result, ensure_ascii=False), encoding="utf-8")
    with open(folder / "findings.csv", "w", newline="", encoding="utf-8-sig") as f:
        w = csv.DictWriter(f, COLUMNS, extrasaction="ignore")
        w.writeheader()
        w.writerows(result["findings"])

    money = "extra_cost" in result
    unit = f" {escape(currency)}" if currency else ""
    on = result["always_on"]
    note = {id(f): f"<br><b>{escape(stayed(f, currency))}</b>" for f in result["findings"] if stayed(f)}
    rows = "".join(
        f"<tr><td>{escape(f['what'])}{note.get(id(f), '')}</td>"
        f"<td class=d>{f['from']}{'' if f['from'] == f['to'] else '<br>to ' + f['to']}</td>"
        f"<td class=n>{f['actual_kw']:g}</td><td class=n>{f['normal_kw']:g}</td><td class=n>{f['extra_kwh']:,.0f}</td>"
        + (f"<td class=n>{f['extra_cost']:,.2f}{unit}</td>" if money else "") + "</tr>" for f in result["findings"])
    s, k = result["series"], result["series"]["since"]
    nights = [(f["from"], f.get("stayed_until", f["to"])) for f in result["findings"] if f["kind"] in ("night", "week")]
    days = [(f["from"], f["to"]) for f in result["findings"] if f["kind"] == "weekend"]
    head = escape(headline({**result, "findings_total": len(result["findings"])}, currency))
    cost = f", about {on['cost_per_year']:,}{unit} a year" if "cost_per_year" in on else ""
    table = ("<div class=scroll><table><tr><th>What</th><th>When</th><th class=n>Used, kW</th>"
             f"<th class=n>Normal, kW</th><th class=n>Extra kWh</th>"
             f"{'<th class=n>Extra cost</th>' if money else ''}</tr>{rows}</table></div>"
             if rows else "")
    html = f"""<!doctype html><html lang="en"><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1"><title>Energy check: {escape(result['file'])}</title>
<style>{CSS}</style><h1>Energy check</h1>
<p class=small>{escape(result['file'])}, {result['from']} to {result['to']}. {result['nights_judged']} of
{result['nights']} nights and {result['days_off_judged']} days off judged.</p><p class=big>{head}.</p>{table}
{_checks(explained or [])}
<h2>Always on</h2><p>At night this building usually uses {on['night_kw']:g} kW. If that runs all year it is
{on['kwh_per_year']:,} kWh{cost}. The check above finds changes. Waste that is there every night looks normal to it, so
ask what really has to run at night.</p>
<h2>Nights, 00:00 to 05:00</h2>{_chart(s['days'][k:], s['night'][k:], s['night_normal'][k:], nights, 'Night use')}
<h2>Days, 09:00 to 17:00</h2>{_chart(s['days'][k:], s['day'][k:], s['day_normal'][k:], days, 'Day use')}
<p class=small>Average kW. Blue: used. Grey dashes: normal for this building. Orange: findings.</p>
<h2>Good to know</h2><ul>{''.join(f'<li>{escape(n)}</li>' for n in result['notes'])}
<li>The kit is set to call about {result['false_alarm_setting']:g}% of normal nights and days off unusual.
A finding is a reason to look, not proof of waste. An event, or cooling and heating in a new season, can look the same.
</li>
<li>Extra energy is counted only for 00:00 to 05:00 and 09:00 to 17:00, so the real amount can be higher.</li>
</ul></html>"""
    out = folder / "report.html"
    out.write_text(html, encoding="utf-8")
    return out

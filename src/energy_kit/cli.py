"""The energy-kit command."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from . import __version__

HOME = Path(".energy-kit")
READING = ("unit", "price", "column", "temperature", "timezone", "weekend", "false_alarms", "since")


def _parser() -> argparse.ArgumentParser:
    common = argparse.ArgumentParser(add_help=False)
    common.add_argument("--json", action="store_true", help="short machine-readable output")
    reading = argparse.ArgumentParser(add_help=False)
    g = reading.add_argument_group("about the readings")
    g.add_argument("file", type=Path, help="CSV or text file with a time column and a readings column")
    g.add_argument("--unit", choices=["kwh", "wh", "kw", "w", "total"], default="kwh",
                   help="kwh/wh = energy per step (default kwh), kw/w = power, total = a counter that only goes up")
    g.add_argument("--price", type=float, help="price of one kWh, for example 0.25")
    g.add_argument("--currency", default="", help="only for the text, for example EUR")
    g.add_argument("--column", help="name of the readings column, if there is more than one")
    g.add_argument("--temperature", metavar="COLUMN", help="name of the outdoor temperature column (Celsius)")
    g.add_argument("--timezone", help="the building's time zone, if the times are in UTC. Example: Europe/Rome")
    g.add_argument("--weekend", default="sat,sun", help="the two days off, for example fri,sat (default sat,sun)")
    g.add_argument("--since", metavar="DATE", help="only show findings from this date on")
    g.add_argument("--false-alarms", type=float, default=2, metavar="PERCENT",
                   help="how many normal nights and days off may be called unusual (0.5 to 10, default 2)")
    g.add_argument("--out", type=Path, help="also write a report into this folder")

    p = argparse.ArgumentParser(prog="energy-kit", description="Finds unusual electricity use. No AI key needed.")
    p.add_argument("--version", action="version", version=__version__)
    sub = p.add_subparsers(dest="command", required=True)
    s = sub.add_parser("check", parents=[reading, common], help="check a file of meter readings (no AI)")
    s.add_argument("--strict", action="store_true", help="exit with code 1 if there is a finding")
    s = sub.add_parser("facts", parents=[reading, common], help="check, plus what to look at first (no AI)")
    s.add_argument("--top", type=int, default=3, help="how many of the biggest findings, 1 to 5 (default 3)")
    s.add_argument("--notes", type=Path, help="your own notes about the building (.md or .txt)")

    s = sub.add_parser("explain", parents=[reading, common], help="the same in plain words, with your own AI key")
    s.add_argument("--top", type=int, default=3, help="how many of the biggest findings, 1 to 5 (default 3)")
    s.add_argument("--notes", type=Path, help="notes about the building (.md or .txt). They are sent to the AI")
    s.add_argument("--provider", choices=["gemini", "openai", "claude", "local"], default="gemini")
    s.add_argument("--model", help="another model of the same provider")
    s.add_argument("--url", help="address of a local model server (only with --provider local)")
    s.add_argument("--max-tokens", type=int, default=10_000, help="never use more than this (default 10000)")
    s.add_argument("--estimate", action="store_true", help="only show the highest possible cost, send nothing")
    s.add_argument("--yes", action="store_true", help="do not ask before sending")

    s = sub.add_parser("skills", parents=[common], help="add the skills to your AI assistant")
    s.add_argument("--for", dest="agent", choices=["claude", "codex", "all"], default="all",
                   help="claude = .claude/skills, codex = .agents/skills (also read by some other tools)")
    s.add_argument("--only", nargs="+", metavar="SKILL", help="check, explain (default: both)")
    s.add_argument("--project", type=Path, default=Path("."), help="project folder to add them to")
    s.add_argument("--user", action="store_true", help="add them for all your projects instead")
    sub.add_parser("usage", parents=[common], help="tokens and money used so far with your AI key")
    return p


def _money(dollars: float | None) -> str:
    return "price unknown" if dollars is None else f"${dollars:.4f}"


def _confirm(a: argparse.Namespace):
    def ask(e: dict) -> bool:
        if a.estimate or a.yes:
            return a.yes and not a.estimate
        if a.json or not sys.stdin.isatty():
            return False
        where = "a model on your own computer" if a.provider == "local" else f"{e['provider']} ({e['model']})"
        notes = f" and {e['building_notes_sent']} building notes" if e["building_notes_sent"] else ""
        print(f"This sends the measured facts{notes} to {where}. Your readings are not sent.\n"
              f"At most {e['tokens_at_most']} tokens, {_money(e['cost_at_most_usd'])}.")
        return input("Send? [y/N] ").strip().lower() in ("y", "yes")
    return ask


def _text(r: dict, currency: str) -> list[str]:
    from . import report

    cur = f" {currency}" if currency else ""
    text = [f"{r['file']}, {r['from']} to {r['to']}: {r['nights_judged']} of {r['nights']} nights and "
            f"{r['days_off_judged']} days off judged"]
    text.append(report.headline(r, currency))
    for f in r["biggest_findings"]:
        when = f["from"] if f["from"] == f["to"] else f"{f['from']} to {f['to']}"
        cost = f", {f['extra_cost']:,.2f}{cur}" if "extra_cost" in f else ""
        text.append(f"  {when}  {f['what']}: {f['actual_kw']:g} kW instead of {f['normal_kw']:g} kW, "
                    f"{f['extra_kwh']:,.0f} kWh extra{cost}")
        if report.stayed(f):
            text.append(f"    {report.stayed(f, currency)}")
        text += _why(f)
    if r["findings_total"] > len(r["biggest_findings"]):
        text.append(f"  ... and {r['findings_total'] - len(r['biggest_findings'])} smaller ones")
    on = r["always_on"]
    cost = f", about {on['cost_per_year']:,}{cur} a year" if "cost_per_year" in on else ""
    text.append(f"Always on: {on['night_kw']:g} kW at night{cost}")
    return text + [f"Note: {n}" for n in r["notes"]]


def _why(f: dict) -> list[str]:
    from . import facts, report

    if "facts" not in f:
        return []
    out = [f"    Measured: {report.facts_line(f['facts'])}"]
    if "says" in f:
        out.append(f"    AI: {f['says']}")
    if "note" in f:
        out.append(f"    {f['note']}")
    out += [f"    Check: {c['title']}. {c['what']}" for c in facts.text_of(f["check"])]
    if "building_note" in f:
        out.append(f"    Your note, {f['building_note']['title']}: {f['building_note']['text']}")
    return out + [""]


def _run(a: argparse.Namespace) -> tuple[dict, list[str], bool]:
    """Result, text for people, and whether there was a finding."""
    from . import explain, facts, kit, report

    if a.command == "usage":
        r = explain.usage(HOME)
        lines = [f"{x['model']}: {x['calls']} calls, {x['input_tokens']:,} tokens in, {x['output_tokens']:,} out, "
                 f"{_money(x['cost_usd'])}" for x in r]
        return {"usage": r}, lines or ["No AI calls yet."], False
    if a.command == "skills":
        from .skills import install_skills
        r = install_skills(a.agent, a.only, Path.home() if a.user else a.project)
        return {"added": r}, [f"Added {x}" for x in r] + ["Restart your AI assistant so it finds them."], False

    if a.command != "check" and not 1 <= a.top <= 5:
        raise ValueError("--top must be between 1 and 5.")
    notes = explain.load_notes(a.notes) if getattr(a, "notes", None) else []
    client = None
    if a.command == "explain":
        from .llm import AIClient, load_env
        load_env()
        client = AIClient(a.provider, a.model, a.url)  # a missing key should fail before the work starts
    full, readings = kit.analyse(a.file, **{k: getattr(a, k) for k in READING})
    r = kit.short(full, a.top if a.command != "check" else 5)
    explained, extra = [], []
    if a.command != "check":
        explained = facts.add(full, readings, a.top, a.weekend)
        if client:
            e = explain.explain(explained, client, notes, HOME, a.max_tokens, _confirm(a))
            explained = e.pop("findings")
            r |= e
            if "stopped" in e:
                extra.append(f"AI: {e['stopped']}")
            if "used" in e:
                u = e["used"]
                extra.append(f"AI use: {u['input_tokens'] + u['output_tokens']} tokens, {_money(u['cost_usd'])}")
            elif "from_cache" in e:
                extra.append("AI use: none, this answer was saved before.")
            elif "estimate" in e:
                x = e["estimate"]
                extra.append(f"At most {x['tokens_at_most']} tokens, {_money(x['cost_at_most_usd'])}, {x['model']}")
        r["biggest_findings"] = explained
    text = _text(r, a.currency) + extra
    if a.command == "facts" and notes:
        text += ["Your building notes:"] + [f"  {n['title']}: {n['text']}" for n in notes]
    if a.out:
        if a.command == "check":
            explained = facts.add(full, readings, 3, a.weekend)
        r["report"] = str(report.write(full, a.out, a.currency, explained))
        text.append(f"Report: {r['report']}")
    if a.command != "check":  # programs and assistants get the text of the checks, not only their names
        r["biggest_findings"] = [{**f, "check": facts.text_of(f["check"])} for f in explained]
        if a.command == "facts" and notes:
            r["building_notes"] = notes
    return r, text, bool(full["findings"])


def main(argv: list[str] | None = None) -> int:
    a = _parser().parse_args(argv)
    try:
        r, text, found = _run(a)
    except (ValueError, OSError) as e:
        print(json.dumps({"error": str(e)}) if a.json else f"Error: {e}", file=sys.stdout if a.json else sys.stderr)
        return 2
    print(json.dumps(r, separators=(",", ":"), ensure_ascii=False) if a.json else "\n".join(text))
    return int(getattr(a, "strict", False) and found)


if __name__ == "__main__":
    sys.exit(main())

# Energy AI Kit

[![tests](https://github.com/AliHaider5577/energy-ai-kit/actions/workflows/ci.yml/badge.svg)](https://github.com/AliHaider5577/energy-ai-kit/actions/workflows/ci.yml)

*The second kit of [AI Kits by Ali](https://learnaiwithali.com/ai-kits/): AI toolkits that publish their accuracy and cost.*

**Full write-up:** [learnaiwithali.com/projects/energy-ai-kit](https://learnaiwithali.com/projects/energy-ai-kit/)

Finds unusual electricity use in a building from its meter readings: lights, heating or machines that keep running at night or on days off. It tells you when it happened, how much energy it took and what it cost.

It learns what is normal for **your** building from the past weeks, on your own computer. Code makes every decision. AI is optional and only puts the findings in plain words.

## Does it work?

Tested on 802 buildings on 12 sites that were not used to build it. Waste of a known size was added to their real readings: 25% of the gap between the building's day use and night use.

| New buildings, fair test | Energy AI Kit | Best simple rule* | "More than last week" |
| --- | --- | --- | --- |
| One wasted night found | **33.8%** | 26.0% | 13.3% |
| A wasted week of nights found | **38.5%** | 32.0% | 26.5% |
| Normal nights called unusual | 1.9% | 2.1% | 4.1% |

Bigger waste is easier: at 50% of the gap it finds 56% of single nights and 61% of weeks. It works best in schools and universities, then offices, and poorly in halls of residence (10%). All numbers, also the bad ones: [docs/RESULTS.md](https://github.com/AliHaider5577/energy-ai-kit/blob/main/docs/RESULTS.md).

*\*The middle of the last four same weekdays, with a limit that fits each building.*

> Status: early version (0.2).

## Install

Needs Python 3.10 or newer.

```bash
python3 -m venv .venv && source .venv/bin/activate   # Windows: .venv\Scripts\activate
pip install energy-ai-kit
```

It is small: the only package it needs is numpy.

## Use

Try it on a [real office](https://github.com/AliHaider5577/energy-ai-kit/raw/main/examples/office.csv) (download the file, or use this command):

```bash
curl -LO https://github.com/AliHaider5577/energy-ai-kit/raw/main/examples/office.csv
energy-kit check office.csv --price 0.25 --currency EUR --out report
```

```
5 findings: at least 603 kWh (150.86 EUR) more than normal, plus 3,980 kWh (994.98 EUR) from changes that stayed
  2014-11-11 to 2014-11-19  Night use higher than normal for a week or more: 18.5 kW instead of 9.56 kW, ...
    Stayed higher until 2015-03-06: 3,255 kWh more, 813.72 EUR, if this was not planned
```

`report` then holds `report.html` with charts, `findings.csv` for spreadsheets and `results.json` for programs.

To also see what to check first in the building, use `energy-kit facts` with the same options. It measures at which hours the extra use ran, how steady it was and how it began, and shows the checks that fit. Still no AI:

```
    Measured: first day: Tuesday, 94% more than normal, extra use: almost all day and night, steady, started suddenly
    Check: Heating or cooling in a new season. Check whether heating or cooling now has to run at night. ...
```

Your own file needs a time column and a readings column, hourly or more often, for at least 6 weeks. CSV with commas, semicolons or tabs, decimal commas and 15-minute steps all work.

| Option | What it does |
| --- | --- |
| `--unit` | `kwh` or `wh` per step (default `kwh`), `kw` or `w` for power, `total` for a counter that only goes up |
| `--price 0.25` | Price of one kWh, to show the cost |
| `--column` | Name of the readings column, if there is more than one |
| `--timezone Europe/Rome` | The building's time zone, if the times are in UTC |
| `--weekend fri,sat` | The two days off (default `sat,sun`) |
| `--since 2026-12-01` | Only show findings from this date on, for a weekly check |
| `--false-alarms 2` | How many percent of normal nights and days off may be called unusual. Lower means more missed waste |
| `--temperature` | Name of an outdoor temperature column. It made almost no difference in our tests |
| `--json` | Short output for programs |
| `--strict` | Only for `check`: exit code 1 if there is a finding |

## Use it with AI

**In an AI assistant** such as Claude Code or Codex. Add the two skills to your project, restart the assistant, then ask "check office.csv for wasted energy":

```bash
energy-kit skills
```

The assistant runs the command and reads a short result, not your readings.

**With your own API key** (Gemini, OpenAI, Claude, or a local model). Make a file named `.env` in the folder you work in with one key, for example `GEMINI_API_KEY=your-key` ([all names](https://github.com/AliHaider5577/energy-ai-kit/blob/main/.env.example)). Never share that file. Then:

```bash
energy-kit explain office.csv --price 0.25 --currency EUR
```

- It shows the highest possible cost and asks before it sends anything. `--estimate` only shows the cost.
- Three findings need one question of about 800 tokens, well under a cent with the default models. The same question is never paid twice. `energy-kit usage` shows what you really used.
- Only the measured facts are sent: dates, kW, hours and pattern. Not your readings, the file name or the price. If you add `--notes building.md` with your own notes, those are sent too.
- The AI picks checks by number and the kit shows them word for word. Text with a number that was not measured is thrown away, and so is a sentence that calls a cause certain or impossible: readings alone cannot show that.
- Nobody has measured how often the suggested checks lead to the real cause: there is no public data with known causes. Treat them as a starting point.

Tested live: the command line, the skill in Claude Code, and Gemini (three findings: 1,062 tokens, $0.0006). Codex was not tested. OpenAI, Claude by API key and local models were tested against a stand-in server only.

## Good to know

- **It finds changes.** Waste that is there every night looks normal. That is why the report also shows what is always on, and what it costs per year.
- **A finding is a reason to look, not proof of waste.** An event, or heating and cooling in a new season, can look the same.
- Expect about 6 single-night alerts a year for a typical building, most of them small.
- It checks 00:00 to 05:00 every night and 09:00 to 17:00 on days off. Extra energy is counted only in those hours, so the real amount can be higher.
- Working days are not checked: the first day after a holiday always looks high.
- Missing or negative readings are never treated as zero. Nights without enough readings are "not judged", never "normal".

## How it works

A small model (gradient-boosted trees, 0.6 MB) predicts each night from the building's own past weeks, the weekday and the night before. It learned from 507 public buildings how use usually develops. The limit follows the building's own recent errors, so a building with restless use gets a wider limit. A second check looks at seven nights together. Code makes every decision; the same file always gives the same answer.

To train the model again: [training/genome1.py](https://github.com/AliHaider5577/energy-ai-kit/blob/main/training/genome1.py). To repeat the test: [benchmarks/genome2.py](https://github.com/AliHaider5577/energy-ai-kit/blob/main/benchmarks/genome2.py).

## Develop

```bash
git clone https://github.com/AliHaider5577/energy-ai-kit.git && cd energy-ai-kit
pip install -e ".[dev]"
ruff check . && pytest
```

## Author

Built by [Ali Haider](https://learnaiwithali.com), with AI assistance.

## Licence

The code is MIT. The model was trained on the [Building Data Genome Project](https://github.com/buds-lab/the-building-data-genome-project) (Miller and Meggers, 2017, MIT licence), and `examples/office.csv` comes from it. The test uses [Building Data Genome Project 2](https://github.com/buds-lab/building-data-genome-project-2) (Miller et al., 2020, CC BY-SA 4.0); none of its data is included here.

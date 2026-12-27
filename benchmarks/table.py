"""Print the tables of docs/RESULTS.md from benchmarks/results/genome2.json."""

import json
from pathlib import Path

r = json.loads((Path(__file__).parent / "results/genome2.json").read_text())
RULES = {"kit": "**Energy AI Kit**", "simple": "Best simple rule", "last_week": "More than last week"}
CHECKS = {"one night": "One night", "week": "A whole week of nights", "saturday": "One Saturday, daytime"}
print("| Waste lasts | Method | False alarms | +10% | +25% | +50% |\n| --- | --- | --- | --- | --- | --- |")
for c, name in CHECKS.items():
    for m, label in RULES.items():
        x = r["found"][c][m]
        print(f"| {name} | {label} | {x['false alarms']}% | {x['+10%']}% | {x['+25%']}% | {x['+50%']}% |")
print("\n| Building use | One night | A week | Nights tested |\n| --- | --- | --- | --- |")
one, week = r["found_by_use_at_25"]["one night"], r["found_by_use_at_25"]["week"]
for u, (found, n) in sorted(one.items(), key=lambda x: -x[1][0]):
    print(f"| {u} | {found}% | {week[u][0]}% | {n} |")
for k in ("alerts_per_year_on_untouched_readings", "typical_error_percent", "night_cases", "weekend_cases",
          "new_meters", "new_sites", "found_on_shared_campuses"):
    print(k, r[k])

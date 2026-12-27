"""Set the limits of the simple rules: 2% false alarms on the training buildings (Genome 1), as for the kit.

    PYTHONPATH=training python benchmarks/simple_limits.py data/genome1
"""

import json
import sys
import warnings
from pathlib import Path

import genome1
import numpy as np
import simulate as sm

if __name__ == "__main__":
    warnings.filterwarnings("ignore")
    data, weekdays = genome1.stack(genome1.load(Path(sys.argv[1])))
    nights = sm.cases(data, weekdays, 8, seed=1)[0]
    weekends = sm.cases(data, weekdays, 8, seed=1, weekend=True)[0]
    out = {}
    for name, rule in (("simple", sm.simple_scores), ("last_week", sm.last_week_rule)):
        scores = {**rule(nights), **rule(weekends, True)}
        out[name] = {k: round(float(np.quantile(v[np.isfinite(v)], 0.98)), 3) for k, v in scores.items()}
    (Path(__file__).parent / "simple_limits.json").write_text(json.dumps(out, indent=1))
    print(out)

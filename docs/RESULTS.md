# Results

Measured with version 0.1.0 on 27 December 2026. Version 0.2 uses the same model and limits. Default settings, no AI involved.

## Finding waste in buildings the kit has never seen

The readings come from [Building Data Genome Project 2](https://github.com/buds-lab/building-data-genome-project-2): hourly electricity of non-residential buildings in 2016 and 2017. Nobody knows which of those nights were really wasteful, so a known amount of waste was added to real readings, up to 3 random cases per building. The size is a share of the gap between the building's own day use and night use. +25% means: a quarter of what normally switches off at night stayed on.

| Waste lasts | Method | False alarms | +10% | +25% | +50% |
| --- | --- | --- | --- | --- | --- |
| One night | **Energy AI Kit** | 1.9% | 11.9% | 33.8% | 56.0% |
| One night | Best simple rule | 2.1% | 8.9% | 26.0% | 42.7% |
| One night | More than last week | 4.1% | 6.1% | 13.3% | 30.2% |
| A whole week of nights | **Energy AI Kit** | 2.2% | 15.2% | 38.5% | 61.4% |
| A whole week of nights | Best simple rule | 1.8% | 13.2% | 32.0% | 51.9% |
| A whole week of nights | More than last week | 4.4% | 8.9% | 26.5% | 50.6% |
| One Saturday, daytime | **Energy AI Kit** | 2.8% | 6.5% | 18.9% | 41.7% |
| One Saturday, daytime | Best simple rule | 2.2% | 4.5% | 11.9% | 28.1% |
| One Saturday, daytime | More than last week | 4.1% | 5.3% | 8.2% | 17.3% |

802 buildings on 12 sites, 2,158 night cases and 2,148 weekend cases.

- **False alarms**: how often the same nights are called unusual when nothing was added. The setting asks for 2%.
- **Best simple rule**: compare with the middle of the last four same weekdays, with a limit that follows the building's own recent errors.
- **More than last week**: a fixed percentage above the same day one week earlier.
- The limits of all three were set for 2% false alarms on the training buildings. On Saturdays the kit's false alarms came out higher than the simple rule's (2.8% against 2.2%), so part of its lead there comes from that.
- Knowing the outdoor temperature made almost no difference: 33.8% with it, 34.0% without.

## Strong and weak buildings

Found at +25%:

| Building use | One night | A week | Nights tested |
| --- | --- | --- | --- |
| Education | 47.7% | 52.6% | 932 |
| Office | 31.8% | 39.6% | 308 |
| Healthcare | 18.9% | 22.6% | 53 |
| Entertainment/public assembly | 17.5% | 21.9% | 269 |
| Public services | 17.4% | 21.2% | 316 |
| Other | 15.8% | 15.8% | 38 |
| Lodging/residential | 9.9% | 11.7% | 111 |

## Alerts on untouched readings

Two years of real readings with nothing added. A typical building gets 5.7 single-night alerts, 1.6 week alerts and 2.0 weekend alerts a year. Some of them may be real waste. The kit shows neighbouring alerts as one finding, so the report has fewer lines.

The expected night use is typically 7.2% of the building's level away from the real one. "The same as last week" is 12.7% away.

## Buildings that were left out of the fair test

Seven campuses are both in the training data and in the test data, in different years: many buildings have exactly the same floor area. They do not count above. The kit does better there: 48.1% of single nights at +25%, with 2.4% false alarms (best simple rule: 36.0%, with 2.9%). Other shared buildings could only be found by their floor area, so a few may remain.

## What this does not show

- How much real waste the kit finds. The added waste is a flat amount; real waste has many shapes.
- Homes, shops and factories. Almost all test buildings are schools, universities, offices and public buildings.
- Changes that stay for good. The kit reports them when they start and follows them, but this was only tested on made-up examples.

## Repeat it

```bash
pip install -e ".[train]"
python benchmarks/genome2.py data/genome2    # about 20 minutes on two cores
python benchmarks/table.py
```

The script explains which files it needs. Raw numbers: [genome2.json](../benchmarks/results/genome2.json).

## Data

- Training: Miller and Meggers, "The Building Data Genome Project", Energy Procedia 122, 2017. MIT licence.
- Test: Miller et al., "The Building Data Genome Project 2", Scientific Data 7, 368, 2020. CC BY-SA 4.0.

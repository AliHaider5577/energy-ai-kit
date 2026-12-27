import json
from datetime import datetime, timedelta

import numpy as np
import pytest

from energy_kit import engine, kit
from energy_kit.cli import main


def office(tmp_path, days=120, waste=None, off=(5, 6), level=1.0, name="office.csv", seed=0):
    """An office: 10 kW at night and on days off, 50 kW in working hours, 3% noise. waste(day, hour) adds kW."""
    rng, rows = np.random.default_rng(seed), []
    for i in range(days * 24):
        t = datetime(2026, 1, 5) + timedelta(hours=i)  # a Monday
        work = t.weekday() not in off and 8 <= t.hour < 18
        v = (50 if work else 10) * rng.normal(1, 0.03) + (waste(i // 24, t.hour) if waste else 0)
        rows.append(f"{t},{v * level:.3f}")
    p = tmp_path / name
    p.write_text("time,kwh\n" + "\n".join(rows))
    return p


def test_normal_building_is_called_normal_most_of_the_time(tmp_path):
    r = kit.check(office(tmp_path))
    assert r["nights_judged"] == 120 - 35
    assert len(r["findings"]) <= 6 and r["extra_kwh"] < 60


def test_one_night_left_on(tmp_path):
    p = office(tmp_path, waste=lambda d, h: 20 if d == 90 and h < 5 else 0)
    top = kit.check(p, price=0.5)["findings"][0]
    assert (top["kind"], top["from"], top["days"]) == ("night", "2026-04-05", 1)
    assert 90 < top["extra_kwh"] < 110 and top["extra_cost"] == pytest.approx(top["extra_kwh"] * 0.5, abs=0.1)


def test_two_weeks_left_on_is_one_finding_from_the_first_night(tmp_path):
    p = office(tmp_path, waste=lambda d, h: 4 if 80 <= d < 94 and h < 5 else 0)
    top = kit.check(p)["findings"][0]
    assert top["kind"] == "week" and top["from"] == "2026-03-26" and top["days"] >= 7
    assert not [f for f in kit.check(p)["findings"] if f["kind"] == "night" and "2026-03-26" <= f["from"] <= top["to"]]


def test_a_change_that_stays_is_followed(tmp_path):
    f = kit.check(office(tmp_path, waste=lambda d, h: 10 if d >= 60 and h < 5 else 0), price=1)["findings"][0]
    assert f["kind"] == "week" and f["from"] == "2026-03-06" and f["still_going"]
    total = f["extra_kwh"] + f["stayed_extra_kwh"]
    assert 2500 < total < 3100 and f["stayed_extra_cost"] == f["stayed_extra_kwh"]  # 60 nights x 5 hours x 10 kW
    f = kit.check(office(tmp_path, waste=lambda d, h: 10 if 60 <= d < 95 and h < 5 else 0))["findings"][0]
    assert not f["still_going"] and f["stayed_until"] == "2026-04-09"
    f = kit.check(office(tmp_path, waste=lambda d, h: 10 if 60 <= d < 67 and h < 5 else 0))["findings"][0]
    assert "stayed_until" not in f


def test_weekend_running(tmp_path):
    p = office(tmp_path, waste=lambda d, h: 40 if d in (89, 90) and 8 <= h < 18 else 0)
    top = kit.check(p)["findings"][0]
    assert (top["kind"], top["from"], top["to"]) == ("weekend", "2026-04-04", "2026-04-05")


def test_other_weekend(tmp_path):
    p = office(tmp_path, off=(4, 5), waste=lambda d, h: 40 if d == 88 and 8 <= h < 18 else 0)
    top = kit.check(p, weekend="fri,sat")["findings"][0]
    assert (top["kind"], top["from"]) == ("weekend", "2026-04-03")
    for bad in ("sat", "sat,mon", "sun,sat", "x,y"):
        with pytest.raises(ValueError, match="--weekend"):
            kit.check(p, weekend=bad)


def test_size_of_the_building_does_not_matter(tmp_path):
    def waste(d, h):
        return 20 if d == 90 and h < 5 else 0
    a = kit.check(office(tmp_path, waste=waste))
    b = kit.check(office(tmp_path, waste=waste, level=100, name="big.csv"))
    assert [f["from"] for f in a["findings"]] == [f["from"] for f in b["findings"]]


def test_the_future_never_changes_the_past(tmp_path):
    full = kit.check(office(tmp_path, days=120))["series"]
    part = kit.check(office(tmp_path, days=100, name="part.csv"))["series"]
    assert full["night_normal"][:100] == part["night_normal"] and full["day_normal"][:100] == part["day_normal"]


def test_since_shows_only_new_findings(tmp_path):
    p = office(tmp_path, waste=lambda d, h: 20 if d in (70, 110) and h < 5 else 0)
    r = kit.check(p, since="2026-04-20")
    assert r["findings"][0]["from"] == "2026-04-25" and all(f["to"] >= "2026-04-20" for f in r["findings"])
    assert r["nights"] == 15
    with pytest.raises(ValueError, match="No readings since"):
        kit.check(p, since="2027-01-01")


def test_too_little_history(tmp_path):
    with pytest.raises(ValueError, match="6 weeks"):
        kit.check(office(tmp_path, days=30))


def test_empty_building_is_not_judged_and_does_not_crash(tmp_path):
    r = kit.check(office(tmp_path, level=0))
    assert r["status"] == "not judged" and r["findings"] == []


def test_fewer_false_alarms_means_fewer_findings(tmp_path):
    p = office(tmp_path)
    assert len(kit.check(p, false_alarms=0.5)["findings"]) <= len(kit.check(p, false_alarms=10)["findings"])
    with pytest.raises(ValueError, match="between 0.5 and 10"):
        kit.check(p, false_alarms=50)


def test_model_handles_unknown_values():
    m = engine.load_model()
    x = np.full((3, len(engine.FEATURES)), np.nan)
    assert np.isfinite(m.night.predict(x)).all() and m.night.predict(x[:0]).shape == (0,)
    assert set(m.limits) == {"night", "week", "weekend"} and all(np.all(np.diff(v) < 0) for v in m.limits.values())


def test_command_and_report(tmp_path, capsys):
    p = office(tmp_path, waste=lambda d, h: 20 if d == 90 and h < 5 else 0, name="<b>.csv")
    assert main(["check", str(p), "--price", "0.3", "--currency", "EUR", "--out", str(tmp_path / "r"), "--strict"]) == 1
    assert "2026-04-05  Night use higher than normal" in capsys.readouterr().out
    html = (tmp_path / "r/report.html").read_text(encoding="utf-8")
    assert "&lt;b&gt;.csv" in html and "<b>.csv" not in html and html.count("<svg") == 2
    assert json.loads((tmp_path / "r/results.json").read_text())["findings"]
    assert main(["check", str(p), "--json"]) == 0
    out = capsys.readouterr().out
    assert len(out) < 3000 and json.loads(out)["status"] == "look at this" and "series" not in out


def test_errors_are_one_line(tmp_path, capsys):
    assert main(["check", str(tmp_path / "none.csv")]) == 2
    assert capsys.readouterr().err.startswith("Error: No such file")
    assert main(["check", str(tmp_path / "none.csv"), "--json"]) == 2
    assert "error" in json.loads(capsys.readouterr().out)

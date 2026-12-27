import json

import pytest
from test_kit import office

from energy_kit import facts, kit
from energy_kit.cli import main
from energy_kit.skills import available, install_skills


def first(path, **kw):
    r, readings = kit.analyse(path, **kw)
    return facts.add(r, readings, 1, kw.get("weekend", "sat,sun"))[0]


def test_left_on_in_the_evening(tmp_path):
    f = first(office(tmp_path, waste=lambda d, h: 20 if (d == 90 and h < 8) or (d == 89 and h >= 18) else 0))
    assert f["check"][0] == "left on" and f["facts"]["pattern"] == "steady" and f["facts"]["percent_more"] > 150


def test_started_in_the_middle_of_the_night(tmp_path):
    f = first(office(tmp_path, waste=lambda d, h: 30 if d == 90 and 1 <= h < 7 else 0))
    assert f["check"][0] == "schedule" and f["facts"]["extra_hours"] == "01:00-07:00"


def test_new_load_all_day_and_night(tmp_path):
    f = first(office(tmp_path, waste=lambda d, h: 10 if d >= 80 else 0))
    assert f["facts"]["extra_hours"] == "all day and night" and f["facts"]["development"] == "sudden"
    assert f["check"][:2] == ["new", "schedule"] and "stayed_until" in f


def test_growing(tmp_path):
    f = first(office(tmp_path, waste=lambda d, h: 0.9 * (d - 80) if 80 < d < 92 and h < 6 else 0))
    assert f["facts"]["development"] == "growing" and f["check"][0] == "growing"


def test_on_and_off(tmp_path):
    f = first(office(tmp_path, waste=lambda d, h: 16 * (h % 2) if d in range(80, 92) and h < 6 else 0))
    assert f["facts"]["pattern"] == "on and off" and f["check"][0] == "on and off"


def test_weekend_like_a_working_day(tmp_path):
    f = first(office(tmp_path, waste=lambda d, h: 38 if d in (89, 90) and 8 <= h < 18 else 0))
    assert f["facts"]["percent_of_a_working_day"] > 90 and f["check"][0] == "normal day"


def test_clock_change(tmp_path):
    # 5 January + 84 days = 30 March 2026, the day after summer time starts in Europe
    f = first(office(tmp_path, waste=lambda d, h: 12 if d in range(84, 95) and h < 5 else 0))
    assert f["from"] == "2026-03-30" and f["check"][0] == "clock"


def test_hours_text():
    def on(*hours):
        import numpy as np
        return facts._hours(np.isin(np.arange(24), hours))
    assert on(0, 1, 2) == "00:00-03:00" and on(22, 23, 0, 1) == "22:00-02:00" and on(*range(24)) == "all day and night"
    assert on(1, 3) == "01:00-04:00" and on() == ""
    assert on(*range(21)) == "almost all day and night"


def test_facts_command(tmp_path, capsys):
    p = office(tmp_path, waste=lambda d, h: 20 if d == 90 and h < 5 else 0)
    (tmp_path / "b.md").write_text("# Kitchen\nOven on a timer until 23:00.\n# Lift\nServiced in March.")
    args = ["facts", str(p), "--notes", str(tmp_path / "b.md"), "--out", str(tmp_path / "r"), "--json"]
    assert main(args) == 0
    r = json.loads(capsys.readouterr().out)
    assert r["biggest_findings"][0]["check"][0]["what"]
    assert [n["title"] for n in r["building_notes"]] == ["Kitchen", "Lift"]
    html = (tmp_path / "r/report.html").read_text(encoding="utf-8")
    assert "What to check first" in html and "written by AI" not in html
    assert main(["facts", str(p), "--top", "9"]) == 2


def test_skills(tmp_path):
    assert available() == ["energy-check", "energy-explain"]
    assert len(install_skills(root=tmp_path)) == 4
    for name in available():
        text = (tmp_path / ".claude/skills" / name / "SKILL.md").read_text(encoding="utf-8")
        _, head, body = text.split("---\n", 2)
        meta = dict(x.split(": ", 1) for x in head.strip().splitlines())
        assert meta["name"] == name and len(meta["description"]) < 1024 and len(body) < 6000
        for command in ("energy-kit facts FILE",):
            assert command in body
    with pytest.raises(ValueError, match="Unknown skill"):
        install_skills(only=["nope"], root=tmp_path)

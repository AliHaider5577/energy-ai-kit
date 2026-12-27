from datetime import datetime, timedelta

import numpy as np
import pytest

from energy_kit.readings import load


def write(tmp_path, rows, header="time,kwh", name="m.csv", encoding="utf-8"):
    p = tmp_path / name
    p.write_text(header + "\n" + "\n".join(rows) + "\n", encoding=encoding)
    return p


def times(n, minutes=60, start=datetime(2026, 1, 1)):
    return [start + timedelta(minutes=minutes * i) for i in range(n)]


def test_hourly_and_quarter_hour_give_the_same_power(tmp_path):
    a = load(write(tmp_path, [f"{t},4" for t in times(72)]))
    b = load(write(tmp_path, [f"{t},1" for t in times(288, 15)]))
    assert np.allclose(a.hourly, 4) and np.allclose(b.hourly, 4) and a.hourly.shape == (3, 24)


def test_units(tmp_path):
    rows = [f"{t},2000" for t in times(192, 15)]
    assert np.allclose(load(write(tmp_path, rows), unit="w").hourly, 2)
    assert np.allclose(load(write(tmp_path, rows), unit="wh").hourly, 8)


def test_counter(tmp_path):
    p = write(tmp_path, [f"{t},{1000 + 3 * i}" for i, t in enumerate(times(97))])
    with pytest.raises(ValueError, match="--unit total"):
        load(p)
    r = load(p, unit="total")
    assert np.allclose(r.hourly[~np.isnan(r.hourly)], 3) and r.hourly[0, 0] == 3


def test_counter_reset_and_gap_are_unknown_not_zero(tmp_path):
    rows = [f"{t},{1000 + 3 * i if i < 40 else 3 * i}" for i, t in enumerate(times(96)) if i not in (60, 61)]
    r = load(write(tmp_path, rows), unit="total").hourly.ravel()
    assert np.isnan(r[39]) and np.isnan(r[59]) and np.nanmax(r) == 3


def test_european_file(tmp_path):
    rows = [f"{t:%d/%m/%Y %H:%M};1.234,5" for t in times(24 * 20)]
    r = load(write(tmp_path, rows, "Data;Energia (kWh)", encoding="cp1252"))
    assert np.allclose(r.hourly, 1234.5) and str(r.days[-1]) == "2026-01-20"


def test_unclear_dates_are_refused(tmp_path):
    with pytest.raises(ValueError, match="day/month"):
        load(write(tmp_path, [f"{t:%d/%m/%Y %H:%M},1" for t in times(24 * 5)]))


def test_utc_needs_a_time_zone(tmp_path):
    p = write(tmp_path, [f"{t:%Y-%m-%dT%H:%M:%SZ},{t.hour}" for t in times(72)])
    with pytest.raises(ValueError, match="--timezone"):
        load(p)
    assert load(p, zone="Asia/Tokyo").hourly[1, 9] == 0  # midnight UTC is 9 in the morning in Tokyo


@pytest.mark.parametrize("ending", ["Z", "+00:00", "+0000", "+00", " UTC", ".0Z", ".0000000Z", ".000+00:00"])
def test_every_way_to_write_utc(tmp_path, ending):
    r = load(write(tmp_path, [f"{t:%Y-%m-%dT%H:%M:%S}{ending},{t.hour}" for t in times(72)]), zone="Asia/Tokyo")
    assert r.hourly[1, 9] == 0


@pytest.mark.parametrize("form", ["%Y-%m-%d %H:%M", "%Y-%m-%dT%H:%M", "%Y-%m-%d %H:%M:%S.0"])
def test_local_times(tmp_path, form):
    assert load(write(tmp_path, [f"{t:{form}},{t.hour}" for t in times(72)])).hourly[1, 9] == 9


def test_missing_hours_stay_unknown(tmp_path):
    r = load(write(tmp_path, [f"{t},{'' if t.hour == 3 else 5}" for t in times(72)]))
    assert np.isnan(r.hourly[:, 3]).all() and np.nansum(r.hourly) == 5 * 69


@pytest.mark.parametrize("rows,header,match", [
    ([f"{t},1,2" for t in times(48)], "time,a,b", "--column"),
    ([f"{t},x" for t in times(48)], "time,a", "Columns with numbers: none"),
    ([f"{t:%Y-%m-%d},5" for t in times(20, 1440)], "time,a", "hourly or more often"),
    ([f"day{i},5" for i in range(48)], "time,a", "Cannot read the times"),
])
def test_clear_errors(tmp_path, rows, header, match):
    with pytest.raises(ValueError, match=match):
        load(write(tmp_path, rows, header))


def test_negative_readings_are_reported(tmp_path):
    r = load(write(tmp_path, [f"{t},{-1 if t.hour == 12 else 2}" for t in times(72)]))
    assert np.isnan(r.hourly[:, 12]).all() and "3 negative" in r.notes[0]

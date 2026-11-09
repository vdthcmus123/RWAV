"""Kiểm tra tính toàn vẹn của config/stations.csv."""

import re
from collections import Counter

from rwav_common.schemas import STATION_ID_PATTERN
from rwav_common.stations import load_stations

REGION_CODES = {"tbb", "dbb", "dbbb", "btb", "ttb", "ntb", "tn", "nb"}

stations = load_stations()


def test_34_province_centers_one_per_province():
    centers = [s for s in stations if s.kind == "province_center"]
    assert len(centers) == 34
    assert len({s.province for s in centers}) == 34


def test_unique_ids_and_format():
    ids = [s.station_id for s in stations]
    dup = [k for k, v in Counter(ids).items() if v > 1]
    assert not dup, dup
    assert all(re.match(STATION_ID_PATTERN, i) for i in ids)


def test_grid_points_in_range():
    grid = [s for s in stations if s.kind == "grid"]
    assert 30 <= len(grid) <= 60


def test_grid_points_belong_to_known_province():
    provinces = {s.province for s in stations if s.kind == "province_center"}
    assert {s.province for s in stations} == provinces


def test_coordinates_inside_vietnam_bbox():
    for s in stations:
        assert 8.0 <= s.lat <= 23.5, s
        assert 102.0 <= s.lon <= 110.0, s


def test_region_codes_consistent():
    pairs = {(s.region_code, s.region) for s in stations}
    assert {c for c, _ in pairs} <= REGION_CODES
    # mỗi mã vùng ứng với đúng một tên vùng
    assert len({c for c, _ in pairs}) == len(pairs)

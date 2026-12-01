"""tdx_road：逐塊找鄰接最高等級道路（純幾何，不連網）。2026-12-01 左鎮光和段案補。"""
import sys
from pathlib import Path

import geopandas as gpd
import pytest
from shapely.geometry import LineString, MultiPolygon, box

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import tdx_road as tr  # noqa: E402


def _roads():
    return gpd.GeoDataFrame({
        "RoadClassName": ["鄉道", "省道", "縣道"],
        "RoadName": ["南171", "臺20線", "南182"],
    }, geometry=[LineString([(0, -3), (100, -3)]),          # 窄鄉道貼著第一塊南側 3 m
                 LineString([(105, -50), (105, 200)]),       # 省道在第二塊東側 5 m
                 LineString([(-500, 500), (-400, 500)])],    # 遠處縣道
        crs=3826)


def test_wide_road_found_per_block():
    """錯法鎖：塊間窄路不可掩蓋另一塊緊鄰的省道（左鎮案台20線）。"""
    site = MultiPolygon([box(0, 0, 40, 40), box(60, 0, 100, 40)])
    blocks = tr.nearest_by_block(site, _roads(), dist_m=30)
    by = {round(b["面積_m2"]): b for b in blocks}
    assert len(blocks) == 2
    assert all(b["道路等級"] for b in blocks)
    east = [b for b in blocks if b["路名"] == "臺20線"]
    assert east and east[0]["距離_m"] == 5.0
    s = tr.summarize(blocks)
    assert s["道路等級"] == "省道" and s["鄰接最高等級道路"] == "臺20線"
    assert s["未鄰接TDX道路塊數"] == 0
    assert by  # 面積欄存在


def test_block_without_road_reported():
    site = MultiPolygon([box(0, 0, 40, 40), box(1000, 1000, 1040, 1040)])
    blocks = tr.nearest_by_block(site, _roads(), dist_m=30)
    assert [b["道路等級"] for b in blocks].count("無") == 1
    assert tr.summarize(blocks)["未鄰接TDX道路塊數"] == 1


def test_class_rank_and_city():
    assert tr.class_rank("國道") < tr.class_rank("省道快速公路") < tr.class_rank("省道") \
        < tr.class_rank("縣道") < tr.class_rank("鄉道") < tr.class_rank("其他")
    assert tr.city_of("台南市") == "Tainan" and tr.city_of("嘉義市") == "Chiayi"
    with pytest.raises(SystemExit):
        tr.city_of("火星市")

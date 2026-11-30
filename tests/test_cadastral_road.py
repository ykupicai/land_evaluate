"""地籍臨路比對：LUIMAP 判定 vs 鄰地交通用地（2026-11-30 岡子林／見龍／彌陀案型）。"""
import sys
from pathlib import Path

import geopandas as gpd
import pandas as pd
from shapely.geometry import box

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from cadastral_road import compare  # noqa: E402

CRS = "EPSG:3826"
SITE = gpd.GeoDataFrame({"site_id": ["001"]}, geometry=[box(0, 0, 20, 20)], crs=CRS)


def _neigh(rows):
    return gpd.GeoDataFrame([{"地號": n, "使類": t} for n, t, _ in rows],
                            geometry=[g for _, _, g in rows], crs=CRS)


def _lu(status):
    return pd.DataFrame([{"site_id": "001", "臨路狀態": status}])


def test_luimap_not_adjacent_but_cadastral_road_adjacent_is_flagged():
    # 岡子林／見龍型：南側緊鄰交通用地，現況路面在幾公尺外 → LUIMAP 判不臨路
    n = _neigh([("521-2", "交通用地", box(0, -6, 20, 0)), ("478-3", "農牧用地", box(0, 20, 20, 30))])
    r = compare(SITE, n, _lu("不臨路")).iloc[0]
    assert r["地籍臨路"] == "是" and r["鄰接交通用地地號"] == "521-2"
    assert r["交通用地共同邊界_m"] >= 19
    assert r["臨路比對"].startswith("不一致")


def test_luimap_adjacent_but_road_on_private_land_is_flagged():
    # 彌陀型：現況巷道坐落私有建地／農牧 → LUIMAP 直接臨路、地籍無交通用地
    n = _neigh([("558", "乙種建築用地", box(-5, 0, 0, 20))])
    r = compare(SITE, n, _lu("直接臨路")).iloc[0]
    assert r["地籍臨路"] == "否" and r["臨路比對"].startswith("不一致")


def test_consistent_and_point_touch_not_counted():
    # 只角碰一點的交通用地不算臨路；兩邊都判不臨路 → 一致
    n = _neigh([("1", "交通用地", box(20, 20, 30, 30))])
    r = compare(SITE, n, _lu("不臨路")).iloc[0]
    assert r["地籍臨路"] == "否" and r["臨路比對"] == "一致"
    assert r["50m內最近交通用地距離_m"] == 0.0


def test_blank_usetype_listed_not_counted_and_base_excluded():
    n = gpd.GeoDataFrame(
        [{"地號": "9999-1", "使類": None, "是否基地": ""},
         {"地號": "10", "使類": "交通用地", "是否基地": "Y"}],
        geometry=[box(20, 0, 30, 20), box(0, -5, 20, 0)], crs=CRS)
    r = compare(SITE, n, None).iloc[0]
    assert r["地籍臨路"] == "否"                     # 基地自身的交通用地不算
    assert "9999-1" in r["鄰接空白使類地號(都市土地或未登錄地,須人工看)"]
    assert r["臨路比對"] == "無 LUIMAP 判定"

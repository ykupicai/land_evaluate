"""road_access._width_flags：路寬人工覆核旗標（2026-12-01 左鎮光和段案補）。"""
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE / "fixtures"))
sys.path.insert(0, str(HERE.parent / "scripts"))
import fake_osgeo  # noqa: E402  不用真 GDAL
fake_osgeo.install_stub()
import road_access as ra  # noqa: E402


def test_narrow_median_hides_wide_road():
    """錯法鎖：中位數 3.16 m 判不足 8 m，但基地其實緊鄰台20線（左鎮案）。"""
    flags = ra._width_flags(3.16, 2.0, 15.0, 30, 40, n_parts=6)
    assert any("局部量測值達8m" in f and "15.0m" in f and "取樣偏差" in f for f in flags)
    assert any("分6塊" in f for f in flags)


def test_single_block_uniform_width_no_flags():
    assert ra._width_flags(6.0, 5.5, 6.5, 30, 40, n_parts=1) == []


def test_existing_dispersion_flag_kept():
    flags = ra._width_flags(22.48, 0.36, 23.11, 30, 40)       # 新化案高估
    assert "路寬量測離散(須人工覆核)" in flags


def test_median_already_wide_not_flagged_as_hidden():
    flags = ra._width_flags(10.0, 9.0, 12.0, 30, 40)
    assert not any("局部量測值" in f for f in flags)


# ── TDX 道路路網加欄（2026-12-01）────────────────────────────
def _fake_roads():
    import geopandas as gpd
    from shapely.geometry import LineString
    return gpd.GeoDataFrame({"RoadClassName": ["省道一般道路"], "RoadName": ["臺20線"]},
                            geometry=[LineString([(115, -50), (115, 200)])], crs=3826)


def _sites_and_joined(tmp_path):
    import geopandas as gpd
    import pandas as pd
    from shapely.geometry import MultiPolygon, box
    geom = MultiPolygon([box(0, 0, 40, 40), box(60, 0, 100, 40)])
    sites = gpd.GeoDataFrame({"site_id": ["S001"]}, geometry=[geom], crs=3826)
    j = tmp_path / "基地.shp"
    gpd.GeoDataFrame({"縣市": ["臺南市"], "地號": ["1"]}, geometry=[geom], crs=3826).to_file(j, encoding="big5")
    return pd.DataFrame([{"site_id": "S001", "臨路狀態": "直接臨路"}]), sites, str(j)


def test_tdx_columns_added_without_changing_judgement(tmp_path, monkeypatch):
    import tdx_road
    monkeypatch.setattr(tdx_road, "load_city", lambda city, refresh=False: _fake_roads())
    table, sites, joined = _sites_and_joined(tmp_path)
    out = ra._add_tdx_columns(table, sites, joined, 30)
    assert out.loc[0, "臨路狀態"] == "直接臨路"                 # 原判定不動
    assert out.loc[0, "TDX鄰接最高等級道路"] == "臺20線"
    assert out.loc[0, "TDX中心線距離_m"] == 15.0
    assert "第2塊省道一般道路" in out.loc[0, "TDX逐塊"] and "第1塊無" in out.loc[0, "TDX逐塊"]


def test_tdx_failure_does_not_block(tmp_path, monkeypatch):
    import tdx_road

    def boom(city, refresh=False):
        raise RuntimeError("額度用盡")
    monkeypatch.setattr(tdx_road, "load_city", boom)
    table, sites, joined = _sites_and_joined(tmp_path)
    out = ra._add_tdx_columns(table, sites, joined, 30)
    assert out.loc[0, "TDX鄰接最高等級道路"] == "TDX查詢失敗"

def test_no_measurement_flagged_only_when_road_present():
    assert "路寬無有效量測(須人工確認)" in ra._width_flags(None, None, None, 0, 40, has_road=True)
    assert ra._width_flags(None, None, None, 0, 40, has_road=False) == []
    assert ra._width_flags(0, None, None, 0, 40, has_road=True) == ["路寬無有效量測(須人工確認)"]


def test_partial_stats_still_flag_wide_sample():
    """中位數缺、最大值達 8 m（邊界：缺單一統計值）仍要提醒。"""
    assert any("局部量測值達8m" in f for f in ra._width_flags(None, None, 9.5, 3, 40, has_road=True))
"""適用條件（2026-12-01）：不適用項目不可計成 △。"""
import sys
from pathlib import Path

import geopandas as gpd
from shapely.geometry import box

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import check_zones as cz  # noqa: E402


def _site(zone, ltype, size=60):
    return gpd.GeoDataFrame({"地號": ["1", "2"], "使分": zone, "使類": ltype},
                            geometry=[box(0, 0, size, size), box(size, 0, 2 * size, size)], crs=3826)


def _run(item, site):
    log, res = [], []
    su = site.geometry.union_all()
    cz.run_item(item, site, su, float(su.area), None, "", log, res)
    return res[0]


def test_area_threshold_not_applicable_below():
    r = _run({"類型": "note", "名稱": "2公頃", "級別": "△", "適用條件": {"面積達_公頃": 2}},
             _site(["一般農業區"] * 2, ["農牧用地"] * 2))
    assert r["判定"] == "不適用"


def test_area_threshold_applies_above():
    r = _run({"類型": "note", "名稱": "2公頃", "級別": "△", "適用條件": {"面積達_公頃": 2}},
             _site(["一般農業區"] * 2, ["農牧用地"] * 2, size=110))
    assert r["判定"] == "△"


def test_zone_condition_and_subset():
    item = {"類型": "note", "名稱": "特農重劃", "級別": "△",
            "適用條件": {"使分含": "特定農業區", "使類含": "農牧用地"}}
    assert _run(item, _site(["一般農業區"] * 2, ["農牧用地"] * 2))["判定"] == "不適用"
    r = _run(item, _site(["特定農業區", "一般農業區"], ["農牧用地"] * 2))
    assert r["判定"] == "△" and r["適用地號"] == ["1"]


def test_any_of_groups_outflow():
    item = {"類型": "note", "名稱": "出流", "級別": "△",
            "適用條件": [{"面積達_公頃": 1}, {"面積達_公頃": 0.2, "使分空白": True}]}
    assert _run(item, _site(["一般農業區"] * 2, ["農牧用地"] * 2))["判定"] == "不適用"
    assert _run(item, _site([None, None], [None, None]))["判定"] == "△"


def test_missing_field_does_not_skip():
    site = _site(["一般農業區"] * 2, ["農牧用地"] * 2).drop(columns=["使分"])
    r = _run({"類型": "note", "名稱": "x", "級別": "△", "適用條件": {"使分含": "特定農業區"}}, site)
    assert r["判定"] == "△"        # 無法判定時照常檢核，不可判不適用


TRIG = {
    "WRA-002": {"組合": "全部", "條件": [{"面積_公頃": "1", "門檻方向": "達", "開發樣態": ["21類"]}],
                "須人工判斷": "是否屬開發樣態"},
    "WRA-002-1": {"組合": "全部", "條件": [{"地區": "都市計畫區", "面積_公頃": "0.2", "門檻方向": "達"}]},
}


def _run_trig(item, site, monkeypatch):
    monkeypatch.setattr(cz, "load_triggers", lambda path=None: TRIG)
    return _run(item, site)


def test_rule_triggers_any_rule(monkeypatch):
    item = {"類型": "note", "名稱": "出流", "級別": "△", "規則編號": ["WRA-002", "WRA-002-1"]}
    small = _site(["一般農業區"] * 2, ["農牧用地"] * 2)
    assert _run_trig(item, small, monkeypatch)["判定"] == "不適用"
    urban = _site([None, None], [None, None])          # 0.72 公頃、使分空白 → WRA-002-1 成立
    r = _run_trig(item, urban, monkeypatch)
    assert r["判定"] == "△" and r["適用依據"].startswith("WRA-002-1")


def test_rule_manual_judgment_becomes_confirm(monkeypatch):
    item = {"類型": "note", "名稱": "出流", "級別": "△", "規則編號": ["WRA-002"]}
    big = _site(["一般農業區"] * 2, ["農牧用地"] * 2, size=110)    # 2.42 公頃
    r = _run_trig(item, big, monkeypatch)
    assert r["判定"].startswith("須人工確認") and r["原判定"] == "△"


def test_declared_dev_type_resolves_manual(monkeypatch):
    """清單宣告申請目的屬第N款 → 達門檻判 △（不再須人工確認）；宣告「不屬」→ 不適用。"""
    big = _site(["一般農業區"] * 2, ["農牧用地"] * 2, size=110)    # 2.42 公頃
    item = {"類型": "note", "名稱": "出流", "級別": "△", "規則編號": ["WRA-002"],
            "_開發樣態認定": {"WRA-002": "第13款（老人福利機構）"}}
    r = _run_trig(item, big, monkeypatch)
    assert r["判定"] == "△" and "須人工判斷" not in r and "第13款" in r["適用依據"]
    small = _site(["一般農業區"] * 2, ["農牧用地"] * 2)
    assert _run_trig(item, small, monkeypatch)["判定"] == "不適用"     # 未達 1 公頃仍不適用
    item["_開發樣態認定"] = {"WRA-002": "不屬第1～20款"}
    r = _run_trig(item, big, monkeypatch)
    assert r["判定"] == "不適用" and "不屬" in r["不適用理由"]


def test_declared_path_resolves_manual(monkeypatch):
    trig = {"LUR-030-3": {"組合": "全部", "條件": [{"地區": "非都市"}], "須人工判斷": "走變更編定且位於二級才適用"}}
    monkeypatch.setattr(cz, "load_triggers", lambda path=None: trig)
    site = _site(["一般農業區"] * 2, ["農牧用地"] * 2)
    item = {"類型": "note", "名稱": "二級", "級別": "△", "規則編號": ["LUR-030-3"]}
    assert _run(item, site)["判定"].startswith("須人工確認")
    item["_辦理路徑認定"] = {"LUR-030-3": "變更編定"}
    r = _run(item, site)
    assert r["判定"] == "△" and "變更編定" in r["適用依據"]


def test_rule_without_structure_unchanged(monkeypatch):
    item = {"類型": "note", "名稱": "x", "級別": "△", "規則編號": ["WRA-002", "ZZ-1"]}
    assert _run_trig(item, _site(["一般農業區"] * 2, ["農牧用地"] * 2), monkeypatch)["判定"] == "△"


def test_yaml_condition_overrides_rule(monkeypatch):
    item = {"類型": "note", "名稱": "出流", "級別": "△", "規則編號": ["WRA-002"],
            "適用條件": {"面積達_公頃": 0.1}}
    assert _run_trig(item, _site(["一般農業區"] * 2, ["農牧用地"] * 2), monkeypatch)["判定"] == "△"

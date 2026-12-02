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


def test_rule_manual_judgment_is_reminder_only(monkeypatch):
    """2026-12-02 使用者定案：規則庫「須人工判斷」只當提醒，不改判（避免 ╳ 被稀釋成須人工確認）。"""
    item = {"類型": "note", "名稱": "出流", "級別": "△", "規則編號": ["WRA-002"]}
    big = _site(["一般農業區"] * 2, ["農牧用地"] * 2, size=110)    # 2.42 公頃
    r = _run_trig(item, big, monkeypatch)
    assert r["判定"] == "△" and r["須人工判斷"] and "原判定" not in r
    item = {**item, "級別": "╳"}
    assert _run_trig(item, big, monkeypatch)["判定"] == "╳"


def test_declared_dev_type_resolves_manual(monkeypatch):
    """清單宣告申請目的屬第N款 → 達門檻判 △ 且不附開發樣態提醒；宣告「不屬」→ 不適用。"""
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
    r = _run(item, site)
    assert r["判定"] == "△" and r.get("須人工判斷")            # 只提醒
    item["_辦理路徑認定"] = {"LUR-030-3": "變更編定"}
    r = _run(item, site)
    assert r["判定"] == "△" and "變更編定" in r["適用依據"]


def test_route_and_use_keys(monkeypatch):
    """規則庫「辦理路徑」「用途」鍵比對清單檔頭；未宣告→無法判定、照常檢核。"""
    trig = {"R-1": {"組合": "全部", "條件": [{"辦理路徑": ["變更編定"], "用途": ["社會福利設施"]}]}}
    monkeypatch.setattr(cz, "load_triggers", lambda path=None: trig)
    site = _site(["一般農業區"] * 2, ["農牧用地"] * 2)
    base = {"類型": "note", "名稱": "x", "級別": "△", "規則編號": ["R-1"]}
    r = _run({**base, "_案件辦理路徑": ["變更編定"], "_案件用途": ["社會福利設施"]}, site)
    assert r["判定"] == "△" and "辦理路徑＝變更編定" in r["適用依據"]
    r = _run({**base, "_案件辦理路徑": ["開發許可"], "_案件用途": ["社會福利設施"]}, site)
    assert r["判定"] == "不適用" and "開發許可" in r["不適用理由"]
    assert _run(base, site)["判定"] == "△"          # 未宣告不可判不適用


TH = [{"用途": ["住宅社區"], "面積_公頃": "1", "門檻方向": "達", "須人工判斷": "50 戶"},
      {"用途": ["其他"], "面積_公頃": "2", "門檻方向": "達"}]


def test_yaml_condition_route_key():
    item = {"類型": "note", "名稱": "一級（開發許可）", "級別": "△", "適用條件": {"辦理路徑": ["開發許可"]}}
    site = _site(["一般農業區"] * 2, ["農牧用地"] * 2)
    assert _run({**item, "_案件辦理路徑": ["變更編定"]}, site)["判定"] == "不適用"
    assert _run({**item, "_案件辦理路徑": ["開發許可"]}, site)["判定"] == "△"


def test_case_profile_route_from_area():
    """評估順序（2026-12-02 使用者定案）：申請方向＋面積 → 比 LUR-011 門檻 → 辦理路徑。"""
    cfgs = {"社福設施": {"申請方向": ["非都市土地變更"], "用途類別": ["社會福利設施"]}, "_共通_農業用地變更": {}}
    p, u, n = cz.case_profile(cfgs, 0.38, thresholds=TH)
    assert p == ["變更編定"] and u == ["社會福利設施"] and "未達" in n[0]
    p, _, n = cz.case_profile(cfgs, 2.4, thresholds=TH)
    assert p == ["開發許可"] and any("未加跑 _共通_開發許可" in x for x in n)
    assert cz.case_profile({"x": {"申請方向": ["都計變更"]}}, 5, thresholds=TH)[0] == ["都計變更"]
    assert cz.case_profile(cfgs, 2.4, thresholds=[])[0] == []           # 規則庫尚無門檻 → 不判


def test_case_profile_multiple_uses_need_override():
    cfgs = {"養生村": {"申請方向": ["非都市土地變更"], "用途類別": ["住宅社區", "社會福利設施"]}}
    assert cz.case_profile(cfgs, 1.5, thresholds=TH)[0] == []           # 門檻不同 → 須指定
    p, u, n = cz.case_profile(cfgs, 1.5, "住宅社區", TH)
    assert p == ["開發許可"] and u == ["住宅社區"] and "50 戶" in n[0]
    assert cz.case_profile(cfgs, 1.5, "社會福利設施", TH)[0] == ["變更編定"]
    same = {"交通": {"申請方向": ["非都市土地變更"], "用途類別": ["停車場", "汽車運輸業場站"]}}
    assert cz.case_profile(same, 0.4, thresholds=TH)[0] == ["變更編定"]   # 門檻相同可直接判


def test_rule_without_structure_unchanged(monkeypatch):
    item = {"類型": "note", "名稱": "x", "級別": "△", "規則編號": ["WRA-002", "ZZ-1"]}
    assert _run_trig(item, _site(["一般農業區"] * 2, ["農牧用地"] * 2), monkeypatch)["判定"] == "△"


def test_yaml_condition_overrides_rule(monkeypatch):
    item = {"類型": "note", "名稱": "出流", "級別": "△", "規則編號": ["WRA-002"],
            "適用條件": {"面積達_公頃": 0.1}}
    assert _run_trig(item, _site(["一般農業區"] * 2, ["農牧用地"] * 2), monkeypatch)["判定"] == "△"


def test_resolve_matter_paths():
    M = {"ENV-L1": {"代碼": "ENV-L1", "名稱": "第一級環敏", "路徑": {
        "變更編定": {"狀態": "適用", "規則": {"LUR-030-2": "conditional_exception", "LUR-030-1": "primary"}},
        "開發許可": {"狀態": "適用", "規則": {"GEN-009": "primary"}},
        "容許使用": {"狀態": "待查", "理由": "缺全國區域計畫原文"},
        "農村社區土地重劃": {"狀態": "不適用", "理由": "明文排除"}}}}
    st, rules, _ = cz.resolve_matter("ENV-L1", ["變更編定"], M)
    assert st == "適用" and rules == ["LUR-030-1", "LUR-030-2"]          # 主要依據排前面
    assert cz.resolve_matter("ENV-L1", ["容許使用"], M)[0] == "法源缺漏"
    assert cz.resolve_matter("ENV-L1", ["農村社區土地重劃"], M)[0] == "不適用"
    assert cz.resolve_matter("ENV-L1", [], M)[0] == "法源缺漏"            # 路徑未判定
    assert cz.resolve_matter("XX", ["變更編定"], M)[0] == "法源缺漏"      # 事項查無
    st, rules, _ = cz.resolve_matter("ENV-L1", ["變更編定", "開發許可"], M)
    assert st == "適用" and set(rules) == {"LUR-030-1", "LUR-030-2", "GEN-009"}


def test_matter_item_not_applicable_and_gap(monkeypatch):
    M = {"SLOPE-MIN": {"代碼": "SLOPE-MIN", "名稱": "山坡地面積下限", "路徑": {
        "容許使用": {"狀態": "不適用", "理由": "§52-1第一款排除"},
        "都計變更": {"狀態": "待查", "理由": "缺"}}}}
    monkeypatch.setattr(cz, "load_matters", lambda path=None: M)
    site = _site(["一般農業區"] * 2, ["農牧用地"] * 2)
    item = {"類型": "note", "名稱": "山坡地下限", "級別": "△", "事項": "SLOPE-MIN"}
    r = _run({**item, "_案件辦理路徑": ["容許使用"]}, site)
    assert r["判定"] == "不適用" and "第一款" in r["不適用理由"]
    r = _run({**item, "_案件辦理路徑": ["都計變更"]}, site)
    assert r["判定"] == "△" and "待查" in r["法源缺漏"]


def test_purpose_law_coverage():
    assert cz.purpose_law_coverage({"_共通_開發許可": {}})["評估完整度"] == "僅共通事項"
    assert cz.purpose_law_coverage({"_共通_開發許可": {}, "儲能": {"目的事業法令": []}})["評估完整度"] == "僅共通事項"
    r = cz.purpose_law_coverage({"社福": {"目的事業法令": ["社福設施審查要點"]}})
    assert r["評估完整度"] == "完整" and "社福設施審查要點" in r["說明"]


def test_manual_confirm_condition():
    item = {"類型": "note", "名稱": "山坡地下限", "級別": "╳",
            "須人工確認條件": {"辦理路徑": ["開發許可"], "面積達_公頃": 0.5, "面積未達_公頃": 10},
            "須人工確認說明": "10公頃限制能否免除"}
    site = _site(["一般農業區"] * 2, ["農牧用地"] * 2)            # 0.72 公頃
    r = _run({**item, "_案件辦理路徑": ["開發許可"]}, site)
    assert r["判定"].startswith("須人工確認") and r["原判定"] == "╳"
    assert _run({**item, "_案件辦理路徑": ["變更編定"]}, site)["判定"] == "╳"

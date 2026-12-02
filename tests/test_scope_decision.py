"""評估範圍與分析單元登記（2026-12-01 使用者裁示；分析單元登記重新設計，見
docs/superpowers/specs/2026-12-01-分析單元登記重新設計.md）。驗收對照設計第 1～5 點。"""
import json
import sys
from pathlib import Path

import geopandas as gpd
import pytest
from pptx.util import Inches
from shapely.geometry import box

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import check_zones as cz  # noqa: E402
import deck_layout as deck  # noqa: E402
import scope_decision as sd  # noqa: E402

BASES = {"S1": ["A段1", "A段2"], "S10": ["A段9"], "S3": ["B段5"]}


def _confirmed(method, exclude=None, bases=BASES):
    return sd.confirm({"候選基地": bases}, method, "王", "使用者：就照這樣", exclude or {}, "2026-12-01")


# ── 1. 範圍確認紀錄 ─────────────────────────────────────────────
def test_three_choices_and_exclusion():
    assert sd.analysis_units(_confirmed("合併")) == {"合併": ["A段1", "A段2", "A段9", "B段5"]}
    assert list(sd.analysis_units(_confirmed("分別"))) == ["S1", "S10", "S3"]
    ex = {"S3": "零碎且不相連"}
    assert sd.analysis_units(_confirmed("排除後合併", ex)) == {"合併": ["A段1", "A段2", "A段9"]}
    assert list(sd.analysis_units(_confirmed("排除後分別", ex))) == ["S1", "S10"]


@pytest.mark.parametrize("mutate, msg", [
    (lambda r: r.pop("確認"), "尚未確認"),
    (lambda r: r["確認"].update(答覆摘錄=""), "答覆摘錄"),
    (lambda r: r["確認"]["候選快照"]["S1"].append("A段3"), "快照雜湊不符"),         # 確認紀錄被改
    (lambda r: r["候選基地"]["S1"].append("A段3"), "範圍待重新確認"),               # 候選範圍變了
    (lambda r: r["候選基地"].pop("S3"), "S3 已移除"),
    (lambda r: r["確認"]["排除"].update(S3={"理由": "x", "使用者確認": "待確認"}), "排除"),
])
def test_confirmation_record_rejected(mutate, msg):
    r = json.loads(json.dumps(_confirmed("分別")))
    mutate(r)
    with pytest.raises(sd.ScopeError, match=msg):
        sd.analysis_units(r)


def test_legacy_flat_record_needs_reconfirm_and_hash_changes():
    with pytest.raises(sd.ScopeError, match="舊格式"):
        sd.analysis_units({"方式": "合併", "候選基地": BASES})
    a, b = _confirmed("分別"), _confirmed("合併")
    ha = sd.scope_hash(sd.analysis_units(a), a["確認"])
    assert ha == sd.scope_hash(sd.analysis_units(_confirmed("分別")), _confirmed("分別")["確認"])
    assert ha != sd.scope_hash(sd.analysis_units(b), b["確認"])


# ── 2. 範圍綁定實際計算（check_zones 逐單元） ──────────────────────
@pytest.fixture
def case(tmp_path, monkeypatch):
    """tmp 案件：基地 shp 4 筆（段 A段/B段）、一份只含 inquiry＋note 的檢核清單。"""
    cfg = tmp_path / "cfg"
    cfg.mkdir()
    (cfg / "測試.yaml").write_text(
        "用途: 測試\n目的事業法令: [測試法]\n檢核項目:\n"
        "  - {名稱: 營區距離, 條號: 測, 類型: inquiry, 機關: 國防部}\n"
        "  - {名稱: 提醒, 條號: 測, 類型: note, 級別: △, 備註: x}\n", encoding="utf-8")
    monkeypatch.setattr(cz, "CFG_DIR", str(cfg))
    d = tmp_path / "case"
    (d / "cadastre").mkdir(parents=True)
    g = gpd.GeoDataFrame({"段": ["A段", "A段", "A段", "B段"], "地號": ["1", "2", "9", "5"]},
                         geometry=[box(i * 10, 0, i * 10 + 9, 9) for i in range(4)], crs="EPSG:3826")
    g.to_file(d / "cadastre" / "基地.shp", encoding="utf-8")
    return d


def _run_cz(case, monkeypatch, *extra):
    monkeypatch.setattr(sys, "argv", ["check_zones", "--joined", str(case / "cadastre" / "基地.shp"),
                                      "--checklist", "測試", "--out", str(case), *extra])
    return cz.main()


def test_unconfirmed_is_prelim_only(case, monkeypatch):
    assert _run_cz(case, monkeypatch) == 2
    d = json.loads((case / "檢核" / "_初步辨識" / "禁止事由檢核.json").read_text(encoding="utf-8"))
    assert d["用途"] == "初步辨識" and all(r["用途"] == "初步辨識" for r in d["結果"])
    assert _run_cz(case, monkeypatch, "--all-units") == 3                 # 未確認不能跑正式


def test_per_unit_inputs_and_fingerprint(case, monkeypatch):
    sd.save(str(case), _confirmed("排除後分別", {"S3": "零碎"}))
    _run_cz(case, monkeypatch, "--all-units")
    s1 = json.loads((case / "檢核" / "S1" / "禁止事由檢核.json").read_text(encoding="utf-8"))
    assert s1["用途"] == "正式" and s1["輸入指紋"]["地號"] == ["A段1", "A段2"]
    assert set(deck.FP_FIELDS) <= set(s1["輸入指紋"])
    assert not (case / "檢核" / "S3").exists()                              # 排除者不計算
    assert (case / "cadastre" / "基地.shp").exists()                         # 不刪原始資料


def test_unit_parcels_must_match_exactly(case, monkeypatch):
    sd.save(str(case), _confirmed("分別", bases={"S1": ["A段1", "A段7"]}))   # A段7 不在圖資
    assert _run_cz(case, monkeypatch, "--all-units") == 3
    assert not (case / "檢核" / "S1").exists()


# ── 3. 總表登記與 4. 版本閘門（定稿） ─────────────────────────────
HDR = deck.SUM_HDR_1SITE


def _finalize(case, monkeypatch, tables, method="分別", bases=None):
    """確認範圍、逐單元檢核、寫覆核紀錄，再依 tables 產總表並定稿；回傳 SystemExit 訊息或 None。"""
    bases = bases or {"S1": ["A段1", "A段2"], "S10": ["A段9"]}
    sd.save(str(case), _confirmed(method, bases=bases))
    _run_cz(case, monkeypatch, "--all-units")
    units, _, _ = sd.confirmed_units(str(case))
    lines = []
    for u in units:
        p = deck.unit_check_file(str(case), u)
        key = "營區距離" + ("" if len(units) == 1 else f"@{u}")
        lines.append(f"{key}:\n  狀態: 已確認\n  確認人: 王\n  日期: 2026-12-01\n  證據: 函\n"
                     f"  總表項目: 營區距離\n  採用結論: {u}無營區\n  檢核檔雜湊: {deck._short_sha(p)}\n")
    (case / "覆核紀錄.yaml").write_text("".join(lines), encoding="utf-8")
    deck.init(str(case), "f.pptx", final=True, force=True)
    for unit, rows in tables:
        if unit == "手工表":
            s = deck.new()
            t = s.shapes.add_table(len(rows) + 1, 5, 0, 0, Inches(8), Inches(2)).table
            for ri, r in enumerate([HDR] + rows):
                for ci, v in enumerate(r):
                    t.cell(ri, ci).text = v
            continue
        deck.sum_page(len(deck._prs.slides) + 1, "測試", [HDR] + rows, unit=unit, chapter=False)
    try:
        deck.save()
    except SystemExit as e:
        return str(e)
    return None


def _row(site_text, law="營區法"):
    return ["營區距離", law, "", site_text, "△"]


def test_registered_tables_pass(case, monkeypatch):
    assert _finalize(case, monkeypatch, [("S1", [_row("S1無營區")]), ("S10", [_row("S10無營區")])]) is None
    reg = json.loads((case / "f.pptx.summary.json").read_text(encoding="utf-8"))
    assert {t["單元"] for t in reg["總表"]} == {"S1", "S10"}


@pytest.mark.parametrize("tables, why", [
    ([("S10", [_row("S10無營區")])], "S1"),                                     # S1 沒表，不可讀 S10
    ([("S1", [_row("S1無營區")]), ("S1", [_row("S1無營區")]), ("S10", [_row("S10無營區")])], "S1"),  # 同單元兩表
    ([("手工表", [_row("S1無營區")]), ("S10", [_row("S10無營區")])], "S1"),        # 手工表不算
    ([("S1", [_row("待函詢", law="S1無營區")]), ("S10", [_row("S10無營區")])], "基地情形"),  # 結論只在法規欄
])
def test_registry_mismatch_blocked(case, monkeypatch, tables, why):
    msg = _finalize(case, monkeypatch, tables)
    assert msg is not None
    bad = deck.conclusions_missing_in_deck(str(case), sd.confirmed_units(str(case))[0])
    assert any(why in b for b in bad), bad


def test_merge_mode_single_table(case, monkeypatch):
    assert _finalize(case, monkeypatch, [(None, [_row("合併無營區")])], method="合併") is None


def test_version_gate_unknown_and_changed(case, monkeypatch):
    sd.save(str(case), _confirmed("分別", bases={"S1": ["A段1"]}))
    units, h, _ = sd.confirmed_units(str(case))
    assert "不明——沒有檢核結果" in deck.version_gate(str(case), units, h)[0]
    _run_cz(case, monkeypatch, "--all-units")
    assert deck.version_gate(str(case), units, h) == []                      # 版本一致
    p = Path(deck.unit_check_file(str(case), "S1"))
    d = json.loads(p.read_text(encoding="utf-8"))
    p.write_text(json.dumps({**d, "結果": []}, ensure_ascii=False), encoding="utf-8")
    assert "空的" in deck.version_gate(str(case), units, h)[0]
    d2 = {**d, "輸入指紋": {k: v for k, v in d["輸入指紋"].items() if k != "規則庫雜湊"}}
    p.write_text(json.dumps(d2, ensure_ascii=False), encoding="utf-8")
    assert "缺" in deck.version_gate(str(case), units, h)[0]
    p.write_text(json.dumps(d, ensure_ascii=False), encoding="utf-8")
    g = gpd.read_file(case / "cadastre" / "基地.shp")
    g.loc[0, "geometry"] = box(0, 0, 5, 5)                                   # 資料變動
    g.to_file(case / "cadastre" / "基地.shp", encoding="utf-8")
    assert "基地圖資" in deck.version_gate(str(case), units, h)[0]
    assert "評估範圍" in deck.version_gate(str(case), {"S1": ["A段1", "A段2"]}, h)[0]   # 本單元範圍變動


def test_unchanged_unit_reused_when_other_unit_changes(case, monkeypatch):
    """R8-1：S1 新增地號並重新確認、S10 不變 → 只 S1 須重跑，S10 可沿用。"""
    sd.save(str(case), _confirmed("分別", bases={"S1": ["A段1"], "S10": ["A段9"]}))
    _run_cz(case, monkeypatch, "--all-units")
    rec = sd.load(str(case))
    rec["候選基地"] = {"S1": ["A段1", "A段2"], "S10": ["A段9"]}
    sd.save(str(case), sd.confirm(rec, "分別", "王", "S1 加 2 號", {}))
    units, h, _ = sd.confirmed_units(str(case))
    bad = deck.version_gate(str(case), units, h)
    assert len(bad) == 1 and bad[0].startswith("S1：不一致"), bad


# ── 5. 初步辨識可見標示 ─────────────────────────────────────────
def test_draft_without_scope_is_stamped(tmp_path):
    deck.init(str(tmp_path), "d.pptx")
    deck.tb(deck.new(), 0, 0, Inches(5), Inches(1), "封面")
    deck.save()
    from pptx import Presentation
    texts = [sh.text_frame.text for sh in Presentation(tmp_path / "d.pptx").slides[0].shapes if sh.has_text_frame]
    assert any("初步辨識" in t for t in texts)
    deck.init(str(tmp_path), "f.pptx", final=True)
    deck.tb(deck.new(), 0, 0, Inches(5), Inches(1), "封面")
    with pytest.raises(SystemExit, match="評估範圍"):
        deck.save()


def test_single_base_auto_confirmed_multi_needs_user(tmp_path):
    """2026-12-01 使用者裁示：基地僅一處不必再確認；兩處以上仍須使用者答覆。"""
    one = tmp_path / "one"; one.mkdir()
    assert sd.main(["--case", str(one), "--candidates", "S001=管寮段:868,869"]) == 0
    units, _, err = sd.confirmed_units(str(one))
    assert not err and len(units) == 1
    two = tmp_path / "two"; two.mkdir()
    assert sd.main(["--case", str(two), "--candidates", "S1=光和段:337", "S2=光和段:400"]) == 0
    _, _, err2 = sd.confirmed_units(str(two))
    assert err2

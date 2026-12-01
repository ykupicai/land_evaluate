"""評估範圍確認與跨分析單元隔離（2026-12-01 使用者裁示，herdr 第六輪交接 R6-4／R6-5）。

驗收：三種範圍選擇、未答覆不先正式分析、排除須確認且不刪原始資料、排除後合併／分別確認；
S1／S2 同名項目不同結論、S2 缺表、結論只在法規欄、範圍變更、依據未變的續作。"""
import json
import sys
from pathlib import Path

import pytest
from pptx.util import Inches

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import deck_layout as deck  # noqa: E402
import scope_decision as sd  # noqa: E402

BASES = {"S1": ["A段1", "A段2"], "S2": ["A段9"], "S3": ["B段5"]}


def _rec(方式, 排除=None):
    return {"方式": 方式, "確認人": "王", "日期": "2026-12-01", "候選基地": BASES, "排除": 排除 or {}}


# ── 範圍決定 ───────────────────────────────────────────────
def test_three_choices():
    assert sd.analysis_units(_rec("合併")) == {"合併": ["A段1", "A段2", "A段9", "B段5"]}
    assert sd.analysis_units(_rec("分別")) == {"S1": ["A段1", "A段2"], "S2": ["A段9"], "S3": ["B段5"]}
    ex = {"S3": {"理由": "零碎且不相連", "使用者確認": "是"}}
    assert sd.analysis_units(_rec("排除後合併", ex)) == {"合併": ["A段1", "A段2", "A段9"]}
    assert list(sd.analysis_units(_rec("排除後分別", ex))) == ["S1", "S2"]


@pytest.mark.parametrize("rec, msg", [
    (_rec(""), "未確認"),                                                       # 未答覆
    ({**_rec("合併"), "確認人": ""}, "確認人"),
    (_rec("排除後分別", {"S3": {"理由": "零碎", "使用者確認": "待確認"}}), "尚未經使用者確認"),
    (_rec("排除後合併", {"S3": {"使用者確認": "是"}}), "缺理由"),
    (_rec("排除後合併"), "沒有排除"),
    (_rec("分別", {"S3": {"理由": "零碎", "使用者確認": "是"}}), "排除後"),       # 排除後須再選合併／分別
    (_rec("排除後合併", {k: {"理由": "x", "使用者確認": "是"} for k in BASES}), "全部基地都被排除"),
])
def test_unconfirmed_or_bad_scope_rejected(rec, msg):
    with pytest.raises(sd.ScopeError, match=msg):
        sd.analysis_units(rec)


def test_exclusion_does_not_delete_source_and_template(tmp_path):
    src = tmp_path / "cadastre" / "基地.shp"
    src.parent.mkdir(); src.write_bytes(b"x")
    sd.write_template(str(tmp_path), BASES)
    assert (tmp_path / "評估範圍_待確認.yaml").exists() and src.exists()
    assert sd.confirmed_units(str(tmp_path))[0] is None                       # 待確認檔不算確認


def test_scope_version_changes_with_units():
    v1 = sd.unit_key(sd.analysis_units(_rec("分別")))
    assert v1 == sd.unit_key(sd.analysis_units(_rec("分別")))                 # 範圍未變 → 版本相同（可沿用）
    assert v1 != sd.unit_key(sd.analysis_units(_rec("合併")))                 # 改合併 → 版本變


# ── 簡報定稿：跨分析單元隔離 ─────────────────────────────────
def _case(tmp_path, 方式="分別", 排除=None):
    import yaml
    rec = {"方式": 方式, "確認人": "王", "日期": "2026-12-01",
           "候選基地": {"S1": ["A段1"], "S2": ["A段9"]}, "排除": 排除 or {}}
    (tmp_path / "評估範圍.yaml").write_text(yaml.safe_dump(rec, allow_unicode=True), encoding="utf-8")
    units, ver, _ = sd.confirmed_units(str(tmp_path))
    (tmp_path / "禁止事由檢核.json").write_text(json.dumps(
        [{"名稱": "營區距離", "案場": "S1", "判定": "須函詢", "評估範圍版本": ver},
         {"名稱": "營區距離", "案場": "S2", "判定": "須函詢", "評估範圍版本": ver}], ensure_ascii=False),
        encoding="utf-8")
    sha = deck._short_sha(str(tmp_path / "禁止事由檢核.json"))
    (tmp_path / "覆核紀錄.yaml").write_text(
        "".join(f"營區距離@{s}:\n  狀態: 已確認\n  確認人: 王\n  日期: 2026-12-01\n  證據: 函\n"
                f"  總表項目: 營區距離\n  採用結論: {c}\n  檢核檔雜湊: {sha}\n"
                for s, c in (("S1", "周邊無營區"), ("S2", "距營區150公尺須函詢後定"))), encoding="utf-8")
    return ver


def _deck(tmp_path, tables):
    """tables：{表名: [(評估事項, 相關法規, 基地情形)]}，五欄同 SUM_HDR_1SITE。"""
    deck.init(str(tmp_path), "f.pptx", final=True, force=True)
    for name, rows in tables.items():
        s = deck.new()
        gf = s.shapes.add_table(len(rows) + 1, 5, 0, 0, Inches(8), Inches(2))
        gf.name = name
        for ci, h in enumerate(deck.SUM_HDR_1SITE):
            gf.table.cell(0, ci).text = h
        for ri, (a, law, site) in enumerate(rows, 1):
            for ci, v in enumerate((a, law, "", site, "△")):
                gf.table.cell(ri, ci).text = v


OK = {"SUMMARY_TABLE:S1": [("營區距離", "營區法", "周邊無營區")],
      "SUMMARY_TABLE:S2": [("營區距離", "營區法", "距營區150公尺須函詢後定")]}


def test_each_unit_reads_only_its_own_table(tmp_path):
    _case(tmp_path)
    _deck(tmp_path, OK)
    deck.save()
    assert (tmp_path / "f.pptx").exists()


@pytest.mark.parametrize("tables, msg", [
    # S1／S2 同名項目、結論不同：S2 表寫成 S1 的結論 → 擋
    ({**OK, "SUMMARY_TABLE:S2": [("營區距離", "營區法", "周邊無營區")]}, "營區距離@S2"),
    # S2 缺表：不可退回 S1 表
    ({"SUMMARY_TABLE:S1": OK["SUMMARY_TABLE:S1"]}, "S2"),
    # 只有一張不帶案場的總表：有明確案場時不退回
    ({"SUMMARY_TABLE": OK["SUMMARY_TABLE:S1"]}, "S1"),
    # 結論只寫在相關法規欄、基地情形仍待函詢 → 擋（R6-5）
    ({**OK, "SUMMARY_TABLE:S2": [("營區距離", "距營區150公尺須函詢後定", "待函詢")]}, "基地情形"),
])
def test_cross_unit_mismatch_blocked(tmp_path, tables, msg):
    _case(tmp_path)
    _deck(tmp_path, tables)
    with pytest.raises(SystemExit):
        deck.save()
    bad = deck.conclusions_missing_in_deck(str(tmp_path), deck._summary_tables(),
                                           sd.confirmed_units(str(tmp_path))[0])
    assert any(msg in b for b in bad), bad


def test_final_requires_summary_and_confirmed_scope(tmp_path):
    _case(tmp_path)
    assert deck.conclusions_missing_in_deck(str(tmp_path), {}, None)[0].startswith("簡報沒有總表")   # R6-6
    (tmp_path / "評估範圍.yaml").unlink()
    _deck(tmp_path, OK)
    with pytest.raises(SystemExit, match="評估範圍"):
        deck.save()


def test_scope_change_requires_rerun_and_unchanged_reuse(tmp_path):
    _case(tmp_path)                                             # 檢核以「分別」版本產出
    import yaml
    rec = yaml.safe_load((tmp_path / "評估範圍.yaml").read_text(encoding="utf-8"))
    rec["方式"] = "合併"                                        # 範圍改了，檢核未重跑
    (tmp_path / "評估範圍.yaml").write_text(yaml.safe_dump(rec, allow_unicode=True), encoding="utf-8")
    _deck(tmp_path, {"SUMMARY_TABLE": [("營區距離", "營區法", "周邊無營區")]})
    with pytest.raises(SystemExit, match="評估範圍"):
        deck.save()
    _case(tmp_path)                                             # 範圍與依據未變的續作：照常通過，不要求重做
    _deck(tmp_path, OK)
    deck.save()

"""scope_compare：評估範圍對照（2026-12-01 左鎮光和段案 23／6／24 筆範圍混用補；同日 Codex 複查修正）。"""
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import scope_compare as sc  # noqa: E402

BASE = ["337", "338-1", "339", "340", "341-1", "1271"]


def _t(lst, seg=""):
    return [(seg, n) for n in lst]


def test_scope_mismatch_listed():
    """錯法鎖：正式環敏多一筆 1360、暫置申請只有部分，必須列出差異。"""
    r = sc.compare({"基本圖": _t(BASE, "光和段"),
                    "暫置申請": _t(["338-1", "340", "341-1"], "光和段"),
                    "正式環敏": _t(BASE + ["1360"], "光和段")})
    assert r["狀態"] == "有差異" and r["鍵"] == "(段, 地號)"
    assert r["筆數"] == {"基本圖": 6, "暫置申請": 3, "正式環敏": 7}
    diff = dict(r["差異"])
    assert diff[("光和段", "1360")] == {"基本圖": False, "暫置申請": False, "正式環敏": True}
    assert ("光和段", "338-1") not in diff                 # 三份都有者不列


def test_identical_sets_and_landno_normalised(tmp_path):
    f = tmp_path / "a.txt"
    f.write_text("# 註解\n光和段 0338-0001\n光和段 340\n", encoding="utf-8")
    c = tmp_path / "b.csv"
    c.write_text("段,地號\n光和段,338之1\n光和段,340\n", encoding="utf-8")
    assert sc.main([f"甲={f}", f"乙={c}"]) == 0


def test_missing_section_is_unconfirmable_not_merged():
    """錯法鎖（Codex 複查）：缺段名時不可退回只比地號——A段1、B段1 會被併成一筆。"""
    r = sc.compare({"甲": [("A段", "1"), ("B段", "1")], "乙": [("", "1")]})
    assert r["狀態"] == "無法確認" and r["缺段名"] == {"乙": ["1"]}
    assert r["筆數"]["甲"] == 2                            # 跨段同號仍是兩筆


def test_ignore_section_is_explicit():
    r = sc.compare({"甲": _t(["1", "2"], "A段"), "乙": _t(["1", "2"])}, ignore_section=True)
    assert r["狀態"] == "一致" and "明示忽略" in r["鍵"]


def test_tuple_key_avoids_concatenation_collision():
    """段碼12＋地號3 與 段碼1＋地號23 不可視為同一筆。"""
    r = sc.compare({"甲": [("12", "3")], "乙": [("1", "23")]})
    assert r["狀態"] == "有差異" and len(r["差異"]) == 2


@pytest.mark.parametrize("sets, msg", [
    ({"甲": [("A段", "1")]}, "至少要兩份"),
    ({"甲": [], "乙": [("A段", "1")]}, "沒有任何有效地號"),
    ({"甲": [("A段", "")], "乙": [("A段", "")]}, "沒有任何有效地號"),
    ({"甲": [("A段", "nan地號")], "乙": [("A段", "1")]}, "格式不合"),
    ({"甲": [("A段", "1"), ("A段", "")], "乙": [("A段", "1")]}, "地號空白"),   # Codex 第三輪 N4
])
def test_bad_input_rejected(sets, msg):
    with pytest.raises(sc.InputError, match=msg):
        sc.compare(sets)


def test_duplicate_source_names_rejected(tmp_path):
    f = tmp_path / "a.txt"
    f.write_text("A段 1\n", encoding="utf-8")
    assert sc.main([f"甲={f}", f"甲={f}"]) == 3
    assert sc.main([f"甲={f}"]) == 3                       # 單一來源


def test_empty_files_not_reported_consistent(tmp_path):
    a, b = tmp_path / "a.txt", tmp_path / "b.txt"
    a.write_text("", encoding="utf-8"); b.write_text("# 只有註解\n", encoding="utf-8")
    assert sc.main([f"甲={a}", f"乙={b}"]) == 3

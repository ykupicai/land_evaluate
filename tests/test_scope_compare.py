"""scope_compare：評估範圍對照（2026-12-01 左鎮光和段案 23／6／24 筆範圍混用補）。"""
import sys
from pathlib import Path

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
    assert r["鍵"] == "段+地號"
    assert r["筆數"] == {"基本圖": 6, "暫置申請": 3, "正式環敏": 7}
    diff = dict(r["差異"])
    assert diff["光和段1360"] == {"基本圖": False, "暫置申請": False, "正式環敏": True}
    assert "光和段338-1" not in diff                      # 三份都有者不列


def test_identical_sets_and_landno_normalised(tmp_path):
    f = tmp_path / "a.txt"
    f.write_text("# 註解\n光和段 0338-0001\n光和段 340\n", encoding="utf-8")
    c = tmp_path / "b.csv"
    c.write_text("段,地號\n光和段,338之1\n光和段,340\n", encoding="utf-8")
    assert sc.main([f"甲={f}", f"乙={c}"]) == 0


def test_missing_section_falls_back_to_landno_key():
    r = sc.compare({"甲": _t(["1", "2"], "A段"), "乙": _t(["1", "2"])})
    assert r["鍵"] == "地號" and r["差異"] == []

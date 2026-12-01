"""check_zones 法源核對狀態（2026-12-01，Codex 檢視 P1）：規則編號對回規則庫快取。"""
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import check_zones as cz  # noqa: E402


def test_rule_verification_maps_version_and_status():
    lib = {"TNN-CDW-19-2": {"法規": "臺南市土資場自治條例", "現行版本": "112.10.19",
                            "條號": "§19②", "核對狀態": "已核對(官方原文)"}}
    out = cz.rule_verification(["TNN-CDW-19-2", "XXX-999"], lib)
    assert out[0]["現行版本"] == "112.10.19" and out[0]["核對狀態"].startswith("已核對")
    assert out[1] == {"規則編號": "XXX-999", "核對狀態": "規則庫查無"}   # 查無不靜默略過
    assert cz.rule_verification([], lib) == []


def test_real_cache_has_status_for_checklist_rule():
    """規則庫快取實讀：清單常用的規則都帶得出核對狀態。"""
    lib = cz.load_rule_library()
    assert lib, "規則庫快取讀不到"
    got = cz.rule_verification(["TNN-CDW-18-1-1"], lib)[0]
    assert got.get("核對狀態") and got["核對狀態"] != "規則庫查無"


def test_missing_library_file_returns_empty(tmp_path):
    assert cz.load_rule_library(str(tmp_path / "none.csv")) == {}

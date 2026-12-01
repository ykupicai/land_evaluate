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
    assert out[1] == {"規則編號": "XXX-999", "核對狀態": "規則庫查無", "規則庫快取版本": ""}   # 查無不靜默略過
    assert cz.rule_verification([], lib) == []


def test_source_trace_url_date_and_cache_version(tmp_path):
    # 全國法規資料庫 pcode 才產網址；FL／GL 等代碼分屬不同系統，不臆造網址
    t = cz.source_trace({"法規代碼": "J0030153", "核對狀態": "已核對(全國法規資料庫 J0030153 原文 115.03.20)"})
    assert t["官方網址"].endswith("pcode=J0030153")
    assert t["官方來源"].startswith("全國法規資料庫")
    # 根因重新設計：核對日期只讀結構化欄位，**不從文字猜**（文字裡有 2026-11-20 也不取）
    t = cz.source_trace({"法規代碼": "FL014304", "核對狀態": "已核對(全國法規資料庫全文，2026-11-20 TN 逐字)"})
    assert t["官方網址"] == "" and t["核對日期"] == "未載（規則庫尚無結構化核對日期欄）"
    s = {"核對狀態": "已核對(2026-11-20 逐字)"}
    assert cz.source_trace({**s, "核對日期": "", "文中版本日": ""})["核對日期"] == "未載"
    t = cz.source_trace({**s, "核對日期": "2026-11-20", "文中版本日": "民國115.03.20"})
    assert t["核對日期"] == "2026-11-20" and t["文中版本日"] == "民國115.03.20"
    for bad in ("2026/11/20", "2026-13-40", "115.11.20", "2026-11-20 核對"):
        assert cz.source_trace({**s, "核對日期": bad})["核對日期"].startswith("格式錯誤")
    # Codex 第三輪 N6：原文版本日不可當核對日、無效日期與數字黏連不收、中文年月日可讀
    assert cz.check_date("原文版本2025-01-01，2026-12-01核對") == "2026-12-01"
    assert cz.check_date("2026-13-40 核對") == "未載"
    assert cz.check_date("12026-01-01 核對") == "未載"
    assert cz.check_date("2026年11月20日逐字核對") == "2026-11-20"
    assert cz.check_date("依 2025-01-01 版原文") == "未載"
    assert cz.check_date("115.03.20 原文；2026/12/01 核對") == "2026-12-01"
    assert cz.check_date("已核對(FL014304 原文逐點抄錄，2026-07-29；第一~十一點)") == "2026-07-29"
    assert cz.check_date("使用者 2026-11-12 提供") == "未載"                  # 無核對動作字
    # Codex 第四輪 R4-3：提供日、否定、修正日、版本冒號
    assert cz.check_date("已核對，2026-11-20逐字核對；使用者2026-12-01提供") == "2026-11-20"
    assert cz.check_date("未核對，2026-12-01收到") == "未載"
    assert cz.check_date("已核對原文（修正日期2026-11-01），2026-10-01核對") == "2026-10-01"
    assert cz.check_date("原文版本：2025-01-01；已核對") == "未載"
    # R4-4：連寫區間
    assert cz.check_date("已核對(GL001127，2026-08-06/08-07，新化案)") == "2026-08-07"
    v = tmp_path / ".版本.txt"
    v.write_text("來源：X\nMD5：abc\n規則數：397\n同步時間：2026-12-01 10:43\n", encoding="utf-8")
    assert cz.cache_version(str(v)) == "同步 2026-12-01 10:43／MD5 abc／397 條"
    assert cz.cache_version(str(tmp_path / "none.txt")) == ""


def test_real_cache_has_status_for_checklist_rule():
    """規則庫快取實讀：清單常用的規則都帶得出核對狀態。"""
    lib = cz.load_rule_library()
    assert lib, "規則庫快取讀不到"
    got = cz.rule_verification(["TNN-CDW-18-1-1"], lib)[0]
    assert got.get("核對狀態") and got["核對狀態"] != "規則庫查無"


def test_missing_library_file_returns_empty(tmp_path):
    assert cz.load_rule_library(str(tmp_path / "none.csv")) == {}


def test_verification_report_flags_not_found_and_unverified():
    """錯法鎖（Codex 複查）：「規則庫查無」回非空 list，原本 if not 判斷會漏報。"""
    lib = {"A-1": {"法規": "甲", "現行版本": "115.1.1", "條號": "§1", "核對狀態": "已核對(官方)"},
           "B-2": {"法規": "乙", "現行版本": "", "條號": "§2", "核對狀態": "待補"}}
    res = [{"名稱": "甲項", "規則編號": ["A-1"]}, {"名稱": "乙項", "規則編號": ["B-2"]},
           {"名稱": "丙項", "規則編號": ["Z-9"]}, {"名稱": "丁項", "規則編號": []}]
    txt = "\n".join(cz.verification_report(res, lib))
    assert "1 個規則編號在規則庫查無" in txt and "丙項［Z-9］" in txt
    assert "核對狀態不是「已核對」" in txt and "乙項［B-2］" in txt
    assert "1 項未填規則編號" in txt
    assert "甲項［A-1］115.1.1：已核對" in txt                      # TXT 也帶逐項狀態
    assert res[0]["法源核對"][0]["核對狀態"].startswith("已核對")     # JSON 同一份資料


def test_verification_report_missing_cache():
    res = [{"名稱": "甲項", "規則編號": ["A-1"]}]
    txt = "\n".join(cz.verification_report(res, {}))
    assert "規則庫快取讀不到" in txt and "查無" in txt
"""法規版本比對（2026-12-01 使用者定案：文中版本日 vs 官方最新修正日為主要判斷）。不連網。"""
import sys
from datetime import date
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import law_version_check as L  # noqa: E402


def test_to_date_roc_and_ad():
    assert L.to_date("115.03.18") == date(2026, 3, 18)
    assert L.to_date("民國115年3月18日") == date(2026, 3, 18)
    assert L.to_date("2026-03-18") == date(2026, 3, 18)
    assert L.to_date("115.02.30") is None and L.to_date("") is None and L.to_date("現行") is None


def test_parse_official_page():
    html = "<div>修正日期：</div><div> 民國 115 年 03 月 18 日 </div>"
    assert L.parse_official(html) == {"修正日": date(2026, 3, 18), "廢止": False, "尚未生效": False}
    html = "法規名稱： X 發布日期： 民國 114 年 05 月 01 日 生效狀態： ※本法規部分或全部條文尚未生效"   # 命令類、未施行
    assert L.parse_official(html) == {"修正日": date(2025, 5, 1), "廢止": False, "尚未生效": True}
    html = "<td>公發布日：</td><td>民國 105 年 11 月 30 日</td>"            # 從未修正
    assert L.parse_official(html)["修正日"] == date(2016, 11, 30)
    assert L.parse_official("<b>廢止日期：</b> 民國 110 年 1 月 1 日")["廢止"] is True


def test_judge():
    off = {"修正日": date(2026, 3, 18), "廢止": False}
    assert L.judge(date(2025, 1, 1), off) == "待重核"
    assert L.judge(date(2026, 3, 18), off) == "現行版"
    assert L.judge(date(2027, 1, 1), off) == "版本日有疑義"
    assert L.judge(None, off) == "無從比對"
    assert L.judge(date(2026, 3, 18), {"廢止": True}) == "法規已廢止"
    assert L.judge(date(2026, 3, 18), None) == "查詢失敗"
    assert L.judge(date(2026, 3, 18), {"修正日": None}) == "查詢失敗"         # 抓不到不當現行版


def test_rule_version_prefers_structured_column():
    assert L.rule_version({"文中版本日": "民國115.03.18", "現行版本": "112.01.01"})[1] == "文中版本日"
    assert L.rule_version({"文中版本日": "", "現行版本": "112.01.01"}) == (date(2023, 1, 1), "現行版本", "112.01.01")
    assert L.rule_version({}) == (None, "", "")

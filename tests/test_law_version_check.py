"""啟動時法規修正日比對（不連網，fetcher 以假資料替代）。"""
import sys
from datetime import date
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import law_version_check as L  # noqa: E402


def test_page_date_prefers_amendment_over_promulgation():
    html = "<td>公發布日：</td><td>民國 108 年 01 月 02 日</td><td>修正日期：</td><td>民國 115 年 03 月 18 日</td>"
    assert L.page_date(html) == (date(2026, 3, 18), "修正日期")
    assert L.page_date("發布日期：民國 107 年 06 月 26 日") == (date(2018, 6, 26), "發布日期")
    assert L.page_date("Just a moment... Cloudflare") == (None, "")


def test_to_date_formats():
    assert L.to_date("民國 111 年 05 月 20 日") == date(2022, 5, 20)
    assert L.to_date("111.05.20") == date(2022, 5, 20)
    assert L.to_date("2026-11-20") == date(2026, 11, 20)
    assert L.to_date("") is None and L.to_date("民國 111 年 13 月 40 日") is None


def test_compare_states():
    row = {"官方網址": "https://x"}
    assert L.compare(row, date(2026, 3, 18), date(2022, 5, 20)) == "官方已更新"
    assert L.compare(row, date(2022, 5, 20), date(2022, 5, 20)) == "未變動"
    assert L.compare(row, None, date(2022, 5, 20)) == "抓取失敗"
    assert L.compare({"官方網址": ""}, None, None) == "無官方網址"


def test_run_tolerates_fetch_failure(tmp_path, monkeypatch):
    lst = tmp_path / "list.csv"
    lst.write_text("法規代碼,法規名稱,官方網址,最新修正或發布日期,rule_id\n"
                   "A1,甲法,https://a,民國 111 年 05 月 20 日,R1\n"
                   "B1,乙要點,https://b,民國 107 年 06 月 26 日,R2\n"
                   "C1,丙函,,,R3\n", encoding="utf-8-sig")
    monkeypatch.setattr(L, "LIST_CSV", lst)
    monkeypatch.setattr(L, "RULE_CSV", tmp_path / "none.csv")
    monkeypatch.setattr(L, "OUT_DIR", tmp_path / "out")
    monkeypatch.setattr(L.time, "sleep", lambda s: None)

    def fake(url):
        if url == "https://b":
            raise OSError("403 Cloudflare")
        return "修正日期：民國 115 年 01 月 02 日"
    res = {r["法規代碼"]: r for r in L.run(force=True, quiet=True, fetcher=fake, today=date(2026, 12, 1))}
    assert res["A1"]["狀態"] == "官方已更新" and res["A1"]["基準來源"] == "清單最新修正或發布日期"
    assert res["B1"]["狀態"] == "抓取失敗" and "Cloudflare" in res["B1"]["錯誤"]
    assert res["C1"]["狀態"] == "無官方網址"
    assert "官方已更新" in (tmp_path / "out" / "最新報告.md").read_text(encoding="utf-8")
    # 同日第二次啟動讀快取，不再連線
    assert L.run(quiet=True, fetcher=lambda u: (_ for _ in ()).throw(AssertionError("不該連線")),
                 today=date(2026, 12, 1))

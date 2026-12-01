"""規則庫「核對日期」欄一次性轉換建議清單（2026-12-01 根因重新設計第三處）。

共用規則庫 Ykupic_ontology 要新增結構化欄位「核對日期」（YYYY-MM-DD）與「文中版本日」。
本支讀本機規則庫快取，用 check_zones.check_date()（自由文字判讀）產生**建議值**，
連同原文與判讀說明寫成 CSV，交使用者逐條確認後，由知識庫工作階段在共用 repo 寫入。
**本支不改規則庫，建議值未經確認不可直接採用。**

用法：python -X utf8 scripts/rule_date_suggest.py [--out <csv>]
預設輸出：outputs/_maintenance/規則庫核對日期建議清單_<今天>.csv（UTF-8 BOM）
"""
from __future__ import annotations

import argparse
import csv
import re
import sys
from datetime import date
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO / "scripts"))
import check_zones as cz  # noqa: E402


def classify(st: str) -> tuple[str, str, str]:
    """→ (建議核對日期, 建議文中版本日, 判讀說明)。"""
    d = cz.check_date(st)
    roc = cz._ROC_DATE.search(st)
    roc_s = f"民國{int(roc[1])}.{int(roc[2]):02d}.{int(roc[3]):02d}" if roc else ""
    if d != "未載":
        why = "依文字判讀（排除版本、提供、修正等日期後取最晚者）"
    elif re.search(r"20\d{2}[.\-/年]", st):
        why = "有西元日期但判為非核對日（提供、修正、版本等），請確認"
    elif roc_s:
        why = "只有民國日期（多為所依原文的版本日），無核對日期"
    else:
        why = "文字中沒有日期"
    return ("" if d == "未載" else d), roc_s, why


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--out", default=str(REPO / "outputs" / "_maintenance" /
                                         f"規則庫核對日期建議清單_{date.today():%Y%m%d}.csv"))
    a = ap.parse_args(argv)
    with open(cz.RULE_LIB_CSV, encoding="utf-8-sig", newline="") as fh:
        rows = list(csv.DictReader(fh))
    out = Path(a.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    n_date = 0
    with open(out, "w", encoding="utf-8-sig", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=["rule_id", "法規", "條號", "核對狀態原文", "建議核對日期",
                                           "建議文中版本日", "判讀說明", "使用者確認（填 同意／改為YYYY-MM-DD／留空）"])
        w.writeheader()
        for r in rows:
            d, roc, why = classify(r.get("核對狀態") or "")
            n_date += bool(d)
            w.writerow({"rule_id": r["rule_id"], "法規": r.get("法規", ""), "條號": r.get("條號", ""),
                        "核對狀態原文": r.get("核對狀態", ""), "建議核對日期": d, "建議文中版本日": roc,
                        "判讀說明": why, "使用者確認（填 同意／改為YYYY-MM-DD／留空）": ""})
    print(f"寫出 {out}：{len(rows)} 條，建議有核對日期 {n_date} 條、無 {len(rows) - n_date} 條")
    return 0


if __name__ == "__main__":
    sys.exit(main())

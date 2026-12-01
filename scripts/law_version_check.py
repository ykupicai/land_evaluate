"""法規版本比對：規則的「文中版本日」vs 全國法規資料庫最新修正日（2026-12-01 使用者定案：每次啟動時跑）。

為什麼：規則庫每條規則依某一版法規原文寫成。法規之後若再修正，規則就可能過時。使用者決定以
「文中版本日」對照官方最新修正日作為主要判斷，「核對日期」只作稽核參考（空白不算異常）。

判定：
  官方修正日 > 規則版本日 → 待重核（法規已修正，規則可能過時）
  官方修正日 = 規則版本日 → 現行版
  官方修正日 < 規則版本日 → 版本日有疑義（規則寫的版本比官方還新，多半是日期寫錯）
  規則沒有版本日          → 無從比對
  官方頁面顯示已廢止      → 法規已廢止
  非全國法規資料庫代碼    → 需另行處理（內政部 glrs、農業部、縣市法規、解釋函、公告、會議紀錄沒有統一修正日）
  抓取失敗                → 查詢失敗（不當成現行版）
規則版本日取共用規則庫的「文中版本日」欄；該欄尚未同步到本機快取（或空白）時，退用既有「現行版本」欄並註明來源。
⚠ 只抓得到「法規修正了」，抓不到「規則本來就寫錯或漏」——那仍要靠每月人工抽查。

快取：outputs/_maintenance/law_version/官方修正日快取.json（同一天內不重抓，--refresh 強制重抓）。
輸出：outputs/_maintenance/law_version/法規版本比對.csv（UTF-8 BOM）＋終端摘要。
用法：python -X utf8 scripts/law_version_check.py [--refresh] [--quiet]
run_case.py 每次啟動時自動呼叫（--quiet，失敗不阻斷產線）。
"""
from __future__ import annotations

import argparse
import csv
import json
import re
import sys
import time
import urllib.request
from datetime import date
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
RULE_CSV = REPO / "config" / "規則庫快取" / "法令檢核規則庫.csv"
OUT_DIR = REPO / "outputs" / "_maintenance" / "law_version"
CACHE = OUT_DIR / "官方修正日快取.json"
REPORT = OUT_DIR / "法規版本比對.csv"
PCODE = re.compile(r"^[A-Z]\d{7}$")
URL = "https://law.moj.gov.tw/LawClass/LawAll.aspx?pcode={}"
_DATE_LABEL = re.compile(r"(修正日期|公發布日|發布日期|公布日期)：\s*民國\s*(\d{2,3})\s*年\s*(\d{1,2})\s*月\s*(\d{1,2})\s*日")


def to_date(s: str):
    """民國（115.03.18、115-03-18、115年3月18日）或西元（2026-03-18）→ date；認不出回 None（純函式）。"""
    s = str(s or "").strip()
    m = re.search(r"(?<!\d)(\d{2,4})\s*[.\-/年]\s*(\d{1,2})\s*[.\-/月]\s*(\d{1,2})", s)
    if not m:
        return None
    y, mo, d = int(m[1]), int(m[2]), int(m[3])
    if y < 1000:
        y += 1911
    try:
        return date(y, mo, d)
    except ValueError:
        return None


def parse_official(html: str) -> dict:
    """全國法規資料庫 LawAll 頁 → {"修正日": date|None, "廢止": bool}（純函式）。
    優先取「修正日期」，沒有修正過的法規取「公發布日」。"""
    text = re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", html))
    found = {m[1]: date(int(m[2]) + 1911, int(m[3]), int(m[4])) for m in _DATE_LABEL.finditer(text)}
    # 已修正者頁面標「修正日期」；從未修正者依類型標「公發布日」（法律）或「發布日期」（命令）
    d = found.get("修正日期") or found.get("公發布日") or found.get("發布日期") or found.get("公布日期")
    return {"修正日": d, "廢止": bool(re.search(r"廢止日期|（廢）|已廢止", text)),
            "尚未生效": "尚未生效" in text}


def judge(rule_ver, official: dict | None) -> str:
    """純函式：規則版本日（date|None）＋官方資訊 → 判定。"""
    if official is None or official.get("錯誤"):
        return "查詢失敗"
    if official.get("廢止"):
        return "法規已廢止"
    od = official.get("修正日")
    if od is None:
        return "查詢失敗"
    if rule_ver is None:
        return "無從比對"
    if od > rule_ver:
        return "待重核"
    if od == rule_ver:
        return "現行版"
    return "版本日有疑義"


def fetch(pcode: str, timeout: int = 30) -> dict:
    try:
        req = urllib.request.Request(URL.format(pcode), headers={"User-Agent": "Mozilla/5.0"})
        html = urllib.request.urlopen(req, timeout=timeout).read().decode("utf-8", "replace")
        r = parse_official(html)
        if r["修正日"] is None and not r["廢止"]:
            return {"錯誤": "頁面找不到修正日期／公發布日（版型可能已改）"}
        return {"修正日": r["修正日"].isoformat() if r["修正日"] else "", "廢止": r["廢止"],
                "尚未生效": r["尚未生效"]}
    except Exception as e:  # noqa: BLE001
        return {"錯誤": f"{type(e).__name__}: {e}"}


def rule_version(row: dict) -> tuple:
    """→ (版本日 date|None, 來源欄名, 原值)。優先「文中版本日」，空白或無此欄退用「現行版本」。"""
    for col in ("文中版本日", "現行版本"):
        v = (row.get(col) or "").strip()
        if v:
            return to_date(v), col, v
    return None, "", ""


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--refresh", action="store_true", help="忽略當日快取，全部重抓")
    ap.add_argument("--quiet", action="store_true", help="只印摘要與待重核清單（run_case 啟動時用）")
    a = ap.parse_args(argv)
    if not RULE_CSV.exists():
        print(f"[法規版本] 找不到規則庫快取 {RULE_CSV}，略過"); return 0
    with open(RULE_CSV, encoding="utf-8-sig", newline="") as fh:
        rows = list(csv.DictReader(fh))
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    cache = {}
    if CACHE.exists():
        try:
            cache = json.loads(CACHE.read_text(encoding="utf-8"))
        except ValueError:
            cache = {}
    today = date.today().isoformat()
    codes = sorted({r["法規代碼"].strip() for r in rows if PCODE.match((r.get("法規代碼") or "").strip())})
    todo = [c for c in codes if a.refresh or cache.get(c, {}).get("查詢日") != today or cache[c].get("錯誤")]
    for i, c in enumerate(todo):
        cache[c] = {**fetch(c), "查詢日": today}
        CACHE.write_text(json.dumps(cache, ensure_ascii=False, indent=1), encoding="utf-8")   # 逐筆存，中斷可續
        if i + 1 < len(todo):
            time.sleep(1)                       # 對官方網站放慢速度

    out, cnt = [], {}
    for r in rows:
        code = (r.get("法規代碼") or "").strip()
        ver, col, raw = rule_version(r)
        if not PCODE.match(code):
            st, off = "需另行處理", {}
        else:
            off = cache.get(code) or {}
            od = to_date(off.get("修正日")) if off.get("修正日") else None
            st = judge(ver, None if off.get("錯誤") else {"修正日": od, "廢止": off.get("廢止")})
        cnt[st] = cnt.get(st, 0) + 1
        out.append({"rule_id": r.get("rule_id", ""), "法規": r.get("法規", ""), "法規代碼": code,
                    "條號": r.get("條號", ""), "規則版本日": raw, "版本日來源欄": col,
                    "官方修正日": off.get("修正日", ""), "官方已廢止": "是" if off.get("廢止") else "",
                    "官方尚未生效": "是" if off.get("尚未生效") else "",
                    "判定": st, "說明": off.get("錯誤", ""),
                    "官方網址": URL.format(code) if PCODE.match(code) else ""})
    with open(REPORT, "w", encoding="utf-8-sig", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=list(out[0]))
        w.writeheader(); w.writerows(out)
    has_col = "文中版本日" in (rows[0] if rows else {})
    print(f"[法規版本] {len(rows)} 條規則（全國法規資料庫 {len(codes)} 部法規，本次抓取 {len(todo)} 部）："
          + "、".join(f"{k} {v}" for k, v in sorted(cnt.items(), key=lambda x: -x[1])))
    if not has_col:
        print("  ※ 規則庫尚無「文中版本日」欄，暫以「現行版本」欄比對")
    attn = [o for o in out if o["判定"] in ("待重核", "法規已廢止", "版本日有疑義", "查詢失敗")]
    by_law = {}
    for o in attn:
        by_law.setdefault((o["判定"], o["法規"], o["官方修正日"], o["規則版本日"]), []).append(o["rule_id"])
    for (st, law, od, rv), ids in sorted(by_law.items())[: (15 if a.quiet else 200)]:
        print(f"  ⚠ {st}：{law}（官方 {od or '—'}／規則 {rv or '—'}）{len(ids)} 條：{'、'.join(ids[:5])}"
              + ("…" if len(ids) > 5 else ""))
    print(f"  → {REPORT}（只比得出法規是否修正，規則本身寫錯或漏仍須每月人工抽查）")
    return 0


if __name__ == "__main__":
    sys.exit(main())

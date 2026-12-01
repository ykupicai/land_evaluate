"""啟動時法規修正日比對（2026-12-01 使用者定案：每次啟動時跑）。

讀 config/法規官方網址.csv（76 部，知識庫複核），逐部抓官方頁的「修正日期」（沒有才用公發布日／發布日期），
與基準日比對：
  基準日＝規則庫快取的「文中版本日」（共用 repo 加欄後才有）；沒有時用清單的「最新修正或發布日期」。
狀態：
  未變動          官方日期＝基準日
  官方已更新      官方日期晚於基準日 → 相關規則待重核（列出 rule_id）
  抓取失敗        連不上、被站台擋（如經濟部 Cloudflare）、頁面找不到日期 → 沿用清單日期，不擋產線
  無官方網址      清單標待提供（解釋函、公告、行政計畫等），無從自動比對
⚠ 只抓得到「法規修正了」，抓不到「規則本來就寫錯或漏」，後者仍靠每月人工抽查。

同一天只真正連線一次（結果快取在 outputs/_maintenance/law_version/），之後的啟動直接讀當日結果。
輸出：outputs/_maintenance/law_version/最新報告.md、比對結果.csv。永遠 exit 0（不擋產線）。

用法：python -X utf8 scripts/law_version_check.py [--force] [--quiet]
"""
from __future__ import annotations

import argparse
import csv
import io
import json
import re
import sys
import time
import urllib.request
from datetime import date
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
LIST_CSV = REPO / "config" / "法規官方網址.csv"
RULE_CSV = REPO / "config" / "規則庫快取" / "法令檢核規則庫.csv"
OUT_DIR = REPO / "outputs" / "_maintenance" / "law_version"
UA = {"User-Agent": "Mozilla/5.0 (law-version-check)"}

_ROC = r"民國\s*(\d{2,3})\s*年\s*(\d{1,2})\s*月\s*(\d{1,2})\s*日"
_LABELS = ("修正日期", "公發布日", "發布日期")


def to_date(s: str):
    """「民國 115 年 03 月 18 日」「115.03.18」「2026-03-18」→ date；認不出回 None。"""
    s = str(s or "")
    m = re.search(_ROC, s) or re.search(r"(?<!\d)(1\d{2})[.\-/](\d{1,2})[.\-/](\d{1,2})(?!\d)", s)
    try:
        if m:
            return date(int(m[1]) + 1911, int(m[2]), int(m[3]))
        m = re.search(r"(20\d{2})[.\-/年](\d{1,2})[.\-/月](\d{1,2})", s)
        return date(int(m[1]), int(m[2]), int(m[3])) if m else None
    except ValueError:
        return None


def page_date(html: str):
    """官方頁 → (日期, 日期類型)。優先「修正日期」，沒有才「公發布日／發布日期」（知識庫複核要求）。"""
    text = re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", html))
    for lab in _LABELS:
        m = re.search(lab + r"\s*[:：]?\s*" + _ROC, text)
        if m:
            return date(int(m[1]) + 1911, int(m[2]), int(m[3])), lab
    return None, ""


def fetch(url: str, timeout=25) -> str:
    req = urllib.request.Request(url, headers=UA)
    return urllib.request.urlopen(req, timeout=timeout).read().decode("utf-8", "replace")


def baselines() -> dict:
    """法規代碼 → 規則庫「文中版本日」（快取有此欄才有；同法規取最早者，保守）。"""
    out = {}
    try:
        with open(RULE_CSV, encoding="utf-8-sig", newline="") as fh:
            rd = csv.DictReader(fh)
            if "文中版本日" not in (rd.fieldnames or []):
                return {}
            for r in rd:
                d = to_date(r.get("文中版本日"))
                if d:
                    k = (r.get("法規代碼") or "").strip()
                    out[k] = min(out.get(k, d), d)
    except OSError:
        pass
    return out


def compare(row: dict, official, base) -> str:
    """純函式：清單列＋官方日期＋基準日 → 狀態。"""
    if not (row.get("官方網址") or "").strip():
        return "無官方網址"
    if official is None:
        return "抓取失敗"
    if base is None:
        return "無基準日"
    return "官方已更新" if official > base else "未變動"


def run(force=False, quiet=False, fetcher=fetch, today=None) -> list[dict]:
    today = today or date.today()
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    cache = OUT_DIR / f"結果_{today:%Y%m%d}.json"
    if cache.exists() and not force:
        res = json.loads(cache.read_text(encoding="utf-8"))
    else:
        with open(LIST_CSV, encoding="utf-8-sig", newline="") as fh:
            rows = list(csv.DictReader(fh))
        bases = baselines()
        res = []
        for r in rows:
            url = (r.get("官方網址") or "").strip()
            official, kind, err = None, "", ""
            if url:
                try:
                    official, kind = page_date(fetcher(url))
                    if official is None:
                        err = "頁面找不到修正／發布日期"
                except Exception as e:  # noqa: BLE001 — 抓取失敗不擋產線
                    err = f"{type(e).__name__}: {str(e)[:80]}"
                time.sleep(0.3)
            code = (r.get("法規代碼") or "").strip()
            base = bases.get(code) or to_date(r.get("最新修正或發布日期"))
            st = compare(r, official, base)
            res.append({"法規代碼": code, "法規名稱": r.get("法規名稱", ""), "狀態": st,
                        "官方日期": official.isoformat() if official else "", "官方日期類型": kind,
                        "基準日": base.isoformat() if base else "",
                        "基準來源": "規則庫文中版本日" if code in bases else "清單最新修正或發布日期",
                        "清單日期": r.get("最新修正或發布日期", ""), "官方網址": url,
                        "rule_id": r.get("rule_id", ""), "錯誤": err})
        cache.write_text(json.dumps(res, ensure_ascii=False, indent=1), encoding="utf-8")
        write_report(res, today)
    if not quiet:
        summary(res)
    return res


def write_report(res, today):
    with open(OUT_DIR / "比對結果.csv", "w", encoding="utf-8-sig", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=list(res[0]))
        w.writeheader(); w.writerows(res)
    cnt = {}
    for r in res:
        cnt[r["狀態"]] = cnt.get(r["狀態"], 0) + 1
    L = [f"# 法規修正日比對 {today:%Y-%m-%d}", "",
         "、".join(f"{k} {v}" for k, v in cnt.items()), ""]
    upd = [r for r in res if r["狀態"] == "官方已更新"]
    if upd:
        L += ["## 官方已更新（相關規則待重核）", ""]
        L += [f"- {r['法規名稱']}（{r['法規代碼']}）：官方 {r['官方日期']}（{r['官方日期類型']}）"
              f"> 基準 {r['基準日']}；規則 {r['rule_id']}" for r in upd] + [""]
    bad = [r for r in res if r["狀態"] in ("抓取失敗", "無官方網址", "無基準日")]
    if bad:
        L += ["## 無法自動比對（沿用清單日期，不擋產線）", ""]
        L += [f"- {r['法規名稱']}（{r['法規代碼']}）：{r['狀態']} {r['錯誤']}" for r in bad] + [""]
    L += ["⚠ 只抓得到「法規修正了」，抓不到「規則本來就寫錯或漏」，後者仍靠每月人工抽查。"]
    io.open(OUT_DIR / "最新報告.md", "w", encoding="utf-8").write("\n".join(L) + "\n")


def summary(res):
    upd = [r for r in res if r["狀態"] == "官方已更新"]
    fail = sum(r["狀態"] == "抓取失敗" for r in res)
    print(f"[法規修正日] {len(res)} 部：官方已更新 {len(upd)}、抓取失敗 {fail}"
          f"（報告：{OUT_DIR / '最新報告.md'}）")
    for r in upd[:10]:
        print(f"  ⚠ {r['法規名稱']} 官方 {r['官方日期']} > 基準 {r['基準日']}，規則 {r['rule_id'][:60]} 待重核")


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--force", action="store_true", help="忽略當日快取重抓")
    ap.add_argument("--quiet", action="store_true")
    a = ap.parse_args(argv)
    try:
        run(a.force, a.quiet)
    except Exception as e:  # noqa: BLE001 — 永不擋產線
        print(f"[法規修正日] 比對未完成（{type(e).__name__}: {e}），不影響產線")
    return 0


if __name__ == "__main__":
    sys.exit(main())

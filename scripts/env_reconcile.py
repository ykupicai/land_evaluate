"""正式環敏查詢結果 vs NGIS 套疊逐項對帳（2026-12-01，Codex 第二輪複查第 3 條：對帳要有可驗證的輸出）。

為什麼：左鎮光和段案的正式環敏查詢（eland 單一窗口查詢結果通知書）由公路局在備註註明 337、338-1、339
三筆位於省道兩側禁建限建，NGIS 未命中；臺南文資自 114.10.01 起須另至市府系統查詢（另洽）。
這些都只靠人記得對帳。本支把正式結果轉成表、逐項對 NGIS，**凡不一致、另洽、暫緩或備註涉及地號一律列「須確認」**。

輸入：
  <案>/環敏NGIS.csv（ngis_sensitive.py 產出）
  正式查詢結果 CSV（人工從通知書謄錄；先用 --template 產生待填檔），欄位：
    項目        通知書上的項目名稱（必填）
    結果        有／無／免查／另洽／暫緩受理（必填）
    涉及地號    選填，以「、」分隔
    查復機關    選填
    備註        選填（通知書備註原文，有寫地號者會列須確認）
    NGIS圖層    選填，名稱比對不到時手動指定 NGIS 圖層名稱（可用「、」列多個）
輸出：<案>/環敏對帳.csv（UTF-8 BOM）＋終端摘要。有「須確認」exit 1，輸入錯誤 exit 3。

對帳結果五種：
  一致                正式「有」且 NGIS 命中，或正式「無／免查」且 NGIS 未命中
  正式有、NGIS 未命中  以正式為準（NGIS 涵蓋落差），須確認範圍與面積
  NGIS 有、正式無      須確認（可能是平台圖層門檻或版次不同，以正式為準但要說明）
  另洽／暫緩待查      正式結果要求另洽或暫緩受理，未查前不得當成排除
  備註涉及地號        備註點名地號，須逐筆確認（即使結果欄寫無）
⚠ NGIS 0 命中不代表已排除；「免查」＝法定免查範圍，與「查了無交集」不同。

用法：
  python -X utf8 scripts/env_reconcile.py --case <案> --template          # 產生 正式環敏查詢_待填.csv
  python -X utf8 scripts/env_reconcile.py --case <案> --formal <正式結果.csv>
"""
from __future__ import annotations

import argparse
import csv
import re
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
RESULTS = {"有", "無", "免查", "另洽", "暫緩受理"}
FIELDS = ["項目", "結果", "涉及地號", "查復機關", "備註", "NGIS圖層"]


class InputError(ValueError):
    pass


def norm(name: str) -> str:
    """名稱正規化：去層級碼（1-07）、版次數字、括號與空白、常見贅字。"""
    s = re.sub(r"^\s*\d+\s*-\s*\d+", "", str(name))
    s = re.sub(r"\d{5,}", "", s)
    s = re.sub(r"[\s（）()「」【】\[\]、，,．.·\-_/]", "", s)
    for w in ("範圍", "地區", "區域", "圖"):
        s = s.replace(w, "")
    return s


def ngis_hits(rows: list[dict]) -> dict:
    """環敏NGIS.csv 列 → {圖層名稱: 合計重疊面積}（跨案場合計）。"""
    out = {}
    for r in rows:
        n = (r.get("圖層名稱") or "").strip()
        if not n:
            continue
        try:
            a = float(r.get("重疊面積_m2") or 0)
        except ValueError:
            a = 0.0
        out[n] = out.get(n, 0.0) + a
    return out


def match_layers(item: dict, layers: dict) -> list[str]:
    manual = [x.strip() for x in re.split(r"[、,，]", item.get("NGIS圖層") or "") if x.strip()]
    if manual:
        return [l for l in layers if l in manual or norm(l) in {norm(m) for m in manual}]
    k = norm(item["項目"])
    if not k:
        return []
    return [l for l in layers if (nl := norm(l)) and (k in nl or nl in k or _similar(k, nl))]


def _similar(a: str, b: str, th: float = 0.8) -> bool:
    """詞序不同的同名項（「山崩與地滑地質敏感區」vs「地質敏感區（山崩與地滑）」）：雙字組覆蓋率。"""
    ga, gb = {a[i:i + 2] for i in range(len(a) - 1)}, {b[i:i + 2] for i in range(len(b) - 1)}
    if min(len(ga), len(gb)) < 3:
        return False
    return len(ga & gb) / min(len(ga), len(gb)) >= th


def validate(formal: list[dict]) -> None:
    if not formal:
        raise InputError("正式查詢結果沒有任何列")
    bad = [f"{r.get('項目')!r}:{r.get('結果')!r}" for r in formal
           if not (r.get("項目") or "").strip() or (r.get("結果") or "").strip() not in RESULTS]
    if bad:
        raise InputError(f"項目空白或結果不在 {sorted(RESULTS)}：{bad[:5]}")


def reconcile(formal: list[dict], ngis_rows: list[dict]) -> list[dict]:
    """純函式：逐項對帳，另把 NGIS 命中但正式表沒列的圖層補成「NGIS 有、正式無」。"""
    validate(formal)
    layers = ngis_hits(ngis_rows)
    used, out = set(), []
    for it in formal:
        res = it["結果"].strip()
        ms = match_layers(it, layers)
        used |= set(ms)
        hit = any(layers[m] > 0 for m in ms)
        note = (it.get("備註") or "").strip()
        reasons = []
        if res in ("另洽", "暫緩受理"):
            reasons.append("另洽／暫緩待查")
        if res == "有" and not hit:
            reasons.append("正式有、NGIS 未命中")
        if res in ("無", "免查") and hit:
            reasons.append("NGIS 有、正式無")
        if re.search(r"\d+(-\d+)?\s*(地號|、|號)", note) or (it.get("涉及地號") or "").strip() and res != "有":
            reasons.append("備註涉及地號")
        out.append({"項目": it["項目"].strip(), "正式結果": res, "涉及地號": (it.get("涉及地號") or "").strip(),
                    "查復機關": (it.get("查復機關") or "").strip(), "正式備註": note,
                    "對應NGIS圖層": "、".join(ms) or "（未對應）",
                    "NGIS重疊面積_m2": round(sum(layers[m] for m in ms), 2),
                    "對帳結果": "；".join(reasons) if reasons else "一致",
                    "須確認": "是" if reasons else ""})
    for l, a in layers.items():
        if l not in used and a > 0:
            out.append({"項目": f"（正式表未列）{l}", "正式結果": "", "涉及地號": "", "查復機關": "", "正式備註": "",
                        "對應NGIS圖層": l, "NGIS重疊面積_m2": round(a, 2),
                        "對帳結果": "NGIS 有、正式無（正式表未列此項，確認是否漏謄或項目名稱不同）", "須確認": "是"})
    return out


def _read(p: Path) -> list[dict]:
    with open(p, encoding="utf-8-sig", newline="") as fh:
        return list(csv.DictReader(fh))


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--case", required=True)
    ap.add_argument("--formal", help="正式查詢結果 CSV")
    ap.add_argument("--template", action="store_true", help="產生待填的正式查詢結果 CSV")
    a = ap.parse_args(argv)
    case = Path(a.case) if Path(a.case).is_dir() else REPO / "outputs" / a.case
    ngis_p = case / "環敏NGIS.csv"
    ngis_rows = _read(ngis_p) if ngis_p.exists() else []
    if a.template:
        t = case / "正式環敏查詢_待填.csv"
        with open(t, "w", encoding="utf-8-sig", newline="") as fh:
            w = csv.DictWriter(fh, fieldnames=FIELDS)
            w.writeheader()
            for l in ngis_hits(ngis_rows):
                w.writerow({"項目": re.sub(r"^\s*\d+\s*-\s*\d+", "", l), "結果": "", "NGIS圖層": l})
        print(f"[環敏對帳] 寫出 {t}——依正式查詢結果通知書逐項謄錄（含結果為無、另洽與各機關備註），"
              f"已預填 NGIS 命中的 {len(ngis_hits(ngis_rows))} 項")
        return 0
    if not a.formal:
        print("[環敏對帳] 需 --formal 或 --template"); return 3
    if not ngis_p.exists():
        print(f"[環敏對帳] ⚠ 找不到 {ngis_p}，NGIS 視為未查，所有正式「有」項目都會列須確認")
    try:
        rows = reconcile(_read(Path(a.formal)), ngis_rows)
    except (InputError, OSError, KeyError) as e:
        print(f"[環敏對帳] 輸入錯誤：{e}"); return 3
    out = case / "環敏對帳.csv"
    with open(out, "w", encoding="utf-8-sig", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=list(rows[0]))
        w.writeheader(); w.writerows(rows)
    need = [r for r in rows if r["須確認"]]
    print(f"[環敏對帳] 寫出 {out}：{len(rows)} 項，須確認 {len(need)} 項")
    for r in need:
        print(f"  ⚠ {r['項目']}（正式：{r['正式結果'] or '未列'}；NGIS {r['NGIS重疊面積_m2']} ㎡）：{r['對帳結果']}")
    print("  ※ NGIS 0 命中不代表已排除；「免查」為法定免查範圍，與「查了無交集」不同。")
    return 1 if need else 0


if __name__ == "__main__":
    sys.exit(main())

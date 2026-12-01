# -*- coding: utf-8 -*-
"""評估範圍對照：比對同一標的多份地號集合（基本圖、申請書、正式環敏查詢…）的差異。

2026-12-01 建立（Codex 檢視 P0「開案先對齊評估範圍」的工具化）。左鎮光和段案同時存在
23 筆基本圖、6 筆暫置申請、24 筆正式環敏查詢（多 1360）三種範圍，未對齊就下結論。
2026-12-01 第二輪修正（Codex 複查）：
  ‧ 比對鍵一律 (段, 地號) tuple，不串接字串（避免「段12＋地號3」與「段1＋地號23」碰撞）；
  ‧ 任一列缺段名 → 判「無法確認」（exit 2），**不自動退回只比地號**（跨段同號會被併成一筆）；
    確知全部同一段時才可用 `--ignore-section` 明示只比地號，輸出會註記；
  ‧ 少於兩份來源、來源名稱重複、某份沒有有效地號、地號格式不合 → 輸入錯誤（exit 3），不印「一致」。

用法：
    python -X utf8 scripts\\scope_compare.py 基本圖=outputs\\<案>\\cadastre\\基地.shp ^
        暫置申請=待評估資訊\\<案>\\申請地號.csv 正式環敏=待評估資訊\\<案>\\環敏地號.txt
輸入：
    .shp／.gpkg → 讀「段」「地號」欄（欄名別名依 shp_trust_utils）
    .csv        → 需有「地號」欄，「段」欄選填（缺段名者判無法確認）
    .txt        → 每行一筆「段 地號」；只寫地號者視為缺段名；# 開頭為註解
接受的地號格式：母號或「母號-子號」，「之」、全形與前導零可自動正規化（例 0338-0001、338之1）。
結束碼：0 一致／1 有差異／2 缺段名無法確認／3 輸入錯誤。
"""
from __future__ import annotations

import csv
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from shp_trust_utils import F_LANDNO, F_SEG, normalize_landno  # noqa: E402

LANDNO_RE = re.compile(r"^\d+(-\d+)?$")


class InputError(ValueError):
    """輸入不合格（不可當成比對結果）。"""


def _pick(cols, names):
    return next((c for c in names if c in cols), None)


def _row(seg, ln) -> tuple[str, str]:
    seg = "" if seg is None or str(seg).strip().lower() in ("", "nan", "none") else str(seg).strip()
    raw = "" if ln is None or str(ln).strip().lower() in ("", "nan", "none") else str(ln)
    return seg, normalize_landno(raw)


def read_set(path: str) -> list[tuple[str, str]]:
    """檔案 → [(段, 地號)]；段可能是空字串（＝缺段名）。"""
    p = Path(path)
    if not p.exists():
        raise InputError(f"找不到檔案：{p}")
    ext = p.suffix.lower()
    if ext in (".shp", ".gpkg"):
        import geopandas as gpd
        df = gpd.read_file(p)
        ln, sg = _pick(df.columns, F_LANDNO), _pick(df.columns, F_SEG)
        if not ln:
            raise InputError(f"{p.name} 找不到地號欄（{F_LANDNO}）")
        return [_row(r[sg] if sg else "", r[ln]) for _, r in df.iterrows()]
    if ext == ".csv":
        with open(p, encoding="utf-8-sig", newline="") as fh:
            rows = list(csv.DictReader(fh))
        cols = rows[0].keys() if rows else []
        ln, sg = _pick(cols, F_LANDNO), _pick(cols, F_SEG)
        if rows and not ln:
            raise InputError(f"{p.name} 找不到地號欄（{F_LANDNO}）")
        return [_row(r.get(sg) if sg else "", r.get(ln)) for r in rows]
    out = []
    for line in p.read_text(encoding="utf-8-sig").splitlines():
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        parts = line.split()
        out.append(_row(parts[0], parts[1]) if len(parts) >= 2 else _row("", parts[0]))
    return out


def validate(sets: dict[str, list[tuple[str, str]]]) -> None:
    """比對前檢查：至少兩份、每份至少一筆有效地號、**每一列都要有地號**、地號格式合格。不合格拋 InputError。
    （Codex 第三輪 N4：原本只檢查「至少一筆非空」，混在其中的空地號列會被靜默丟掉、照樣判一致。）"""
    if len(sets) < 2:
        raise InputError("至少要兩份不同來源才能比對")
    for name, rows in sets.items():
        blank = [i for i, (_, ln) in enumerate(rows, 1) if not ln]
        if blank and len(blank) < len(rows):
            raise InputError(f"「{name}」第 {blank[:10]} 筆（資料列序）地號空白，共 {len(blank)} 筆；"
                             "請補齊或自來源刪除該列後再比對，不可略過")
        bad = [ln for _, ln in rows if ln and not LANDNO_RE.match(ln)]
        if bad:
            raise InputError(f"「{name}」有 {len(bad)} 筆地號格式不合（例：{bad[:3]}），"
                             "接受母號或母號-子號")
        if not any(ln for _, ln in rows):
            raise InputError(f"「{name}」沒有任何有效地號")


def compare(sets: dict[str, list[tuple[str, str]]], ignore_section: bool = False) -> dict:
    """純函式：{名稱: [(段, 地號)]} → 比對結果。

    回 {"狀態": "一致"|"有差異"|"無法確認", "鍵": "(段, 地號)"|"地號（明示忽略段名）",
        "筆數": {名稱: 筆數}, "缺段名": {名稱: [地號…]}, "差異": [(鍵, {名稱: bool})]}。"""
    validate(sets)
    missing = {n: sorted({ln for s, ln in v if ln and not s}) for n, v in sets.items()}
    missing = {n: v for n, v in missing.items() if v}
    if ignore_section:
        keyed = {n: {ln for _, ln in v if ln} for n, v in sets.items()}
    else:
        keyed = {n: {(s, ln) for s, ln in v if ln and s} for n, v in sets.items()}
    allk = sorted(set().union(*keyed.values()),
                  key=lambda k: (k if isinstance(k, str) else k[1], "" if isinstance(k, str) else k[0]))
    diff = [(k, {n: (k in ks) for n, ks in keyed.items()}) for k in allk
            if not all(k in ks for ks in keyed.values())]
    if missing and not ignore_section:
        state = "無法確認"
    else:
        state = "有差異" if diff else "一致"
    return {"狀態": state, "鍵": "地號（明示忽略段名）" if ignore_section else "(段, 地號)",
            "筆數": {n: len(ks) for n, ks in keyed.items()}, "缺段名": missing, "差異": diff}


def _parse_args(args: list[str]) -> tuple[list[tuple[str, str]], bool]:
    ignore = "--ignore-section" in args
    pairs = [a for a in args if a != "--ignore-section"]
    if any("=" not in a for a in pairs):
        raise InputError("參數格式應為 名稱=檔案路徑")
    out = [tuple(a.split("=", 1)) for a in pairs]
    names = [n for n, _ in out]
    dup = sorted({n for n in names if names.count(n) > 1})
    if dup:
        raise InputError(f"來源名稱重複：{dup}（後一份會蓋掉前一份）")
    return out, ignore


def main(argv=None) -> int:
    args = argv if argv is not None else sys.argv[1:]
    if not args:
        print(__doc__); return 3
    try:
        pairs, ignore = _parse_args(args)
        r = compare({n: read_set(p) for n, p in pairs}, ignore_section=ignore)
    except InputError as e:
        print(f"✖ 輸入錯誤：{e}"); return 3
    print(f"比對鍵：{r['鍵']}")
    for n, c in r["筆數"].items():
        print(f"  {n}：{c} 筆")
    for n, lns in r["缺段名"].items():
        print(f"  ⚠ {n} 有 {len(lns)} 筆缺段名：{lns[:10]}")
    if r["差異"]:
        names = [n for n, _ in pairs]
        print(f"✖ {len(r['差異'])} 筆不一致（○＝有、－＝無）：")
        print("  段\t地號\t" + "\t".join(names))
        for k, m in r["差異"]:
            seg, ln = ("", k) if isinstance(k, str) else k
            print(f"  {seg}\t{ln}\t" + "\t".join("○" if m[n] else "－" for n in names))
    if r["狀態"] == "無法確認":
        print("？ 有來源缺段名，跨段同號無法分辨，**不能判定一致**。請補段名；確知全部同一段才加 --ignore-section")
        return 2
    if r["狀態"] == "一致":
        print("✓ 各份地號集合一致" + ("（僅比地號，已明示忽略段名）" if ignore else ""))
        return 0
    print("→ 評估範圍未對齊前不得出 ○△╳ 定論（CLAUDE.md 案型判斷節）")
    return 1


if __name__ == "__main__":
    sys.exit(main())

# -*- coding: utf-8 -*-
"""評估範圍對照：比對同一標的多份地號集合（基本圖、申請書、正式環敏查詢…）的差異。

2026-12-01 建立（Codex 檢視 P0「開案先對齊評估範圍」的工具化）。左鎮光和段案同時存在
23 筆基本圖、6 筆暫置申請、24 筆正式環敏查詢（多 1360）三種範圍，未對齊就下結論。

用法：
    python -X utf8 scripts\\scope_compare.py 基本圖=outputs\\<案>\\cadastre\\基地.shp ^
        暫置申請=待評估資訊\\<案>\\申請地號.csv 正式環敏=待評估資訊\\<案>\\環敏地號.txt
輸入：
    .shp／.gpkg → 讀「段」「地號」欄（欄名別名依 shp_trust_utils）
    .csv        → 需有「地號」欄，「段」欄選填
    .txt        → 每行一筆，「段 地號」或只寫「地號」；# 開頭為註解
比對鍵：有段時用（段, 正規化地號），任一份沒段就全部只用地號。
輸出：各份筆數、全部一致與否、逐筆在哪幾份出現（只列不一致者）。有差異 exit 1。
"""
from __future__ import annotations

import csv
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from shp_trust_utils import F_LANDNO, F_SEG, normalize_landno  # noqa: E402


def _pick(cols, names):
    return next((c for c in names if c in cols), None)


def read_set(path: str) -> list[tuple[str, str]]:
    """檔案 → [(段, 地號)]；段可能是空字串。"""
    p = Path(path)
    ext = p.suffix.lower()
    if ext in (".shp", ".gpkg"):
        import geopandas as gpd
        df = gpd.read_file(p)
        ln, sg = _pick(df.columns, F_LANDNO), _pick(df.columns, F_SEG)
        if not ln:
            raise SystemExit(f"{p.name} 找不到地號欄（{F_LANDNO}）")
        return [(str(r[sg]).strip() if sg else "", normalize_landno(r[ln])) for _, r in df.iterrows()]
    if ext == ".csv":
        with open(p, encoding="utf-8-sig", newline="") as fh:
            rows = list(csv.DictReader(fh))
        cols = rows[0].keys() if rows else []
        ln, sg = _pick(cols, F_LANDNO), _pick(cols, F_SEG)
        if not ln:
            raise SystemExit(f"{p.name} 找不到地號欄（{F_LANDNO}）")
        return [((r.get(sg) or "").strip() if sg else "", normalize_landno(r[ln])) for r in rows]
    out = []
    for line in p.read_text(encoding="utf-8-sig").splitlines():
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        parts = line.split()
        out.append((parts[0], normalize_landno(parts[1])) if len(parts) >= 2 else ("", normalize_landno(parts[0])))
    return out


def compare(sets: dict[str, list[tuple[str, str]]]) -> dict:
    """純函式：{名稱: [(段, 地號)]} → {"鍵": "段+地號"|"地號", "筆數": {}, "差異": [(鍵, {名稱: bool})]}。"""
    use_seg = all(all(s for s, _ in v) for v in sets.values() if v)
    key = (lambda t: f"{t[0]}{t[1]}") if use_seg else (lambda t: t[1])
    keyed = {n: {key(t) for t in v if t[1]} for n, v in sets.items()}
    allk = sorted(set().union(*keyed.values()), key=lambda k: (len(k), k))
    diff = [(k, {n: (k in ks) for n, ks in keyed.items()}) for k in allk
            if not all(k in ks for ks in keyed.values())]
    return {"鍵": "段+地號" if use_seg else "地號", "筆數": {n: len(ks) for n, ks in keyed.items()},
            "差異": diff}


def main(argv=None) -> int:
    args = argv if argv is not None else sys.argv[1:]
    if len(args) < 2 or any("=" not in a for a in args):
        print(__doc__); return 2
    sets = {a.split("=", 1)[0]: read_set(a.split("=", 1)[1]) for a in args}
    r = compare(sets)
    print(f"比對鍵：{r['鍵']}")
    for n, c in r["筆數"].items():
        print(f"  {n}：{c} 筆")
    if not r["差異"]:
        print("✓ 各份地號集合一致")
        return 0
    names = list(sets)
    print(f"✖ {len(r['差異'])} 筆不一致（○＝有、－＝無）：")
    print("  地號\t" + "\t".join(names))
    for k, m in r["差異"]:
        print(f"  {k}\t" + "\t".join("○" if m[n] else "－" for n in names))
    print("→ 評估範圍未對齊前不得出 ○△╳ 定論（CLAUDE.md 案型判斷節）")
    return 1


if __name__ == "__main__":
    sys.exit(main())

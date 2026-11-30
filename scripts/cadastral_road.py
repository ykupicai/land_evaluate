"""地籍臨路比對：把 road_access（LUIMAP 國土利用調查）的臨路判定，與「鄰地是不是交通用地」對照。

為什麼要有這支（2026-11-30 使用者定案）：
  LUIMAP 是柵格分類結果，只代表「與現況道路面相接」，不是道路權屬。近案反覆出現兩者相反：
  ‧ 左鎮岡子林段474、布袋見龍段876：LUIMAP 判「不臨路」，地籍上卻緊鄰交通用地（現況路面離基地幾公尺）
  ‧ 彌陀安港段495（2026-10-03）：LUIMAP 判「直接臨路」，但那條巷道坐落私有地，地籍上不是交通用地
  過去靠人工逐案對照；本支自動算出並在不一致時標出，**不改變 road_access 的判定本身**。

判準：
  ‧ 地籍臨路＝基地（案場）邊界與鄰地中「使類＝交通用地」者共同邊界 ≥ 1.5 公尺（以 0.5 m 容差量）。
  ‧ 鄰地使類空白者無法判斷（都市土地的道路用地要看都市計畫圖、未登錄地可能是現況道路或水路），
    另列「空白使類鄰地」供人工看，不自動算成臨路。
  ‧ 交付口徑不變：實際臨路與已開闢路寬仍以測量及地籍鑑界為準。

輸入：<案>/臨路評估/sites.shp、成果.xlsx；<案>/cadastre/鄰地.shp（⓪a 路徑才有）。
輸出：<案>/臨路評估/地籍臨路比對.csv（UTF-8 BOM），不一致時印「⚠ 臨路比對不一致」。

用法：python -X utf8 scripts/cadastral_road.py --case <案名或案件資料夾>
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

import geopandas as gpd
import pandas as pd

REPO = Path(__file__).resolve().parents[1]
TOL = 0.5          # 鄰接判定容差（m）
MIN_SHARED = 1.5   # 共同邊界門檻：須大於 2×TOL（只角碰一點時容差區兩側各量到 0.5 m＝1 m，不可算臨路）
SEARCH = 50.0      # 找最近交通用地的範圍（m）


def _blank(v) -> bool:
    return v is None or (isinstance(v, float) and pd.isna(v)) or str(v).strip() in ("", "None", "nan")


def compare(sites: gpd.GeoDataFrame, neigh: gpd.GeoDataFrame, luimap: pd.DataFrame | None) -> pd.DataFrame:
    """逐案場算地籍臨路並與 LUIMAP 臨路狀態比對（純函式，供單測）。"""
    neigh = neigh.to_crs(sites.crs) if neigh.crs and sites.crs and neigh.crs != sites.crs else neigh
    if "是否基地" in neigh.columns:
        neigh = neigh[neigh["是否基地"].astype(str) != "Y"]
    road = neigh[neigh["使類"].astype(str).str.contains("交通用地", na=False)] if "使類" in neigh else neigh.iloc[0:0]
    blank = neigh[neigh["使類"].map(_blank)] if "使類" in neigh else neigh.iloc[0:0]
    lu = {}
    if luimap is not None and "site_id" in luimap.columns:
        lu = {str(r["site_id"]): str(r.get("臨路狀態", "")) for _, r in luimap.iterrows()}
    rows = []
    for _, s in sites.iterrows():
        sid, g = str(s["site_id"]), s.geometry
        edge = g.boundary
        touching, shared = [], 0.0
        for _, r in road[road.geometry.distance(g) <= TOL].iterrows():
            ln = edge.intersection(r.geometry.buffer(TOL)).length
            if ln >= MIN_SHARED:
                touching.append(str(r["地號"])); shared += ln
        near = road[road.geometry.distance(g) <= SEARCH]
        dmin = round(float(near.geometry.distance(g).min()), 2) if len(near) else None
        blank_adj = [str(r["地號"]) for _, r in blank[blank.geometry.distance(g) <= TOL].iterrows()
                     if edge.intersection(r.geometry.buffer(TOL)).length >= MIN_SHARED]
        cad = "是" if touching else "否"
        lstat = lu.get(sid, "")
        lu_adj = lstat == "直接臨路"
        if not lstat:
            cmp_ = "無 LUIMAP 判定"
        elif lu_adj == bool(touching):
            cmp_ = "一致"
        else:
            cmp_ = (f"不一致：LUIMAP「{lstat}」、地籍「{'緊鄰交通用地' if touching else '未緊鄰交通用地'}」"
                    "——請以正射／地籍圖人工確認")
        rows.append({"site_id": sid, "地籍臨路": cad,
                     "鄰接交通用地地號": "、".join(touching),
                     "交通用地共同邊界_m": round(shared, 1),
                     f"{int(SEARCH)}m內最近交通用地距離_m": dmin,
                     "LUIMAP臨路狀態": lstat, "臨路比對": cmp_,
                     "鄰接空白使類地號(都市土地或未登錄地,須人工看)": "、".join(blank_adj)})
    return pd.DataFrame(rows)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--case", required=True)
    a = ap.parse_args(argv)
    case = Path(a.case) if Path(a.case).is_dir() else REPO / "outputs" / a.case
    ra = case / "臨路評估"
    neigh_p = case / "cadastre" / "鄰地.shp"
    if not (ra / "sites.shp").exists():
        print("[地籍臨路] 無 臨路評估/sites.shp，略過"); return 0
    if not neigh_p.exists():
        print("[地籍臨路] 無 cadastre/鄰地.shp（非 ⓪a 路徑），略過；請人工核對地籍臨路"); return 0
    sites = gpd.read_file(ra / "sites.shp")
    if "site_id" not in sites.columns:
        print("[地籍臨路] sites.shp 無 site_id 欄，略過"); return 0
    neigh = gpd.read_file(neigh_p)
    lu = pd.read_excel(ra / "成果.xlsx") if (ra / "成果.xlsx").exists() else None
    df = compare(sites, neigh, lu)
    out = ra / "地籍臨路比對.csv"
    df.to_csv(out, index=False, encoding="utf-8-sig")
    print(f"[地籍臨路] 寫出 {out}")
    for _, r in df.iterrows():
        tag = "⚠ 臨路比對不一致" if r["臨路比對"].startswith("不一致") else "  "
        print(f"{tag} {r['site_id']}：地籍臨路＝{r['地籍臨路']}"
              f"（{r['鄰接交通用地地號'] or '無'}，共同邊界 {r['交通用地共同邊界_m']} m）；{r['臨路比對']}")
    return 0


if __name__ == "__main__":
    sys.exit(main())

# -*- coding: utf-8 -*-
"""TDX 道路路網：逐塊找出基地鄰接的最高等級道路（等級、路名、距離）。

2026-12-01 建立（左鎮光和段案：LUIMAP 國土利用調查不分道路等級，鄰接路寬中位數 3.16 m
掩蓋了緊鄰的台20線）。資料源＝交通部 TDX「取得指定縣市之道路路網圖資資料」
`/V3/Map/Road/Network/City/{City}`：每段道路有道路分類、路名與線形，**沒有路寬**——
路寬仍走 road_access 的 LUIMAP 量測＋人工覆核，本模組只補「等級與路名」。

金鑰：Windows 使用者環境變數 TDX_CLIENT_ID／TDX_CLIENT_SECRET（使用者自行設定，
程式不印、不寫檔）；剛設定而本行程讀不到時，改讀登錄檔 HKCU\\Environment。
沒有金鑰退回不登入呼叫（每 IP 每日 20 次）。⚠ 一律完整憑證驗證，不可 verify=False。

快取：<repo>/道路路網_TDX/<City>.geojson（EPSG:4326）＋ .版本.txt（取得日、筆數、資料產製日）。
一個縣市只抓一次，`--refresh` 才重抓。

用法（系統 Python 或 QGIS python 皆可）：
    python -X utf8 scripts\\tdx_road.py fetch --county 臺南市
    python -X utf8 scripts\\tdx_road.py near --joined outputs\\<案>\\cadastre\\基地.shp [--dist 30]
"""
from __future__ import annotations

import gzip
import io
import json
import os
import sys
import urllib.parse
import urllib.request
from datetime import date
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
CACHE_DIR = REPO / "道路路網_TDX"
TOKEN_URL = "https://tdx.transportdata.tw/auth/realms/TDXConnect/protocol/openid-connect/token"
API = "https://tdx.transportdata.tw/api/basic/V3/Map/Road/Network/City/{city}"
UA = "land-evaluate-pipeline/1.0"

COUNTY_TO_CITY = {
    "臺北市": "Taipei", "新北市": "NewTaipei", "桃園市": "Taoyuan", "臺中市": "Taichung",
    "臺南市": "Tainan", "高雄市": "Kaohsiung", "基隆市": "Keelung", "新竹市": "Hsinchu",
    "新竹縣": "HsinchuCounty", "苗栗縣": "MiaoliCounty", "彰化縣": "ChanghuaCounty",
    "南投縣": "NantouCounty", "雲林縣": "YunlinCounty", "嘉義縣": "ChiayiCounty",
    "嘉義市": "Chiayi", "屏東縣": "PingtungCounty", "宜蘭縣": "YilanCounty",
    "花蓮縣": "HualienCounty", "臺東縣": "TaitungCounty", "金門縣": "KinmenCounty",
    "澎湖縣": "PenghuCounty", "連江縣": "LienchiangCounty",
}

# 道路等級排序（數字小＝等級高）。依 RoadClassName 關鍵字判，查不到者排最後。
CLASS_RANK = [("國道", 0), ("快速", 1), ("省道", 2), ("縣道", 3), ("鄉道", 4), ("區道", 4),
              ("市道", 4), ("產業道路", 6), ("農路", 6), ("林道", 6)]


def city_of(county: str) -> str:
    c = str(county or "").strip().replace("台", "臺")
    if c not in COUNTY_TO_CITY:
        raise SystemExit(f"TDX 道路路網：縣市「{county}」無對應代碼")
    return COUNTY_TO_CITY[c]


def class_rank(name: str) -> int:
    name = str(name or "")
    return next((r for k, r in CLASS_RANK if k in name), 9)


# ── 認證與下載 ───────────────────────────────────────────────────────────
def _cred(name: str) -> str:
    v = os.environ.get(name, "")
    if v:
        return v
    try:                                   # 剛設定、本行程環境尚未帶入時讀登錄檔
        import winreg
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, "Environment") as k:
            return str(winreg.QueryValueEx(k, name)[0])
    except Exception:
        return ""


def _token() -> str:
    cid, sec = _cred("TDX_CLIENT_ID"), _cred("TDX_CLIENT_SECRET")
    if not (cid and sec):
        return ""
    body = urllib.parse.urlencode({"grant_type": "client_credentials",
                                   "client_id": cid, "client_secret": sec}).encode()
    req = urllib.request.Request(TOKEN_URL, data=body, headers={
        "Content-Type": "application/x-www-form-urlencoded", "User-Agent": UA})
    with urllib.request.urlopen(req, timeout=30) as r:
        return json.loads(r.read().decode("utf-8"))["access_token"]


# ★2026-12-01 實測：不帶 $top 整個縣市回空內容（[] 或 0 bytes）；$skip 分頁無效（任何 skip 都回 []）；
#   GEOJSON 格式把屬性包在 properties.model 底下。→ 一律 JSON 格式、單次給足 $top，自行轉 GeoJSON。
#   臺南市 5,740 筆（全為省道：快速公路＋一般道路；本路網不含縣道、鄉道）。
TOP = 200000


def _get(url: str, token: str, retries: int = 4) -> tuple[bytes, dict]:
    """GET；429（會員每分鐘 5 次、不登入每日 20 次）依 Retry-After 等待重試。"""
    import time
    import urllib.error
    h = {"Accept-Encoding": "gzip", "User-Agent": UA}
    if token:
        h["Authorization"] = f"Bearer {token}"
    for i in range(retries + 1):
        try:
            with urllib.request.urlopen(urllib.request.Request(url, headers=h), timeout=300) as r:
                raw = r.read()
                if r.headers.get("Content-Encoding") == "gzip":
                    raw = gzip.decompress(raw)
                return raw, dict(r.headers)
        except urllib.error.HTTPError as e:
            if e.code != 429 or i == retries or e.headers.get("X-RateLimit-Remaining-Day") == "0":
                raise
            time.sleep(int(e.headers.get("Retry-After") or 15) + 1)
    raise RuntimeError("unreachable")


def fetch_city(city: str, refresh: bool = False) -> Path:
    """下載（或取用快取）縣市道路路網 → GeoJSON 路徑。失敗拋例外，不留半份快取。"""
    CACHE_DIR.mkdir(exist_ok=True)
    out = CACHE_DIR / f"{city}.geojson"
    if out.exists() and not refresh:
        return out
    from shapely import wkt
    from shapely.geometry import mapping
    token = _token()
    q = {"$format": "JSON", "$top": str(TOP)}
    raw, hdr = _get(API.format(city=city) + "?" + urllib.parse.urlencode(q), token)
    rows = json.loads(raw.decode("utf-8")) if raw.strip() else []
    if len(rows) >= TOP:
        raise RuntimeError(f"TDX {city} 回傳筆數達上限 {TOP}，可能未取完，請加大 TOP")
    feats = [{"type": "Feature", "geometry": mapping(wkt.loads(r["Geometry"])),
              "properties": {k: v for k, v in r.items() if k != "Geometry"}}
             for r in rows if r.get("Geometry")]
    print(f"  TDX {city}：{len(feats)} 筆", file=sys.stderr)
    data = {"type": "FeatureCollection", "features": feats}
    if not feats:
        raise RuntimeError(f"TDX 回傳無道路資料（{city}）；剩餘額度 "
                           f"{hdr.get('X-RateLimit-Remaining-Day') or hdr.get('X-RateLimit-Remaining-Minute', '?')}")
    tmp = out.with_suffix(".geojson.tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
    tmp.replace(out)
    info = sorted({str(f["properties"].get("InfoDate", ""))[:10] for f in feats if f.get("properties")})
    (CACHE_DIR / f"{city}.版本.txt").write_text(
        f"來源：TDX /V3/Map/Road/Network/City/{city}\n取得日：{date.today()}\n"
        f"筆數：{len(feats)}\n資料產製日：{(min(i for i in info if i) + ' ～ ' + max(i for i in info if i)) if any(info) else '未載'}\n"
        f"認證：{'會員金鑰' if token else '不登入'}\n", encoding="utf-8")
    return out


def load_city(city: str, refresh: bool = False):
    import geopandas as gpd
    g = gpd.read_file(fetch_city(city, refresh))
    if g.crs is None:
        g = g.set_crs(4326)
    return g.to_crs(3826)


# ── 鄰接判定 ─────────────────────────────────────────────────────────────
def nearest_by_block(site_geom, roads, dist_m: float = 30.0) -> list[dict]:
    """基地每一塊 → dist_m 內等級最高（同級取最近）的道路。純幾何，可單測。

    roads：EPSG:3826 GeoDataFrame，需有 RoadClassName／RoadName 欄。
    回 [{"塊": i, "面積_m2", "道路等級", "路名", "距離_m"}]；dist_m 內無道路者道路等級為「無」。"""
    parts = list(site_geom.geoms) if hasattr(site_geom, "geoms") else [site_geom]
    parts = sorted((p for p in parts if not p.is_empty), key=lambda p: -p.area)
    sidx = roads.sindex
    out = []
    for i, p in enumerate(parts, 1):
        cand = roads.iloc[list(sidx.query(p.buffer(dist_m), predicate="intersects"))]
        best = None
        for _, r in cand.iterrows():
            d = float(p.distance(r.geometry))
            if d > dist_m:
                continue
            k = (class_rank(r.get("RoadClassName")), d)
            if best is None or k < best[0]:
                best = (k, r, d)
        if best:
            _, r, d = best
            out.append({"塊": i, "面積_m2": round(p.area, 1), "道路等級": str(r.get("RoadClassName") or ""),
                        "路名": str(r.get("RoadName") or ""), "距離_m": round(d, 1)})
        else:
            out.append({"塊": i, "面積_m2": round(p.area, 1), "道路等級": "無", "路名": "", "距離_m": None})
    return out


def summarize(blocks: list[dict]) -> dict:
    """逐塊結果 → 案場一列：最高等級道路（全案）＋未鄰接道路塊數。"""
    hit = [b for b in blocks if b["道路等級"] != "無"]
    if not hit:
        return {"鄰接最高等級道路": "", "道路等級": "無", "道路距離_m": None,
                "未鄰接TDX道路塊數": len(blocks)}
    b = min(hit, key=lambda x: (class_rank(x["道路等級"]), x["距離_m"]))
    return {"鄰接最高等級道路": b["路名"], "道路等級": b["道路等級"], "道路距離_m": b["距離_m"],
            "未鄰接TDX道路塊數": len(blocks) - len(hit)}


def main(argv=None) -> int:
    import argparse
    ap = argparse.ArgumentParser(description="TDX 道路路網")
    sp = ap.add_subparsers(dest="cmd", required=True)
    f = sp.add_parser("fetch"); f.add_argument("--county", required=True); f.add_argument("--refresh", action="store_true")
    n = sp.add_parser("near"); n.add_argument("--joined", required=True); n.add_argument("--dist", type=float, default=30.0)
    n.add_argument("--county", help="預設取基地 shp 縣市欄")
    a = ap.parse_args(argv)
    if a.cmd == "fetch":
        p = fetch_city(city_of(a.county), a.refresh)
        print(p); print((p.with_suffix("").with_suffix(".版本.txt")).read_text(encoding="utf-8")
                        if p.with_name(p.stem + ".版本.txt").exists() else "")
        return 0
    import geopandas as gpd
    from shapely.ops import unary_union
    base = gpd.read_file(a.joined).to_crs(3826)
    county = a.county or str(base.iloc[0].get("縣市") or "")
    roads = load_city(city_of(county))
    blocks = nearest_by_block(unary_union(base.geometry), roads, a.dist)
    for b in blocks:
        print(f"  第{b['塊']}塊（{b['面積_m2']:,.0f} ㎡）：{b['道路等級']} {b['路名']} "
              f"{'' if b['距離_m'] is None else str(b['距離_m']) + ' m'}")
    print("全案：", summarize(blocks))
    return 0


if __name__ == "__main__":
    sys.exit(main())

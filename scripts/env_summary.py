# -*- coding: utf-8 -*-
"""環敏總表：合併「免查初篩」與「NGIS 套疊」（2026-12-02 使用者定案）。

為什麼要合：NGIS 54 圖層只涵蓋部分環敏項目——開發審議規範附表二之一的第一級 26 項中，
洪氾區一級管制區、活動斷層、重要文化景觀、重要史蹟、水下文化資產、水庫蓄水範圍、優良農地
7 項 NGIS 沒有圖層（知識庫 2026-12-02 對照）。只看 NGIS 會把「沒查」誤寫成「無涉及」。
單一窗口「應免查範圍」清單（env_prescreen.py）逐項給出 免查（＝依法不涉及）／應查，
應查項再用本機或 TGOS 圖資套疊；兩者合併後，每一項都有明確結論與後續動作。

輸入（outputs/<案>/）：環境敏感初篩.json（env_prescreen.py）、環敏NGIS.csv（ngis_sensitive.py）
輸出：環敏總表.csv（每個應免查項目一列）＋ 終端摘要。

綜合結論分類：
  依法免查            免查，且 NGIS 未命中
  ★免查但NGIS命中     真矛盾（eland 免查＝依法不涉及），以平台／正式查復為準，須查證
  涉及                應查，且初篩套疊有交集或 NGIS 命中
  初步未涉及          應查，初篩套疊無交集或依使用分區排除，NGIS 未命中——仍待單一窗口正式查詢
  須單一窗口查詢      應查，且初篩與 NGIS 都沒有可用圖資（查無圖資／須洽主管機關）
NGIS 命中但對不到任何清單項目者，另列在檔尾（分類「NGIS命中_未對應項目」）。

用法：python -X utf8 scripts\\env_summary.py --case <案名> [--stale-days 45]
"""
from __future__ import annotations

import argparse
import csv
import datetime
import io
import json
import os
import re
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
EXEMPT_JSON = REPO / "config" / "環敏應免查範圍.json"
OUT_NAME = "環敏總表.csv"
COLS = ["級別", "題號", "子項", "應免查", "初篩", "NGIS圖層", "NGIS重疊_m2", "NGIS占基地_pct",
        "綜合結論", "查復機關"]


def _pre(f: dict) -> str:
    """env_prescreen 的 action → 初篩分類（與 env_prescreen.reconcile 一致）。"""
    if (f.get("eland_status") or "") == "免查":
        return "依法免查"
    act = str(f.get("action") or "")
    if "有交集" in act:
        return "有交集"
    if "無交集" in act or "初步排除" in act:
        return "無交集"
    if "錯誤" in act:
        return "套疊錯誤"
    return "無圖資"


def ngis_keyword(name: str) -> str:
    """「2-01-2地質敏感區-山崩與地滑」→「山崩與地滑」；「1-07自然保留區」→「自然保留區」。"""
    s = re.sub(r"^\d+(?:-\d+)+", "", name.strip())        # 1-23-1-1國有林事業區 → 國有林事業區
    s = re.sub(r"\d{6,}$", "", s).strip()          # 尾碼版次（如 1140603）
    return s.split("-")[-1].strip() if "-" in s else s


def _norm(s: str) -> str:
    return re.sub(r"[（）()\s、，]", "", s or "").replace("臺", "台")


def match(findings: list, level: str, kw: str):
    """NGIS 圖層 → 應免查項目。先比子項名、再比無子項的題目；級別須相同。對不上回 None（不猜）。"""
    k = _norm(kw)
    if not k:
        return None
    same = [f for f in findings if (f.get("level") or "").endswith(level)] or findings
    for f in same:
        sub = _norm(f.get("sub_name"))
        if sub and (k in sub or sub in k):
            return f
    for f in same:
        if not f.get("sub_name") and k in _norm(f.get("question")):
            return f
    return None


CONSOLIDATION_SHP = REPO / "農地重劃區" / "20230505農地重劃區.shp"


def base_in_sfa(case_dir: Path):
    """優良農地判定（2026-12-03 使用者定案）：基地任一宗地屬非都市土地特定農業區 → True（涉及）。
    否則若有一般農業區宗地位於農地重劃區 → "函詢"（已辦竣重劃者另提示函詢）；其餘 False。讀不到回 None。
    ⚠ 與全國區域計畫原文不完全一致（優良農地＝符合特定農業區劃定原則、由農業主管機關確認），
      交付仍以農業主管機關查詢回復為準；判準登記於衍古 _判準登記表。"""
    shp = case_dir / "cadastre" / "基地.shp"
    if not shp.exists():
        return None
    try:
        import geopandas as gpd  # noqa: PLC0415
        df = gpd.read_file(shp)
    except Exception:  # noqa: BLE001
        return None
    if "使分" not in df.columns:
        return None
    zone = df["使分"].astype(str)
    if zone.str.contains("特定農業").any():
        return True
    gen = df[zone.str.contains("一般農業")]
    if not gen.empty and CONSOLIDATION_SHP.exists():
        try:
            cz = gpd.read_file(CONSOLIDATION_SHP, bbox=tuple(gen.total_bounds))
            cz = cz.set_crs(3826) if cz.crs is None else cz.to_crs(gen.crs or 3826)
            if not cz.empty and cz.intersects(gen.union_all()).any():
                return "函詢"
        except Exception:  # noqa: BLE001
            return "函詢"
    return False


def conclude(pre: str, hit: bool) -> str:
    if pre == "依法免查":
        return "★免查但NGIS命中" if hit else "依法免查"
    if hit or pre in ("有交集", "使用分區判定屬於"):
        return "涉及"
    if pre in ("無交集", "NGIS有圖層未命中", "使用分區判定不屬於"):
        return "初步未涉及"
    return "須單一窗口查詢"


def dedupe(findings: list) -> list:
    """同級別同子項只留第一筆。skill env-sensitivity-check 的「缺項補充」（森林系 23、優良農地、莫拉克）
    是當年 PDF 解析漏掉 23-1 等子號時補的、一律應查，附在 PDF 項目之後；PDF 解析修好後兩者並存，
    須以 PDF（官方應免查）為準（2026-12-02 龍崎案：PDF 判大專院校實驗林地免查、補充項卻判應查）。"""
    seen, out = set(), []
    for f in findings:
        k = (f.get("level"), _norm(f.get("sub_name") or f.get("question")))
        if k in seen:
            continue
        seen.add(k)
        out.append(f)
    return out


LAYER_CACHE = "環敏NGIS_圖層清單.json"


def ngis_layer_names(case_dir: Path, refresh: bool = False) -> list[tuple[str, str]] | None:
    """NGIS 一／二級圖層清單 [(級別, 圖層名)]。線上取得並存案件層快取（可重現）；失敗回 None。"""
    cache = case_dir / LAYER_CACHE
    if cache.exists() and not refresh:
        return [tuple(x) for x in json.loads(cache.read_text(encoding="utf-8"))]
    try:
        sys.path.insert(0, str(REPO / "scripts"))
        from config_loader import skill_path              # noqa: PLC0415
        sys.path.insert(0, str(skill_path("ngis-sensitive", "scripts")))
        import ngis                                       # noqa: PLC0415
        tok = ngis.fetch_token()
        out = [(lv, name) for lv in ("一級", "二級") for _, name in ngis.list_layers(tok, lv)]
    except Exception as e:  # noqa: BLE001
        print(f"[env_summary] ⚠ 取不到 NGIS 圖層清單（{type(e).__name__}: {e}），"
              "「應查且初篩無圖資」者一律列須單一窗口查詢")
        return None
    cache.write_text(json.dumps(out, ensure_ascii=False), encoding="utf-8")
    return out


def summarize(case_dir: Path, layers: list | None = None) -> list[dict]:
    pj, nc = case_dir / "環境敏感初篩.json", case_dir / "環敏NGIS.csv"
    if not pj.exists():
        raise SystemExit(f"[env_summary] 缺 {pj.name}，先跑 env_prescreen.py --case {case_dir.name}")
    findings = dedupe(json.loads(pj.read_text(encoding="utf-8")).get("findings") or [])
    hits = {}
    unmatched = []
    if nc.exists():
        with io.open(nc, encoding="utf-8-sig") as fh:
            for r in csv.DictReader(fh):
                if (r.get("案場") or "全案") != "全案":
                    continue
                lvl = "一級" if str(r.get("級別", "")).startswith("一") else "二級"
                f = match(findings, lvl, ngis_keyword(r.get("圖層名稱", "")))
                area = float(r.get("重疊面積_m2") or 0)
                pct = float(r.get("佔基地_pct") or 0)
                if f is None:
                    unmatched.append((r.get("級別"), r.get("圖層名稱"), area, pct))
                    continue
                h = hits.setdefault(id(f), {"名稱": set(), "m2": 0.0, "pct": 0.0})
                h["名稱"].add(r.get("圖層名稱", ""))
                h["m2"] += area
                h["pct"] += pct
    else:
        print(f"[env_summary] ⚠ 缺 {nc.name}（ngis_sensitive.py 未跑），NGIS 欄留空")
    # NGIS 有對應圖層（查了、未命中）的項目：初篩沒圖資也能判「初步未涉及」
    covered = set()
    for lv, name in layers or []:
        f = match(findings, lv, ngis_keyword(name))
        if f is not None:
            covered.add(id(f))
    sfa = base_in_sfa(case_dir)
    rows = []
    for f in findings:
        pre = _pre(f)
        h = hits.get(id(f))
        if pre in ("無圖資", "套疊錯誤") and not h and id(f) in covered:
            pre = "NGIS有圖層未命中"
        # 優良農地＝特定農業區（2026-12-03 使用者定案）：無圖資，改以基地使用分區判定
        if (f.get("sub_name") or "") == "優良農地" and sfa is not None:
            pre = ("使用分區判定屬於" if sfa is True else
                   "無圖資" if sfa == "函詢" else "使用分區判定不屬於")
            if sfa == "函詢":
                f = {**f, "authority": "一般農業區位於農地重劃區，請函詢農業主管機關是否屬優良農地"}
        rows.append({
            "級別": f.get("level"), "題號": f.get("item_no"), "子項": f.get("sub_name") or "",
            "應免查": f.get("eland_status"), "初篩": pre,
            "NGIS圖層": "、".join(sorted(h["名稱"])) if h else "",
            "NGIS重疊_m2": round(h["m2"], 2) if h else "",
            "NGIS占基地_pct": round(min(h["pct"], 100.0), 2) if h else "",
            "綜合結論": conclude(pre, bool(h)), "查復機關": f.get("authority") or ""})
    for lvl, name, area, pct in unmatched:
        rows.append({"級別": lvl, "題號": "", "子項": name, "應免查": "", "初篩": "",
                     "NGIS圖層": name, "NGIS重疊_m2": round(area, 2), "NGIS占基地_pct": round(pct, 2),
                     "綜合結論": "NGIS命中_未對應項目", "查復機關": ""})
    return rows


def exempt_age_days(path: Path = EXEMPT_JSON) -> int | None:
    if not path.exists():
        return None
    return (datetime.date.today() - datetime.date.fromtimestamp(os.path.getmtime(path))).days


def main():
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--case", required=True)
    ap.add_argument("--stale-days", type=int, default=45, help="應免查範圍清單逾此天數未更新即警告")
    ap.add_argument("--refresh-layers", action="store_true", help="重抓 NGIS 圖層清單（預設用案件層快取）")
    a = ap.parse_args()
    case_dir = REPO / "outputs" / a.case
    rows = summarize(case_dir, ngis_layer_names(case_dir, a.refresh_layers))
    with io.open(case_dir / OUT_NAME, "w", encoding="utf-8-sig", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=COLS)
        w.writeheader()
        w.writerows(rows)
    cnt = {}
    for r in rows:
        cnt[r["綜合結論"]] = cnt.get(r["綜合結論"], 0) + 1
    print("[env_summary] " + "、".join(f"{k} {v}" for k, v in cnt.items()))
    for r in rows:
        if r["綜合結論"] in ("涉及", "★免查但NGIS命中", "須單一窗口查詢", "NGIS命中_未對應項目"):
            extra = f"（NGIS {r['NGIS重疊_m2']} ㎡，{r['NGIS占基地_pct']}%）" if r["NGIS圖層"] else ""
            print(f"    {r['綜合結論']}：{r['級別']} {r['子項'] or r['題號']}{extra}"
                  f"{('；查復機關 ' + r['查復機關']) if r['查復機關'] else ''}")
    age = exempt_age_days()
    if age is None:
        print("[env_summary] ⚠ 找不到應免查範圍清單（config/環敏應免查範圍.json），初篩可能回退線上")
    elif age > a.stale_days:
        print(f"[env_summary] ⚠ 應免查範圍清單已 {age} 天未更新，請跑 update_exempt.py --download")
    print("[env_summary] 口徑：初步評估；依法免查＝依法不涉及，初步未涉及與須單一窗口查詢皆待正式查詢確認。")
    print(f"→ {case_dir / OUT_NAME}")
    return 1 if cnt.get("★免查但NGIS命中") else 0


if __name__ == "__main__":
    sys.exit(main())

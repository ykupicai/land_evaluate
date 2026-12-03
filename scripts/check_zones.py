# -*- coding: utf-8 -*-
"""禁止事由檢核引擎（YAML 驅動）— 評估「第0步」的機械化

★ 案件成果沉澱機制（2026-07-29 建立）：
  以前每個案子手寫一支 `_check_xxx.py`（安南案的 _check_tuzichang / _check_breed），
  法條清單存在寫的人腦中，漏了就漏了（養殖漁業生產區實錯）。
  現在：**清單寫在 config/檢核清單/*.yaml**，本引擎逐項執行——
  換用途只寫 YAML 不寫碼；新案發現的新條款／新圖層，加進 YAML 即成為所有後案的資產。

用法（系統 Python 即可，不需 QGIS）：
  python scripts/check_zones.py --joined <面積join.shp> \
      --checklist 土資場_臺南市 _共通_農業用地變更 \
      [--sites <臨路評估/sites.shp>] [--out <案件資料夾>]

YAML 項目類型：
  overlay      圖層套疊（觸及→依「級別」判 ╳/△），逐案場輸出面積與佔比
  distance     距離門檻（「距離_m」內有無圖徵）
  area         面積門檻（非山坡地/山坡地雙門檻，山坡地屬性由「山坡地圖層」套疊判定）
  attribute    屬性檢核（基地 shp 某欄位含某值，例：使分＝特定農業區）
  settlement   十戶以上村莊或聚落（門牌坐標開放資料聚類實算，見 settlement_check.py）
  api_distance 國土測繪中心環域 API（醫療／文教／鄰避設施，見 nlsc_facility.py）
  inquiry      圖資查不到、必須函詢（明列機關，輸出到「須函詢」清單——不臆測）
  note         純敘述提醒（無圖資可套疊，判斷已寫在備註裡，如時程約束、程序要件）
  osm_distance OSM Overpass 單類別距離查詢（目前僅「營區」）。判定恆為須函詢，
               OSM 結果只附參考距離，不可取代官方確認（見 osm_sensitive_poi.py）

適用與否（見 applicability()）：清單 YAML 有「適用條件」用它，否則依「規則編號」讀規則庫的
觸發條件結構（config/規則庫快取/觸發條件結構.json，sync_rule_library.py 同步）。條件不成立 →
判「不適用」，不計入 △／╳；規則庫的「須人工判斷」只當提醒附在該項，不改變判定（2026-12-02 使用者定案）。
辦理路徑由清單檔頭「申請方向」＋基地面積比 LUR-011 規模門檻算出（case_profile）。

引擎內建的教訓（皆本專案實錯）：
  ・逐圖層印**檔案日期**，逾「陳舊警告_年」（預設 3 年）即警告
    →「圖資一律確認版本年度」：安南案用 2016 年舊檔把「100%涉及」判成「未涉及」
  ・無 .prj 時假定 CRS 前先驗 bounds 落在台灣本島 TWD97 TM2 範圍，不符即硬停
  ・編碼自動嘗試 utf-8 / big5 / cp950（BREED47 舊檔是 UTF-8、114 年版是 Big5）
"""
from __future__ import annotations

import argparse
import datetime
import io
import json
import os
import re
import sys

import geopandas as gpd
import yaml
from config_loader import resource_path

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))  # settlement_check / nlsc_facility
CFG_DIR = os.path.join(REPO, "config", "檢核清單")
TWD97_BOUNDS = (60_000, 2_400_000, 420_000, 2_900_000)  # 台灣本島 TM2 粗略範圍

# ★ 法令檢核規則庫已知缺口（2026-08-06 建）：v9 草稿本身載明還缺這幾類，若案子
#   剛好用到，規則庫查不到不代表真的沒有規定——只是還沒建表，須另行查證原始法規。
#   補進規則庫後從這裡刪除該項。
RULEBASE_KNOWN_GAPS = [
    # 2026-11-12：水保法§12（SWC-012）、高雄細則附表一（KCG-18）已由知識庫補入並核對，自此移除。
    "縣市自訂可擴充層（各縣市地方自治條例／審查要點；已建：臺南市土資場 TNN-CDW、臺南市都計"
    "保護區農業區審查要點 TNN-UPA、臺南市委任區公所 LOCAL-TNN-001、屏東縣交通用地 PTH-TRA。"
    "**他縣市規定不可沿用這幾筆**）",
]
# 2026-08-07 移除「農業設施容許使用審查辦法」一項：規則庫 v9d 已建入 AGF-001~005
#   （M0020022 §6/§7/§12/§13附表一農糧產品加工室/§4§5），該缺口已填。
# ⚠ 另有兩筆「已建但核對狀態未達權威」，不列為缺口但引用前要注意（詳規則庫導讀）：
#   AGF-FN01（農糧字第1021046207號函，無公開全文）、
#   LOCAL-TNN-001（府農務字第1130169295B號公告，PDF 連結已 HTTP 410）。


def _county_variants(name: str) -> list[str]:
    out = [name]
    if "臺" in name:
        out.append(name.replace("臺", "台"))
    if "台" in name:
        out.append(name.replace("台", "臺"))
    return out


def _resolve_paths(item: dict, county: str) -> list[str]:
    raw = item.get("圖層") or []
    if isinstance(raw, str):
        raw = [raw]
    got = []
    for tmpl in raw:
        # @breed_shp 等資源鍵共用 paths.yaml；既有相對/絕對圖層路徑仍照常接受。
        if tmpl.startswith('@'):
            tmpl = str(resource_path(tmpl[1:], repo_root=REPO))
        cands = ([tmpl.format(county=c) for c in _county_variants(county)]
                 if "{county}" in tmpl else [tmpl])
        for p in cands:
            full = p if os.path.isabs(p) or p.startswith("\\\\") \
                else os.path.join(REPO, p)
            if os.path.exists(full) and full not in got:
                got.append(full)
    return got


def _load_layer(path: str, item: dict, log: list) -> gpd.GeoDataFrame | None:
    encs = [item.get("編碼"), "utf-8", "big5", "cp950", None]
    g = None
    for enc in encs:
        try:
            g = gpd.read_file(path, engine="pyogrio",
                              **({"encoding": enc} if enc else {}))
            break
        except Exception:  # noqa: BLE001
            continue
    if g is None:
        log.append(f"    ⚠ 讀取失敗：{path}")
        return None
    # 圖資版本教訓：逐層印檔案日期，過舊即警告
    mtime = datetime.date.fromtimestamp(os.path.getmtime(path))
    age_y = (datetime.date.today() - mtime).days / 365.25
    warn_y = float(item.get("陳舊警告_年", 3))
    stale = f"　⚠ 已逾 {warn_y:.0f} 年，確認是否有新版！" if age_y > warn_y else ""
    log.append(f"    圖資：{os.path.basename(path)}（{mtime}）{stale}")
    if g.crs is None:
        assume = item.get("無prj假定", 3826)
        b = g.total_bounds
        if not (TWD97_BOUNDS[0] <= b[0] and b[2] <= TWD97_BOUNDS[2]
                and TWD97_BOUNDS[1] <= b[1] and b[3] <= TWD97_BOUNDS[3]):
            log.append(f"    ✗ 無 .prj 且 bounds 不像 TWD97 TM2（{b}）——"
                       f"不得假定 EPSG:{assume}，本項改列須人工確認")
            return None
        g = g.set_crs(assume)
        log.append(f"    無 .prj → bounds 驗證後假定 EPSG:{assume}")
    elif g.crs.to_epsg() != 3826:
        g = g.to_crs(3826)
    return g


def _per_site(sites, geom_fn) -> list[str]:
    out = []
    if sites is None:
        return out
    for _, s in sites.iterrows():
        out.append(geom_fn(s["site_id"], s.geometry))
    return out


# ★ 「反向」門檻方向的關鍵字提示（2026-08-06 建）——只是提示，不是判定，因為龍崎案
#   曾經 YAML 已寫 反向:true 但引擎忽略、又曾在別處忘了寫。條號/備註含這些字樣時，
#   跟目前的 反向 設定對照一下，兜不起來就在 log 印一行提醒人工核對。
_CEILING_HINTS = ("以上應", "以上者", "以上實施", "累積")   # 逾門檻才觸發 → 該是 反向:true
_FLOOR_HINTS = ("不得少於", "下限", "至少", "不得低於")     # 達門檻才符合 → 該是 反向:false/省略


def _reverse_hint(item, rev, log):
    text = f"{item.get('條號', '')} {item.get('備註', '')}"
    ceiling = any(k in text for k in _CEILING_HINTS)
    floor = any(k in text for k in _FLOOR_HINTS)
    if ceiling and not rev:
        log.append("    ⚠ 條號/備註含「逾門檻觸發」字樣但 反向 未設為 true，"
                    "請核對此項是否該用 反向:true（例：環評40公頃以上）")
    elif floor and rev:
        log.append("    ⚠ 條號/備註含「下限/不得少於」字樣但 反向 設為 true，"
                    "請核對此項門檻方向是否設反了")


# ★ 基地相連性（2026-11 審查：65 筆分 35 塊、最大塊僅 4.52 公頃仍被判符合 10 公頃）
#   面積下限型門檻（管制規則§52-1、總編§14）要看「相連」的申請範圍，不是合計。
CONTIG_TOL_M = 0.5       # 視為相連的容差（髮絲縫）
CONTIG_REF_TOL_M = 15.0  # 參考：容差 15 m 的塊數（同一開發、內部路水）


RULE_ID_RE = re.compile(r"^[A-Z][A-Z0-9]*-(?=[A-Z0-9-]*\d)[A-Z0-9]+(-[A-Z0-9]+)*$")  # 第一個連字號後須含數字（與知識庫盤點一致）


def normalize_rule_ids(v) -> list[str]:
    """YAML「規則編號」欄（字串或清單，選填）→ 去重清單。格式不符者拋錯。

    格式＝法令檢核規則庫 rule_id，如 AGR-005、GEN-014、SP01-01B、LOCAL-TNN-001。
    純函式，可單測。
    """
    if v is None or v == "" or v == []:
        return []
    items = v if isinstance(v, (list, tuple)) else re.split(r"[,，、\s]+", str(v))
    out = []
    for s in items:
        s = str(s).strip()
        if not s:
            continue
        if not RULE_ID_RE.match(s):
            raise ValueError(f"規則編號格式不符：{s!r}（應如 AGR-005、SP01-01B）")
        if s not in out:
            out.append(s)
    return out


RULE_LIB_CSV = os.path.join(REPO, "config", "規則庫快取", "法令檢核規則庫.csv")


def load_rule_library(path: str = RULE_LIB_CSV) -> dict:
    """規則庫快取 → {rule_id: {"法規","法規代碼","現行版本","條號","核對狀態"[,"核對日期","文中版本日"]}}。
    「核對日期」「文中版本日」是共用規則庫的結構化欄位，**快取有這兩欄才帶入**（沒有＝規則庫尚未加欄）。
    讀不到回空 dict（不阻斷檢核）。"""
    import csv
    try:
        with open(path, encoding="utf-8-sig", newline="") as fh:
            rd = csv.DictReader(fh)
            keys = ["法規", "法規代碼", "現行版本", "條號", "核對狀態"] + \
                   [k for k in STRUCT_DATE_COLS if k in (rd.fieldnames or [])]
            return {row["rule_id"]: {k: (row.get(k) or "").strip() for k in keys}
                    for row in rd if row.get("rule_id")}
    except OSError:
        return {}


STRUCT_DATE_COLS = ("核對日期", "文中版本日")


def cache_version(path=None) -> str:
    """規則庫快取版本：取 `.版本.txt`（sync_rule_library 寫入）的同步時間、MD5、規則數；讀不到回空字串。"""
    p = path or os.path.join(os.path.dirname(str(RULE_LIB_CSV)), ".版本.txt")
    try:
        with io.open(p, encoding="utf-8") as fh:
            kv = dict(ln.strip().split("：", 1) for ln in fh if "：" in ln)
    except OSError:
        return ""
    parts = [f"同步 {kv['同步時間']}" if kv.get("同步時間") else "",
             f"MD5 {kv['MD5']}" if kv.get("MD5") else "",
             f"{kv['規則數']} 條" if kv.get("規則數") else ""]
    return "／".join(x for x in parts if x)


_ROC_DATE = re.compile(r"(?<!\d)(1\d{2})[.\-/](\d{1,2})[.\-/](\d{1,2})(?!\d)")
_AD_DATE = re.compile(r"(?<![\d.\-/])(20\d{2})(?:[.\-/](\d{1,2})[.\-/](\d{1,2})|年(\d{1,2})月(\d{1,2})日)(?![\d.\-/])")
_SEG_END = re.compile(r"[，,；;）)。\n]")
_CHECK_WORD = re.compile(r"核對|逐點核|逐字|逐條|抄錄|查核|校對|覆核|重讀相符")


def check_date(st: str) -> str:
    """核對狀態文字 → **建議**核對日期（YYYY-MM-DD）或「未載」（Codex 第三輪 N6）。
    ⚠ 2026-12-01 起不參與檢核，只用於產生共用規則庫「核對日期」欄的一次性轉換建議清單
    （scripts/rule_date_suggest.py），建議值須經使用者確認才寫入規則庫。

    文字須含核對動作字（已核對／逐點核／逐字／抄錄…），否則一律未載。候選＝西元日期，排除：
    標為版本者（緊前「版／版本」或緊後「版」，例「原文版本2025-01-01」「依 2025-01-01 版原文」）、
    無效日曆日、前後接數字（12026-01-01）。民國日期多半是所依原文的版本日，一律不當核對日期。
    多個合格日期取最晚者（後補的覆核日）；沒有合格者標「未載」（寧可未載，不可填錯）。
    ⚠ 規則庫實際寫法常把日期放在獨立分句（「原文逐點抄錄，2026-07-29；」），故不要求同分句。

    2026-12-01 Codex 第四輪 R4-3／R4-4 補強：
      ‧ 否定說法（未核對、尚未核對、待覆核…）不算核對動作；
      ‧ 排除非核對日期：緊前「版本／修正日期／公布／發布／生效／提供／收到」（可帶冒號），或緊後接
        「版／提供／收到／公布／發布／修正／生效」；
      ‧ 同分句有核對動作字的日期優先，沒有才退而取其他合格日期；
      ‧ 連寫區間「2026-08-06/08-07」展開為兩個日期（取較晚者）。"""
    import datetime as _dt
    st = re.sub(r"(20\d{2})([.\-/])(\d{1,2})\2(\d{1,2})/(\d{1,2})\2(\d{1,2})(?!\d)",
                r"\1\2\3\2\4、\1\2\5\2\6", st)
    positive = re.sub(r"(尚未|未|待|仍須|須)(核對|覆核|查核|校對)", "", st)
    if not _CHECK_WORD.search(positive):
        return "未載"
    strong, weak = [], []
    for m in _AD_DATE.finditer(st):
        y = int(m[1]); mo = int(m[2] or m[4]); d = int(m[3] or m[5])
        try:
            dt = _dt.date(y, mo, d)
        except ValueError:
            continue
        start = max((x.end() for x in _SEG_END.finditer(st, 0, m.start())), default=0)
        nxt = _SEG_END.search(st, m.end())
        before, after = st[start:m.start()], st[m.end():nxt.start() if nxt else len(st)]
        if re.search(r"(版本?|修正(日期)?|公布(日期)?|發布(日期)?|生效(日期)?|提供|收到)\s*[:：]?\s*$", before) \
                or re.match(r"\s*(版|提供|收到|公布|發布|修正|生效)", after):
            continue
        seg = re.sub(r"(尚未|未|待|仍須|須)(核對|覆核|查核|校對)", "", before + after)
        (strong if _CHECK_WORD.search(seg) else weak).append(dt)
    found = strong or weak
    return max(found).isoformat() if found else "未載"


def source_trace(info: dict) -> dict:
    """由規則庫欄位推出可追溯資訊（純函式）：
    官方網址——只對全國法規資料庫 pcode（1 英文＋7 數字）產生，其他代碼（FL／GL 等）分屬內政部、
    農業部、縣市法規系統，無法由代碼唯一決定，留空並以「官方來源」文字為準；
    官方來源——核對狀態括號內的說明；核對日期——其中第一個西元日期，查無標「未載」；
    文中版本日——第一個民國日期（通常是所依原文的版本，不當成核對日期）。
    ⚠ 規則庫本身沒有結構化網址與核對日期欄（由共用 repo Ykupic_ontology 維護），這裡只是從文字擷取。"""
    st = info.get("核對狀態", "")
    code = info.get("法規代碼", "")
    url = f"https://law.moj.gov.tw/LawClass/LawAll.aspx?pcode={code}" if re.fullmatch(r"[A-Z]\d{7}", code) else ""
    m = re.search(r"[（(](.+)[）)]", st)
    return {"官方網址": url, "官方來源": (m[1] if m else "").strip()[:80],
            "核對日期": structured_date(info), "文中版本日": info.get("文中版本日", "")}


def structured_date(info: dict) -> str:
    """核對日期**只讀規則庫的結構化欄位**，不從自由文字猜（2026-12-01 根因重新設計，
    見 docs/superpowers/specs/2026-12-01-複查根因重新設計.md）：
      欄位不存在 → 「未載（規則庫尚無結構化核對日期欄）」；空白 → 「未載」；
      不是有效的 YYYY-MM-DD → 「格式錯誤：<原值>」；否則原值。
    check_date() 只保留作一次性轉換的建議值工具，不參與檢核。"""
    import datetime as _dt
    if "核對日期" not in info:
        return "未載（規則庫尚無結構化核對日期欄）"
    v = str(info.get("核對日期") or "").strip()
    if not v:
        return "未載"
    try:
        if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", v):
            raise ValueError
        _dt.date.fromisoformat(v)
    except ValueError:
        return f"格式錯誤：{v}"
    return v


def rule_verification(rule_ids, lib: dict, version: str = "") -> list[dict]:
    """規則編號清單 → 各條的法規、現行版本、條號、核對狀態與來源追溯（純函式，可單測）。
    規則庫查無的編號標「規則庫查無」，不靜默略過。"""
    out = []
    for rid in rule_ids or []:
        info = lib.get(rid)
        out.append({"規則編號": rid, **info, **source_trace(info), "規則庫快取版本": version} if info
                   else {"規則編號": rid, "核對狀態": "規則庫查無", "規則庫快取版本": version})
    return out


def verification_report(results: list, lib: dict) -> list[str]:
    """逐項寫入 r["法源核對"]，回傳 TXT 用的段落（JSON 與 TXT 用同一份資料）。

    四類分開列（2026-12-01 Codex 複查：原本「規則庫查無」被當成有對應而漏報）：
    規則庫快取讀不到／無規則編號／編號查無／核對狀態不是「已核對」。"""
    ver = cache_version() if lib else ""
    lines = ["== 法源核對（規則編號對回規則庫快取）==",
             f"  規則庫快取版本：{ver or '未載（請跑 scripts/sync_rule_library.py）'}"]
    if not lib:
        lines.append(f"  ✖ 規則庫快取讀不到（{RULE_LIB_CSV}），本次全部項目法源核對狀態不明；"
                     "請先跑 scripts/sync_rule_library.py")
    no_id, not_found, unverified = [], [], []
    for r in results:
        if "規則編號" not in r:
            continue
        name = r.get("名稱", "?")
        r["法源核對"] = rule_verification(r.get("規則編號") or [], lib, ver) if lib else \
            [{"規則編號": x, "核對狀態": "規則庫快取讀不到"} for x in (r.get("規則編號") or [])]
        if not r["法源核對"]:
            no_id.append(name)
            lines.append(f"  ・{name}：未填規則編號")
            continue
        for v in r["法源核對"]:
            st = str(v.get("核對狀態") or "").strip()
            if st in ("規則庫查無", "規則庫快取讀不到"):
                not_found.append(f"{name}［{v['規則編號']}］")
            elif not st.startswith("已核對"):
                unverified.append(f"{name}［{v['規則編號']}］")
            lines.append(f"  ・{name}［{v['規則編號']}］{v.get('現行版本', '') or ''}："
                         f"{(st or '核對狀態空白')[:40]}"
                         + (f"（核對日期 {v['核對日期']}）" if v.get("核對日期") else "")
                         + (f" {v['官方網址']}" if v.get("官方網址") else ""))
    if no_id:
        lines.append(f"⚠ 法源核對：{len(no_id)} 項未填規則編號，法源版本與原文核對狀態不明，引用前須回官方原文確認")
    if not_found:
        lines.append(f"⚠ 法源核對：{len(not_found)} 個規則編號在規則庫查無：{not_found}")
    if unverified:
        lines.append(f"⚠ 法源核對：{len(unverified)} 個規則的核對狀態不是「已核對」：{unverified}")
    return lines


def contiguous_blocks(geom, tol: float = CONTIG_TOL_M) -> list[float]:
    """把（已 union 的）基地幾何拆成相連塊，回各塊面積（m²，由大到小）。

    tol＝兩塊距離不超過 tol 公尺即視為相連。純函式，可單測。
    """
    from shapely.ops import unary_union
    if geom is None or geom.is_empty:
        return []
    parts = list(geom.geoms) if hasattr(geom, "geoms") else [geom]
    parts = [p for p in parts if not p.is_empty]
    if len(parts) <= 1:
        return [float(parts[0].area)] if parts else []
    r = tol / 2.0
    merged = unary_union([p.buffer(r) for p in parts])
    comps = list(merged.geoms) if hasattr(merged, "geoms") else [merged]
    areas = [0.0] * len(comps)
    for p in parts:
        rp = p.representative_point()
        for i, c in enumerate(comps):
            if c.intersects(rp):
                areas[i] += float(p.area)
                break
    return sorted((a for a in areas if a > 0), reverse=True)


def judge_floor_area(total_m2: float, blocks: list[float], th_ha: float):
    """面積下限型判定。回 (狀態, 最大塊公頃)。
    狀態：'符合'／'不足'／'須確認'（合計達標但最大相連塊未達）。
    只有 1 塊（或無塊資料）時沿用合計，行為與修前相同。"""
    ha = total_m2 / 10000
    if len(blocks) <= 1:
        return ("符合" if ha >= th_ha else "不足"), ha
    mx = blocks[0] / 10000
    if mx >= th_ha:
        return "符合", mx
    if ha >= th_ha:
        return "須確認", mx
    return "不足", mx


def _field(gdf, cands):
    return next((f for f in cands if f in gdf.columns), None)


SLOPE_LAYER = r"環境敏感相關\第二級\2-06 山坡地 (1060531update)\BOUNDARY.shp"
CONSOLIDATION_LAYER = r"農地重劃區\20230505農地重劃區.shp"
TRIGGER_JSON = os.path.join(REPO, "config", "規則庫快取", "觸發條件結構.json")
MATTERS_JSON = os.path.join(REPO, "config", "規則庫快取", "評估事項對照.json")
_ROLE_ORDER = ("primary", "scope_support", "conditional_exception", "conditional_alternative",
               "procedural_support", "usage_specific_supplement")


def load_matters(path: str = MATTERS_JSON) -> dict:
    """評估事項 × 辦理路徑對照（知識庫提供）→ {代碼: 事項}。讀不到回空 dict。"""
    try:
        data = json.load(open(path, encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return {m["代碼"]: m for m in data.get("matters", [])}


def resolve_matter(code: str, case_paths, matters: dict | None = None) -> tuple[str, list, str]:
    """事項代碼＋本案辦理路徑 → (狀態, 規則編號清單, 說明)。
    狀態：適用（規則依角色主從排序）／不適用（附理由）／法源缺漏（事項查不到、路徑未判定、待查）。
    本案多條路徑時：任一適用 → 適用（規則取聯集）；全部不適用 → 不適用；其餘 → 法源缺漏。"""
    matters = load_matters() if matters is None else matters
    m = matters.get(code)
    if m is None:
        return "法源缺漏", [], f"評估事項對照查無事項 {code}"
    paths = list(case_paths or [])
    if not paths:
        return "法源缺漏", [], f"{m['名稱']}：本案辦理路徑未判定，無法查對照表"
    rules, why_na, why_gap, notes = {}, [], [], []
    for p in paths:
        cell = (m.get("路徑") or {}).get(p)
        if not cell:
            why_gap.append(f"{p}：對照表查無此路徑")
        elif cell.get("狀態") == "適用":
            for rid, role in (cell.get("規則") or {}).items():
                rules.setdefault(rid, role)
            if cell.get("備註"):
                notes.append(f"{p}：{cell['備註']}")
        elif cell.get("狀態") == "不適用":
            why_na.append(f"{p}：{cell.get('理由', '')}")
        else:
            why_gap.append(f"{p}：待查（{cell.get('理由', '')}）")
    if rules:
        order = sorted(rules, key=lambda r: (_ROLE_ORDER.index(rules[r]) if rules[r] in _ROLE_ORDER else 99, r))
        return "適用", order, (f"{m['名稱']}依辦理路徑{'／'.join(paths)}適用"
                               + (f"｜備註：{'；'.join(notes)}" if notes else ""))
    if why_na and not why_gap:
        return "不適用", [], f"{m['名稱']}：" + "；".join(why_na)
    return "法源缺漏", [], f"{m['名稱']}：" + "；".join(why_gap or why_na)


def _blank(s):
    return s.isna() | s.astype(str).str.strip().isin(["", "None", "nan"])


def _layer_hit(decl, sub, county, item, log):
    """圖層與宗地是否相交 → True／False／None（缺檔或讀取失敗）。"""
    paths = _resolve_paths({"圖層": decl}, county)
    if not paths:
        return None
    su_sub = sub.geometry.union_all()
    hit = False
    for p in paths:
        g = _load_layer(p, item, log)
        if g is None:
            return None
        if len(g) and bool(g.geometry.intersects(su_sub).any()):
            hit = True
    return hit


def _as_list(v) -> list:
    if v is None or v == "":
        return []
    return [str(x).strip() for x in (v if isinstance(v, (list, tuple)) else [v])]


FIXED_ROUTES = ("容許使用", "臨時使用", "都計變更", "興辦事業計畫變更", "農村社區土地重劃")
SCALE_RULE = "LUR-011"      # 管制規則§11：申請開發達一定規模應辦使用分區變更（＝開發許可）


def load_scale_thresholds(path: str = TRIGGER_JSON) -> list:
    """LUR-011 依用途的規模門檻（知識庫提供，欄位「規模門檻」）→ [{用途:[…], 面積_公頃, 門檻方向, 須人工判斷}]。
    尚未提供時回空清單（辦理路徑即無法由面積判定）。"""
    try:
        data = json.load(open(path, encoding="utf-8"))
    except (OSError, ValueError):
        return []
    for r in data.get("rules", []):
        if r.get("rule_id") == SCALE_RULE and r.get("status", "active") == "active":
            return (r.get("觸發條件_結構") or {}).get("規模門檻") or []
    return []


def _scale_route(uses: list, ha: float, thresholds: list) -> tuple[str | None, str]:
    """非都市土地變更：面積與§11 門檻比較 → (開發許可／變更編定／None, 說明)。"""
    if not thresholds:
        return None, f"規則庫尚無 {SCALE_RULE} 規模門檻，辦理路徑無法由面積判定"
    if not uses:
        return None, "用途類別未宣告，辦理路徑無法判定"

    def _find(u):
        return next((t for t in thresholds if u in _as_list(t.get("用途"))), None) \
            or next((t for t in thresholds if "其他" in _as_list(t.get("用途"))), None)
    hits = {u: _find(u) for u in uses}
    if any(h is None for h in hits.values()):
        return None, f"{SCALE_RULE} 無「{'／'.join(u for u, h in hits.items() if h is None)}」或「其他」門檻，辦理路徑無法判定"
    if len({(h["面積_公頃"], h.get("門檻方向", "達")) for h in hits.values()}) > 1:   # 多種用途、門檻不同
        return None, (f"用途類別有 {len(uses)} 種（{'／'.join(uses)}）且門檻不同，"
                      "請以 --用途類別 指定當案定位，辦理路徑無法判定")
    use, hit = next(iter(hits.items()))
    if hit.get("固定路徑"):            # 依法不比規模（如特定工廠另有專法），由知識庫標示
        return hit["固定路徑"], f"{use}依 {SCALE_RULE} 規模門檻表標示固定走{hit['固定路徑']}" + (
            f"（{hit['說明']}）" if hit.get("說明") else "")
    th = float(hit["面積_公頃"])
    word = hit.get("門檻方向", "達")
    over = ha > th if word == "逾" else ha >= th
    route = "開發許可" if over else "變更編定"
    why = (f"基地 {ha:.4f} 公頃，{'' if over else '未'}{word}{use if use in _as_list(hit.get('用途')) else '其他開發'}"
           f" {th:g} 公頃（{SCALE_RULE}）→ {route}")
    if hit.get("須人工判斷"):
        why += f"；{hit['須人工判斷']}須人工確認"
    return route, why


def case_profile(cfgs: dict, ha: float = 0.0, use_override=None,
                 thresholds: list | None = None) -> tuple[list, list, list]:
    """本次檢核的辦理路徑、用途類別（2026-12-02 使用者定案的評估順序）：
    清單檔頭寫「申請方向」與「用途類別」→ 申請方向為容許使用／臨時使用／都計變更／興辦事業計畫變更／
    農村社區土地重劃者即為辦理路徑；「非都市土地變更」則以基地面積比較 LUR-011 依用途的規模門檻，
    決定開發許可或變更編定。用途類別可由 --用途類別 指定當案定位（清單列多種時必須指定）。
    回 (辦理路徑, 用途類別, 說明與提醒)。路徑判不出時為空清單（含該鍵的規則改為照常檢核）。"""
    dirs, uses, notes = [], [], []
    for c in cfgs.values():
        for v in _as_list(c.get("申請方向")):
            if v not in dirs:
                dirs.append(v)
        for v in _as_list(c.get("用途類別")):
            if v not in uses:
                uses.append(v)
    if use_override:
        uses = _as_list(use_override)
    paths = [d for d in dirs if d in FIXED_ROUTES]
    if "非都市土地變更" in dirs:
        thresholds = load_scale_thresholds() if thresholds is None else thresholds
        route, why = _scale_route(uses, ha, thresholds)
        notes.append(why)
        if route is None and "_共通_開發許可" in cfgs:
            route = "開發許可"
            notes.append("有加跑 _共通_開發許可，暫以開發許可判斷")
        if route and route not in paths:
            paths.append(route)
        if route == "開發許可" and "_共通_開發許可" not in cfgs:
            notes.append("⚠ 判定走開發許可，但本次未加跑 _共通_開發許可")
        if route == "變更編定" and "_共通_開發許可" in cfgs:
            notes.append("⚠ 判定走變更編定，但本次加跑了 _共通_開發許可，請確認申請方向")
    return paths, uses, notes


def _cond_ok(cond: dict, site_gdf, tot, county, item, log):
    """單組適用條件（各鍵全部成立）→ (成立 True／不成立 False／無法判定 None, 說明, 符合的宗地)。"""
    from shp_trust_utils import F_ZONE, F_LTYPE
    sub = site_gdf
    if cond.get("_不屬樣態"):
        return False, cond["_不屬樣態"], sub
    why = [cond["_樣態依據"]] if cond.get("_樣態依據") else []
    for key, label, case in (("_路徑含", "辦理路徑", item.get("_案件辦理路徑")),
                             ("_用途含", "用途", item.get("_案件用途"))):
        if key in cond:
            want = _as_list(cond[key])
            if not case:
                return None, f"清單未宣告{label}，無法比對規則庫「{'／'.join(want)}」", sub
            hit = [v for v in case if v in want]
            if not hit:
                return False, f"本案{label}為{'／'.join(case)}，非「{'／'.join(want)}」", sub
            why.append(f"{label}＝{'／'.join(hit)}")
    # 使用者指定申請面積（申請範圍只取宗地一部分、範圍幾何未提供時）→ 面積門檻以它判斷
    ha = APPLY_HA if APPLY_HA is not None else tot / 10000
    if APPLY_HA is not None:
        why.append(f"申請面積依使用者指定 {APPLY_HA:g} 公頃")
    for key, cmp_, word in (("面積達_公頃", lambda h, t: h >= t, "達"),
                            ("面積逾_公頃", lambda h, t: h > t, "逾"),
                            ("面積未達_公頃", lambda h, t: h < t, "未達")):
        if key in cond:
            th = float(cond[key])
            if not cmp_(ha, th):
                return False, f"基地 {ha:.4f} 公頃，不符「{word} {th} 公頃」", sub
            why.append(f"面積{word} {th} 公頃")
    if cond.get("使分非空白") or cond.get("使分空白"):
        fld = _field(sub, F_ZONE)
        if fld is None:
            return None, "基地無使分欄", sub
        b = _blank(sub[fld])
        if cond.get("使分空白"):
            if not b.any():
                return False, "基地使分皆有值（非都市土地）", sub
            sub = sub[b]
            why.append("使分空白（都市土地或未登錄地）")
        else:
            if b.all():
                return False, "基地使分皆空白（非屬非都市土地）", sub
            sub = sub[~b]
            why.append("非都市土地")
    for key, cands in (("使分含", F_ZONE), ("使類含", F_LTYPE)):
        if key in cond:
            fld = _field(sub, cands)
            if fld is None:
                return None, f"基地無 {key[:2]} 欄", sub
            vals = cond[key] if isinstance(cond[key], list) else [cond[key]]
            m = sub[fld].astype(str).apply(lambda s: any(str(v) in s for v in vals))
            sub = sub[m]
            if not len(sub):
                return False, f"基地無{key[:2]}屬「{'／'.join(map(str, vals))}」者", sub
            why.append(f"{key[:2]}含{'／'.join(map(str, vals))}")
    for key, decl, yes, no in (("山坡地", cond.get("山坡地圖層") or item.get("山坡地圖層") or SLOPE_LAYER,
                               "位於山坡地", "基地非山坡地"),
                              ("農地重劃", CONSOLIDATION_LAYER, "位於農地重劃區", "基地未位於農地重劃區")):
        if key in cond:
            hit = _layer_hit(decl, sub, county, item, log)
            if hit is None:
                return None, f"{key}圖層缺檔或讀取失敗，無法判定", sub
            if hit != bool(cond[key]):
                return False, no if cond[key] else yes, sub
            why.append(yes if cond[key] else no.replace("基地", ""))
    return True, "、".join(why), sub


def load_triggers(path: str = TRIGGER_JSON) -> dict:
    """讀知識庫的觸發條件結構（2026-12-01 上線）→ {rule_id: 觸發條件_結構}。讀不到回空 dict。"""
    try:
        data = json.load(open(path, encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return {r["rule_id"]: r["觸發條件_結構"] for r in data.get("rules", [])
            if r.get("status", "active") == "active" and r.get("觸發條件_結構")}


def _rule_cond(c: dict) -> tuple[dict, list]:
    """規則庫條件（trigger_structure 一組）→ (本引擎條件鍵, 程式判不了的鍵)。"""
    out, manual = {}, []
    if "面積_公頃" in c:
        out[{"達": "面積達_公頃", "逾": "面積逾_公頃", "未達": "面積未達_公頃"}[c.get("門檻方向", "達")]] = c["面積_公頃"]
    reg = c.get("地區")
    if reg == "非都市":
        out["使分非空白"] = True
    elif reg == "都市計畫區":
        out["使分空白"] = True          # 空白也可能是未登錄地 → 保守視為可能位於都市計畫區
    if c.get("使用分區"):
        out["使分含"] = c["使用分區"]
    if c.get("使用地"):
        out["使類含"] = c["使用地"]
    for k in ("山坡地", "農地重劃"):
        if k in c:
            out[k] = str(c[k]) == "是"
    # 2026-12-02 共用 repo 4586139 定案：辦理路徑（7 種）、用途（23 種）→ 比對清單檔頭「辦理路徑」「用途類別」
    if c.get("辦理路徑"):
        out["_路徑含"] = c["辦理路徑"]
    if c.get("用途"):
        out["_用途含"] = c["用途"]
    for k in ("開發樣態", "山坡地可利用限度"):
        if c.get(k):
            manual.append(k)
    return out, manual


def rule_groups(rule_ids, triggers: dict, declared: dict | None = None, paths: dict | None = None):
    """清單項目的規則編號 → 條件組清單 [(rule_id, 條件, 須人工判斷說明)]（任一組成立即適用）；
    任一規則沒有結構 → None（不套用，照舊檢核）。

    同一項目引多條規則時視為「任一規則觸發即適用」（例：出流管制 WRA-002 或 WRA-002-1）；
    須人工判斷只跟著該條規則，不擴及同項目的其他規則。

    declared＝清單頂層「開發樣態認定」{rule_id: 說明}（2026-12-01 使用者裁示：開發樣態依申請目的
    自動判斷，不再問人）。說明以「不屬」開頭 → 該規則不適用；其他值 → 開發樣態已認定、不再須人工判斷
    （該規則若還有其他程式判不了的鍵，如山坡地可利用限度，仍附提醒）。未宣告者附規則庫的須人工判斷提醒。

    paths＝清單頂層「辦理路徑認定」{rule_id: 路徑}（2026-12-02 使用者同意）：規則庫須人工判斷只問辦理路徑
    與所在環敏等級時用；宣告後不再須人工判斷，所在等級由本項套疊命中與否決定（只宣告在套疊二級環敏圖層的清單）。
    值以「不屬」開頭 → 該規則不適用。
    """
    declared = declared or {}
    paths = paths or {}
    if not rule_ids or any(r not in triggers for r in rule_ids):
        return None
    groups = []
    for rid in rule_ids:
        st = triggers[rid]
        conds = [_rule_cond(c) for c in st.get("條件", [])]
        if st.get("組合", "全部") == "全部":
            merged, man = {}, []
            for o, m in conds:
                merged.update(o)
                man += m
            conds = [(merged, man)]
        for o, man in conds:
            dv = str(declared.get(rid) or "").strip()
            if "開發樣態" in man and dv:
                if dv.startswith("不屬"):
                    o = {"_不屬樣態": f"申請目的{dv}"}
                    man = []
                else:
                    o = {**o, "_樣態依據": f"申請目的屬{dv}"}
                    man = [k for k in man if k != "開發樣態"]
                note = f"{'、'.join(man)}須人工判斷" if man else ""
            else:
                note = st.get("須人工判斷") or (f"{'、'.join(man)}須人工判斷" if man else "")
            pv = str(paths.get(rid) or "").strip()
            if pv:      # 清單宣告辦理路徑（2026-12-02 使用者同意）：路徑已知、等級由本項套疊決定
                if pv.startswith("不屬"):
                    o, note = {"_不屬樣態": f"辦理路徑{pv}"}, ""
                else:
                    o, note = {**o, "_樣態依據": f"辦理路徑＝{pv}"}, ""
            groups.append((rid, o, f"{rid}：{note}" if note else ""))
    return groups


def applicability(item, site_gdf, tot, county, log, triggers=None):
    """適用條件（2026-12-01 使用者裁示：不適用的項目不可計成 △）。

    來源優先序：①清單 YAML「適用條件」（個別清單的特殊情況）②規則庫觸發條件結構（依規則編號）。
    YAML：一組條件或多組條件清單（任一組成立即適用），鍵：面積達／逾／未達_公頃、使分含、使類含、
    使分空白、使分非空白、山坡地、農地重劃。
    回 (狀態, 說明, 符合的宗地, 須人工判斷)：狀態 True 適用／False 不適用／None 無法判定（照常檢核）。
    規則庫的「須人工判斷」或程式判不了的鍵（開發樣態等）→ 第四個回傳值，run_item 只當提醒、不改判。
    """
    conds = item.get("適用條件")
    if conds:
        # YAML 也可寫「辦理路徑」「用途類別」（2026-12-02），對到本案推算的辦理路徑／用途類別
        ren = {"辦理路徑": "_路徑含", "用途類別": "_用途含"}
        groups = [("", {ren.get(k, k): v for k, v in c.items()}, "")
                  for c in (conds if isinstance(conds, list) else [conds])]
    else:
        triggers = load_triggers() if triggers is None else triggers
        groups = rule_groups(normalize_rule_ids(item.get("規則編號")), triggers,
                             item.get("_開發樣態認定"), item.get("_辦理路徑認定"))
        if not groups:
            return True, "", site_gdf, ""
    reasons, unknown = [], False
    for rid, c, man in groups:
        st, why, sub = _cond_ok(c, site_gdf, tot, county, item, log)
        tag = f"{rid}：" if rid else ""
        if st:
            return True, tag + (why or "條件成立"), sub, man
        if st is None:
            unknown = True
        reasons.append(tag + why)
    if unknown:
        return None, "；".join(reasons), site_gdf, ""
    return False, "；".join(reasons), site_gdf, ""


CASE_DIR = None                       # main() 設定；環敏總表等案件層輸入用
APPLY_HA = None                       # main() 設定：--申請面積_公頃（適用條件的面積門檻改用它）
ENV_LEVEL_RULES = {"LUR-030-1": "第一級", "GEN-009": "第一級", "LUR-030-3": "第二級", "GEN-009-4": "第二級",
                   "ACM-3-1": "第一級"}


def env_items_for(rule_ids, case_dir=None) -> dict:
    """環敏函詢項目 → 讀 環敏總表.csv（env_summary.py）列出該級別的涉及／矛盾／須單一窗口查詢項目。
    非環敏項目回空 dict；總表缺檔回 {"_缺檔": 說明}。"""
    levels = {ENV_LEVEL_RULES[r] for r in rule_ids if r in ENV_LEVEL_RULES}
    if not levels:
        return {}
    case_dir = case_dir or CASE_DIR
    p = os.path.join(case_dir or "", "環敏總表.csv")
    if not case_dir or not os.path.exists(p):
        return {"_缺檔": "缺 環敏總表.csv（env_prescreen.py＋env_summary.py），第一／二級環敏逐項結論未整合"}
    out = {}
    import csv as _csv
    with io.open(p, encoding="utf-8-sig", newline="") as fh:
        for r in _csv.DictReader(fh):
            if r.get("級別") not in levels:
                continue
            k = r.get("綜合結論", "")
            if k in ("涉及", "★免查但NGIS命中", "須單一窗口查詢"):
                out.setdefault(k, []).append(r.get("子項") or r.get("題號") or "?")
    return out


def run_item(item, site_gdf, su, tot, sites, county, log, results):
    """檢核一項。規則庫的「須人工判斷」只當提醒附在該項，不改變判定
    （2026-12-02 使用者定案：該欄多為套疊判法說明或但書提醒，改判須人工確認會把 ╳ 稀釋掉；
    作用同 YAML「翻轉條件」）。"""
    n0 = len(results)
    _run_item(item, site_gdf, su, tot, sites, county, log, results)
    # 清單指定的「須人工確認條件」成立 → 明確改判須人工確認（2026-12-03 使用者裁示，限清單明列的情形；
    #   規則庫的須人工判斷文字仍只當提醒）。鍵同 YAML 適用條件（辦理路徑、用途類別、面積、山坡地…）。
    mc = item.get("須人工確認條件")
    if mc:
        ren = {"辦理路徑": "_路徑含", "用途類別": "_用途含"}
        cond = {ren.get(k, k): v for k, v in mc.items()}
        ok, why, _ = _cond_ok(cond, site_gdf, tot, county, item, log)
        if ok:
            msg = item.get("須人工確認說明") or "清單指定須人工確認"
            for r in results[n0:]:
                if r.get("判定") != "不適用":
                    r["原判定"] = r.get("判定")
                    r["判定"] = f"須人工確認（{msg}）"
                    log.append(f"    → {r['名稱']}：{why}，{msg} → 須人工確認")
    for r in results[n0:]:
        if r.get("須人工判斷") and r.get("判定") in ("╳", "△"):
            log.append(f"    ⚠ {r['名稱']}（{r['判定']}）規則庫提醒：{r['須人工判斷']}")


def _run_item(item, site_gdf, su, tot, sites, county, log, results):
    # ★ 評估事項（2026-12-02 上線）：清單項目寫「事項: <代碼>」時，依本案辦理路徑查對照表取條文，
    #   取代清單自己寫的規則編號；不適用照判；待查／查不到標「法源缺漏」，照常檢核但不可默默跳過。
    matter_gap = matter_note = ""
    if item.get("事項"):
        mst, mrules, mwhy = resolve_matter(item["事項"], item.get("_案件辦理路徑"))
        if mst == "不適用":
            nm = item.get("名稱", item.get("id", "?"))
            log.append(f"  － {nm}（事項 {item['事項']}）：不適用（{mwhy}）")
            results.append({"名稱": nm, "條號": item.get("條號", ""), "類型": item["類型"],
                            "級別": item.get("級別", "△"), "規則編號": [], "事項": item["事項"],
                            "判定": "不適用", "不適用理由": mwhy})
            return
        if mst == "適用":
            item = {**item, "規則編號": mrules}
            if "｜備註：" in mwhy:      # 對照表該格的備註（例外、待查子題）一律提醒，不改判定
                matter_note = mwhy.split("｜備註：", 1)[1]
                log.append(f"  ⚠ {item.get('名稱', item.get('id', '?'))}：對照表備註——{matter_note}")
        else:
            matter_gap = mwhy
            log.append(f"  ⚠ {item.get('名稱', item.get('id', '?'))}：法源缺漏——{mwhy}（照常檢核，須補法源）")
    typ = item["類型"]
    name = item.get("名稱", item.get("id", "?"))
    ref = item.get("條號", "")
    mark = item.get("級別", "△")
    rule_ids = normalize_rule_ids(item.get("規則編號"))
    rec = {"名稱": name, "條號": ref, "類型": typ, "級別": mark,
           "規則編號": rule_ids}
    if item.get("事項"):
        rec["事項"] = item["事項"]
    if matter_gap:
        rec["法源缺漏"] = matter_gap
    if matter_note:
        rec["事項備註"] = matter_note
    # ★ 2026-11-12：規則編號（法令檢核規則庫 rule_id，選填）。只填經逐條核對條號
    #   相符者；規則庫未收錄的法源留空（json 為 []），不可拿名稱相近的規則湊。
    #   顯示用的 ref 帶上編號，json 的「條號」維持 YAML 原文。
    if rule_ids:
        ref = f"{ref}［{'、'.join(rule_ids)}］" if ref else "、".join(rule_ids)

    # ★ 翻轉條件（2026-08-06 建，安定六塊寮段案教訓）：機械判定容易停在條文表面，
    #   有已知但書/例外款的項目在 YAML 加這個欄位，不管判定結果是什麼都提醒查核，
    #   避免像 sfa_zone 那樣「條文原則╳，但有行政院核定計畫時該改判△」被漏讀。
    if item.get("翻轉條件"):
        log.append(f"  ⚠ {name}（{ref}）有已知翻轉條件，開案先確認是否成立："
                   f"{item['翻轉條件']}")

    # ★ 適用條件（2026-12-01 安定管寮段重跑：0.38 公頃一般農業區平地，2 公頃門檻、特農區重劃、
    #   宜林地、出流管制 1 公頃四項仍被計成 △）。不成立 → 判「不適用」，不計入 △。
    st, why, sub, manual = applicability(item, site_gdf, tot, county, log)
    if st is False:
        log.append(f"  － {name}（{ref}）：不適用（{why}）")
        rec["判定"] = "不適用"
        rec["不適用理由"] = why
        results.append(rec)
        return
    if st is None:
        log.append(f"    ⚠ {name}：適用條件無法判定（{why}），照常檢核")
    elif why:
        rec["適用依據"] = why
        if manual:
            rec["須人工判斷"] = manual
        if len(sub) < len(site_gdf):      # 只有部分宗地符合（如特定農業區農牧用地）→ 只檢核這些
            log.append(f"    {name}：僅 {len(sub)}／{len(site_gdf)} 筆符合適用條件（{why}），以這幾筆檢核")
            site_gdf, su = sub, sub.geometry.union_all()
            tot = float(su.area)
            rec["適用地號"] = sorted(sub["地號"].astype(str)) if "地號" in sub.columns else []
    # ★ 2026-08-06 修：note 型（純敘述提醒，無圖資可套疊，判斷已寫在備註裡）先前
    #   不是文件列的 7 種類型之一，YAML 卻有 4 項在用（社福設施.yaml），
    #   之前會落到最後 overlay/distance 的通用分支、印成「找不到圖層檔案」——
    #   看起來像資料缺失，實際上是條款本身就沒有可套疊的圖資，是引擎沒認得這個型別。
    #   後壁南海段社福案重跑時發現（2026-08-06）。
    if typ == "note":
        log.append(f"  ・{name}（{ref}）：{str(item.get('備註', '')).strip()}")
        rec["判定"] = mark
        results.append(rec)
        return

    if typ == "inquiry":
        log.append(f"  ？ {name}（{ref}）：圖資查不到 → 須函詢 {item.get('機關', '主管機關')}"
                   f"{('。' + item['備註']) if item.get('備註') else ''}")
        env = env_items_for(rule_ids)
        if env:
            rec["環敏總表"] = env
            for k in ("涉及", "★免查但NGIS命中", "須單一窗口查詢"):
                if env.get(k):
                    log.append(f"    環敏總表 {k}：{'、'.join(env[k])}")
            if env.get("_缺檔"):
                log.append(f"    ⚠ {env['_缺檔']}")
        rec["判定"] = "須函詢"
        results.append(rec)
        return

    if typ == "attribute":
        # 欄位可給多個候選名（tcdgis 匯出叫「使用分區」、match_parcels 叫「使分」）
        cands = item["欄位"] if isinstance(item["欄位"], list) else [item["欄位"]]
        fld = next((f for f in cands if f in site_gdf.columns), None)
        val = item["含值"]
        if fld is None:
            log.append(f"  ？ {name}（{ref}）：基地 shp 無 {cands} 任一欄 → 須人工確認")
            rec["判定"] = "欄位缺失須確認"
        else:
            hit = site_gdf[site_gdf[fld].astype(str).str.contains(val, na=False)]
            if len(hit):
                log.append(f"  ✗ {name}（{ref}）：{len(hit)} 筆 {fld} 含「{val}」"
                           f"（地號 {sorted(hit['地號'].astype(str))}）→ {mark}")
                rec["判定"] = mark
                if item.get("備註"):
                    log.append("      " + str(item["備註"]).strip().replace("\n", " "))
                # ★ 逐案場拆分（2026-08-06 建）：多案場批次跑時，overlay 型早就有
                #   逐案場面積，attribute 型之前只知道「整批有沒有」、不知道是哪個
                #   案場，多案場案子要另外人工比對。用地號跟 sites 空間relate回去。
                persite_hit = _per_site(sites, lambda sid, g: sid
                                        if hit.geometry.intersects(g).any() else None)
                persite_hit = [s for s in persite_hit if s]
                if persite_hit:
                    log.append(f"      涉及案場：{persite_hit}")
                    rec["逐案場"] = persite_hit
            else:
                log.append(f"  ✓ {name}（{ref}）：無 {fld} 含「{val}」")
                rec["判定"] = "未觸及"
        results.append(rec)
        return

    if typ == "settlement":
        # 「十戶以上之村莊或聚落」：門牌點聚類→群內達門檻才算聚落→量基地到該聚落最短距離
        # ★ 不是「數 N 公尺內幾個門牌」，兩者結論可能相反（見 settlement_check.py 開頭）
        import settlement_check as sc
        dist = float(item.get("距離_m", 200))
        min_n = int(item.get("最少戶數", 10))
        eps = item.get("群聚門檻_m", [30, 50, 100])
        eps = eps if isinstance(eps, list) else [eps]
        log.append(f"  ・{name}（{ref}）：{min_n} 戶以上聚落 > {dist:,.0f}m")
        try:
            r = sc.check(su, sites, county, dist, min_n, [float(e) for e in eps],
                         log, item.get("門牌資料"))
        except FileNotFoundError as e:  # noqa: PERF203
            log.append(f"    ？ {e} → 本項改列須人工確認")
            rec["判定"] = "缺門牌資料須確認"
            results.append(rec)
            return
        v = r["全案"]["判定"]
        rec["判定"] = mark if v == "觸及" else ("未觸及" if v == "未觸及" else "須人工確認")
        rec["聚落"] = r
        log.append(f"    → {name}：{rec['判定']}")
        # ★ 逐案場拆分（2026-08-06 建）：settlement_check.check() 本來就算了
        #   逐案場（見 r["逐案場"]），只是原本沒印到 log/txt，只藏在 json 裡，
        #   多案場批次跑時人工要另外翻 json 才知道是哪個案場觸及。改成順手印出。
        for sid, sr in r.get("逐案場", {}).items():
            if sr.get("判定") == "觸及":
                log.append(f"      案場 {sid}：觸及")
        results.append(rec)
        return

    if typ == "api_distance":
        import nlsc_facility as nf
        dist = float(item.get("距離_m", 200))
        eps_list = item.get("端點", ["med", "edu"])
        log.append(f"  ・{name}（{ref}）：門檻 {dist:,.0f}m（設施到基地面實距）")
        name_kw = item.get("名稱含")
        r = nf.nearest(su, eps_list, dist, log, name_contains=name_kw)
        hit = [k for k, v in r.items() if v["判定"] == "觸及"]
        fail = [k for k, v in r.items() if v["判定"] == "API失敗須確認"]
        if hit:
            rec["判定"] = "參考" if mark == "參考" else mark
        elif fail:
            rec["判定"] = "API失敗須確認"
        else:
            rec["判定"] = "未觸及"
        rec["設施"] = r
        log.append(f"    → {name}：{rec['判定']}")
        # ★ 逐案場拆分（2026-08-06 建）：只在整案已觸及時才逐案場查，避免對每個
        #   案場都打一次國土測繪中心 API（多案場批次案無謂增加外部呼叫次數）。
        if hit and sites is not None:
            persite_hit = []
            for _, s in sites.iterrows():
                rs = nf.nearest(s.geometry, eps_list, dist, log, name_contains=name_kw)
                if any(v["判定"] == "觸及" for v in rs.values()):
                    persite_hit.append(s["site_id"])
            if persite_hit:
                log.append(f"      涉及案場：{persite_hit}")
                rec["逐案場"] = persite_hit
        results.append(rec)
        return

    if typ == "osm_distance":
        # OSM Overpass 單類別距離查詢（2026-08-06 建）——目前僅「營區」：機密設施無
        # 公開權威圖資，NLSC 環域 API 也不涵蓋（見 api_distance），OSM 群眾協作資料
        # 可當參考距離，但**判定恆為須函詢**，不因 OSM 查無就判未觸及（見
        # osm_sensitive_poi.nearest_category docstring）。
        import osm_sensitive_poi as osp
        dist = float(item.get("距離_m", 200))
        category = item.get("OSM類別", "營區")
        log.append(f"  ・{name}（{ref}）：門檻 {dist:,.0f}m（OSM 參考距離，非官方確認）")
        r = osp.nearest_category(su, category, dist, log)
        rec["判定"] = "須函詢"
        rec["OSM參考"] = r
        log.append(f"    → {name}：須函詢（OSM 僅供參考，見上）")
        results.append(rec)
        return

    if typ == "area":
        # 山坡地屬性 → 決定門檻（area 型的圖層鍵是「山坡地圖層」，不走通用 paths 檢查）
        slope_decl = item.get("山坡地圖層")
        slope_paths = _resolve_paths({"圖層": slope_decl or []}, county)
        in_slope = False
        slope_fail = bool(slope_decl) and not slope_paths
        if slope_fail:
            log.append(f"    ⚠ {name}：宣告了山坡地圖層但檔案不存在（{slope_decl}）"
                       f"——不可預設非山坡地")
        for p in slope_paths:
            g = _load_layer(p, item, log)
            if g is None:
                slope_fail = True
                log.append(f"    ⚠ {name}：山坡地圖層讀取失敗（{p}）——不可預設非山坡地")
            elif len(g) and bool(g.geometry.intersects(su).any()):
                in_slope = True
        if slope_fail and not in_slope:
            ha0 = tot / 10000
            log.append(f"  ？ {name}（{ref}）：基地 {ha0:.4f} 公頃，山坡地屬性無法判定 → 須人工確認")
            rec["判定"] = "山坡地屬性無法判定須確認"
            rec["公頃"] = round(ha0, 4)
            rec["反向"] = bool(item.get("反向"))
            rec["門檻公頃"] = None   # 山坡地屬性未定，無法決定採用哪個門檻
            results.append(rec)
            return
        th = item["山坡地_公頃"] if in_slope else item["非山坡地_公頃"]
        ha = tot / 10000
        # ★ 兩種相反的門檻語意，`反向: true` 切換（2026-08-02 龍崎光電案補）：
        #   預設（反向 false）＝「**達**門檻才符合」——如管制規則§52-1 山坡地 ≥10 公頃、
        #     土資場自治條例§18①1 面積下限。
        #   反向 true＝「**逾**門檻即觸發」——如環評法§5Ⅲ⑨「40 公頃以上應實施環評」、
        #     各種面積上限。沒有這個開關時只能寫成前者，輸出會印成「✓ 符合」，
        #     與「逾門檻＝應辦環評」的真意完全相反（本案實踩，YAML 已寫 反向 但引擎忽略）。
        rev = bool(item.get("反向"))
        _reverse_hint(item, rev, log)
        blocks = contiguous_blocks(su) if not rev else []
        blk_status, max_ha = judge_floor_area(tot, blocks, th) if not rev else (None, ha)
        needs_confirm = (blk_status == "須確認")
        if rev:
            ok = ha < th
        else:
            ok = (blk_status == "符合")
        how = f"逾 {th} 公頃即觸發" if rev else f"門檻 {th} 公頃"
        if rev:
            res = "未逾門檻" if ok else f"**逾門檻**→{mark}"
        elif needs_confirm:
            res = "須人工確認（合計達標但最大相連塊未達）"
        else:
            res = "符合" if ok else mark
        if not rev and len(blocks) > 1:
            n15 = len(contiguous_blocks(su, CONTIG_REF_TOL_M))
            top5 = "、".join(f"{a/10000:.4f}" for a in blocks[:5])
            log.append(f"    基地分 {len(blocks)} 塊不相連（容差 {CONTIG_TOL_M} m；"
                       f"容差 {CONTIG_REF_TOL_M:.0f} m 則 {n15} 塊），最大相連塊 {max_ha:.4f} 公頃；"
                       f"前 5 塊（公頃）：{top5}")
            rec["塊數"] = len(blocks)
            rec["塊數_15m"] = n15
            rec["最大塊公頃"] = round(max_ha, 4)
            rec["各塊公頃前5"] = [round(a / 10000, 4) for a in blocks[:5]]
        log.append(f"  {'✓' if ok else ('？' if needs_confirm else '✗')} {name}（{ref}）：基地 {ha:.4f} 公頃、"
                   f"{'位於' if in_slope else '非'}山坡地 → {how} → {res}")
        if rev:
            rec["判定"] = "未逾門檻" if ok else mark
        elif needs_confirm:
            rec["判定"] = "須人工確認（最大相連塊未達門檻）"
        else:
            rec["判定"] = "符合" if ok else mark
        rec["公頃"] = round(ha, 4)
        rec["門檻公頃"] = th
        rec["反向"] = rev
        if not ok and item.get("備註"):
            log.append("      " + str(item["備註"]).strip().replace("\n", " "))
        results.append(rec)
        return

    # overlay / distance：合併所有路徑的圖層
    paths = _resolve_paths(item, county)
    if not paths:
        log.append(f"  ？ {name}（{ref}）：找不到圖層檔案 → 須補圖資或人工確認"
                   f"（樣板：{item.get('圖層')}）")
        rec["判定"] = "缺圖資須確認"
        results.append(rec)
        return
    hit_area = 0.0
    nearest = None
    persite = {}
    n_ok = n_fail = 0
    for p in paths:
        g = _load_layer(p, item, log)
        if g is None:
            n_fail += 1
            continue
        n_ok += 1
        if len(g) == 0:
            continue
        bbox_target = su.buffer(item.get("距離_m", 0) + 50) if typ == "distance" else su
        cand = g[g.geometry.intersects(bbox_target.envelope.buffer(1000))]
        if typ == "overlay":
            ov = cand.geometry.intersection(su).area
            hit_area += float(ov.sum())
            d = float(g.geometry.distance(su).min()) if len(g) else None
            nearest = d if nearest is None else min(nearest, d)
            if sites is not None and float(ov.sum()) > 1:
                for _, s in sites.iterrows():
                    a2 = float(cand.geometry.intersection(s.geometry).area.sum())
                    persite[s["site_id"]] = persite.get(s["site_id"], 0.0) + a2
        else:  # distance
            dist = item["距離_m"]
            within = cand[cand.geometry.distance(su) <= dist]
            hit_area += len(within)
            d = float(g.geometry.distance(su).min()) if len(g) else None
            nearest = d if nearest is None else min(nearest, d)

    load_problem = (n_ok == 0 or n_fail > 0)
    if load_problem and not (hit_area > (1 if typ == "overlay" else 0)):
        # ★ 圖層讀取失敗不可印「未觸及」（2026-11 審查）
        log.append(f"  ？ {name}（{ref}）：{len(paths)} 個圖層中 {n_fail} 個讀取／驗證失敗"
                   f"（成功 {n_ok}）→ 缺圖資須確認，不得記為未觸及")
        rec["判定"] = "缺圖資須確認"
        results.append(rec)
        return
    if load_problem:
        log.append(f"    ⚠ {name}：有 {n_fail} 個圖層讀取失敗，以下結果僅含成功載入者")
    if typ == "overlay":
        if hit_area > 1:
            pct = 100 * hit_area / tot
            log.append(f"  ✗ {name}（{ref}）：套疊 {hit_area:,.2f} m²"
                       f"（占基地 {pct:.1f}%）→ {mark}"
                       f"{('。' + item['備註']) if item.get('備註') else ''}")
            for sid, a2 in persite.items():
                log.append(f"      {sid}：{a2:,.2f} m²")
            rec["判定"] = mark
            rec["套疊_m2"] = round(hit_area, 2)
            rec["逐案場"] = {k: round(v, 2) for k, v in persite.items()}
        else:
            near_s = f"（最近 {nearest:,.0f} m）" if nearest is not None else ""
            log.append(f"  ✓ {name}（{ref}）：未觸及{near_s}")
            rec["判定"] = "未觸及"
            rec["最近_m"] = round(nearest, 1) if nearest is not None else None
    else:
        dist = item["距離_m"]
        if hit_area:
            log.append(f"  ✗ {name}（{ref}）：{dist:,.0f} m 內有 {int(hit_area)} 筆"
                       f"（最近 {nearest:,.1f} m）→ {mark}")
            rec["判定"] = mark
        else:
            near_s = f"（最近 {nearest:,.0f} m）" if nearest is not None else ""
            log.append(f"  ✓ {name}（{ref}）：{dist:,.0f} m 內無{near_s}")
            rec["判定"] = "未觸及"
    results.append(rec)


COVERAGE = {"評估完整度": "完整", "說明": ""}


def purpose_law_coverage(cfgs: dict) -> dict:
    """目的事業法令涵蓋檢查（2026-12-02 使用者定案）：用途清單（非 _共通_）須在檔頭「目的事業法令」
    列出所涵蓋的目的事業法令。沒有用途清單、或用途清單沒列（欄位缺或空），即「僅共通事項」。"""
    usage = {n: c for n, c in cfgs.items() if not n.startswith("_共通_")}
    if not usage:
        return {"評估完整度": "僅共通事項",
                "說明": "缺目的事業法令，未檢核用途專屬規定：本案用途沒有對應的用途清單（只跑了共通清單）"}
    missing = [n for n, c in usage.items() if not _as_list(c.get("目的事業法令"))]
    laws = sorted({x for c in usage.values() for x in _as_list(c.get("目的事業法令"))})
    if missing and not laws:
        return {"評估完整度": "僅共通事項",
                "說明": f"缺目的事業法令，未檢核用途專屬規定：{'、'.join(missing)} 未列目的事業法令"}
    if missing:
        return {"評估完整度": "完整", "說明": f"目的事業法令：{'、'.join(laws)}（{'、'.join(missing)} 未列）"}
    return {"評估完整度": "完整", "說明": f"目的事業法令：{'、'.join(laws)}"}


def _run(site, a, sites):
    """對一份基地圖資跑全部檢核 → (log, results, bad)。"""
    su = site.geometry.union_all()
    # ★ 基地面積用 **dissolve 後的面積**，不可逐筆相加（2026-08-02 龍崎光電案實踩）：
    #   官方界址環對「內含飛地」的宗地，回的是**含飛地在內**的整圈範圍——龍崎案
    #   112-19 的環 100% 包住 108／109／140-5／140-6／140-7 五筆獨立宗地，112-17 包住 60。
    #   逐筆相加會把飛地重複計一次（本案多算 8,140 ㎡），分母被灌大 →
    #   **套疊占比被系統性低估**（山坡地實為 100%，卻印成 98.5%），
    #   而「全區位於」與「部分位於」在法律論述上差很多。
    #   佐證：扣除飛地後 112-19 的圖登偏差由 +9.41% 降到 +2.04%、112-17 由 +0.32% 降到 +0.08%。
    tot = float(su.area)
    raw = float(site.area.sum())
    enclave_note = None
    if raw - tot > max(1.0, tot * 1e-6):
        enclave_note = (f"⚠ 宗地幾何含內含飛地或重疊：逐筆相加 {raw:,.2f} m²、"
                        f"dissolve 後 {tot:,.2f} m²（差 {raw - tot:,.2f}）。"
                        f"**以 dissolve 面積為基地面積**，避免飛地被重複計入分母。")
    county = ""
    for c in ("縣市名稱", "縣市"):
        if c in site.columns:
            county = str(site.iloc[0][c] or "").strip()
            break

    log, results = [], []
    log.append(f"基地 {len(site)} 筆、{tot:,.2f} m² = {tot/10000:.4f} 公頃　縣市：{county}")
    if enclave_note:
        log.append(enclave_note)
    log.append(f"檢核清單：{a.checklist}\n")
    loaded_cfgs = {}
    for cl in a.checklist:
        p = os.path.join(CFG_DIR, cl + ".yaml")
        if not os.path.exists(p):
            raise SystemExit(f"找不到檢核清單：{p}")
        loaded_cfgs[cl] = yaml.safe_load(io.open(p, encoding="utf-8"))
    case_paths, case_uses, prof_notes = case_profile(
        loaded_cfgs, APPLY_HA if APPLY_HA is not None else tot / 10000, getattr(a, "用途類別", None))
    if getattr(a, "辦理路徑", None):     # 使用者指定（如申請範圍只取宗地一部分、面積另計）
        prof_notes.append(f"辦理路徑由使用者指定為 {'／'.join(a.辦理路徑)}（推算值 {'／'.join(case_paths) or '無'} 不採用）")
        case_paths = list(a.辦理路徑)
    if case_paths or case_uses or prof_notes:
        log.append(f"本案辦理路徑：{'／'.join(case_paths) or '未判定'}；用途類別：{'／'.join(case_uses) or '未宣告'}")
        log += [f"    {n}" for n in prof_notes]
        log.append("")
    global COVERAGE
    COVERAGE = purpose_law_coverage(loaded_cfgs)
    if COVERAGE["評估完整度"] != "完整":
        # 放在報告最開頭（2026-12-02 使用者定案：先補目的事業法令再評估，共通事項可先跑供參考）
        log[0:0] = [f"⚠⚠ {COVERAGE['說明']}", "   ★ 共通事項已檢核，用途專屬法令未檢核；本結果不可當完整評估。"
                    "請先由知識庫補目的事業法令（官方原文→法規重點筆記→規則）、補用途清單後再評估。", ""]
    for cl in a.checklist:
        cfg = loaded_cfgs[cl]
        log.append(f"== {cfg.get('用途', cl)} ==（{cl}.yaml"
                   f"{('，' + cfg['法源版本']) if cfg.get('法源版本') else ''}）")
        # ★ 法源版本陳舊警告（2026-08-06 建，仿圖資的「陳舊警告_年」機制）：
        #   圖資有版本過舊提醒，法條文字本身（門檻數字/條號）修法後卻沒有——
        #   全靠「查了新法規？」這句人工觸發。YAML 加 法源查核日期 才能提醒。
        chk_date = cfg.get("法源查核日期")
        if chk_date:
            try:
                d = datetime.date.fromisoformat(str(chk_date))
                age_y = (datetime.date.today() - d).days / 365.25
                warn_y = float(cfg.get("法源陳舊警告_年", 2))
                if age_y > warn_y:
                    log.append(f"    ⚠ 法源查核日期 {d} 已逾 {warn_y:.0f} 年，"
                               f"建議核對母法/要點是否已修正")
            except ValueError:
                log.append(f"    ⚠ 法源查核日期格式錯誤：{chk_date}（應為 YYYY-MM-DD）")
        else:
            log.append("    ？ 本清單未標 法源查核日期，無法判斷法源是否過舊")
        # 辦理路徑認定：dict {rule_id: 路徑}，或清單 [rule_id…]＝路徑取本案檔頭「辦理路徑」（2026-12-02）
        dpath = cfg.get("辦理路徑認定")
        if isinstance(dpath, list):
            dpath = {r: "／".join(case_paths) for r in dpath} if case_paths else None
        for item in cfg.get("檢核項目", []):
            item = {**item, "_案件辦理路徑": case_paths, "_案件用途": case_uses}
            if cfg.get("開發樣態認定"):
                item["_開發樣態認定"] = cfg["開發樣態認定"]
            if dpath:
                item["_辦理路徑認定"] = dpath
            run_item(item, site, su, tot, sites, county, log, results)
        log.append("")

    # ★ 搭配清單提醒（2026-08-06 建，社福案漏帶 _共通_農業用地變更 的假設情境）：
    #   只提醒不擋——某些情境確實只想跑局部清單。
    for cl, cfg in loaded_cfgs.items():
        for need in cfg.get("搭配清單", []) or []:
            if need not in a.checklist:
                log.append(f"⚠ {cl}.yaml 建議搭配 {need} 一起跑，本次未帶入"
                           f"（若為刻意省略可忽略）")

    # 法源版本與原文核對狀態（2026-12-01，Codex 檢視 P1）：由規則編號對回規則庫快取，
    # 不用整份清單的「法源查核日期」代表每一條都核對過。
    lib = load_rule_library()
    log.extend(verification_report(results, lib))

    # 總結
    bad = [r for r in results if r.get("判定") in ("╳",)]
    warn = [r for r in results if r.get("判定") in ("△",)]
    ask = [r for r in results if "函詢" in str(r.get("判定")) or "確認" in str(r.get("判定"))]
    log.append("== 總結 ==")
    log.append(f"  ╳ 級觸及 {len(bad)} 項：{[r['名稱'] for r in bad] or '無'}")
    log.append(f"  △ 級觸及 {len(warn)} 項：{[r['名稱'] for r in warn] or '無'}")
    log.append(f"  須函詢／須確認 {len(ask)} 項：{[r['名稱'] for r in ask] or '無'}")
    na = [r for r in results if r.get("判定") == "不適用"]
    if na:
        log.append(f"  不適用 {len(na)} 項：{[r['名稱'] for r in na]}")
    gap = [r for r in results if r.get("法源缺漏")]
    if gap:
        log.append(f"  ⚠ 法源缺漏 {len(gap)} 項（評估事項對照查無或待查，未能確認應適用條文）："
                   f"{[r['名稱'] for r in gap]}")
    if bad:
        log.append("  ★ 有 ╳ 級障礙——依評估順序規則 A1，先解決或確認翻轉條件，"
                   "再投入其他細項檢核")
    log.append("")
    log.append("  法令檢核規則庫已知缺口（若本案用途/縣市剛好落在這幾類，規則庫查不到"
               "不代表沒有規定，須另行查證）：")
    for gap in RULEBASE_KNOWN_GAPS:
        log.append(f"    ・{gap}")

    return log, results, bad


def _gdf_key(site) -> list:
    """基地圖資各列的地號鍵（段＋正規化地號），與 評估範圍.yaml 的地號鍵同一寫法。"""
    from shp_trust_utils import F_LANDNO, F_SEG, normalize_landno
    ln = next((c for c in F_LANDNO if c in site.columns), None)
    sg = next((c for c in F_SEG if c in site.columns), None)
    if not ln:
        raise SystemExit("基地圖資找不到地號欄，無法依分析單元篩選")
    return [f"{str(r[sg]).strip() if sg else ''}{normalize_landno(r[ln])}" for _, r in site.iterrows()]


def _sha(path) -> str:
    import hashlib
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for blk in iter(lambda: fh.read(1 << 20), b""):
            h.update(blk)
    return h.hexdigest()


def geom_hash(site) -> str:
    """基地幾何雜湊：依地號鍵排序後的 WKB，供版本閘門比對資料是否變動。"""
    import hashlib
    keys = _gdf_key(site)
    h = hashlib.sha256()
    for k, g in sorted(zip(keys, site.geometry), key=lambda x: x[0]):
        h.update(k.encode("utf-8")); h.update(g.wkb if g is not None else b"")
    return h.hexdigest()[:16]


def fingerprint(unit, keys, site, scope_hash, joined, checklists, use_override=None) -> dict:
    """單元檢核結果的輸入指紋（2026-12-01 分析單元登記重新設計第二、四處）。
    2026-12-02 加：觸發條件雜湊（適用判定依它）、指定用途類別（--用途類別，影響辦理路徑）。"""
    return {"單元": unit, "地號": sorted(keys), "基地來源": os.path.abspath(joined),
            "觸發條件雜湊": _sha(TRIGGER_JSON)[:16] if os.path.exists(TRIGGER_JSON) else "",
            "事項對照雜湊": _sha(MATTERS_JSON)[:16] if os.path.exists(MATTERS_JSON) else "",
            "指定用途類別": _as_list(use_override),
            "基地幾何雜湊": geom_hash(site), "範圍確認雜湊": scope_hash,   # 整案確認，供追溯
            "單元範圍雜湊": __import__("scope_decision").unit_scope_hash(unit, keys),   # 版本閘門比這個（R8-1）
            "規則庫雜湊": _sha(RULE_LIB_CSV)[:16] if os.path.exists(RULE_LIB_CSV) else "",
            "清單雜湊": {cl: _sha(os.path.join(CFG_DIR, cl + ".yaml"))[:16] for cl in checklists},
            "產出時間": datetime.datetime.now().isoformat(timespec="seconds")}


def _write(dest, log, results, meta):
    os.makedirs(dest, exist_ok=True)
    txt = "\n".join(log)
    print(txt)
    io.open(os.path.join(dest, "禁止事由檢核.txt"), "w", encoding="utf-8").write(txt)
    io.open(os.path.join(dest, "禁止事由檢核.json"), "w", encoding="utf-8").write(
        json.dumps({**meta, "結果": results}, ensure_ascii=False, indent=1))
    print(f"\n→ {os.path.join(dest, '禁止事由檢核.txt')} / .json")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--joined", required=True, help="基地 shp（②的面積join）")
    ap.add_argument("--checklist", nargs="+", required=True,
                    help="config/檢核清單/ 下的 yaml 名（免副檔名，可多份）")
    ap.add_argument("--sites", default=None, help="案場面 shp（有則逐案場輸出）")
    ap.add_argument("--out", default=None, help="案件資料夾（預設＝基地 shp 上兩層）")
    ap.add_argument("--用途類別", dest="用途類別", nargs="+", default=None,
                    help="指定當案用途類別（清單列多種定位時必填，如養生村：住宅社區 或 社會福利設施）")
    ap.add_argument("--辦理路徑", dest="辦理路徑", nargs="+", default=None,
                    choices=["變更編定", "開發許可", "容許使用", "臨時使用", "都計變更", "興辦事業計畫變更",
                             "農村社區土地重劃"],
                    help="指定本案辦理路徑（申請範圍只取宗地一部分等，面積推算不適用時）")
    ap.add_argument("--申請面積_公頃", dest="申請面積", type=float, default=None,
                    help="申請範圍面積（只取宗地一部分且無範圍幾何時）；適用條件與辦理路徑的面積門檻改用此值")
    ap.add_argument("--unit", default=None, help="只跑某一個已確認的分析單元")
    ap.add_argument("--all-units", action="store_true", help="逐一跑全部已確認的分析單元")
    a = ap.parse_args()

    site_all = gpd.read_file(a.joined, engine="pyogrio")
    sites = gpd.read_file(a.sites, engine="pyogrio") if a.sites else None
    case_dir = a.out or os.path.dirname(os.path.dirname(os.path.abspath(a.joined)))
    global CASE_DIR, APPLY_HA
    CASE_DIR = case_dir
    APPLY_HA = a.申請面積
    # 評估範圍（2026-12-01 使用者裁示＋分析單元登記重新設計）：正式檢核**逐分析單元**、只拿該單元的地號計算；
    # 範圍未確認時只能做初步辨識，輸出到 檢核/_初步辨識/、標用途、以非零碼結束
    import scope_decision as _sd
    units, shash, serr = _sd.confirmed_units(case_dir)
    if not (a.unit or a.all_units):
        log, results, bad = _run(site_all, a, sites)
        note = ("⚠ 初步辨識：未指定分析單元（--unit／--all-units），不可作為正式分析結論" if units else
                f"⚠ 初步辨識：評估範圍未確認，不可作為正式分析結論（{serr}）")
        log.insert(0, note)
        for r in results:
            r["用途"] = "初步辨識"
        _write(os.path.join(case_dir, "檢核", "_初步辨識"), log, results,
               {"用途": "初步辨識", "說明": note, "地號": sorted(_gdf_key(site_all)),
                "評估完整度": COVERAGE["評估完整度"], "評估完整度說明": COVERAGE["說明"]})
        return 2
    if serr:
        print(f"✖ 評估範圍未確認，不能跑正式檢核：{serr}")
        return 3
    targets = list(units) if a.all_units else [a.unit]
    if a.unit and a.unit not in units:
        print(f"✖ 分析單元「{a.unit}」不在已確認範圍中：{list(units)}")
        return 3
    keys = _gdf_key(site_all)
    code = 0
    for u in targets:
        want = set(units[u])
        mask = [k in want for k in keys]
        got = {k for k, m in zip(keys, mask) if m}
        if got != want or sum(mask) != len(want):
            print(f"✖ 分析單元「{u}」的地號與基地圖資對不上：缺 {sorted(want - got)[:5]}，"
                  f"重複 {sum(mask) - len(got)} 筆——不計算，請先修正圖資或重新確認範圍")
            code = 3
            continue
        site = site_all[mask].copy()
        log, results, bad = _run(site, a, sites)
        fp = fingerprint(u, got, site, shash, a.joined, a.checklist, a.用途類別)
        fp["指定辦理路徑"] = list(a.辦理路徑 or [])
        fp["指定申請面積_公頃"] = a.申請面積
        log.insert(0, f"分析單元：{u}（{len(got)} 筆；範圍確認雜湊 {shash}）")
        for r in results:
            r["用途"] = "正式"
        _write(os.path.join(case_dir, "檢核", u), log, results,
               {"用途": "正式", "輸入指紋": fp,
                "評估完整度": COVERAGE["評估完整度"], "評估完整度說明": COVERAGE["說明"]})
        code = max(code, 1 if bad else 0)
        if COVERAGE["評估完整度"] != "完整" and not bad:
            code = max(code, 4)        # 4＝缺目的事業法令，流程應暫停（先補法令與用途清單）
    return code


if __name__ == "__main__":
    sys.exit(main())

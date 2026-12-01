"""案件成果歸檔上 NAS（CLAUDE.md「案件生命週期與NAS歸檔」⑤ 的固化工具，2026-11-30）。

把本機 outputs/<案> 依 NAS 案件整理規則分流進標準結構（00_案件索引／01_原始資料／02_GIS工作／
03_評估成果／05_評估歷程），只複製、不覆寫、逐檔 MD5 驗證；**不刪本機**（刪不刪由使用者決定）。
整理規則本身屬 NAS整理 專案；本工具只照該規則與使用者在本專案定案的做法執行，規則有變請同步這裡。

兩個子命令：
  plan  只讀：建議案號（類別×縣市×年各自編序號，2026-11-27 使用者定案「照實務」）、
        列出 NAS 上疑似同標的舊案、印出檔案分流統計。
  run   實際複製。--target 給 NAS 相對路徑（可用 plan 建議的那個，或既有案件＝併入舊案）。

用法：
  python -X utf8 scripts/archive_to_nas.py plan --case <本機案名> --category SWF --title 臺南後壁南海段社福評估
  python -X utf8 scripts/archive_to_nas.py run  --case <本機案名> --target "02非都市土地\\004社福機構\\臺南市\\2026…_EV-NUR-SWF-TNN-2026-002_…"
      [--sub <方案名>]   同一 NAS 案件放第二個本機方案（GIS 放 02_GIS工作\\<方案>\\、其餘檔名加前綴）

坑（2026-11-27 首次大批歸檔實踩，皆已內建）：
  ‧ NAS 路徑一律 \\\\ 開頭（單反斜線會靜默寫進 C:\\192.168…）。
  ‧ qgz 與其引用檔維持原相對配置（拆開會讓 NAS 上的 qgz 缺圖層）；.aux.xml 跟著影像本體走。
  ‧ shp 檔組任一成員與既有檔衝突 → 整組加尾碼，不可只換 .dbf（會拆散檔組）。
  ‧ 案件內任何位置已有相同內容（MD5）就不再複製；同名不同內容不覆寫，改加尾碼或移 05。
  ‧ 檔名含「備份／backup」的簡報 → 05_評估歷程；產線工作檔（腳本、出圖清單、.dump.txt、log、
    圖磚快取、_work、_parts、_nluz_out 暫存）不入案。
"""
from __future__ import annotations

import argparse
import hashlib
import re
import shutil
import sys
import zipfile
from collections import Counter
from datetime import date
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
NAS = Path(r"\\192.168.1.134\Public-TN\1. 案件統整\2. 評估案件")
assert str(NAS).startswith("\\\\"), "NAS 路徑必須是 \\\\ 開頭的 UNC"
REQUIRE_UNC = True   # 只有測試在暫存目錄跑 run 時才關

# ── NAS 整理規則的代碼表（來源：NAS整理/claude_code_案件整理規則.md）───────────
CAT_NUR = {"UNK": "000無明確標的", "REN": "001再生能源", "IP": "002產業園區", "RES": "003住宅開發",
           "SWF": "004社福機構", "REL": "005宗教機構", "LFA": "006休閒農場", "ADJ": "007毗鄰擴大",
           "SFR": "008特登工廠", "AGR": "009農業容許(非光電)", "CDP": "010變更開發計畫",
           "EWK": "011土石方相關", "OTH": "012其它"}
CAT_UP = {"UNK": "000無明確標的", "AGR": "001農業區變更", "IND": "002工業區變更", "ADJ": "003毗鄰擴大",
          "SFR": "004特登工廠", "PUB": "005公共設施用地變更", "PRO": "006保護區變更",
          "URN": "007都市更新", "OTH": "008其它"}
COUNTY = {"臺北市": "TPE", "新北市": "NTP", "桃園市": "TAO", "臺中市": "TXG", "臺南市": "TNN",
          "高雄市": "KHH", "新竹市": "HSZ", "嘉義市": "CYI", "基隆市": "KEE", "新竹縣": "HSQ",
          "苗栗縣": "MIA", "彰化縣": "CHW", "南投縣": "NAN", "雲林縣": "YUN", "嘉義縣": "CYQ",
          "屏東縣": "PIF", "宜蘭縣": "ILA", "花蓮縣": "HUA", "臺東縣": "TTT", "金門縣": "KIN",
          "澎湖縣": "PEN", "連江縣": "LIE"}

# ── 分流規則 ─────────────────────────────────────────────
EXCL_DIR = {"_tilecache", "_work", "_parts", "__pycache__"}
EXCL = re.compile(r"(\.py$|^05_出圖清單|\.dump\.txt$|^00_總區位圖\.png$|^_grid_bg\.png$|\.log$|^batches\.json$|"
                  r"^sites_status\.csv$|^Thumbs\.db$|^desktop\.ini$|^~\$|^_nluz_out|進度\.json$|_backup\.)", re.I)
BACKUP = re.compile(r"(備份|backup|_bak)", re.I)
# 簡報產生腳本入案（使用者 2026-12-01 定案，NAS整理規則第 7 行）：只此一支，其餘 .py 仍不入案
DECK_SCRIPT = {"build_deck.py"}
SHP_EXT = {".shp", ".dbf", ".shx", ".prj", ".cpg", ".qmd", ".sbn", ".sbx", ".qix", ".qpj", ".kml", ".kmz",
           ".geojson", ".gpkg"}
RESULT = re.compile(r"(檢核|統計|綠帶|環敏|環境敏感|周邊使用地|國土功能分區|灌排|區位圖_道路基準|計算式|環域|"
                    r"分塊面積|連通|對帳|解析|欄位對照|聚落|坡度|臨路比對)")


def deck_states(src: Path) -> list:
    """簡報定稿狀態（2026-12-01 Codex 複查修正）：回 [(pptx 檔名, 狀態, 說明)]。

    狀態取自 deck_layout.deck_state（完整檔案雜湊，改字級、高度、圖片都抓得到）：
    「已修改」→ 內容檔不可重產；「未偵測到變動」→ 未經重建比對，不等於已驗證可重產；
    「內容檔已變更」→ build_deck.py 產出後被改；「無法確認」→ 沒有產出紀錄或內容檔遺失。
    有 build_deck.py 卻找不到任何簡報，列「無法確認」；有簡報卻沒有 build_deck.py，每份也列「無法確認」
    （Codex 第三輪 N8：不可用空清單代表沒事）。兩者都沒有才回空清單。"""
    decks = [p for p in sorted(src.glob("*.pptx")) if not BACKUP.search(p.name) and not p.name.startswith("~$")]
    if not (src / "build_deck.py").exists():
        return [(p.name, "無法確認", "沒有內容檔 build_deck.py（人工製作或內容檔遺失），無法重產") for p in decks]
    sys.path.insert(0, str(REPO / "scripts"))
    from deck_layout import deck_state
    if not decks:
        return [("（無簡報檔）", "無法確認", "有 build_deck.py 但案件資料夾沒有簡報輸出")]
    out = []
    for p in decks:
        try:
            st, why = deck_state(str(p))
        except Exception as e:                       # 讀不了一律當無法確認，寧嚴勿漏
            st, why = "無法確認", f"雜湊比對失敗：{e}"
        out.append((p.name, st, why))
    return out


def deck_note(states: list, dest_names: dict, label: str) -> str:
    """寫進 NAS 的簡報重產狀態說明。dest_names：來源檔名 → NAS 實際檔名。"""
    lines = [f"## {date.today():%Y-%m-%d} {label}", ""]
    for n, st, why in states:
        lines.append(f"- {dest_names.get(n, n)}：**{st}**——{why}")
    if any(st == "已修改" for _, st, _ in states):
        lines += ["", "上列「已修改」的簡報為最終權威檔，**不可用 build_deck.py 重產**，否則會蓋掉人工修改；"
                  "要沿用內容檔，須先把定稿的修改逐頁回寫，並以新格式範本"
                  "（skill parcel-briefing-deck/references/build_deck_範本.py）核對。"]
    lines += ["", "「未偵測到變動」只代表簡報與產出時一致，未經重建比對，不等於已驗證可重產。", ""]
    return "\n".join(lines)

def copy_no_overwrite(src: Path, dst: Path) -> Path:
    """複製到 dst；dst 已存在就依序試 _2、_3…，以「不存在才建立」（xb）開檔，**絕不覆寫既有檔**
    （Codex 第五輪 R5-6：原本只試一次 _2，_2 也存在時 copy2 直接覆寫既有歷程檔）。回傳實際寫入路徑。"""
    dst.parent.mkdir(parents=True, exist_ok=True)
    for i in range(1, 1000):
        cand = dst if i == 1 else dst.with_name(f"{dst.stem}_{i}{dst.suffix}")
        try:
            fh = open(cand, "xb")
        except FileExistsError:
            continue
        with fh, open(src, "rb") as s:
            shutil.copyfileobj(s, fh)
        shutil.copystat(src, cand)
        return cand
    raise OSError(f"{dst} 的 _2～_999 都已存在")


def md5(p: Path) -> str:
    h = hashlib.md5()
    with open(p, "rb") as f:
        for b in iter(lambda: f.read(1 << 20), b""):
            h.update(b)
    return h.hexdigest()


def qgz_refs(q: Path) -> set:
    """qgz 以相對路徑（./）引用的本案檔案（shp 含附屬檔）。"""
    with zipfile.ZipFile(q) as z:
        xml = z.read([n for n in z.namelist() if n.endswith(".qgs")][0]).decode("utf-8", "replace")
    out = set()
    for ds in re.findall(r"<datasource>([^<]+)</datasource>", xml):
        p = ds.split("|")[0].replace("&amp;", "&")
        if not p.startswith("./"):
            continue
        f = q.parent / p[2:]
        if f.suffix.lower() == ".shp":
            out.update(f.parent.glob(f.stem + ".*"))
        elif f.exists():
            out.add(f)
    return {x.resolve() for x in out}


def classify(src: Path, f: Path, refs: set, gis_sub: str) -> Path:
    """單檔 → 案件內相對目的地（純函式，供單測）。"""
    rel = f.relative_to(src); ext = f.suffix.lower(); n = f.name
    if n.lower().endswith(".aux.xml"):
        owner = f.with_name(n[:-8]).resolve()
        return (Path("02_GIS工作") / gis_sub / rel) if owner in refs else Path("02_GIS工作") / "空照及其他" / n
    if ext == ".qgz" or f.resolve() in refs:
        return Path("02_GIS工作") / gis_sub / rel
    if n == "STATE.md":
        return Path("00_案件索引") / "STATE_產線進度與案件事實.md"
    if n in DECK_SCRIPT and rel.parent == Path("."):
        return Path("00_案件索引") / "產線工作檔" / n
    if n == "_SESSION_STATE.md":
        return Path("00_案件索引") / "產線工作紀錄_SESSION_STATE.md"
    if ext == ".pptx" and BACKUP.search(n):
        return Path("05_評估歷程") / n.lstrip("_")
    if "法規佐證" in rel.parts or n.startswith("法源_"):
        return Path("01_原始資料") / "參考資料" / n
    in_maps = any(p in rel.parts for p in ("圖檔_maxmap", "圖檔", "隔離綠帶", "緩衝綠帶"))
    if ext == ".pptx" or (ext == ".pdf" and ("_qa" in rel.parts or rel.parent == Path("."))) or \
       (ext in (".png", ".jpg", ".jpeg", ".rar", ".zip") and (in_maps or rel.parent == Path("."))):
        return Path("03_評估成果") / n
    if ext in (".json", ".txt", ".csv", ".xlsx") and (RESULT.search(n) or ("臨路評估" in rel.parts and n == "成果.xlsx")):
        return Path("03_評估成果") / ("臨路評估成果.xlsx" if n == "成果.xlsx" else n)
    if ext in (".xls", ".xlsx") or re.search(r"清冊|中繼檔|謄本|地籍圖|地號", n):
        return Path("01_原始資料") / "土地清冊" / n
    if ext in SHP_EXT or ext == ".zip" or (ext in (".csv", ".json") and len(rel.parts) > 1):
        stem = f"{f.stem}_{rel.parts[0]}" if f.stem in ("sites", "sitemap", "features") and len(rel.parts) > 1 else f.stem
        return Path("02_GIS工作") / "shp" / (stem + f.suffix)
    if ext in (".tif", ".tiff", ".jpg", ".png"):
        return Path("02_GIS工作") / "空照及其他" / n
    return Path("01_原始資料") / "其他原始資料" / n


def build_plan(src: Path, case: Path, sub: str = ""):
    """回傳 (動作清單, 統計)；動作＝("複製"|"舊版移05", 來源, 目的)。不寫任何東西。"""
    files = [p for p in src.rglob("*") if p.is_file() and not (EXCL_DIR & set(p.relative_to(src).parts))]
    keep = [p for p in files if not EXCL.search(p.name) or (p.suffix.lower() == ".pptx" and BACKUP.search(p.name))
            or (p.name in DECK_SCRIPT and p.parent == src)]
    refs = set()
    for q in src.glob("*.qgz"):
        refs |= qgz_refs(q)

    def is_gis_set(f):
        return f.suffix.lower() == ".qgz" or f.resolve() in refs or \
            (f.name.lower().endswith(".aux.xml") and f.with_name(f.name[:-8]).resolve() in refs)

    idx = {}
    if case.exists():
        for p in case.rglob("*"):
            if p.is_file():
                idx.setdefault(p.stat().st_size, []).append(p)

    def dup_anywhere(f):
        """案內已有相同內容 → 回那個既有檔的路徑（說明檔要記實際位置，Codex 第三輪 N9）；否則 None。"""
        h = md5(f)
        return next((x for x in idx.get(f.stat().st_size, []) if md5(x) == h), None)

    gis_sub = sub
    if not gis_sub:
        for f in keep:
            if is_gis_set(f):
                to = case / classify(src, f, refs, "")
                if to.exists() and md5(to) != md5(f):
                    gis_sub = f"本機最終版_{src.name}"; break
    targets = {f: case / classify(src, f, refs, gis_sub) for f in keep}
    clash = {(t.parent, t.stem) for f, t in targets.items()
             if "02_GIS工作" in t.parts and not is_gis_set(f) and t.exists() and md5(t) != md5(f)}
    acts, stat, seen, dup_map = [], Counter(), set(), {}
    for f in keep:
        to = targets[f]
        if (same := dup_anywhere(f)) is not None:
            dup_map[f] = same
            stat["已有相同"] += 1; continue
        if sub and not is_gis_set(f) and "00_案件索引" not in to.parts:
            to = to.with_name(f"{sub}_{to.name}")
        if "02_GIS工作" in to.parts and not is_gis_set(f) and (to.parent, to.stem) in clash:
            to = to.with_name(f"{to.stem}_本機最終版{to.suffix}"); stat["GIS同名加尾碼"] += 1
        elif to.exists() and md5(to) != md5(f):
            if "00_案件索引" in to.parts:
                to = to.with_name(f"{to.stem}_本機最終版{to.suffix}"); stat["索引同名加尾碼"] += 1
            elif f.stat().st_mtime > to.stat().st_mtime:
                acts.append(("舊版移05", to, case / "05_評估歷程" / to.name)); stat["外層舊版移05"] += 1
            else:
                to = case / "05_評估歷程" / f"{f.stem}_本機最終版{f.suffix}"; stat["本機較舊入05"] += 1
        while str(to).lower() in seen:
            to = to.with_name(f"{to.stem}_2{to.suffix}")
        seen.add(str(to).lower())
        acts.append(("複製", f, to)); stat["複製"] += 1
    stat["不入案(工作檔)"] = len(files) - len(keep)
    stat["_gis_sub"] = gis_sub
    # 去重對照要套用同批的「舊版移05」（Codex 第四輪 R4-7）：既有相同檔若被移走，記它的新位置
    moves = {old: new for a_, old, new in acts if a_ == "舊版移05"}
    stat["_dup_map"] = {f: moves.get(p, p) for f, p in dup_map.items()}   # 來源 → 案內既有相同檔的最終位置
    return acts, stat


def county_of(src: Path) -> str:
    for p in (src / "cadastre" / "基地.shp", *sorted(src.glob("joined/*.shp"))):
        if p.exists():
            import geopandas as gpd
            g = gpd.read_file(p, rows=1)
            for c in ("縣市", "20251201_1"):
                if c in g.columns:
                    return str(g[c].iloc[0]).replace("台", "臺")
    return ""


def is_urban(src: Path) -> bool:
    p = src / "cadastre" / "基地.shp"
    if not p.exists():
        return False
    import geopandas as gpd
    g = gpd.read_file(p)
    return "使分" in g.columns and g["使分"].isna().all()


def suggest(src: Path, category: str, title: str, when: str):
    bucket = "01都市計畫" if is_urban(src) else "02非都市土地"
    cats, pre = (CAT_UP, "UP") if bucket.startswith("01") else (CAT_NUR, "NUR")
    if category not in cats:
        raise SystemExit(f"類別代碼 {category} 不在 {bucket} 的代碼表：{', '.join(cats)}")
    cty = county_of(src)
    code = COUNTY.get(cty)
    if not code:
        raise SystemExit(f"讀不到縣市或縣市碼（{cty!r}），請手動給 --target")
    year = when[:4]
    folder = NAS / bucket / cats[category] / cty
    used = []
    if folder.exists():
        for d in folder.iterdir():
            m = re.search(rf"EV-{pre}-{category}-{code}-{year}-(\d{{3}})", d.name)
            if m:
                used.append(int(m.group(1)))
    seq = max(used, default=0) + 1
    name = f"{when}_EV-{pre}-{category}-{code}-{year}-{seq:03d}_{title}"
    return Path(bucket) / cats[category] / cty / name


def local_terms(src: Path) -> dict:
    """本機案的比對鍵：段名、小段碼（如 CD0053）、新舊地號對照的新段碼。"""
    import geopandas as gpd
    import pandas as pd
    names, rows = set(), []
    for p in (src / "cadastre" / "基地.shp", *sorted(src.glob("joined/*.shp"))):
        if p.exists():
            g = gpd.read_file(p, ignore_geometry=True)
            for c in ("段", "20251201_3"):
                if c in g.columns:
                    for s in g[c].dropna().unique():
                        s = str(s)
                        names.add(re.sub(r"(段|小段)$", "", s))
                        m = re.match(r"(.+?)段(.+?)小段$", s)
                        rows.append((m.group(1), m.group(2)) if m else (re.sub(r"段$", "", s), ""))
    codes = set()
    idx_p = REPO / "config" / "section_index.csv"
    if idx_p.exists() and rows:
        idx = pd.read_csv(idx_p, dtype=str, encoding="utf-8").fillna("")
        for sec, small in rows:
            codes |= set(idx[(idx["段"] == sec) & (idx["小段"] == small)]["小段碼"])
    new_codes = set()
    for p in src.glob("*新舊地號對照*.csv"):
        d = pd.read_csv(p, dtype=str, encoding="utf-8-sig")
        if "新段碼" in d.columns:
            new_codes |= {s.zfill(4) for s in d["新段碼"].dropna()}
    return {"names": {n for n in names if n}, "codes": codes, "new_codes": new_codes}


def _case_info(d: Path) -> tuple:
    """NAS 舊案的索引與清冊文字（STATE／整理紀錄、土地清冊 csv、sitemap，只讀小檔），
    以及其新舊地號對照 csv 的「新段碼」集合。"""
    import csv
    import io
    out, nc = [], set()
    for pat in ("00_案件索引/*.md", "01_原始資料/土地清冊/*.csv", "02_GIS工作/shp/sitemap*.csv"):
        for f in d.glob(pat):
            try:
                if f.stat().st_size >= 5_000_000:
                    continue
                t = f.read_bytes().decode("utf-8-sig", "replace")
            except OSError:
                continue
            out.append(t)
            if f.suffix.lower() == ".csv" and "新舊地號" in f.name:
                for r in csv.DictReader(io.StringIO(t)):
                    if (r.get("新段碼") or "").strip().isdigit():
                        nc.add(r["新段碼"].strip().zfill(4))
    return "\n".join(out), nc


def match_case(d: Path, terms: dict, text: str, nas_new_codes: set = frozenset()) -> list:
    """回傳命中理由（純函式，供單測）。段名比資料夾名與內文；段碼只比帶前綴的小段碼（如 CD0053）；
    4 碼新段碼只與舊案新舊地號對照的「新段碼」欄比對（單獨比 4 碼數字太容易誤中日期等）。"""
    why = [f"資料夾名含「{n}」" for n in sorted(terms["names"]) if n in d.name]
    why += [f"案內文件含段名「{n}」" for n in sorted(terms["names"]) if n not in d.name and n in text]
    why += [f"案內文件含段碼 {c}" for c in sorted(terms["codes"]) if c and c in text]
    why += [f"舊案新舊地號對照含新段碼 {c}" for c in sorted(set(terms["new_codes"]) & set(nas_new_codes))]
    return why


def same_subject(src: Path) -> list:
    """在 NAS 兩桶同縣市下找疑似同標的舊案（只列出，不自動併）。
    2026-12-01 起除資料夾名外，也比對舊案 STATE／清冊／sitemap 內的段名與段碼——
    重測改段名的案子（友蚋段赤皮湖小段 CD0053 → 友二東段 CD0208）資料夾名多寫地名，只比名稱會漏。"""
    terms = local_terms(src)
    cty = county_of(src)
    hits = []
    for b in ("01都市計畫", "02非都市土地"):
        for d in (NAS / b).glob(f"*/{cty or '*'}/*"):
            if d.is_dir():
                why = match_case(d, terms, *_case_info(d))
                if why:
                    hits.append(f"{d.relative_to(NAS)}（{'；'.join(why[:3])}）")
    return sorted(hits)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sp = ap.add_subparsers(dest="cmd", required=True)
    for n in ("plan", "run"):
        p = sp.add_parser(n)
        p.add_argument("--case", required=True, help="本機 outputs 下的案名")
        p.add_argument("--target", help="NAS 相對路徑（run 必填；plan 可省，改用 --category/--title 建議）")
        p.add_argument("--category", help="類別代碼（SWF／REN／OTH…，見 NAS 整理規則）")
        p.add_argument("--title", help="案名（建議案號用）")
        p.add_argument("--date", default=None, help="YYYYMMDD，預設取本機案名開頭日期")
        p.add_argument("--sub", default="", help="方案名：同一 NAS 案件放第二個本機方案")
    a = ap.parse_args(argv)
    src = REPO / "outputs" / a.case
    if not src.is_dir():
        raise SystemExit(f"找不到 {src}")
    when = a.date or (re.match(r"(\d{8})", a.case).group(1) if re.match(r"\d{8}", a.case) else date.today().strftime("%Y%m%d"))
    if a.target:
        target = Path(a.target)
    elif a.cmd == "plan" and a.category and a.title:
        target = suggest(src, a.category, a.title, when)
    else:
        raise SystemExit("run 需 --target；plan 需 --target 或 --category＋--title")
    case = NAS / target
    if REQUIRE_UNC and not str(case).startswith("\\\\"):
        raise SystemExit("目的地不是 \\\\ 開頭的 NAS 路徑")
    acts, stat = build_plan(src, case, a.sub)
    print(f"目的地：{target}（{'既有案件，併入' if case.exists() else '新建'}）")
    print("分流：" + "、".join(f"{k}{v}" for k, v in stat.items() if v and not k.startswith("_")))
    if stat["_gis_sub"]:
        print(f"  GIS（qgz＋引用檔）放 02_GIS工作\\{stat['_gis_sub']}\\")
    for a_, x, y in acts:
        if a_ == "舊版移05" or x.suffix.lower() == ".pptx":
            print(f"  {a_}：{x.name} → {y.relative_to(case)}")
    states = deck_states(src)
    note_name = f"簡報重產狀態{("_" + a.sub) if a.sub else ""}.md"
    for n, st, why in states:
        print(f"  {"⚠" if st != "未偵測到變動" else "・"} 簡報 {n}：{st}——{why}（寫入 {note_name}）")
    if a.cmd == "plan":
        hits = same_subject(src)
        if hits:
            print("疑似同標的舊案（若確為同標的，應改 --target 併入舊案或請使用者確認）：")
            for h in hits[:15]:
                print("  " + h)
        else:
            print("同縣市舊案的資料夾名、STATE、清冊、sitemap 皆查無本案段名／段碼——"
                  "舊案若無這些檔（早期人工歸檔），仍請以地名／業主名人工確認")
        return 0
    bad = 0
    # 簡報來源檔名 → NAS 上**驗證過**的實際位置（相對案件資料夾）：去重略過者記既有檔，
    # 複製成功者記實際目的檔（含方案前綴／尾碼），MD5 不符者記「未歸檔」（Codex 第三輪 N9）
    dup_decks = {f: p for f, p in stat["_dup_map"].items() if f.suffix.lower() == ".pptx"}
    dest_names, actual = {}, {}            # actual：計畫目的地 → 實際寫入位置（撞名時加尾碼）
    for a_, x, y in [t for t in acts if t[0] == "舊版移05"] + [t for t in acts if t[0] == "複製"]:
        try:
            got = copy_no_overwrite(x, y)
        except OSError as e:
            print(f"  ✖ 複製失敗 {x} → {y}：{e}"); bad += 1
            if x.suffix.lower() == ".pptx" and a_ == "複製":
                dest_names[x.name] = "（未歸檔：複製失敗）"
            continue
        actual[y] = got
        if md5(x) != md5(got):
            print("  ✖ MD5 不符", got); bad += 1
            if x.suffix.lower() == ".pptx" and a_ == "複製":
                dest_names[x.name] = "（未歸檔：複製後 MD5 不符）"
            continue
        if a_ == "舊版移05":
            x.unlink()
        elif x.suffix.lower() == ".pptx":
            dest_names[x.name] = str(got.relative_to(case))
    # 去重略過的簡報：套用實際搬移位置後重新驗證存在且內容相同，才記它的位置；不符算未完成（Codex 第五輪 R5-6）
    for f, p in dup_decks.items():
        p = actual.get(p, p)
        if p.exists() and md5(p) == md5(f):
            dest_names[f.name] = str(p.relative_to(case))
        else:
            dest_names[f.name] = "（未確認：案內相同檔已移動或內容不同，請人工核對）"
            print(f"  ✖ 簡報 {f.name} 的案內相同檔位置無法確認"); bad += 1
    if states:   # 依方案分檔、只附加不覆寫，第二方案不會蓋掉第一方案的紀錄
        note = case / "00_案件索引" / "產線工作檔" / note_name
        note.parent.mkdir(parents=True, exist_ok=True)
        with open(note, "a", encoding="utf-8") as fh:
            fh.write(deck_note(states, dest_names, f"本機 outputs\\{a.case}" + (f"（方案 {a.sub}）" if a.sub else "")))
    log = case / "00_案件索引" / "整理紀錄.md"
    log.parent.mkdir(parents=True, exist_ok=True)
    with open(log, "a", encoding="utf-8") as fh:
        fh.write(f"\n\n## {date.today():%Y-%m-%d} 地籍產線成果歸檔（本機 outputs\\{a.case}"
                 + (f"，方案 {a.sub}" if a.sub else "") + "）\n"
                 f"- 依案件整理規則分流 {stat['複製']} 檔（只複製不覆寫、MD5 逐檔驗證），與案內既有相同者 "
                 f"{stat['已有相同']} 檔略過，產線工作檔 {stat['不入案(工作檔)']} 檔不入案。\n"
                 + (f"- qgz 與引用檔置於 `02_GIS工作\\{stat['_gis_sub']}\\`，維持相對配置，勿當重複檔刪除。\n"
                    if stat["_gis_sub"] else "- `02_GIS工作` 內 qgz 與其引用檔維持原相對配置，勿當重複檔刪除。\n")
                 + (f"- 案內較舊之同名成果 {stat['外層舊版移05']} 檔移至 `05_評估歷程`。\n" if stat["外層舊版移05"] else "")
                 + (f"- 簡報重產狀態：{'；'.join(f'{dest_names.get(n, n)} {st}' for n, st, _ in states)}，"
                    f"說明見 `00_案件索引\\產線工作檔\\{note_name}`。\n" if states else ""))
    print(f"完成：失敗或未確認 {bad}；本機資料夾未刪（確認後由使用者決定）")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())

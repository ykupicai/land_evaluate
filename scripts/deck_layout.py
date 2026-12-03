# -*- coding: utf-8 -*-
"""簡報版面引擎 — parcel-briefing-deck 寫作規則（30 條）的**唯一實作處**

★ 案件成果沉澱機制（2026-07-29 建立）：
  各案的 build_deck.py **只寫內容**（頁面文字、表格數據、圖檔名），
  版面、字體、項目符號、總表格式全部 import 本模組。
  版面規則要改（使用者再定案時），**改這裡一次、所有案子重跑即生效**，
  不再於每個案件資料夾各改一份副本（西港/安南時期的做法，兩案重複 130 行）。

案件端最小用法（outputs/<案>/build_deck.py）：
    import os, sys
    HERE = os.path.dirname(os.path.abspath(__file__))
    sys.path.insert(0, os.path.join(HERE, "..", "..", "scripts"))
    from deck_layout import *
    init(HERE, "<案名>評估簡報.pptx")
    s = new(); header(s, "基礎資料", "區位及宗基地劃分", 2)
    bullets(s, COL_L, Inches(2.72), COL_W, ["…", "…"])
    table(s, COL_L, Inches(4.79), TBL_W, rows, col_w=[...], size=TBL_SZ)
    pic(s, "001_<案>_區位圖.png", PIC_L, PIC_T, PIC_W)
    sum_page(10, "法令檢核總表", [SUM_HDR_1SITE, …], colw=SUM_COLW_1SITE,
             merge=[(2, 3)], conclusion=["…", "…"])
    save()
  完整範本：skill parcel-briefing-deck/references/build_deck_範本.py
  （★不要拿舊案的 build_deck.py 當範本——2026-08-07 前的案子是舊總表格式，save() 會擋下）

已固化的規則（對應 skill 條號）：
  13 條列用 PowerPoint 項目符號功能（buFont/buChar＋懸掛縮排），非打字「・」
  17 總表：單一案場五欄（評估事項｜相關法規｜法規要求｜基地情形｜判定）、多案場情形與判定逐案場展開；
     同一評估事項多條法規分列跨列合併；整案結論放頁尾文字方塊；「翻轉條件」欄與「執行疑義」列已廢除（save() 攔檢）
  28 交付字串不得含 markdown 標記（save() 會攔檢）
  版式：大圖 L4.93 W8.20／窄左欄 W4.24 12pt／表格 W3.97 10pt／
        總表 L0.27 W12.78 12pt、圖例置標題右側
"""
from __future__ import annotations

import io
import os
import re as _re

from pptx import Presentation
from pptx.util import Inches, Pt, Emu
from pptx.dml.color import RGBColor
from pptx.enum.text import PP_ALIGN, MSO_ANCHOR
from pptx.oxml.ns import qn
from PIL import Image

__all__ = [
    "Inches", "Pt", "Emu", "PP_ALIGN", "RGBColor",
    "FONT", "FONT_HEAVY", "FONT_SEMI", "BLACK", "RED", "TOPIC", "ACCENT",
    "CAUTION", "GREY", "HDR", "BORDER", "BLUE", "W", "H",
    "PIC_L", "PIC_T", "PIC_W", "COL_L", "COL_W", "TBL_W", "TBL_SZ",
    "LEGEND", "SUM_L", "SUM_W", "SUM_T", "SUM_COLW", "SUM_SZ", "SUM_HDR",
    "SUM_COLW_1SITE", "SUM_HDR_1SITE",
    "init", "new", "cover", "header", "tb", "set_bullet", "bullets",
    "table", "pic", "sum_page", "save",
]

# ── 樣式 Token（訓練專案「簡報版面設計規範.yaml」定為權威，2026-08-19）──────────
# 字型：思源宋體家族（襯線），取代舊 v1 的微軟正黑體。
FONT = "思源宋體"                    # 內文/表格預設（沿用變數名 FONT 以相容各案 build_deck）
FONT_HEAVY = "思源宋體 Heavy"        # 頁首主標、封面案名
FONT_SEMI = "思源宋體 Medium"        # 頁首副標（2026-09-13 字型三級分工改 Medium；變數名沿用以相容各案 build_deck）
BLACK = RGBColor(0, 0, 0)
RED = RGBColor(0xC0, 0, 0)            # 缺圖警告等
TOPIC = RGBColor(0xA6, 0x51, 0x49)   # 頁首副標（磚紅，YAML section_topic_label.default）
ACCENT = RGBColor(0x4A, 0x8C, 0x7A)  # 頁首色條（灰綠，case_accent；逐案可於 build_deck 覆寫）
CAUTION = RGBColor(0xE9, 0x45, 0x41) # 提醒紅字（YAML caution_text）
GREY = RGBColor(0x80, 0x80, 0x80)
HDR = RGBColor(0xE7, 0xE6, 0xE6)     # 表頭淺灰（YAML table_header_fill）
BORDER = "808080"                     # 表格框線色（YAML table_border，約 0.75pt）
BLUE = RGBColor(0x1F, 0x38, 0x64)    # 封面雙線（YAML cover_footer_line）
W, H = Inches(13.333), Inches(7.5)

# 內頁版式（YAML content_split_page 定為權威：左欄較寬靠左、右圖更寬更靠左、頂到頁首下）
PIC_L, PIC_T, PIC_W = Inches(4.30), Inches(1.00), Inches(8.90)
COL_L, COL_W = Inches(0.12), Inches(4.00)
TBL_W = Inches(3.90)
TBL_SZ = 10

# 圖例只留 ○△╳（2026-08-07 兩案人工修正版定案）；非判定項在判定欄填「--」。
LEGEND = "○ 具可行性　　△ 需經後續作業／審議認定　　╳ 不具可行性"
# 總表版式（2026-07-29 使用者手改值：加寬、12pt、圖例移標題右側）
SUM_L, SUM_W, SUM_T = Inches(0.27), Inches(12.78), Inches(1.20)
SUM_COLW = [1.00, 1.71, 3.01, 2.90, 2.90, 0.62, 0.62]
SUM_SZ = 12
SUM_HDR = ["評估事項", "相關法規", "法規要求", "S001 基地情形", "S002 基地情形",
           "S001", "S002"]
# 單一案場案件用：五欄（2026-08-07 定案，2026-12-01 引擎同步）。
# 「翻轉條件／須辦事項」欄已廢除，事實與出路一格寫完放進「基地情形」。
SUM_COLW_1SITE = [1.10, 1.75, 4.40, 4.90, 0.62]
SUM_HDR_1SITE = ["評估事項", "相關法規", "法規要求", "基地情形", "判定"]
# 已廢除的舊格式字樣：出現在總表即擋下存檔（2026-12-01，左鎮案照抄舊案範本實錯）
_LEGACY_SUM_MARKERS = ("翻轉條件", "執行疑義")
# 頁尾結論文字方塊位置（表格外、頁面底部）
SUM_CONC_T, SUM_CONC_H = Inches(6.55), Inches(0.85)

# ── 模組狀態（init() 設定）─────────────────────────────
_prs = None
_blank = None
_grid = None
_here = None
_img = None
_out = None


_missing_pics: list = []      # 缺圖登記簿：(頁碼, 檔名)；save() 會據此硬停

# ── 章節字（壹/貳/參…）自動編號與檢查（2026-11-30 使用者定案）──────────
# 起因：章節字原本由各案 build_deck 逐頁手寫 chapter=，漏寫一頁就靜默沒有章節字，
# 刪頁／調頁後還要人工重編（skill 規則38）。改由 header() 依「頁首主標」自動給號：
# 新的主標進位到下一個數字，同一主標的續頁沿用同一個數字；save() 再逐頁驗證。
NUMERALS = ["壹", "貳", "參", "肆", "伍", "陸", "柒", "捌", "玖", "拾",
            "拾壹", "拾貳", "拾參", "拾肆", "拾伍", "拾陸", "拾柒", "拾捌", "拾玖", "貳拾"]
_chapter_log: list = []       # (頁碼, 主標, 章節字或 None)；chapter=False 的頁不登記
_page_log: list = []          # (slide_id, header 寫的頁碼)；save() 依存檔當下實際頁序檢查

# ── 頁碼／交互參照／法規簡稱檢查（2026-12-01，Codex 檢視 P1；同日複查修正）──────────
# 起因：左鎮案改頁序後頁碼與「詳第N頁」交互參照沒跟著改；法規簡稱有「定義前就先用」與
# 「定義了卻只出現一次」兩種錯。頁碼與交互參照超出範圍＝擋下存檔；簡稱問題只提醒。
# ⚠ 交互參照只驗頁碼「存在」，指到的頁是不是那個主題仍須人工看。
_ABBR_RE = _re.compile(r"(?:「([^」]{2,60})」)?（(?:以下)?簡稱「?([^）」]{1,20})」?）")


def _slide_texts():
    """依頁序、圖形序列出 (頁, 文字)；表格逐格。"""
    out = []
    for i, slide in enumerate(_prs.slides, 1):
        for sh in slide.shapes:
            if sh.has_text_frame and sh.text_frame.text.strip():
                out.append((i, sh.text_frame.text))
            if getattr(sh, "has_table", False) and sh.has_table:
                for row in sh.table.rows:
                    for c in row.cells:
                        if c.text.strip():
                            out.append((i, c.text))
    return out


def _check_pages():
    """頁首頁碼須等於**存檔當下**的實際頁序（以 slide_id 對回，調換頁序也抓得到）；
    「第N頁」交互參照須落在 1..總頁數。回傳問題清單。"""
    order = {s.slide_id: i for i, s in enumerate(_prs.slides, 1)}
    bad = [f"第{order[sid]}頁的頁首頁碼寫成 {pg}" for sid, pg in _page_log
           if sid in order and str(pg).strip() and str(pg).strip() != str(order[sid])]
    n = len(order)
    for i, t in _slide_texts():
        for m in _re.finditer(r"第\s*([\d、,，及與至～~\-\s]+?)\s*頁", t):
            for num in _re.findall(r"\d+", m.group(1)):
                if not 1 <= int(num) <= n:
                    bad.append(f"第{i}頁交互參照「{m.group(0)}」超出範圍（全份 {n} 頁）")
    return bad


def _check_abbreviations():
    """法規簡稱：定義前已使用（含同一文字框）、定義後未再使用。回傳提醒清單（不擋存檔）。
    法規全名（定義前「…」內的文字）裡出現的簡稱字樣不算使用。"""
    texts = _slide_texts()
    flat, pos = [], 0                                   # (頁, 全域起點)
    for i, t in texts:
        flat.append((i, pos)); pos += len(t) + 1
    joined = "\n".join(t for _, t in texts)

    def page_at(p):
        return next(i for i, s in reversed(flat) if s <= p)

    defs = list(_ABBR_RE.finditer(joined))
    full_spans = []                                     # 全名與定義括號本身不算「使用」
    for m in defs:
        full_spans.append((m.start(), m.end()))
        if m.group(1):
            for fm in _re.finditer(_re.escape(m.group(1)), joined):
                full_spans.append((fm.start(), fm.end()))

    def uses(ab):
        return [u.start() for u in _re.finditer(_re.escape(ab), joined)
                if not any(s <= u.start() < e for s, e in full_spans)]

    warn, seen = [], set()
    for m in defs:
        ab = m.group(2).strip()
        if not ab or ab in seen:
            continue
        seen.add(ab)
        u = uses(ab)
        before = [p for p in u if p < m.start()]
        if before:
            warn.append(f"簡稱「{ab}」在第{page_at(m.start())}頁才定義，但第{page_at(before[0])}頁已先使用")
        if not [p for p in u if p >= m.end()]:
            warn.append(f"簡稱「{ab}」（第{page_at(m.start())}頁定義）之後未再使用，只出現一次的法規寫全名即可")
    return warn


# ── 簡報檔指紋：判斷定稿是否被修改（2026-12-01 Codex 複查）──────────────────
# 舊的 _dump_pptx 只記位置與文字，改高度、字級、框線、圖片都抓不到。存檔時另存完整檔案
# 雜湊與內容檔／引擎雜湊；判斷結果分三種，**不宣稱「已驗證可重產」**（那需要實際重建比對）。
def _sha256(path) -> str:
    import hashlib
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for b in iter(lambda: fh.read(1 << 20), b""):
            h.update(b)
    return h.hexdigest()


_assets: dict = {}            # pic() 實際放進簡報的圖檔：相對案件資料夾路徑 → 絕對路徑
_SHA_RE = _re.compile(r"^[0-9a-f]{64}$")


def _is_sha(v) -> bool:
    return isinstance(v, str) and bool(_SHA_RE.match(v))


def load_sha_record(meta_path: str):
    """讀 `<pptx>.sha256.json` 並驗格式 → (紀錄, 錯誤說明)。格式不合一律回錯誤（判無法確認），
    不可把「沒有比對基準」說成「已修改」（Codex 第五輪 R5-7）。"""
    import json as _json
    try:
        rec = _json.loads(io.open(meta_path, encoding="utf-8").read())
    except Exception as e:  # noqa: BLE001
        return None, f"產出雜湊紀錄讀不出（{e}）"
    if not isinstance(rec, dict):
        return None, f"產出雜湊紀錄格式不合（應為物件，實為 {type(rec).__name__}）"
    if not _is_sha(rec.get("pptx_sha256")):
        return None, "產出雜湊紀錄沒有有效的簡報雜湊（pptx_sha256），無比對基準"
    if "assets" in rec and not isinstance(rec["assets"], dict):
        return None, "產出雜湊紀錄的圖檔清單格式不合"
    # R6-7（2026-12-03）：圖檔清單逐項驗——路徑須為非空字串、雜湊須為有效 SHA-256；
    # 壞掉或空白的基準一律判無法確認，不可再從無效基準推出「圖檔已更新」
    bad = [str(k) for k, v in (rec.get("assets") or {}).items()
           if not isinstance(k, str) or not k.strip() or not _is_sha(v)]
    if bad:
        return None, f"產出雜湊紀錄的圖檔雜湊無效（{'、'.join(bad[:5])}），無比對基準"
    for k in ("build_deck_sha256", "deck_layout_sha256"):
        v = rec.get(k)
        if v not in (None, "") and not _is_sha(v):   # 舊紀錄可缺或空字串（＝未記錄），有值就要有效
            return None, f"產出雜湊紀錄的 {k} 不是有效雜湊，無比對基準"
    return rec, ""


def deck_state(pptx_path: str) -> tuple[str, str]:
    """簡報定稿狀態 → (狀態, 說明)。狀態只描述**簡報檔本身與內容檔**：
    「已修改」＝簡報檔雜湊與產出時不同（人工修改或另存），內容檔不可重產；
    「內容檔已變更」＝簡報未變，但 build_deck.py 產出後又被改，重跑結果會與現簡報不同（不是人工改簡報）；
    「未偵測到變動」＝簡報與內容檔都與產出時一致，但未經重建比對，不等於已驗證可重產；
    「無法確認」＝沒有產出紀錄、紀錄讀不出，或內容檔已不存在。
    說明另列建置依賴（引擎 deck_layout.py、圖檔）是否與產出時相同（Codex 第三輪 N8）。"""
    meta = pptx_path + ".sha256.json"
    if not os.path.exists(meta):
        return "無法確認", "沒有產出雜湊紀錄（2026-12-01 前產出，或非由 deck_layout 產出）"
    rec, err = load_sha_record(meta)
    if err:
        return "無法確認", err
    if _sha256(pptx_path) != rec["pptx_sha256"]:
        return "已修改", "簡報檔雜湊與產出時不同（人工修改或另存），內容檔已落後"
    here = os.path.dirname(pptx_path)
    deps = []
    eng = rec.get("deck_layout_sha256")
    if not _is_sha(eng):
        deps.append("產出時未記錄引擎雜湊")
    elif _sha256(__file__) != eng:
        deps.append("引擎 deck_layout.py 已更新")
    if "assets" not in rec:
        deps.append("產出時未記錄圖檔清單")
    for rel, sha in (rec.get("assets") or {}).items():
        p = os.path.join(here, rel)
        if not os.path.exists(p):
            deps.append(f"圖檔遺失：{rel}")
        elif _sha256(p) != sha:
            deps.append(f"圖檔已更新：{rel}")
    dep_note = ("；建置依賴與產出時不同：" + "、".join(deps[:8])) if deps else "；引擎與圖檔與產出時相同"
    deck = os.path.join(here, "build_deck.py")
    if not os.path.exists(deck):
        return "無法確認", "內容檔 build_deck.py 不存在，無法重產" + dep_note
    if not _is_sha(rec.get("build_deck_sha256")):
        # Codex 第四輪 R4-6：產出時沒有內容檔基準，現在才出現的 build_deck.py 無法證明與簡報一致
        return "無法確認", "產出時沒有記錄內容檔雜湊（當時無 build_deck.py），現有內容檔無法證明與簡報一致" + dep_note
    if _sha256(deck) != rec["build_deck_sha256"]:
        return "內容檔已變更", ("build_deck.py 在產出後被修改；簡報檔本身未變動，"
                              "重跑會得到與現簡報不同的結果" + dep_note)
    return "未偵測到變動", "簡報與內容檔與產出時一致" + dep_note + "；未經重建比對，不等於已驗證可重產"


def _write_sha(out_path: str):
    import json as _json
    from datetime import datetime
    here = os.path.dirname(out_path)
    deck = os.path.join(here, "build_deck.py")
    rec = {"pptx_sha256": _sha256(out_path),
           "build_deck_sha256": _sha256(deck) if os.path.exists(deck) else "",
           "deck_layout_sha256": _sha256(__file__),
           "assets": {os.path.relpath(p, here).replace("\\", "/"): _sha256(p)
                      for p in sorted(set(_assets.values())) if os.path.exists(p)},
           "產出時間": datetime.now().isoformat(timespec="seconds")}
    io.open(out_path + ".sha256.json", "w", encoding="utf-8").write(
        _json.dumps(rec, ensure_ascii=False, indent=1))


# ── 定稿覆核：分析單元、檢核結果、總表登記（2026-12-01 分析單元登記重新設計）──────────
# 設計：docs/superpowers/specs/2026-12-01-分析單元登記重新設計.md。產生端登記、檢查端只認登記、缺漏一律不明。
#   ‧ 檢核結果：check_zones --unit/--all-units 寫 檢核/<單元>/禁止事由檢核.json（含輸入指紋）
#   ‧ 總表：sum_page(unit=…) 在 _summary_registry 登記 單元／表格／欄角色／列範圍
#   ‧ 覆核：覆核紀錄.yaml 鍵＝「名稱@單元」（只有一個單元時可省略 @單元）
REVIEW_FILE = "覆核紀錄.yaml"
_final = False
_force = False
_target_state = None          # init 時目標檔的雜湊（不存在為 None）
_summary_registry: list = []  # sum_page 登記：{"unit","table"(shape),"roles":{角色: 欄號},"rows":[(項目, r0, r1)]}

CHECK_DIR, CZ_FILE, ENV_FILE = "檢核", "禁止事由檢核.json", "環敏對帳.csv"
PRELIM_DIR = "_初步辨識"
NO_CZ_KEY = "_無禁止事由檢核"
REVIEW_FIELDS = ("確認人", "日期", "證據", "採用結論")
FP_FIELDS = ("單元", "地號", "基地來源", "基地幾何雜湊", "範圍確認雜湊", "單元範圍雜湊",
             "規則庫雜湊", "清單雜湊", "產出時間")


def _short_sha(path) -> str:
    return _sha256(path)[:12] if os.path.exists(path) else ""


def unit_check_file(case_dir: str, unit: str) -> str:
    return os.path.join(case_dir, CHECK_DIR, unit, CZ_FILE)


def _load_check(path):
    """→ (結果清單, 輸入指紋, 用途) 或 None（檔案不存在）。格式不合回 ([], {}, "格式不合")。"""
    import json as _json
    if not os.path.exists(path):
        return None
    try:
        d = _json.loads(io.open(path, encoding="utf-8").read())
    except Exception:  # noqa: BLE001
        return [], {}, "格式不合"
    if not isinstance(d, dict) or not isinstance(d.get("結果"), list):
        return [], {}, "格式不合"
    return d["結果"], d.get("輸入指紋") or {}, str(d.get("用途") or "")


def _unit_suffix(units, u):
    return "" if units and len(units) == 1 else f"@{u}"


def review_items(case_dir: str, units: dict | None = None) -> dict:
    """須覆核項目 → 來源檔路徑。來源：各分析單元 檢核/<單元>/禁止事由檢核.json 判定含「函詢／確認」者
    （鍵「名稱@單元」，只有一個單元時省略 @單元），以及 環敏對帳.csv 須確認者（鍵「環敏：項目」）。
    範圍未確認時改讀 檢核/_初步辨識/（只供初評稿提醒）。"""
    import csv as _csv
    out = {}
    if units:
        srcs = [(u, unit_check_file(case_dir, u)) for u in units]
    else:
        srcs = [(None, os.path.join(case_dir, CHECK_DIR, PRELIM_DIR, CZ_FILE))]
    for u, p in srcs:
        got = _load_check(p)
        if not got:
            continue
        for r in got[0]:
            if isinstance(r, dict) and ("函詢" in str(r.get("判定", "")) or "確認" in str(r.get("判定", ""))):
                out.setdefault(str(r.get("名稱", "?")) + (_unit_suffix(units, u) if u else ""), p)
    ev = os.path.join(case_dir, ENV_FILE)
    if os.path.exists(ev):
        with io.open(ev, encoding="utf-8-sig", newline="") as fh:
            for r in _csv.DictReader(fh):
                if (r.get("須確認") or "").strip():
                    out.setdefault(f"環敏：{r.get('項目', '?')}", ev)
    return out


def _load_review(case_dir: str) -> dict:
    rp = os.path.join(case_dir, REVIEW_FILE)
    if not os.path.exists(rp):
        return {}
    import yaml
    rec = yaml.safe_load(io.open(rp, encoding="utf-8").read()) or {}
    return rec if isinstance(rec, dict) else {}


def _record_ok(v, src_sha: str) -> bool:
    return (isinstance(v, dict) and str(v.get("狀態", "")) in ("已確認", "不適用")
            and all(v.get(f) is not None and str(v.get(f)).strip() for f in REVIEW_FIELDS)
            and str(v.get("檢核檔雜湊", "")).strip() == src_sha)


def pending_reviews(case_dir: str, final: bool = False, units: dict | None = None) -> list[str]:
    """回傳尚未完成覆核的項目。完成＝狀態（已確認／不適用）、確認人、日期、證據、採用結論齊全，
    且「檢核檔雜湊」等於**目前**來源檔的雜湊前 12 碼（檢核重跑後舊簽認自動失效）。
    final=True：每個分析單元都要有檢核結果，除非覆核紀錄寫 `_無禁止事由檢核`（附確認人、日期、證據）。"""
    rec = _load_review(case_dir)
    items = review_items(case_dir, units)
    out = [n for n, src in items.items() if not _record_ok(rec.get(n), _short_sha(src))]
    if final and units:
        v = rec.get(NO_CZ_KEY)
        exempt = isinstance(v, dict) and all(str(v.get(f) or "").strip() for f in ("確認人", "日期", "證據"))
        miss = [u for u in units if not os.path.exists(unit_check_file(case_dir, u))]
        if miss and not exempt:
            out.insert(0, f"（缺分析單元檢核結果：{'、'.join(miss)}；跑 check_zones --all-units，"
                          f"或在 {REVIEW_FILE} 寫 {NO_CZ_KEY} 說明不適用）")
    return out


def version_gate(case_dir: str, units: dict, scope_hash: str) -> list[str]:
    """逐單元比對檢核結果的輸入指紋與目前的範圍、資料、法規（設計第四處）。回傳不通過原因清單。
    判定：一致／不一致（列出變動欄）／不明（缺檔、缺欄、空結果、非正式用途）；經確認不適用（_無禁止事由檢核）略過。
    **不明一律不放行。**"""
    rec = _load_review(case_dir)
    v = rec.get(NO_CZ_KEY)
    if isinstance(v, dict) and all(str(v.get(f) or "").strip() for f in ("確認人", "日期", "證據")):
        return []
    import sys as _sys
    _sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
    bad = []
    for u, keys in units.items():
        got = _load_check(unit_check_file(case_dir, u))
        if got is None:
            bad.append(f"{u}：不明——沒有檢核結果（檢核/{u}/{CZ_FILE}）")
            continue
        results, fp, use = got
        if use != "正式":
            bad.append(f"{u}：不明——檢核結果用途為「{use or '未標'}」，不是正式成果")
            continue
        if not results:
            bad.append(f"{u}：不明——檢核結果是空的")
            continue
        miss = [f for f in FP_FIELDS if f not in fp or fp[f] in (None, "", [], {})]
        if miss:
            bad.append(f"{u}：不明——輸入指紋缺 {miss}")
            continue
        diff = []
        if fp["單元"] != u or sorted(map(str, fp["地號"])) != sorted(map(str, keys)):
            diff.append("分析單元地號")
        # 比**本單元**的範圍指紋，不比整案雜湊：只改其他單元時本單元可沿用（Codex 第八輪 R8-1）
        import scope_decision as _sd
        if fp["單元範圍雜湊"] != _sd.unit_scope_hash(u, keys):
            diff.append("評估範圍")
        try:
            import check_zones as _cz
            import geopandas as _gpd
            site = _gpd.read_file(fp["基地來源"], engine="pyogrio")
            k = _cz._gdf_key(site)
            site = site[[x in set(keys) for x in k]]
            if _cz.geom_hash(site) != fp["基地幾何雜湊"]:
                diff.append("基地圖資")
            if os.path.exists(_cz.RULE_LIB_CSV) and _cz._sha(_cz.RULE_LIB_CSV)[:16] != fp["規則庫雜湊"]:
                diff.append("規則庫")
            # 觸發條件結構（2026-12-02 起記入指紋；舊結果沒有此鍵則不比）
            if fp.get("觸發條件雜湊") is not None and (
                    _cz._sha(_cz.TRIGGER_JSON)[:16] if os.path.exists(_cz.TRIGGER_JSON) else ""
            ) != fp["觸發條件雜湊"]:
                diff.append("規則庫觸發條件")
            if fp.get("事項對照雜湊") is not None and (
                    _cz._sha(_cz.MATTERS_JSON)[:16] if os.path.exists(_cz.MATTERS_JSON) else ""
            ) != fp["事項對照雜湊"]:
                diff.append("評估事項對照")
            for cl, h in (fp["清單雜湊"] or {}).items():
                p = os.path.join(_cz.CFG_DIR, cl + ".yaml")
                if not os.path.exists(p) or _cz._sha(p)[:16] != h:
                    diff.append(f"檢核清單 {cl}")
        except SystemExit as e:
            bad.append(f"{u}：不明——無法重算資料版本（{e}）")
            continue
        except Exception as e:  # noqa: BLE001
            bad.append(f"{u}：不明——無法重算資料版本（{type(e).__name__}: {e}）")
            continue
        if diff:
            bad.append(f"{u}：不一致——{'、'.join(diff)}已變動，須依目前版本重跑本單元檢核")
    return bad


def _ns(s) -> str:
    return _re.sub(r"\s", "", str(s or ""))


def _locate(unit, registry):
    """分析單元 → [(登記, 基地情形欄號)]：只依登記，不猜表名、表頭。
    單元登記的表（unit 相同、角色「基地情形」）或多單元共用表的「基地情形@單元」欄；ID 完全相同才算。"""
    hits = []
    for e in registry:
        if e["unit"] == unit and "基地情形" in e["roles"]:
            hits.append((e, e["roles"]["基地情形"]))
        elif f"基地情形@{unit}" in e["roles"]:
            hits.append((e, e["roles"][f"基地情形@{unit}"]))
    return hits


def conclusions_missing_in_deck(case_dir: str, units: dict, registry: list | None = None) -> list[str]:
    """定稿比對（設計第三處）：只讀 sum_page 的總表登記，不看任何未登記的表格。
      ‧ 每個分析單元在登記中須**恰好一個**位置（自己的表，或共用表中「基地情形@單元」欄）；
        合併模式只有一個單元「合併」，sum_page 不給 unit 時視為「合併」；
      ‧ 每筆完成覆核（已確認、不適用）的項目：「總表項目」須完全等於登記列的項目且恰好一列，
        採用結論只在該單元的基地情形欄（含合併列範圍）比對；
      ‧ 不帶 @單元 的項目（環敏或單一單元）：只有一個單元時讀它；多單元須填「適用分析單元」逐一比對。
    ⚠ 該列其他文字是否與結論矛盾，仍須人工看。"""
    registry = _summary_registry if registry is None else registry
    if not registry:
        return ["簡報沒有登記的總表（須以 sum_page 產生），定稿不可沒有總表"]
    bad = []
    pos = {}
    for u in units:
        h = _locate(u, registry)
        if len(h) != 1:
            bad.append(f"分析單元「{u}」在總表登記中有 {len(h)} 個位置（須恰好 1 個）")
        else:
            pos[u] = h[0]
    rec = _load_review(case_dir)
    for n in review_items(case_dir, units):
        v = rec.get(n)
        if not (isinstance(v, dict) and str(v.get("狀態")) in ("已確認", "不適用")):
            continue
        item, c = _ns(v.get("總表項目")), _ns(v.get("採用結論"))
        if not item:
            bad.append(f"{n}：覆核紀錄未填「總表項目」")
            continue
        if "@" in n:
            scopes = [n.split("@", 1)[1]]
        elif len(units) == 1:
            scopes = list(units)
        else:
            au = v.get("適用分析單元")
            scopes = [str(x) for x in (au if isinstance(au, list) else [au] if au else [])]
            if not scopes:
                bad.append(f"{n}：有多個分析單元，整案項目須在覆核紀錄填「適用分析單元」")
                continue
        for u in scopes:
            if u not in pos:
                bad.append(f"{n}：分析單元「{u}」沒有唯一的總表位置")
                continue
            e, col = pos[u]
            rows = [(r0, r1) for key, r0, r1 in e["rows"] if _ns(key) == item]
            if len(rows) != 1:
                bad.append(f"{n}：「{u}」總表項目等於「{item}」的列有 {len(rows)} 列（須恰好 1 列）")
                continue
            r0, r1 = rows[0]
            t = e["table"]
            text = "".join(t.cell(r, col).text for r in range(r0, r1 + 1))
            if c not in _ns(text):
                bad.append(f"{n}：「{u}」總表「{item}」的基地情形欄沒有採用結論「{c[:30]}」")
    return bad


def _write_review_template(case_dir: str, names: list[str], units: dict | None = None):
    lines = ["# 覆核紀錄範本：複製到 覆核紀錄.yaml 後逐項填寫。狀態只能填 已確認／不適用；",
             "# 確認人、日期、證據（函文字號、查詢結果、現勘照片等）、總表項目、採用結論必填；",
             "# 總表項目＝該單元總表中那一列的項目名稱（完全相同）；採用結論只在該單元的基地情形欄比對；",
             "# 不帶 @單元 的項目若有多個分析單元，須填 適用分析單元（清單）；",
             "# 檢核檔雜湊已預填，檢核重跑後須重新確認。"]
    items = review_items(case_dir, units)
    for n in names:
        if n.startswith("（缺"):
            lines += [f"{NO_CZ_KEY}:", "  確認人: ", "  日期: ", "  證據: "]
            continue
        sha = _short_sha(items.get(n, ""))
        lines += [f"{n}:", "  狀態: 待覆核", "  確認人: ", "  日期: ", "  證據: ", "  總表項目: ",
                  "  採用結論: "] + ([] if "@" in n else ["  適用分析單元: []"]) + [f"  檢核檔雜湊: {sha}"]
    io.open(os.path.join(case_dir, "覆核紀錄_待填.yaml"), "w", encoding="utf-8").write("\n".join(lines) + "\n")


def _write_summary_registry(out_path: str):
    """把總表登記寫成 <pptx>.summary.json（供日後稽核；定稿判定用的是記憶體中的登記）。"""
    import json as _json
    body = {"pptx_sha256": _sha256(out_path),
            "總表": [{"單元": e["unit"], "投影片": e["slide_id"], "表格": e["table_id"],
                    "欄角色": e["roles"], "列": [[k, r0, r1] for k, r0, r1 in e["rows"]]}
                   for e in _summary_registry]}
    io.open(out_path + ".summary.json", "w", encoding="utf-8").write(_json.dumps(body, ensure_ascii=False, indent=1))


def _stamp_prelim(text: str):
    """草稿每頁右上角加可見標示（設計第五處）。"""
    for s in _prs.slides:
        tb(s, W - Inches(3.3), Inches(0.05), Inches(3.2), Inches(0.3), text, 11, True, RED, PP_ALIGN.RIGHT)

def _auto_chapter(main, chapter):
    """決定本頁章節字。chapter=None → 自動；字串 → 照用；False → 本頁刻意不放（不登記、不檢查）。"""
    if chapter is False:
        return None
    if chapter:
        return chapter
    if _chapter_log and _chapter_log[-1][1] == main and _chapter_log[-1][2]:
        return _chapter_log[-1][2]                      # 同一主標續頁沿用
    last = next((c for _, _, c in reversed(_chapter_log) if c in NUMERALS), None)
    i = NUMERALS.index(last) + 1 if last else 0
    return NUMERALS[i] if i < len(NUMERALS) else None


def _check_chapters():
    """回傳章節字問題清單：缺字、未從壹起、跳號、倒退、同一主標前後不同字、不同主標共用一字。"""
    bad = []
    prev = None                                          # (頁, 主標, 字, 序)
    seen = {}                                            # 字 → 主標
    for page, main, ch in _chapter_log:
        if not ch:
            bad.append(f"第{page}頁「{main}」沒有章節字"); continue
        if ch not in NUMERALS:
            bad.append(f"第{page}頁「{main}」章節字「{ch}」不是壹～貳拾"); continue
        idx = NUMERALS.index(ch)
        if prev is None:
            if idx != 0:
                bad.append(f"第{page}頁「{main}」是第一章卻標「{ch}」（應為壹）")
        else:
            p_page, p_main, p_ch, p_idx = prev
            if main == p_main and ch != p_ch:
                bad.append(f"第{page}頁「{main}」與前頁同一主標，章節字卻由「{p_ch}」變「{ch}」")
            elif main != p_main and idx != p_idx + 1:
                bad.append(f"第{page}頁「{main}」章節字「{ch}」接在第{p_page}頁「{p_ch}」之後，"
                           + ("跳號" if idx > p_idx + 1 else "沒有進位或倒退"))
        if ch in seen and seen[ch] != main:
            bad.append(f"章節字「{ch}」同時用在「{seen[ch]}」與「{main}」")
        seen.setdefault(ch, main)
        prev = (page, main, ch, idx)
    return bad


def _dump_pptx(path: str) -> str:
    """簡報內容指紋：逐頁逐 shape 的幾何與文字（防蓋改鎖用）。"""
    from pptx import Presentation as _P
    EMU = 914400.0
    out = []
    prs = _P(path)
    for i, slide in enumerate(prs.slides, 1):
        out.append(f"S{i}")
        for sh in slide.shapes:
            try:
                out.append("  %.2f,%.2f,%.2f %s" % (sh.left / EMU, sh.top / EMU,
                                                    sh.width / EMU, sh.shape_type))
            except Exception:  # noqa: BLE001
                out.append("  ? " + str(sh.shape_type))
            if sh.has_text_frame:
                for para in sh.text_frame.paragraphs:
                    t = "".join(r.text for r in para.runs)
                    if t.strip():
                        out.append("    " + t)
            if getattr(sh, "has_table", False) and sh.has_table:
                for row in sh.table.rows:
                    out.append("    |" + "|".join(c.text.replace("\n", "\\n")
                                                  for c in row.cells))
    return "\n".join(out)


def init(case_dir: str, out_name: str, img_subdir: str = "圖檔_maxmap",
         force: bool = False, final: bool = False):
    """開一份新簡報。case_dir＝案件資料夾（outputs/<案>）。

    ★防蓋改鎖（2026-07-29 實錯後新增）：save() 會同時寫 `<pptx>.dump.txt` 指紋。
    下次 init() 時若磁碟上的 pptx 與指紋不符＝**使用者在 PowerPoint 手改過**，
    直接硬停——先把手改內容回寫進 build_deck.py（或確認要放棄）再 init(force=True)。
    安南案 2026-07-29 就是重建前沒比對，把使用者整輪手改蓋掉。
    2026-12-01 起另比完整檔案雜湊（`<pptx>.sha256.json`），改字級、高度、圖片也擋得住。

    final：True＝定稿，`禁止事由檢核.json` 的須函詢／須確認項目未在 覆核紀錄.yaml 完成覆核就不存檔；
    False（預設）＝初評稿，只提醒並寫 覆核紀錄_待填.yaml。"""
    global _prs, _blank, _grid, _here, _img, _out, _final, _force, _target_state
    _final, _force = final, force
    _missing_pics.clear()      # 每份簡報獨立計算缺圖
    _chapter_log.clear()       # 章節字也每份簡報重新編號
    _page_log.clear()          # 頁碼檢查也每份簡報重新登記
    _summary_registry.clear()  # 總表登記也每份簡報重新開始
    _assets.clear()
    out_path = os.path.join(case_dir, out_name)
    fp_path = out_path + ".dump.txt"
    meta = out_path + ".sha256.json"
    if not force and os.path.exists(out_path):
        # 完整雜湊與舊版面指紋各自獨立檢查（Codex 第三輪 N7：原本雜湊檢查包在指紋檔存在的條件內，
        # 指紋檔遺失時連雜湊都不查）；兩種紀錄都沒有＝無法確認是否手改，也擋下
        why = []
        if os.path.exists(meta):
            rec, err = load_sha_record(meta)
            if err:
                why.append(err)
            elif _sha256(out_path) != rec["pptx_sha256"]:
                why.append("完整檔案雜湊與上次產出不同")
        if os.path.exists(fp_path):
            try:
                if _dump_pptx(out_path) != io.open(fp_path, encoding="utf-8").read():
                    why.append("版面指紋與上次產出不同")
            except Exception as e:  # noqa: BLE001
                if not os.path.exists(meta):
                    why.append(f"版面指紋讀不出（{e}）")
        if not os.path.exists(meta):
            # Codex 第四輪 R4-5：只剩舊式版面指紋時，字級、高度、框線、圖片等手改都比不出來 → 視為無法確認
            why.append("沒有完整檔案雜湊紀錄（.sha256.json）" +
                       ("，只有舊式版面指紋，字級／高度／圖片等手改比對不出" if os.path.exists(fp_path)
                        else "，也沒有版面指紋") + "，無法確認是否手改")
        if why:
            raise SystemExit(
                "★ 磁碟上的簡報可能已在 PowerPoint 手改過（" + "；".join(why) + "）！\n"
                "  重建會蓋掉手改。請先：\n"
                "  1) 比對找出手改處，回寫進 build_deck.py\n"
                "  2) 確認無誤後改用 init(..., force=True) 重建\n"
                f"  簡報：{out_path}")
    # 記下目標檔此刻的狀態，save() 寫入前再比一次（Codex 第五輪 R5-8：init 之後才被手改或新建的檔也要擋）
    _target_state = _sha256(out_path) if os.path.exists(out_path) else None
    _here = case_dir
    _img = os.path.join(case_dir, img_subdir)
    _out = os.path.join(case_dir, out_name)
    _grid = None  # YAML 定案：純白底，不再用虛線網格 PNG
    _prs = Presentation()
    _prs.slide_width, _prs.slide_height = W, H
    _blank = _prs.slide_layouts[6]


def new():
    """新增一頁。底色純白、無整頁外框、無網格底（YAML 定案）；
    頁首下方的黑分隔線由 header() 繪製，故這裡不必畫任何底。"""
    return _prs.slides.add_slide(_blank)


def tb(slide, l, t, w, h, txt, size=14, bold=False, color=BLACK, align=PP_ALIGN.LEFT,
       space_after=4, line=1.25):
    box = slide.shapes.add_textbox(l, t, w, h)
    tf = box.text_frame
    tf.word_wrap = True
    tf.margin_left = tf.margin_right = Emu(0)
    tf.margin_top = tf.margin_bottom = Emu(0)
    lines = txt.split("\n") if isinstance(txt, str) else txt
    for i, s in enumerate(lines):
        p = tf.paragraphs[0] if i == 0 else tf.add_paragraph()
        p.alignment = align
        p.space_after = Pt(space_after)
        p.line_spacing = line
        r = p.add_run(); r.text = s
        r.font.name = FONT; r.font.size = Pt(size); r.font.bold = bold
        r.font.color.rgb = color
    return box


def set_bullet(p, char="■", hang=0.22):
    """PowerPoint 項目符號功能（規則13）。buFont/buChar 須排在 a:defRPr 之前。"""
    pPr = p._p.get_or_add_pPr()
    pPr.set("marL", str(Emu(Inches(hang))))
    pPr.set("indent", str(-Emu(Inches(hang))))
    bu_font = pPr.makeelement(qn("a:buFont"), {"typeface": FONT})
    bu_char = pPr.makeelement(qn("a:buChar"), {"char": char})
    anchor = pPr.find(qn("a:defRPr"))
    if anchor is None:
        pPr.append(bu_font); pPr.append(bu_char)
    else:
        anchor.addprevious(bu_font); anchor.addprevious(bu_char)


def bullets(slide, l, t, w, items, size=12, h=None):
    box = tb(slide, l, t, w, h or Inches(0.3 * len(items)), list(items), size,
             space_after=6, line=1.3)
    for p in box.text_frame.paragraphs:
        set_bullet(p)
    return box


def _retype(box, name):
    """把 box 內所有 run 的字型改為 name（tb() 預設用 FONT，頁首/封面需改 Heavy/Medium）。"""
    for p in box.text_frame.paragraphs:
        for r in p.runs:
            r.font.name = name
    return box


def header(slide, main, sub, page, chapter=None):
    """頁首（YAML header_bar 定案）：[章節數字]＋灰綠色條＋思源宋體 Heavy 主標(44pt)
    ＋磚紅 Medium 副標(28pt)＋黑分隔線(0.75pt)＋右上頁碼。

    chapter：章節字（壹/貳/參…）。★預設 None＝**自動編號**（2026-11-30 起）：依主標
    給號，新主標進位、同一主標的續頁沿用同一個字（2026-08-20 使用者定案「每頁都顯示」）。
    給字串＝手動指定（舊 build_deck 逐頁明寫者照舊有效）；給 False＝本頁刻意不放章節字。
    save() 會檢查缺字、跳號、同字不同章，有問題不存檔。"""
    _page_log.append((slide.slide_id, page))   # 以 slide_id 綁定，存檔時對回實際頁序
    if chapter is not False:                  # False＝刻意不放，不登記也不檢查
        chapter = _auto_chapter(main, chapter)
        _chapter_log.append((page, main, chapter))
    else:
        chapter = None
    if chapter:
        cb = tb(slide, Inches(0.0), Inches(0.056), Inches(1.014), Inches(0.841),
                chapter, 44, True, BLACK, PP_ALIGN.CENTER)
        cb.text_frame.vertical_anchor = MSO_ANCHOR.MIDDLE
        _retype(cb, FONT_HEAVY)
    # 灰綠色條
    bar = slide.shapes.add_shape(1, Inches(0.915), Inches(0.108), Inches(0.139),
                                 Inches(0.736))
    bar.fill.solid(); bar.fill.fore_color.rgb = ACCENT
    bar.line.fill.background(); bar.shadow.inherit = False
    # 主標（Heavy 44pt，垂直置中於頁首帶）
    mt = tb(slide, Inches(1.13), Inches(0.056), Inches(6.2), Inches(0.841), main, 44,
            True, BLACK)
    mt.text_frame.vertical_anchor = MSO_ANCHOR.MIDDLE
    _retype(mt, FONT_HEAVY)
    # 副標（Medium 28pt 磚紅，緊接主標右側）
    if sub:
        sub_l_in = min(1.13 + 0.62 * len(main) + 0.18, 8.6)
        avail_in = 13.0 - sub_l_in
        # ★2026-08-21 修正：副標長度不一，固定 28pt 常超出可用寬度、往下溢出撞到
        # 分隔線（word_wrap 換行但box高度只留一行）。全形中文字約 1 em 寬
        # （size_pt/72 吋），估需要寬度、超出時等比縮小字級到夠放一行為止
        # （下限 16pt，避免小到不可讀；仍超出則保留 16pt 讓它換行，不強行硬擠）。
        sub_size = 28
        need_in = len(sub) * (sub_size / 72.0)
        if need_in > avail_in > 0:
            sub_size = max(16, int(sub_size * avail_in / need_in))
        sub_l = Inches(sub_l_in)
        st = tb(slide, sub_l, Inches(0.294), Inches(13.0) - sub_l, Inches(0.572), sub,
                sub_size, True, TOPIC)
        st.text_frame.vertical_anchor = MSO_ANCHOR.MIDDLE
        _retype(st, FONT_SEMI)
    # 分隔線（黑 0.75pt，YAML L0.121 W12.891 T0.866）
    ln = slide.shapes.add_shape(1, Inches(0.121), Inches(0.866), W - Inches(0.442),
                                Pt(0.75))
    ln.fill.solid(); ln.fill.fore_color.rgb = BLACK; ln.line.fill.background()
    ln.shadow.inherit = False
    # 頁碼（右上，Heavy）
    pn = tb(slide, W - Inches(1.1), Inches(0.295), Inches(0.9), Inches(0.4), str(page),
            16, False, BLACK, PP_ALIGN.RIGHT)
    _retype(pn, FONT_HEAVY)


def cover(line1, line2, line3, date_str,
          sizes=(32, 30, 34),
          company=("衍古開發顧問有限公司", "Y.KU Planning Intl. Co.")):
    """封面（YAML cover 定案）：三行置中案名（思源宋體 Heavy）＋公司識別＋雙藍線(1F3864,
    2.5+1.0pt)＋日期。company=None 可關閉公司識別。回傳 slide。"""
    s = new()
    for txt, sz, top in [(line1, sizes[0], 2.20), (line2, sizes[1], 2.98),
                         (line3, sizes[2], 3.82)]:
        _retype(tb(s, Inches(0.0), Inches(top), W, Inches(0.75), txt, sz, True, BLACK,
                   PP_ALIGN.CENTER), FONT_HEAVY)
    # 公司識別（雙線上方置中）
    if company:
        cc = tb(s, Inches(0.0), Inches(6.00), W, Inches(0.86), list(company), 16, True,
                BLACK, PP_ALIGN.CENTER)
        ps = cc.text_frame.paragraphs
        for r in ps[0].runs:
            r.font.name = FONT_HEAVY
        for p in ps[1:]:
            for r in p.runs:
                r.font.name = "Times New Roman"; r.font.bold = False; r.font.size = Pt(12)
    # 封面雙藍線（YAML footer_lines：左0.38 寬~12.6）
    for y, wd in [(6.94, 2.5), (6.99, 1.0)]:
        ln = s.shapes.add_shape(1, Inches(0.38), Inches(y), W - Inches(0.76), Pt(wd))
        ln.fill.solid(); ln.fill.fore_color.rgb = BLUE; ln.line.fill.background()
        ln.shadow.inherit = False
    tb(s, Inches(0.0), Inches(7.02), W, Inches(0.4), date_str, 16, False, BLACK,
       PP_ALIGN.CENTER)
    return s


def table(slide, l, t, w, rows, col_w=None, size=11, header_row=True, ncol=None,
          align=None):
    """align：逐欄對齊字串，如 "clll"（c=置中 l=靠左 r=靠右），長度不足者其餘沿用預設。
    預設啟發式＝「非第一欄且字數 ≤12 就置中」，對數值欄很好，但**條文／說明欄會出現
    長句靠左、短句置中的參差**（2026-08-04 保育區頁實見）→ 這種欄位請明確給 align。"""
    nc = ncol or len(rows[0])
    rows = [list(r)[:nc] + [""] * max(0, nc - len(r)) for r in rows]
    nr = len(rows)
    gf = slide.shapes.add_table(nr, nc, l, t, w, Inches(0.30 * nr))
    tbl = gf.table
    if col_w:
        tot = sum(col_w)
        for i, cw in enumerate(col_w):
            tbl.columns[i].width = Emu(int(w * cw / tot))
    for ri, row in enumerate(rows):
        tbl.rows[ri].height = Inches(0.28)
        for ci, val in enumerate(row):
            c = tbl.cell(ri, ci)
            c.text = str(val)
            c.vertical_anchor = MSO_ANCHOR.MIDDLE
            c.margin_left = c.margin_right = Inches(0.04)
            c.margin_top = c.margin_bottom = Emu(0)
            c.fill.solid()
            c.fill.fore_color.rgb = HDR if (header_row and ri == 0) else RGBColor(255, 255, 255)
            for p in c.text_frame.paragraphs:
                a = (align or "")[ci] if align and ci < len(align) else None
                if a:
                    p.alignment = {"c": PP_ALIGN.CENTER, "l": PP_ALIGN.LEFT,
                                   "r": PP_ALIGN.RIGHT}.get(a, PP_ALIGN.LEFT)
                else:
                    p.alignment = (PP_ALIGN.CENTER if (ci > 0 and len(str(val)) <= 12)
                                   else PP_ALIGN.LEFT)
                p.line_spacing = 1.0
                for r in p.runs:
                    r.font.name = FONT; r.font.size = Pt(size)
                    r.font.bold = (header_row and ri == 0)
                    r.font.color.rgb = BLACK
            tcPr = c._tc.get_or_add_tcPr()
            # ★框線元素必須排在儲存格底色（solidFill）之前（OOXML a:tcPr 子元素順序）。
            #   原本 append 在後，LibreOffice 照畫、PowerPoint 整張表不畫框線（2026-12-01 實見）。
            for i, tag in enumerate(("a:lnL", "a:lnR", "a:lnT", "a:lnB")):
                el = tcPr.makeelement(qn(tag), {"w": "9525", "cap": "flat"})
                fill = el.makeelement(qn("a:solidFill"), {})
                clr = fill.makeelement(qn("a:srgbClr"), {"val": BORDER})
                fill.append(clr); el.append(fill); tcPr.insert(i, el)
    return gf


def pic(slide, name, l, t, w):
    """放圖：先找 圖檔_maxmap/，再找案件根目錄；等比縮放至寬 w。

    ★缺圖一律登記到 `_missing_pics`，`save()` 時硬停（2026-08-27 麻豆案實踩）：
    原本只在版面上放一行紅字就繼續，結果兩份變更編定簡報各缺 5 張圖仍「建置成功」，
    要到逐頁目視才發現。簡報每頁的圖是該頁主題的成果，缺圖等同該頁沒有依據——
    這種錯必須在產出當下擋下來，不能靠人眼補救。
    """
    p = os.path.join(_img, name)
    if not os.path.exists(p):
        p = os.path.join(_here, name)
    if not os.path.exists(p):
        _missing_pics.append((len(_prs.slides._sldIdLst), name))
        tb(slide, l, t, w, Inches(0.4), f"（圖檔缺 {name}）", 12, False, RED)
        return
    _assets[p] = p
    im = Image.open(p); ratio = im.height / im.width
    slide.shapes.add_picture(p, l, t, width=w, height=Emu(int(w * ratio)))


SUMMARY_NAME = "SUMMARY_TABLE"


def sum_page(page, sub, rows, conclusion=None, merge=None, top=None, colw=None,
             chapter=None, size=None, doubt_row=None, doubt_to=None, site=None, unit=None):
    """綜合說明總表頁（skill parcel-briefing-deck「法規評估表的定案寫法」，2026-08-07 定案）。

    rows：首列為表頭。單一案場用 SUM_HDR_1SITE＋SUM_COLW_1SITE（五欄：評估事項｜相關法規｜
          法規要求｜基地情形｜判定）；多案場用 SUM_HDR＋SUM_COLW（情形與判定逐案場展開）。
    conclusion：整案結論，字串或字串清單（兩三句短句），放**表格外、頁面底部**的文字方塊。
          「執行疑義」列已廢除——長文字塞進表格列，超出投影片時整列消失。
    merge：同一評估事項有多條法規時分列，給 [(起列, 迄列), …]（含頭尾、以 rows 索引計），
          除「相關法規」「法規要求」兩欄外的欄位（評估事項、基地情形、判定）跨列合併；
          合併後保留起列內容，其餘列對應格請留空。
    doubt_row／doubt_to：舊格式參數，已廢除，傳入即停止。
    unit（舊名 site）：這張總表屬於哪個分析單元，須與 評估範圍.yaml 的單元 ID 完全相同；不給＝「合併」。
          多單元共用一張表時不給 unit，表頭寫「<單元> 基地情形」，引擎登記成「基地情形@<單元>」欄。
          引擎在 _summary_registry 登記 單元／表格／欄角色／列範圍，定稿只讀登記
          （2026-12-01 分析單元登記重新設計，見 docs/superpowers/specs/2026-12-01-分析單元登記重新設計.md）。"""
    if doubt_row is not None or doubt_to is not None:
        raise SystemExit(
            "sum_page 的 doubt_row／doubt_to（「執行疑義」列）已廢除（2026-08-07 定案、2026-12-01 引擎同步）。"
            "整案結論改用 conclusion=[…] 放頁尾文字方塊；請勿照抄 2026-08-07 前的舊案 build_deck.py，"
            "範本見 skill parcel-briefing-deck/references/build_deck_範本.py")
    s = new(); header(s, "綜合說明", sub, page, chapter)
    # 圖例置分隔線(0.866)下方一列、靠右（YAML 頁首改大後，原置頁首右側會與 28pt 副標
    # 重疊，2026-08-19 改）。底緣 ~1.16" < 表格起點 SUM_T 1.20"，不壓表。
    tb(s, SUM_L, Inches(0.92), SUM_W, Inches(0.24), LEGEND, 11, False, GREY,
       PP_ALIGN.RIGHT)
    ncol = len(rows[0])
    # size：列數多到 12pt 撐破版面時降一級（2026-09-04 兩基地合併版新增）。
    # ⚠ 降字級只是最後手段，先想能不能精簡文字——總表塞不下常代表話講太長。
    if colw is None:   # 依欄數挑預設欄寬，避免 5 欄表套到 7 欄欄寬而出錯
        colw = {5: SUM_COLW_1SITE, 7: SUM_COLW}.get(ncol, [1] * ncol)
    gf = table(s, SUM_L, top or SUM_T, SUM_W, rows,
               col_w=colw, size=size or SUM_SZ, ncol=ncol)
    unit = unit or site
    gf.name = SUMMARY_NAME + (f":{unit}" if unit else "")
    t = gf.table
    for r0, r1 in (merge or []):
        if not (1 <= r0 < r1 < len(rows)):
            raise SystemExit(f"sum_page merge 範圍錯誤：({r0}, {r1})，須 1 ≤ 起列 < 迄列 < {len(rows)}")
        for ci in range(ncol):
            if ci in (1, 2):          # 相關法規、法規要求逐列各寫一條，不合併
                continue
            t.cell(r0, ci).merge(t.cell(r1, ci))
    # 登記（設計第三處）：欄角色依表頭的固定名稱；「<單元> 基地情形」登記為「基地情形@<單元>」
    roles = {}
    for ci, h in enumerate(rows[0]):
        h = str(h).strip()
        m = _re.match(r"^(\S+)\s+(基地情形|判定)$", h)
        if h in ("評估事項", "相關法規", "法規要求", "基地情形", "判定"):
            roles[h] = ci
        elif m:
            roles[f"{m[2]}@{m[1]}"] = ci
    spans = {r0: r1 for r0, r1 in (merge or [])}
    inner = {r for r0, r1 in (merge or []) for r in range(r0 + 1, r1 + 1)}
    reg_rows = [(str(rows[i][0]), i, spans.get(i, i)) for i in range(1, len(rows)) if i not in inner]
    _summary_registry.append({"unit": unit or ("合併" if "基地情形" in roles else None), "table": t,
                              "table_id": gf.shape_id, "slide_id": s.slide_id, "roles": roles, "rows": reg_rows})
    if conclusion:
        items = [conclusion] if isinstance(conclusion, str) else list(conclusion)
        box = tb(s, SUM_L, SUM_CONC_T, SUM_W, SUM_CONC_H, items, size or SUM_SZ,
                 space_after=2, line=1.15)
        for p in box.text_frame.paragraphs:
            set_bullet(p, hang=0.18)
    return s


def _check_legacy_summary():
    """舊總表格式（「翻轉條件」欄、「執行疑義」列）出現在任何表格即回報。"""
    bad = []
    for i, slide in enumerate(_prs.slides, 1):
        for sh in slide.shapes:
            if not getattr(sh, "has_table", False) or not sh.has_table:
                continue
            for ri, row in enumerate(sh.table.rows):
                cells = [c.text.strip() for c in row.cells]
                if ri == 0 and any(m in c for c in cells for m in _LEGACY_SUM_MARKERS):
                    bad.append(f"第{i}頁表頭含已廢除欄位：{[c for c in cells if any(m in c for m in _LEGACY_SUM_MARKERS)]}")
                elif cells and cells[0] == "執行疑義":
                    bad.append(f"第{i}頁表格含已廢除的「執行疑義」列")
    return bad


def _lint_markdown():
    """規則28：交付字串不得含 markdown 標記（安南案實錯：`**` 字面印上簡報）。"""
    bad = []
    for i, slide in enumerate(_prs.slides, 1):
        for sh in slide.shapes:
            texts = []
            if sh.has_text_frame:
                texts.append(sh.text_frame.text)
            if getattr(sh, "has_table", False) and sh.has_table:
                for row in sh.table.rows:
                    for c in row.cells:
                        texts.append(c.text)
            for t in texts:
                if _re.search(r"\*\*|(?<!#)##|`", t or ""):
                    bad.append((i, (t or "")[:40]))
    return bad


def _coverage_of(check_json: str) -> str:
    """檢核結果的「評估完整度」（舊結果沒有此鍵回空字串）。"""
    import json as _json
    try:
        return str(_json.load(io.open(check_json, encoding="utf-8")).get("評估完整度") or "")
    except (OSError, ValueError):
        return ""


MAIN_THEMES = ("使用分區", "使用地編定", "權屬", "國土功能分區", "正射套疊", "國土利用調查", "臨路判定")


def unused_theme_maps(img_dir: str, used: set) -> list:
    """已產出、但簡報沒引用的主題圖（2026-12-02 使用者定案：結構保證）。
    只看「簡報至少用了一張主題圖」的那組案場（檔名前綴相同者），避免把未評估案場或
    單一模式的舊圖全列出來。回傳相對 img_dir 的檔名清單。"""
    groups: dict = {}
    for root, _dirs, files in os.walk(img_dir):
        for f in files:
            if not f.lower().endswith(".png"):
                continue
            stem = f[:-4]
            th = next((t for t in MAIN_THEMES if stem.endswith("_" + t)), None)
            if th is None:
                continue
            p = os.path.join(root, f)
            groups.setdefault(stem[: -len(th) - 1], []).append(p)
    used_n = {os.path.normcase(os.path.abspath(u)) for u in used}
    out = []
    for _prefix, paths in groups.items():
        norm = [os.path.normcase(os.path.abspath(p)) for p in paths]
        if not any(n in used_n for n in norm):
            continue
        out += [os.path.relpath(p, img_dir) for p, n in zip(paths, norm) if n not in used_n]
    return sorted(out)


def save():
    global _target_state
    for f in unused_theme_maps(_img, set(_assets)):
        print(f"  ⚠ 已產出但簡報未引用的主題圖：{f}（確認是否該放進對應頁面）")
    if _missing_pics:
        for pg, nm in _missing_pics[:10]:
            print(f"  ✖ 第{pg}頁缺圖：{nm}")
        raise SystemExit(
            f"簡報缺 {len(_missing_pics)} 張圖，未存檔。"
            "請確認圖檔已產出、且檔名與內容檔引用一致"
            "（成果圖命名慣例：<案場ID>_<案場名稱>_<主題>.png）")
    bad = _lint_markdown()
    if bad:
        for pg, t in bad[:10]:
            print(f"  ⚠ 第{pg}頁疑似 markdown 標記殘留：{t!r}")
        raise SystemExit("交付字串含 markdown 標記（規則28），請改用粗體屬性或移除標記")
    bad = _check_legacy_summary()
    if bad:
        for b in bad[:10]:
            print(f"  ✖ {b}")
        raise SystemExit("總表仍是舊格式（「翻轉條件」欄／「執行疑義」列已於 2026-08-07 廢除），未存檔。"
                         "改用五欄 SUM_HDR_1SITE、結論用 sum_page(conclusion=…)；"
                         "範本見 skill parcel-briefing-deck/references/build_deck_範本.py")
    bad = _check_pages()
    if bad:
        for b in bad[:10]:
            print(f"  ✖ {b}")
        raise SystemExit("頁碼或「第N頁」交互參照有誤，未存檔。調整頁序後請同步改 header 頁碼與內文引用")
    for w in _check_abbreviations()[:10]:
        print(f"  ⚠ {w}")
    bad = _check_chapters()
    if bad:
        for b in bad[:10]:
            print(f"  ✖ {b}")
        raise SystemExit("章節字（壹/貳/參…）有缺漏或順序錯誤，未存檔。build_deck 不寫 chapter= "
                         "即由引擎依主標自動編號；手寫的請改正或刪掉讓引擎自動給")
    # 評估範圍與分析單元（2026-12-01 使用者裁示＋分析單元登記重新設計）
    import scope_decision as _sd
    units, shash, serr = _sd.confirmed_units(_here)
    pend = pending_reviews(_here, final=_final, units=units)
    if pend:
        mark = "✖" if _final else "⚠"
        for n in pend[:15]:
            print(f"  {mark} 須函詢／須確認項目未完成覆核：{n}")
        _write_review_template(_here, pend, units)
        if _final:
            raise SystemExit(f"定稿模式：{len(pend)} 項須函詢／須確認未在 {REVIEW_FILE} 完成覆核"
                             "（狀態、確認人、日期、證據、總表項目、採用結論、檢核檔雜湊），未存檔。"
                             "範本已寫入 覆核紀錄_待填.yaml")
        print(f"  （初評稿：{len(pend)} 項待覆核，定稿前須補 {REVIEW_FILE}；範本見 覆核紀錄_待填.yaml）")
    if serr:
        print(f"  {'✖' if _final else '⚠'} 評估範圍：{serr}")
        if _final:
            raise SystemExit("定稿模式：評估範圍未確認，未存檔（scripts/scope_decision.py）")
        _stamp_prelim("初步辨識－評估範圍未確認")      # 草稿每頁可見標示（設計第五處）
    elif _final:
        bad = version_gate(_here, units, shash) + conclusions_missing_in_deck(_here, units)
        if bad:
            for b in bad[:15]:
                print(f"  ✖ {b}")
            raise SystemExit("定稿模式：分析單元的檢核版本、總表登記或覆核紀錄不一致，未存檔（見上列 ✖）")
    elif any(not os.path.exists(unit_check_file(_here, u)) for u in units):
        print("  ⚠ 有分析單元尚無正式檢核結果（check_zones --all-units），本稿僅為初步辨識")
        _stamp_prelim("初步辨識－分析單元檢核未完成")
    # 目的事業法令未涵蓋（2026-12-02 使用者定案）：每頁標示、不可定稿
    partial = [u for u in (units or []) if _coverage_of(unit_check_file(_here, u)) == "僅共通事項"]
    if partial:
        print(f"  {'✖' if _final else '⚠'} 缺目的事業法令，未檢核用途專屬規定（單元：{'、'.join(partial)}）")
        if _final:
            raise SystemExit("定稿模式：用途專屬法令未檢核，未存檔。請先補目的事業法令與用途清單後重跑檢核")
        _stamp_prelim("共通事項已檢核，用途專屬法令未檢核")
    now_state = _sha256(_out) if os.path.exists(_out) else None
    if now_state != _target_state and not _force:
        what = ("init 後出現同名檔" if _target_state is None else
                "init 後已被刪除" if now_state is None else "init 後被修改")
        raise SystemExit(f"★ 目標簡報{what}（{_out}），未存檔以免蓋掉。確認後重新 init（必要時 force=True）")
    _prs.save(_out)
    io.open(_out + ".dump.txt", "w", encoding="utf-8").write(_dump_pptx(_out))
    _write_sha(_out)
    _write_summary_registry(_out)
    # 存檔成功後把基準更新為自己剛寫的版本，同一次產生中再 save 不會誤擋自己（Codex 第六輪 R6-8）
    _target_state = _sha256(_out)
    print("saved", _out)
    print("slides", len(_prs.slides._sldIdLst))

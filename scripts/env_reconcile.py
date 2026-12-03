"""正式環敏查詢結果 vs NGIS 套疊逐項對帳（2026-12-01，Codex 第二輪複查第 3 條：對帳要有可驗證的輸出）。

為什麼：左鎮光和段案的正式環敏查詢（eland 單一窗口查詢結果通知書）由公路局在備註註明 337、338-1、339
三筆位於省道兩側禁建限建，NGIS 未命中；臺南文資自 114.10.01 起須另至市府系統查詢（另洽）。
這些都只靠人記得對帳。本支把正式結果轉成表、逐項對 NGIS，**凡不一致、另洽、暫緩、名稱只是近似、
NGIS 未查或資料有問題、涉及地號一律列「須確認」**——寧可多報，不可誤報一致。

輸入：
  <案>/環敏NGIS.csv（ngis_sensitive.py 產出；「（54 項均無套疊）」列＝該案場零命中）
  <案>/環敏NGIS_查詢紀錄.json（ngis_sensitive.py 最後寫入：每個案場×層級的查詢狀態，綁定 CSV 雜湊；
                     **判斷「未命中＝已查零命中」只認這份**。沒有、不完整、有失敗或與 CSV 不符
                     → 完成狀態不明，未命中項目一律須確認，請重跑 ngis_sensitive.py）
  正式查詢結果 CSV（人工從通知書謄錄；先用 --template 產生待填檔），欄位：
    項目        通知書上的項目名稱（必填，不可重複）
    結果        有／無／免查／另洽／暫緩受理（必填）
    涉及地號    選填，以「、」分隔；有值即列逐筆覆核
    查復機關    選填
    備註        選填（通知書備註原文；提到地號者列須確認）
    NGIS圖層    選填，指定對應的 NGIS 圖層名稱（可用「、」列多個）。**有填才算確定對應**；
                沒填時只接受正規化後名稱完全相同者，名稱近似只列為候選、須確認。
輸出：<案>/環敏對帳.csv（UTF-8 BOM）＋終端摘要。有「須確認」exit 1，輸入錯誤 exit 3。

⚠ 本表是「圖層層級」對帳：NGIS 以整案（或逐案場）合計面積判命中，**不能證明命中的是同一筆地**；
  「地號範圍」欄固定提醒涉及地號仍須逐筆核對。
⚠ NGIS 0 命中不代表已排除；「免查」＝法定免查範圍，與「查了無交集」不同。
⚠ 正式表沒謄到、NGIS 也沒命中的項目，本工具無從發現——謄錄要照通知書逐項抄完。

用法：
  python -X utf8 scripts/env_reconcile.py --case <案> --template          # 產生 正式環敏查詢_待填.csv
  python -X utf8 scripts/env_reconcile.py --case <案> --formal <正式結果.csv>
"""
from __future__ import annotations

import argparse
import csv
import math
import re
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
RESULTS = {"有", "無", "免查", "另洽", "暫緩受理"}
FIELDS = ["項目", "結果", "涉及地號", "查復機關", "備註", "NGIS圖層"]
ZERO_ROW = "（54 項均無套疊）"
PENDING_ROW = "（查詢未完成）"
RECORD_FILE = "環敏NGIS_查詢紀錄.json"
_LEVEL = re.compile(r"(?:第)?([一二三]|[123])級")
_PARCEL_NOTE = re.compile(r"地號\s*[:：]?\s*\d|\d+(?:-\d+)?\s*(?:地號|、\s*\d)|\d+(?:-\d+)?\s*號")


class InputError(ValueError):
    pass


def norm(name: str) -> str:
    """名稱正規化：去層級碼（1-07）、版次數字、括號與空白、常見贅字。等級字（一級／二級）保留。"""
    s = re.sub(r"^\s*\d+\s*-\s*\d+", "", str(name))
    s = re.sub(r"\d{5,}", "", s)
    s = re.sub(r"[\s（）()「」【】\[\]、，,．.·\-_/]", "", s)
    for w in ("範圍", "地區", "區域", "圖"):
        s = s.replace(w, "")
    return s


def _level(name: str) -> str:
    m = _LEVEL.search(str(name))
    return {"1": "一", "2": "二", "3": "三"}.get(m[1], m[1]) if m else ""


REQUIRED_LEVELS = ("一級", "二級")
RECORD_VERSION = 2
_SHA = re.compile(r"^[0-9a-f]{64}$")
_COUNTS = ("identify筆數", "命中數", "缺幾何", "門檻過濾")


def _is_count(v) -> bool:
    return isinstance(v, int) and not isinstance(v, bool) and v >= 0


def _is_time(v) -> bool:
    from datetime import datetime
    try:
        return isinstance(v, str) and bool(datetime.fromisoformat(v))
    except ValueError:
        return False


def check_record(record, csv_sha: str, csv_sites: set, shp_sha: str | None = None) -> str:
    """驗 環敏NGIS_查詢紀錄.json（ngis_sensitive.py 最後寫入）→ 空字串＝完整，否則回不明原因。

    完整的條件（2026-12-01 根因重新設計；2026-12-03 R6-1 定版 schema 第 2 版）：
    ・頂層：版本＝2、批次狀態＝完成、run_id 非空、批次時間為 ISO 時間、應查層級恰為一級＋二級（不重複）、
      圖層範圍非空、min_area 為有限非負數、基地shp_sha256 與 環敏NGIS_csv_sha256 為 64 碼小寫雜湊、紀錄為非空串列；
    ・逐列：案場非空、層級屬應查層級（未知層級一律拒絕）、時間為 ISO 時間、狀態為已查有命中／已查零命中、
      四個計數為非負整數，且與狀態相符（有命中→命中數≥1；零命中→命中數＝0；缺幾何須為 0）；
    ・每個「案場 × 應查層級」恰好一筆；案場集合等於 CSV 案場集合；CSV 雜湊等於目前 CSV；
      有給 shp_sha（目前基地 shp 的雜湊）時須等於紀錄的基地雜湊。"""
    if record is None:
        return f"沒有 {RECORD_FILE}（舊版產出或查詢中斷），請重跑 ngis_sensitive.py"
    if not isinstance(record, dict) or not isinstance(record.get("紀錄"), list):
        return f"{RECORD_FILE} 格式不合"
    if record.get("版本") != RECORD_VERSION:
        return f"{RECORD_FILE} 版本不符（{record.get('版本')!r}，需 {RECORD_VERSION}；舊版紀錄請重跑 ngis_sensitive.py）"
    if record.get("批次狀態") != "完成":
        return f"{RECORD_FILE} 批次狀態為 {record.get('批次狀態')!r}（查詢中斷或失敗）：{record.get('錯誤', '')}"
    need = record.get("應查層級")
    if not isinstance(need, list) or len(need) != len(set(map(str, need))) \
            or set(map(str, need)) != set(REQUIRED_LEVELS):
        return f"{RECORD_FILE} 的應查層級不完整或有不明層級：{need}"
    if not isinstance(record.get("run_id"), str) or not record["run_id"].strip():
        return f"{RECORD_FILE} 缺 run_id"
    if not _is_time(record.get("批次時間")):
        return f"{RECORD_FILE} 批次時間缺漏或格式錯誤：{record.get('批次時間')!r}"
    if not isinstance(record.get("圖層範圍"), str) or not record["圖層範圍"].strip():
        return f"{RECORD_FILE} 缺圖層範圍"
    ma = record.get("min_area")
    if isinstance(ma, bool) or not isinstance(ma, (int, float)) or not math.isfinite(ma) or ma < 0:
        return f"{RECORD_FILE} 的 min_area 不合理：{ma!r}"
    for k in ("基地shp_sha256", "環敏NGIS_csv_sha256"):
        if not isinstance(record.get(k), str) or not _SHA.match(record[k]):
            return f"{RECORD_FILE} 的 {k} 不是有效雜湊：{record.get(k)!r}"
    if record["環敏NGIS_csv_sha256"] != csv_sha:
        return "查詢紀錄綁定的 CSV 與目前的 環敏NGIS.csv 不同（重跑過、被改或截斷）"
    if shp_sha is not None and record["基地shp_sha256"] != shp_sha:
        return "查詢紀錄綁定的基地 shp 與目前的基地 shp 不同（基地已變更，請重跑 ngis_sensitive.py）"
    if not record["紀錄"]:
        return f"{RECORD_FILE} 沒有任何紀錄列"
    cells = {}
    for r in record["紀錄"]:
        if not isinstance(r, dict):
            return f"{RECORD_FILE} 紀錄列格式不合"
        s, lv, st = r.get("案場"), r.get("層級"), r.get("狀態")
        if not isinstance(s, str) or not s.strip():
            return f"{RECORD_FILE} 有紀錄列缺案場"
        if lv not in need:
            return f"{RECORD_FILE} 有不明層級的紀錄列：{s} {lv!r}"
        if (s, lv) in cells:
            return f"{RECORD_FILE} 有重複的案場×層級：{(s, lv)}"
        if not _is_time(r.get("時間")):
            return f"{RECORD_FILE} {s}{lv} 時間缺漏或格式錯誤"
        cells[(s, lv)] = r
    sites = {s for s, _ in cells}
    if sites != csv_sites:
        return f"查詢紀錄案場 {sorted(sites)} 與 CSV 案場 {sorted(csv_sites)} 不一致"
    bad = []
    for s in sorted(sites):
        for lv in need:
            r = cells.get((s, lv))
            st = r.get("狀態") if r else None
            if st not in ("已查有命中", "已查零命中"):
                bad.append(f"{s}{lv}：{st or '缺紀錄'}")
                continue
            if not all(_is_count(r.get(c)) for c in _COUNTS):
                return f"{RECORD_FILE} {s}{lv} 計數缺漏或不是非負整數：{ {c: r.get(c) for c in _COUNTS} }"
            if r["缺幾何"] or (st == "已查有命中") != (r["命中數"] > 0):
                return f"{RECORD_FILE} {s}{lv} 狀態與計數矛盾（{st}，命中數 {r['命中數']}，缺幾何 {r['缺幾何']}）"
    return ("查詢未完成：" + "、".join(bad[:6])) if bad else ""


def load_ngis(rows: list[dict] | None, record=None, csv_sha: str = "", shp_sha: str | None = None) -> dict:
    """環敏NGIS.csv 列＋查詢紀錄 → {"狀態": 已查／完成狀態不明／未查, "圖層": {名稱: 合計面積}, "說明"}。

    CSV 只用來取面積：欄位缺漏、面積非數字／NaN／負數一律 InputError；占位列面積須為 0。
    「已查」**只認** 環敏NGIS_查詢紀錄.json（check_record 全部通過）；其餘一律「完成狀態不明」，
    未命中不能證明零命中，相關項目須確認。"""
    if rows is None:
        return {"狀態": "未查", "圖層": {}, "說明": "無環敏NGIS.csv"}
    if not rows:
        raise InputError("環敏NGIS.csv 沒有任何列（ngis_sensitive.py 零命中也會寫一列占位），視為查詢未完成")
    miss = {"圖層名稱", "重疊面積_m2"} - set(rows[0])
    if miss:
        raise InputError(f"環敏NGIS.csv 缺欄位：{sorted(miss)}")
    layers, sites = {}, set()
    for i, r in enumerate(rows, 2):
        n = (r.get("圖層名稱") or "").strip()
        if not n:
            raise InputError(f"環敏NGIS.csv 第 {i} 列圖層名稱空白")
        sites.add((r.get("案場") or "").strip())
        try:
            a = float(r.get("重疊面積_m2"))
        except (TypeError, ValueError):
            raise InputError(f"環敏NGIS.csv 第 {i} 列面積不是數字：{r.get('重疊面積_m2')!r}") from None
        if not math.isfinite(a) or a < 0:
            raise InputError(f"環敏NGIS.csv 第 {i} 列面積不合理：{a}")
        if n in (ZERO_ROW, PENDING_ROW):
            if a != 0:
                raise InputError(f"環敏NGIS.csv 第 {i} 列為占位列，面積卻是 {a}")
            continue
        layers[n] = layers.get(n, 0.0) + a
    why = check_record(record, csv_sha, sites, shp_sha)
    if why:
        return {"狀態": "完成狀態不明", "圖層": layers, "說明": why}
    return {"狀態": "已查", "圖層": layers, "說明": ""}


def match_layers(item: dict, layers: dict) -> tuple[list[str], list[str], list[str]]:
    """回 (確定對應, 近似候選, 手動指定但 NGIS 命中清單沒有的名稱)。
    確定對應＝手動指定，或正規化名稱完全相同且等級一致；近似（包含／詞序不同）只當候選。"""
    manual = [x.strip() for x in re.split(r"[、,，]", item.get("NGIS圖層") or "") if x.strip()]
    if manual:
        nm = {norm(m) for m in manual}
        exact = [l for l in layers if l in manual or norm(l) in nm]
        missing = [m for m in manual if m not in layers and norm(m) not in {norm(l) for l in layers}]
        return exact, [], missing
    k, lv = norm(item["項目"]), _level(item["項目"])
    if not k:
        return [], [], []
    exact, near = [], []
    for l in layers:
        nl = norm(l)
        if not nl:
            continue
        lv2 = _level(l)
        if lv and lv2 and lv != lv2:            # 一級 vs 二級＝不同項，連候選都不算
            continue
        if nl == k:
            exact.append(l)
        elif k in nl or nl in k or _similar(k, nl):
            near.append(l)
    return exact, near, []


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
    names = [r["項目"].strip() for r in formal]
    dup = sorted({n for n in names if names.count(n) > 1})
    if dup:
        raise InputError(f"正式查詢結果項目重複：{dup}")


def reconcile(formal: list[dict], ngis_rows: list[dict] | None, record=None, csv_sha: str = "",
              shp_sha: str | None = None) -> list[dict]:
    """純函式：逐項對帳。ngis_rows=None 表示 NGIS 未查；record＝環敏NGIS_查詢紀錄.json 內容，
    csv_sha＝目前 環敏NGIS.csv 的 SHA-256（與紀錄綁定值比對）。"""
    validate(formal)
    ng = load_ngis(ngis_rows, record, csv_sha, shp_sha)
    layers, queried = ng["圖層"], ng["狀態"] == "已查"
    unknown = ng["狀態"] == "完成狀態不明"
    used, out = set(), []
    for it in formal:
        res = it["結果"].strip()
        exact, near, missing = match_layers(it, layers)
        used |= set(exact)                       # 近似候選不吃掉 → 仍會出現在「正式表未列」提醒
        hit = any(layers[m] > 0 for m in exact)
        note = (it.get("備註") or "").strip()
        parcels = (it.get("涉及地號") or "").strip()
        reasons = []
        if ng["狀態"] == "未查":
            reasons.append("NGIS 未查（無環敏NGIS.csv），無法對帳")
        if unknown and not hit:
            reasons.append(f"NGIS 查詢完成狀態不明，未命中不能證明零命中（{ng['說明']}）")
        if res in ("另洽", "暫緩受理"):
            reasons.append("另洽／暫緩待查")
        if near:
            reasons.append(f"名稱僅近似 NGIS 圖層（{'、'.join(near)}），請在 NGIS圖層 欄確認對應")
        if missing:
            reasons.append(f"手動指定圖層不在 NGIS 命中清單（{'、'.join(missing)}）：零命中或名稱錯字，須確認")
        if (queried or unknown) and not near:
            if res == "有" and not hit:
                reasons.append("正式有、NGIS 未命中")
            if res in ("無", "免查") and hit:
                reasons.append("NGIS 有、正式無")
        if parcels:
            reasons.append("涉及地號須逐筆核對")
        elif _PARCEL_NOTE.search(note):
            reasons.append("備註涉及地號")
        out.append({"項目": it["項目"].strip(), "正式結果": res, "涉及地號": parcels,
                    "查復機關": (it.get("查復機關") or "").strip(), "正式備註": note,
                    "對應NGIS圖層": "、".join(exact) or ("（僅近似：" + "、".join(near) + "）" if near else "（未對應）"),
                    "NGIS重疊面積_m2": round(sum(layers[m] for m in exact), 2) if ng["狀態"] != "未查" else "",
                    "地號範圍": "未對帳（圖層層級整案合計，不能證明同一筆地）",
                    "對帳結果": "；".join(reasons) if reasons else "一致",
                    "須確認": "是" if reasons else ""})
    for l, a in layers.items():
        if l not in used and a > 0:
            out.append({"項目": f"（正式表未列）{l}", "正式結果": "", "涉及地號": "", "查復機關": "", "正式備註": "",
                        "對應NGIS圖層": l, "NGIS重疊面積_m2": round(a, 2),
                        "地號範圍": "未對帳（圖層層級整案合計，不能證明同一筆地）",
                        "對帳結果": "NGIS 有、正式無（正式表未列此項或只有近似名稱，確認是否漏謄或項目名稱不同）",
                        "須確認": "是"})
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
    ngis_rows = _read(ngis_p) if ngis_p.exists() else None
    import hashlib
    import json
    csv_sha = hashlib.sha256(ngis_p.read_bytes()).hexdigest() if ngis_p.exists() else ""
    rec_p = case / RECORD_FILE
    try:
        record = json.loads(rec_p.read_text(encoding="utf-8")) if rec_p.exists() else None
    except (OSError, ValueError):
        record = "讀不出"                     # 非 dict → check_record 判格式不合
    # 基地 shp 目前的雜湊（紀錄記有基地 shp 路徑且檔案仍在才比對；改過基地＝舊查詢不算數）
    shp_sha = None
    shp_p = Path(record["基地shp"]) if isinstance(record, dict) and isinstance(record.get("基地shp"), str) else None
    if shp_p is not None and shp_p.is_file():
        shp_sha = hashlib.sha256(shp_p.read_bytes()).hexdigest()
    if a.template:
        try:
            layers = load_ngis(ngis_rows)["圖層"]
        except InputError as e:
            print(f"[環敏對帳] 輸入錯誤：{e}"); return 3
        t = case / "正式環敏查詢_待填.csv"
        with open(t, "w", encoding="utf-8-sig", newline="") as fh:
            w = csv.DictWriter(fh, fieldnames=FIELDS)
            w.writeheader()
            for l in layers:                       # 「（54 項均無套疊）」占位列已排除
                w.writerow({"項目": re.sub(r"^\s*\d+\s*-\s*\d+", "", l), "結果": "", "NGIS圖層": l})
        print(f"[環敏對帳] 寫出 {t}——依正式查詢結果通知書逐項謄錄（含結果為無、另洽與各機關備註），"
              f"已預填 NGIS 命中的 {len(layers)} 項" + ("" if ngis_rows is not None else "（⚠ 尚無環敏NGIS.csv）"))
        return 0
    if not a.formal:
        print("[環敏對帳] 需 --formal 或 --template"); return 3
    if ngis_rows is None:
        print(f"[環敏對帳] ⚠ 找不到 {ngis_p}，NGIS 視為未查，全部項目列須確認")
    try:
        rows = reconcile(_read(Path(a.formal)), ngis_rows, record, csv_sha, shp_sha)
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
    print("  ※ NGIS 0 命中不代表已排除；「免查」為法定免查範圍，與「查了無交集」不同；地號範圍仍須逐筆核對。")
    return 1 if need else 0


if __name__ == "__main__":
    sys.exit(main())

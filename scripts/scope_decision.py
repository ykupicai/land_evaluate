"""評估範圍決定（2026-12-01 使用者裁示，經 herdr 第六輪交接）。

**分析前必須先詢問並確認評估範圍，不得預設一定逐基地分開處理。** 三種選擇：
  1. 合併：全部基地合併評估（仍保留各基地／分離區塊識別，不把不相連土地默認為連續基地）
  2. 分別：各基地分別評估、各自覆核並產生結論
  3. 排除後合併／排除後分別：先列出建議排除的零碎或可能無法執行基地（附理由）交使用者逐項確認，
     再確認保留基地要合併還是分別
答覆前只能做釐清範圍所需的資料整理與初步辨識。「排除」＝從本次分析範圍排除，**不刪原始圖資或檔案**。

紀錄檔：<案>/評估範圍.yaml（使用者確認後由 Claude 依答覆填寫；欄位見 TEMPLATE）。
範圍版本＝各分析單元「單元名稱＋排序地號」的 SHA-256 前 12 碼；地號或分組一變，版本就變，須重新確認受影響範圍。

用法：
  python -X utf8 scripts/scope_decision.py --case <案> --template --bases S001=段名:1,2 S002=段名:5
      寫 評估範圍_待確認.yaml（候選基地清單＋三種選擇說明），交使用者選擇
  python -X utf8 scripts/scope_decision.py --case <案>        驗證 評估範圍.yaml，印分析單元與範圍版本
"""
from __future__ import annotations

import argparse
import hashlib
import io
import os
import sys

SCOPE_FILE = "評估範圍.yaml"
METHODS = ("合併", "分別", "排除後合併", "排除後分別")
TEMPLATE_NOTE = """# 評估範圍待確認：請使用者在下列三種方式擇一（排除者須逐項確認理由）
#   1. 合併：全部基地合併評估   2. 分別：各基地分別評估
#   3. 排除後合併／排除後分別：先排除不擬執行的基地（只從本次範圍排除，不刪原始資料），再決定保留者合併或分別
# 確認後另存為 評估範圍.yaml，填 方式、確認人、日期；排除清單每筆要有 理由 與 使用者確認: 是
"""


class ScopeError(ValueError):
    pass


def unit_key(units: dict) -> str:
    """範圍版本：分析單元名稱＋排序地號的 SHA-256 前 12 碼（純函式）。"""
    h = hashlib.sha256()
    for name in sorted(units):
        h.update(f"{name}:{','.join(sorted(map(str, units[name])))};".encode("utf-8"))
    return h.hexdigest()[:12]


def analysis_units(rec: dict) -> dict:
    """驗證範圍決定並回 {分析單元名稱: [地號…]}。不合格拋 ScopeError（純函式，可單測）。

    規則：方式須為四種之一且已有確認人與日期；候選基地每筆有名稱與地號；排除者須在候選中、附理由且
    使用者確認為「是」；「排除後…」至少排除一筆、「合併／分別」不可有排除；保留至少一筆。
    合併 → 單一單元「合併」（地號為全部保留基地聯集）；分別 → 每個保留基地一個單元。"""
    if not isinstance(rec, dict):
        raise ScopeError("評估範圍紀錄格式不合")
    m = str(rec.get("方式") or "").strip()
    if m not in METHODS:
        raise ScopeError(f"評估範圍「方式」未確認（須為 {'／'.join(METHODS)}，目前：{m or '空白'}）——"
                         "答覆前只能做資料整理與初步辨識，不得展開正式分析")
    for f in ("確認人", "日期"):
        if not str(rec.get(f) or "").strip():
            raise ScopeError(f"評估範圍缺「{f}」（使用者確認紀錄）")
    bases = rec.get("候選基地")
    if not isinstance(bases, dict) or not bases:
        raise ScopeError("評估範圍缺「候選基地」（{基地名稱: [地號…]}）")
    for k, v in bases.items():
        if not isinstance(v, list) or not v:
            raise ScopeError(f"候選基地「{k}」沒有地號")
    ex = rec.get("排除") or {}
    if not isinstance(ex, dict):
        raise ScopeError("「排除」格式不合（{基地名稱: {理由, 使用者確認}}）")
    for k, v in ex.items():
        if k not in bases:
            raise ScopeError(f"排除的「{k}」不在候選基地中")
        if not (isinstance(v, dict) and str(v.get("理由") or "").strip()):
            raise ScopeError(f"排除「{k}」缺理由")
        if str(v.get("使用者確認") or "").strip() != "是":
            raise ScopeError(f"排除「{k}」尚未經使用者確認（使用者確認: 是）")
    if m.startswith("排除後") and not ex:
        raise ScopeError(f"方式為「{m}」但沒有排除任何基地")
    if not m.startswith("排除後") and ex:
        raise ScopeError(f"方式為「{m}」卻列了排除基地；請改選「排除後合併」或「排除後分別」")
    keep = {k: v for k, v in bases.items() if k not in ex}
    if not keep:
        raise ScopeError("全部基地都被排除，沒有可分析的範圍")
    if m.endswith("合併"):
        return {"合併": sorted({str(x) for v in keep.values() for x in v})}
    return {k: sorted(map(str, v)) for k, v in keep.items()}


def load(case_dir: str):
    p = os.path.join(case_dir, SCOPE_FILE)
    if not os.path.exists(p):
        return None
    import yaml
    return yaml.safe_load(io.open(p, encoding="utf-8").read()) or {}


def confirmed_units(case_dir: str) -> tuple[dict | None, str, str]:
    """→ (分析單元或 None, 範圍版本, 錯誤說明)。沒有紀錄或不合格時分析單元為 None。"""
    rec = load(case_dir)
    if rec is None:
        return None, "", f"沒有 {SCOPE_FILE}：評估範圍尚未確認（合併／分別／先排除）"
    try:
        units = analysis_units(rec)
    except ScopeError as e:
        return None, "", str(e)
    return units, unit_key(units), ""


def write_template(case_dir: str, bases: dict) -> str:
    import yaml
    body = {"方式": "", "確認人": "", "日期": "", "候選基地": bases,
            "排除": {}, "備註": "建議排除者請列在 排除: {基地: {理由: …, 使用者確認: 待確認}}"}
    p = os.path.join(case_dir, "評估範圍_待確認.yaml")
    io.open(p, "w", encoding="utf-8").write(TEMPLATE_NOTE + yaml.safe_dump(body, allow_unicode=True, sort_keys=False))
    return p


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--case", required=True)
    ap.add_argument("--template", action="store_true")
    ap.add_argument("--bases", nargs="*", default=[], help="基地名稱=段名:地號,地號 …")
    a = ap.parse_args(argv)
    from pathlib import Path
    case = Path(a.case) if Path(a.case).is_dir() else Path(__file__).resolve().parents[1] / "outputs" / a.case
    if a.template:
        bases = {}
        for s in a.bases:
            name, _, rest = s.partition("=")
            sec, _, nos = rest.partition(":")
            bases[name] = [f"{sec}{n}" if sec else n for n in nos.split(",") if n]
        print(f"[評估範圍] 寫出 {write_template(str(case), bases)}——請使用者選擇方式並確認排除清單")
        return 0
    units, ver, err = confirmed_units(str(case))
    if err:
        print(f"[評估範圍] ✖ {err}")
        return 2
    print(f"[評估範圍] 已確認：{len(units)} 個分析單元，範圍版本 {ver}")
    for k, v in units.items():
        print(f"  ・{k}：{len(v)} 筆（{'、'.join(v[:6])}{'…' if len(v) > 6 else ''}）")
    return 0


if __name__ == "__main__":
    sys.exit(main())

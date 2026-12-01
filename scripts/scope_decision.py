"""評估範圍決定（2026-12-01 使用者裁示；同日依第七輪設計改為「候選範圍＋確認紀錄」兩塊）。

**分析前必須先詢問並確認評估範圍，不得預設一定逐基地分開處理。** 三種選擇：
  1. 合併：全部基地合併評估（仍保留各基地識別，不把不相連土地默認為連續基地）
  2. 分別：各基地分別評估、各自覆核並產生結論
  3. 排除後合併／排除後分別：先列出建議排除者（附理由）交使用者逐項確認，再選保留者合併或分別
答覆前只能做釐清範圍所需的資料整理與初步辨識。「排除」＝從本次分析範圍排除，**不刪原始圖資或檔案**。

紀錄檔 <案>/評估範圍.yaml 兩塊（設計見 docs/superpowers/specs/2026-12-01-分析單元登記重新設計.md 第一處）：
  候選基地：目前的候選基地與地號（地號鍵＝基地 shp 的「段」欄＋地號，如「光和段337」）；可隨資料更新
  確認：使用者確認的 方式、排除（理由、使用者確認）、確認人、日期、答覆摘錄（使用者原話節錄）、
        候選快照（確認當下的候選基地）、快照雜湊。由 --confirm 寫入，之後不改。
目前候選範圍與確認快照不同 → 範圍待重新確認（避免續作誤把舊確認當新確認）。

用法：
  python -X utf8 scripts/scope_decision.py --case <案> --candidates S1=光和段:337,338-1 S2=光和段:400
      寫入／更新 候選基地（不影響確認紀錄），並產 評估範圍_待確認.yaml 給使用者看
  python -X utf8 scripts/scope_decision.py --case <案> --confirm --method 分別 --by 王 --quote "使用者原話" \\
      [--exclude S3=零碎且不相連]
      依使用者答覆寫入確認紀錄（候選快照取當下候選基地）
  python -X utf8 scripts/scope_decision.py --case <案>        驗證並印分析單元與範圍確認雜湊
"""
from __future__ import annotations

import argparse
import hashlib
import io
import json
import os
import sys
from datetime import date

SCOPE_FILE = "評估範圍.yaml"
METHODS = ("合併", "分別", "排除後合併", "排除後分別")


class ScopeError(ValueError):
    pass


def _canon(bases: dict) -> str:
    return json.dumps({str(k): sorted(map(str, v)) for k, v in sorted(bases.items())},
                      ensure_ascii=False, sort_keys=True)


def snapshot_hash(bases: dict) -> str:
    return hashlib.sha256(_canon(bases).encode("utf-8")).hexdigest()[:12]


def scope_hash(units: dict, conf: dict) -> str:
    """範圍確認雜湊：分析單元（含地號）＋方式＋排除，任何一項變動就變（純函式）。"""
    body = {"units": json.loads(_canon(units)), "方式": conf.get("方式"),
            "排除": sorted((conf.get("排除") or {}).keys())}
    return hashlib.sha256(json.dumps(body, ensure_ascii=False, sort_keys=True).encode("utf-8")).hexdigest()[:12]


def unit_scope_hash(unit: str, keys) -> str:
    """單一分析單元的範圍指紋：單元 ID＋排序地號（Codex 第八輪 R8-1）。
    只改其他單元時本單元指紋不變，可沿用；合併／分別的差異已反映在單元 ID（「合併」）與地號上。"""
    body = f"{unit}:{','.join(sorted(map(str, keys)))}"
    return hashlib.sha256(body.encode("utf-8")).hexdigest()[:12]


def unit_key(units: dict) -> str:
    """相容舊名：只依分析單元算雜湊。"""
    return snapshot_hash(units)


def analysis_units(rec: dict) -> dict:
    """驗證範圍紀錄並回 {分析單元: [地號鍵…]}（純函式）。不合格拋 ScopeError。"""
    if not isinstance(rec, dict):
        raise ScopeError("評估範圍紀錄格式不合")
    conf = rec.get("確認")
    if not isinstance(conf, dict):
        if rec.get("方式"):
            raise ScopeError("評估範圍紀錄是舊格式（沒有「確認」區塊），請以 --confirm 依使用者答覆重新確認")
        raise ScopeError("評估範圍尚未確認（合併／分別／先排除）——答覆前只能做資料整理與初步辨識，不得展開正式分析")
    m = str(conf.get("方式") or "").strip()
    if m not in METHODS:
        raise ScopeError(f"確認紀錄的「方式」須為 {'／'.join(METHODS)}，目前：{m or '空白'}")
    for f in ("確認人", "日期", "答覆摘錄"):
        if not str(conf.get(f) or "").strip():
            raise ScopeError(f"確認紀錄缺「{f}」")
    snap = conf.get("候選快照")
    if not isinstance(snap, dict) or not snap:
        raise ScopeError("確認紀錄缺「候選快照」（確認當下的候選基地）")
    if conf.get("快照雜湊") != snapshot_hash(snap):
        raise ScopeError("確認紀錄的候選快照與快照雜湊不符（紀錄被改動），請重新確認")
    for k, v in snap.items():
        if not isinstance(v, list) or not v:
            raise ScopeError(f"候選快照中「{k}」沒有地號")
    cur = rec.get("候選基地")
    if not isinstance(cur, dict) or _canon(cur) != _canon(snap):
        raise ScopeError("範圍待重新確認：目前候選基地與確認當時不同（" + _diff(snap, cur if isinstance(cur, dict) else {}) + "）")
    ex = conf.get("排除") or {}
    if not isinstance(ex, dict):
        raise ScopeError("「排除」格式不合（{基地: {理由, 使用者確認}}）")
    for k, v in ex.items():
        if k not in snap:
            raise ScopeError(f"排除的「{k}」不在候選基地中")
        if not (isinstance(v, dict) and str(v.get("理由") or "").strip()):
            raise ScopeError(f"排除「{k}」缺理由")
        if str(v.get("使用者確認") or "").strip() != "是":
            raise ScopeError(f"排除「{k}」尚未經使用者確認（使用者確認: 是）")
    if m.startswith("排除後") and not ex:
        raise ScopeError(f"方式為「{m}」但沒有排除任何基地")
    if not m.startswith("排除後") and ex:
        raise ScopeError(f"方式為「{m}」卻列了排除基地；請改選「排除後合併」或「排除後分別」")
    keep = {k: v for k, v in snap.items() if k not in ex}
    if not keep:
        raise ScopeError("全部基地都被排除，沒有可分析的範圍")
    if m.endswith("合併"):
        return {"合併": sorted({str(x) for v in keep.values() for x in v})}
    return {str(k): sorted(map(str, v)) for k, v in keep.items()}


def _diff(a: dict, b: dict) -> str:
    out = []
    for k in sorted(set(a) | set(b)):
        sa, sb = set(map(str, a.get(k, []))), set(map(str, b.get(k, [])))
        if k not in b:
            out.append(f"{k} 已移除")
        elif k not in a:
            out.append(f"新增 {k}")
        elif sa != sb:
            out.append(f"{k} 地號增 {sorted(sb - sa)[:3]} 減 {sorted(sa - sb)[:3]}")
    return "；".join(out) or "內容不同"


def load(case_dir: str):
    p = os.path.join(case_dir, SCOPE_FILE)
    if not os.path.exists(p):
        return None
    import yaml
    return yaml.safe_load(io.open(p, encoding="utf-8").read()) or {}


def save(case_dir: str, rec: dict) -> str:
    import yaml
    p = os.path.join(case_dir, SCOPE_FILE)
    io.open(p, "w", encoding="utf-8").write(yaml.safe_dump(rec, allow_unicode=True, sort_keys=False))
    return p


def confirmed_units(case_dir: str) -> tuple:
    """→ (分析單元或 None, 範圍確認雜湊, 錯誤說明)。"""
    rec = load(case_dir)
    if rec is None:
        return None, "", f"沒有 {SCOPE_FILE}：評估範圍尚未確認（合併／分別／先排除）"
    try:
        units = analysis_units(rec)
    except ScopeError as e:
        return None, "", str(e)
    return units, scope_hash(units, rec["確認"]), ""


def confirm(rec: dict, method: str, by: str, quote: str, exclude: dict, when: str | None = None) -> dict:
    """依使用者答覆寫入確認紀錄（純函式，回新紀錄）。候選快照取當下的候選基地。"""
    bases = rec.get("候選基地")
    if not isinstance(bases, dict) or not bases:
        raise ScopeError("尚無候選基地，請先 --candidates")
    snap = {str(k): sorted(map(str, v)) for k, v in bases.items()}
    new = dict(rec)
    new["確認"] = {"方式": method, "排除": {k: {"理由": r, "使用者確認": "是"} for k, r in exclude.items()},
                 "確認人": by, "日期": when or date.today().isoformat(), "答覆摘錄": quote,
                 "候選快照": snap, "快照雜湊": snapshot_hash(snap)}
    analysis_units(new)                         # 立即驗證
    return new


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--case", required=True)
    ap.add_argument("--candidates", nargs="*", help="基地=段名:地號,地號 …（寫入／更新候選基地）")
    ap.add_argument("--confirm", action="store_true")
    ap.add_argument("--method", choices=METHODS)
    ap.add_argument("--by", default="")
    ap.add_argument("--quote", default="", help="使用者答覆原話節錄")
    ap.add_argument("--exclude", nargs="*", default=[], help="基地=排除理由（使用者已逐項確認者）")
    a = ap.parse_args(argv)
    from pathlib import Path
    case = Path(a.case) if Path(a.case).is_dir() else Path(__file__).resolve().parents[1] / "outputs" / a.case
    rec = load(str(case)) or {}
    if a.candidates is not None:
        bases = {}
        for s in a.candidates:
            name, _, rest = s.partition("=")
            sec, _, nos = rest.partition(":")
            bases[name] = [f"{sec}{n}" for n in nos.split(",") if n]
        rec["候選基地"] = bases
        print(f"[評估範圍] 候選基地已寫入 {case / SCOPE_FILE}：{ {k: len(v) for k, v in bases.items()} }")
        if len(bases) == 1:
            # 2026-12-01 使用者裁示：「如果基地僅有一處，就不用再透過我確認」
            rec = confirm(rec, "合併", "自動（單一基地）", "使用者裁示：基地僅有一處時不必再確認（2026-12-01）", {})
            save(str(case), rec)
            print("  單一基地：依使用者 2026-12-01 裁示自動確認為合併評估")
        else:
            save(str(case), rec)
            print("  請使用者選：合併／分別／先排除（排除須附理由），確認後用 --confirm 記錄")
            return 0
    if a.confirm:
        try:
            ex = dict(s.split("=", 1) for s in a.exclude)
            rec = confirm(rec, a.method or "", a.by, a.quote, ex)
        except (ScopeError, ValueError) as e:
            print(f"[評估範圍] ✖ {e}"); return 2
        save(str(case), rec)
        print(f"[評估範圍] 已記錄確認：{rec['確認']['方式']}")
    units, ver, err = confirmed_units(str(case))
    if err:
        print(f"[評估範圍] ✖ {err}")
        return 2
    print(f"[評估範圍] 已確認：{len(units)} 個分析單元，範圍確認雜湊 {ver}")
    for k, v in units.items():
        print(f"  ・{k}：{len(v)} 筆（{'、'.join(v[:6])}{'…' if len(v) > 6 else ''}）")
    return 0


if __name__ == "__main__":
    sys.exit(main())

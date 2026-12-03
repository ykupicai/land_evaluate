"""正式環敏查詢 vs NGIS 對帳（左鎮光和段案型＋Codex 第三輪 N1–N3 反例）。"""
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import env_reconcile as E  # noqa: E402

NGIS = [{"案場": "S001", "級別": "二級", "圖層名稱": "2-05淹水潛勢", "重疊面積_m2": "6820.59"},
        {"案場": "S001", "級別": "一級", "圖層名稱": "地質敏感區（山崩與地滑）1140603", "重疊面積_m2": "120.5"}]
SLIDE = "地質敏感區（山崩與地滑）1140603"
SHA = "a" * 64


def _cell(s, lv, st):
    hit = 1 if st == "已查有命中" else 0
    row = {"案場": s, "層級": lv, "狀態": st, "時間": "2026-12-03T10:00:00"}
    if st.startswith("已查"):
        row.update({"identify筆數": hit, "命中數": hit, "缺幾何": 0, "門檻過濾": 0})
    return row


def record(*cells, sha=SHA, levels=("一級", "二級")):
    """查詢紀錄（schema 第 2 版）；cells＝(案場, 層級, 狀態)，預設 S001 兩級皆已查。"""
    cells = cells or (("S001", "一級", "已查有命中"), ("S001", "二級", "已查有命中"))
    return {"版本": 2, "批次狀態": "完成", "run_id": "20261203100000", "批次時間": "2026-12-03T10:00:00",
            "基地shp": "x.shp", "應查層級": list(levels), "圖層範圍": "layers=all", "min_area": 0.01,
            "基地shp_sha256": "c" * 64, "環敏NGIS_csv_sha256": sha,
            "紀錄": [_cell(s, lv, st) for s, lv, st in cells]}


def rec(formal, ngis=None, rcd=None):
    return E.reconcile(formal, NGIS if ngis is None else ngis, rcd or record(), SHA)


def _f(項目, 結果, **kw):
    return {"項目": 項目, "結果": 結果, **kw}


def _by(rows):
    return {r["項目"]: r for r in rows}


def test_consistent_items_exact_or_manual():
    r = _by(rec([_f("淹水潛勢", "有"), _f("山崩與地滑", "有", NGIS圖層=SLIDE), _f("自然保留區", "無")], NGIS))
    assert r["淹水潛勢"]["對帳結果"] == "一致" and r["淹水潛勢"]["NGIS重疊面積_m2"] == 6820.59
    assert r["山崩與地滑"]["對帳結果"] == "一致"
    assert r["自然保留區"]["對帳結果"] == "一致"


def test_near_name_is_only_candidate_not_consistent():
    # N1：名稱近似（詞序不同）不可自動判一致，且近似圖層仍要出現在「正式表未列」
    rows = rec([_f("山崩與地滑地質敏感區", "有"), _f("淹水潛勢", "有")], NGIS)
    r = _by(rows)["山崩與地滑地質敏感區"]
    assert r["須確認"] == "是" and "名稱僅近似" in r["對帳結果"]
    assert any(x["項目"].startswith("（正式表未列）地質敏感區") for x in rows)


def test_different_level_never_matches():
    # N1：一級海岸保護區不可配到二級海岸保護區
    ngis = [{"案場": "S001", "圖層名稱": "2-10二級海岸保護區", "重疊面積_m2": "10"}]
    rows = rec([_f("一級海岸保護區", "有")], ngis)
    r = _by(rows)["一級海岸保護區"]
    assert r["對應NGIS圖層"] == "（未對應）" and "正式有、NGIS 未命中" in r["對帳結果"]
    assert any(x["項目"].startswith("（正式表未列）2-10二級") for x in rows)


def test_ngis_missing_or_bad_data_never_consistent():
    # N2：NGIS 未查 → 全部須確認；面積非法／欄位缺漏 → 輸入錯誤；手動圖層錯字 → 須確認
    r = E.reconcile([_f("自然保留區", "無")], None)[0]
    assert r["須確認"] == "是" and "NGIS 未查" in r["對帳結果"]
    for bad in ("bad", "nan", "-1"):
        with pytest.raises(E.InputError):
            rec([_f("淹水潛勢", "無")], [{"案場": "S001", "圖層名稱": "2-05淹水潛勢", "重疊面積_m2": bad}])
    with pytest.raises(E.InputError):
        rec([_f("淹水潛勢", "無")], [{"圖層": "x"}])
    with pytest.raises(E.InputError):
        rec([_f("淹水潛勢", "無")], [])
    r = rec([_f("淹水潛勢", "無", NGIS圖層="2-05淹水潛勢X")], NGIS)[0]
    assert "手動指定圖層不在 NGIS 命中清單" in r["對帳結果"]


def test_zero_hit_placeholder_means_queried():
    r = rec([_f("自然保留區", "無")], [{"案場": "S001", "圖層名稱": E.ZERO_ROW, "重疊面積_m2": "0"}])[0]
    assert r["對帳結果"] == "一致"


def test_formal_has_but_ngis_missed_and_parcels():
    # 左鎮型：公路局備註點名地號，NGIS 未命中
    r = _by(rec([_f("公路兩側禁建限建", "有", 備註="337、338-1、339地號位於省道兩側禁建限建範圍")], NGIS))
    r = r["公路兩側禁建限建"]
    assert "正式有、NGIS 未命中" in r["對帳結果"] and "備註涉及地號" in r["對帳結果"]
    # N3：「地號：337」前置寫法；涉及地號欄有值時即使結果有且命中也要逐筆核對
    r = rec([_f("淹水潛勢", "無", 備註="地號：337位於限制範圍")], NGIS)[0]
    assert "備註涉及地號" in r["對帳結果"]
    r = rec([_f("淹水潛勢", "有", 涉及地號="337")], NGIS)[0]
    assert "涉及地號須逐筆核對" in r["對帳結果"] and r["須確認"] == "是"
    assert r["地號範圍"].startswith("未對帳")


def test_other_agency_and_input_errors():
    rows = rec([_f("文化資產", "另洽", 備註="臺南市自114.10.01起另至市府系統查詢"), _f("淹水潛勢", "無")], NGIS)
    r = _by(rows)
    assert r["文化資產"]["對帳結果"] == "另洽／暫緩待查"
    assert r["淹水潛勢"]["對帳結果"] == "NGIS 有、正式無"
    with pytest.raises(E.InputError):
        rec([], NGIS)
    with pytest.raises(E.InputError):
        rec([_f("淹水潛勢", "可能")], NGIS)
    with pytest.raises(E.InputError):
        rec([_f("淹水潛勢", "有"), _f("淹水潛勢", "無")], NGIS)


@pytest.mark.parametrize("rcd, sha, why", [
    (None, SHA, "沒有"),                                                          # 無紀錄（舊版產出）
    (record(levels=("一級",)), SHA, "應查層級不完整"),                              # R5-1 層級不足
    (record(("S001", "一級", "已查有命中")), SHA, "缺紀錄"),                         # 缺二級那一格
    (record(("S001", "一級", "已查有命中"), ("S001", "二級", "失敗")), SHA, "失敗"),  # 上游失敗
    (record(("S001", "一級", "已查有命中"), ("S001", "二級", "失敗（幾何缺漏）")), SHA, "幾何缺漏"),
    (record(), "b" * 64, "CSV 與目前"),                                            # 版本混用／截斷
    (record(("S002", "一級", "已查有命中"), ("S002", "二級", "已查有命中")), SHA, "不一致"),
    ({"紀錄": "x"}, SHA, "格式不合"),
    (record(("S001", "一級", "已查有命中"), ("S001", "一級", "已查有命中")), SHA, "重複"),
])
def test_completion_record_is_the_only_evidence(rcd, sha, why):
    """根因重新設計：只認查詢紀錄；任一格缺漏、失敗、與 CSV 不符 → 完成狀態不明，未命中不判一致。"""
    r = E.reconcile([_f("自然保留區", "無")], NGIS, rcd, sha)[0]
    assert r["須確認"] == "是" and "完成狀態不明" in r["對帳結果"] and why in r["對帳結果"], r["對帳結果"]


def test_hit_is_evidence_and_placeholders_validated():
    # 有命中的項目不受完成狀態影響（命中本身就是證據）
    assert E.reconcile([_f("淹水潛勢", "有")], NGIS, None, SHA)[0]["對帳結果"] == "一致"
    for row in (E.ZERO_ROW, E.PENDING_ROW):
        for bad in ("bad", "5"):
            with pytest.raises(E.InputError):
                rec([_f("自然保留區", "無")], [{"案場": "S001", "圖層名稱": row, "重疊面積_m2": bad}])
    # 「查詢未完成」占位列＋紀錄有失敗 → 不明
    r = rec([_f("自然保留區", "無")], [{"案場": "S001", "圖層名稱": E.PENDING_ROW, "重疊面積_m2": "0"}],
            record(("S001", "一級", "失敗"), ("S001", "二級", "已查零命中")))[0]
    assert "完成狀態不明" in r["對帳結果"]


def _drop(k):
    def f(r):
        r.pop(k)
    return f


def _row(k, v=None, drop=False):
    def f(r):
        if drop:
            r["紀錄"][0].pop(k)
        else:
            r["紀錄"][0][k] = v
    return f


@pytest.mark.parametrize("mutate, why", [
    *[(_drop(k), "") for k in ("版本", "批次狀態", "run_id", "批次時間", "圖層範圍", "min_area",
                                "基地shp_sha256", "環敏NGIS_csv_sha256")],
    (lambda r: r.update(版本=1), "版本不符"),                                    # 舊版紀錄要重跑
    (lambda r: r.update(批次狀態="進行中"), "批次狀態"),                           # 中斷留下的
    (lambda r: r.update(批次狀態="失敗", 錯誤="取 token 失敗"), "token"),
    (lambda r: r.update(應查層級=["一級", "二級", "三級"]), "不明層級"),
    (lambda r: r.update(應查層級=["一級", "二級", "二級"]), "不明層級"),
    (lambda r: r.update(min_area=-1), "min_area"),
    (lambda r: r.update(min_area=float("nan")), "min_area"),
    (lambda r: r.update(min_area=True), "min_area"),
    (lambda r: r.update(基地shp_sha256="xyz"), "不是有效雜湊"),
    (lambda r: r.update(批次時間="昨天"), "批次時間"),
    (lambda r: r.update(紀錄=[]), "沒有任何紀錄列"),
    (lambda r: r["紀錄"].append(_cell("S001", "三級", "失敗")), "不明層級"),    # 未知層級失敗列
    (_row("案場", ""), "缺案場"),
    (_row("時間", "x"), "時間"),
    (_row("時間", drop=True), "時間"),
    *[(_row(c, drop=True), "計數") for c in ("identify筆數", "命中數", "缺幾何", "門檻過濾")],
    (_row("命中數", "1"), "計數"),
    (_row("命中數", 1.5), "計數"),
    (_row("命中數", True), "計數"),
    (_row("命中數", -1), "計數"),
    (_row("命中數", 0), "矛盾"),                                                 # 有命中卻 0
    (_row("缺幾何", 2), "矛盾"),
])
def test_record_schema_rejects_each_field(mutate, why):
    """R6-1：逐欄刪除／錯型／狀態矛盾都判完成狀態不明，不可當成正常紀錄。"""
    r = record()
    mutate(r)
    out = E.reconcile([_f("自然保留區", "無")], NGIS, r, SHA)[0]
    assert "完成狀態不明" in out["對帳結果"] and why in out["對帳結果"], out["對帳結果"]


def test_record_zero_hit_counts_and_shp_binding():
    r = record(("S001", "一級", "已查零命中"), ("S001", "二級", "已查零命中"))
    ok = E.reconcile([_f("自然保留區", "無")], NGIS, r, SHA)[0]
    assert ok["對帳結果"] == "一致"
    r["紀錄"][0]["命中數"] = 3                                                    # 零命中卻有命中數
    assert "矛盾" in E.reconcile([_f("自然保留區", "無")], NGIS, r, SHA)[0]["對帳結果"]
    r = record()
    assert "一致" == E.reconcile([_f("自然保留區", "無")], NGIS, r, SHA, "c" * 64)[0]["對帳結果"]
    out = E.reconcile([_f("自然保留區", "無")], NGIS, r, SHA, "d" * 64)[0]["對帳結果"]
    assert "基地 shp 與目前" in out                                               # 基地改過
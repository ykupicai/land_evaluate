"""正式環敏查詢 vs NGIS 對帳（左鎮光和段案型：備註點名地號、另洽項目、NGIS 0 命中）。"""
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import env_reconcile as E  # noqa: E402

NGIS = [{"案場": "S001", "級別": "二級", "圖層名稱": "2-05淹水潛勢", "重疊面積_m2": "6820.59"},
        {"案場": "S001", "級別": "一級", "圖層名稱": "地質敏感區（山崩與地滑）1140603", "重疊面積_m2": "120.5"}]


def _f(項目, 結果, **kw):
    return {"項目": 項目, "結果": 結果, **kw}


def _by(rows):
    return {r["項目"]: r for r in rows}


def test_consistent_items():
    r = _by(E.reconcile([_f("淹水潛勢", "有"), _f("山崩與地滑地質敏感區", "有"), _f("自然保留區", "無")], NGIS))
    assert r["淹水潛勢"]["對帳結果"] == "一致" and r["淹水潛勢"]["NGIS重疊面積_m2"] == 6820.59
    assert r["山崩與地滑地質敏感區"]["對帳結果"] == "一致"
    assert r["自然保留區"]["對帳結果"] == "一致"


def test_formal_has_but_ngis_missed_and_note_parcels():
    # 左鎮型：公路局備註 337、338-1、339 位於省道兩側禁建限建，NGIS 未命中
    r = _by(E.reconcile([_f("公路兩側禁建限建", "有", 備註="337、338-1、339地號位於省道兩側禁建限建範圍"),
                         _f("淹水潛勢", "有"), _f("山崩與地滑", "有")], NGIS))["公路兩側禁建限建"]
    assert "正式有、NGIS 未命中" in r["對帳結果"] and "備註涉及地號" in r["對帳結果"] and r["須確認"] == "是"


def test_other_agency_and_ngis_only_items_need_confirmation():
    rows = E.reconcile([_f("文化資產", "另洽", 備註="臺南市自114.10.01起另至市府系統查詢"),
                        _f("淹水潛勢", "無")], NGIS)
    r = _by(rows)
    assert r["文化資產"]["對帳結果"] == "另洽／暫緩待查"
    assert r["淹水潛勢"]["對帳結果"] == "NGIS 有、正式無"
    assert any(x["項目"].startswith("（正式表未列）地質敏感區") for x in rows)   # 正式表漏列也要報


def test_manual_layer_mapping_and_input_errors():
    r = E.reconcile([_f("坡地災害", "有", NGIS圖層="地質敏感區（山崩與地滑）1140603"), _f("淹水潛勢", "有")], NGIS)
    assert _by(r)["坡地災害"]["對帳結果"] == "一致"
    with pytest.raises(E.InputError):
        E.reconcile([], NGIS)
    with pytest.raises(E.InputError):
        E.reconcile([_f("淹水潛勢", "可能")], NGIS)

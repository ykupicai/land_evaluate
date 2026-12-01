"""NGIS skill 逐層級查詢狀態（2026-12-01 根因重新設計；Codex 第五輪 R5-2）。全程 mock，不連網。

錯法：identify 回合法 JSON 但缺 results（如 {}）被當零命中；命中要素缺幾何被略過、與正常零命中無法分辨。"""
import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from config_loader import skill_path  # noqa: E402

sys.path.insert(0, str(skill_path("ngis-sensitive", "scripts")))
import ngis  # noqa: E402
import overlay  # noqa: E402

SITE = [[(170000, 2540000), (170100, 2540000), (170100, 2540100), (170000, 2540100), (170000, 2540000)]]


@pytest.mark.parametrize("body", ["{}", "[]", '{"results": null}', '{"results": [], "exceededTransferLimit": true}'])
def test_identify_rejects_incomplete_response(monkeypatch, body):
    monkeypatch.setattr(ngis, "_http", lambda *a, **k: body)
    with pytest.raises(ngis.NgisError):
        ngis._identify("t", "一級", {}, "esriGeometryPolygon", (0, 0, 1, 1))


def test_identify_normal_empty_is_ok(monkeypatch):
    monkeypatch.setattr(ngis, "_http", lambda *a, **k: json.dumps({"results": []}))
    assert ngis._identify("t", "一級", {}, "esriGeometryPolygon", (0, 0, 1, 1)) == []


def test_analyze_reports_level_status(monkeypatch):
    def fake(token, rings, levels, return_geometry):
        lv = levels[0]
        if lv == "一級":
            raise ngis.NgisError("一級 identify 回應格式不符")
        return {lv: [{"layerName": "1-07自然保留區", "attributes": {}}]}    # 命中但缺幾何
    monkeypatch.setattr(ngis, "query_polygon", fake)
    res = overlay.analyze(SITE, token="t")
    assert res["hits"] == []
    assert res["levels"]["一級"]["狀態"] == "失敗"
    assert res["levels"]["二級"]["狀態"] == "失敗（幾何缺漏）" and res["levels"]["二級"]["缺幾何"] == 1
    assert "不可採信" in overlay.format_report(res)


def test_analyze_true_zero_hit(monkeypatch):
    monkeypatch.setattr(ngis, "query_polygon", lambda token, rings, levels, return_geometry: {levels[0]: []})
    res = overlay.analyze(SITE, token="t")
    assert {lv: s["狀態"] for lv, s in res["levels"].items()} == {"一級": "已查零命中", "二級": "已查零命中"}

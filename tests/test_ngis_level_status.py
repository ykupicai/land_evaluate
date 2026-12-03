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


# ── R6-2（2026-12-03）：非 NgisError 的上游錯誤也要留下失敗紀錄 ─────────────────────
@pytest.mark.parametrize("http", [
    lambda *a, **k: "<html>維護中</html>",                       # 非法 JSON
    lambda *a, **k: (_ for _ in ()).throw(TimeoutError("timed out")),   # 一般網路錯誤
])
def test_identify_wraps_transport_and_parse_errors(monkeypatch, http):
    monkeypatch.setattr(ngis, "_http", http)
    with pytest.raises(ngis.NgisError):
        ngis._identify("t", "一級", {}, "esriGeometryPolygon", (0, 0, 1, 1))


@pytest.mark.parametrize("fake", [
    lambda token, rings, levels, return_geometry: (_ for _ in ()).throw(ValueError("bad json")),
    lambda token, rings, levels, return_geometry: (_ for _ in ()).throw(ConnectionResetError("reset")),
    lambda token, rings, levels, return_geometry: {levels[0]: ["不是物件"]},       # 結果元素錯型
    lambda token, rings, levels, return_geometry: {},                               # 缺該層級鍵
])
def test_analyze_any_upstream_error_is_level_failure(monkeypatch, fake):
    monkeypatch.setattr(ngis, "query_polygon", fake)
    res = overlay.analyze(SITE, token="t")
    assert {s["狀態"] for s in res["levels"].values()} == {"失敗"}


# ── ngis_sensitive 主流程：開跑即讓舊成功紀錄失效；token／案場失敗都留紀錄 ─────────────
import ngis_sensitive as NS  # noqa: E402
import env_reconcile as ER  # noqa: E402


def _case(tmp_path, monkeypatch, analyze=None, token=None):
    import geopandas as gpd
    from shapely.geometry import box
    monkeypatch.setattr(NS, "REPO", tmp_path)
    case = tmp_path / "outputs" / "c"
    (case / "cadastre").mkdir(parents=True)
    gpd.GeoDataFrame({"地號": ["1"]}, geometry=[box(170000, 2540000, 170100, 2540100)], crs=3826) \
        .to_file(case / "cadastre" / "基地.shp")

    class FakeNgis:
        @staticmethod
        def fetch_token():
            return token() if token else "t"

    class FakeOverlay:
        @staticmethod
        def analyze(rings, token, min_area):
            if analyze:
                return analyze()
            st = {"狀態": "已查零命中", "identify筆數": 0, "命中數": 0, "缺幾何": 0, "門檻過濾": 0}
            return {"site_area": 10000.0, "hits": [], "total_overlap_ratio": 0.0,
                    "levels": {lv: dict(st) for lv in NS.LEVELS}}
    monkeypatch.setattr(NS, "_load_skill", lambda: (FakeNgis, FakeOverlay))
    monkeypatch.setattr(sys, "argv", ["ngis_sensitive.py", "--case", "c", "--no-geometry"])
    return case


def _check(case):
    import hashlib
    rec = json.loads((case / NS.RECORD_FILE).read_text(encoding="utf-8"))
    rows = ER._read(case / "環敏NGIS.csv") if (case / "環敏NGIS.csv").exists() else None
    sha = hashlib.sha256((case / "環敏NGIS.csv").read_bytes()).hexdigest() if rows else ""
    shp = hashlib.sha256((case / "cadastre" / "基地.shp").read_bytes()).hexdigest()
    return rec, (ER.load_ngis(rows, rec, sha, shp) if rows else None)


def test_success_record_passes_v2_schema(tmp_path, monkeypatch):
    case = _case(tmp_path, monkeypatch)
    NS.main()
    rec, ng = _check(case)
    assert rec["批次狀態"] == "完成" and ng["狀態"] == "已查", ng["說明"]


def test_token_failure_invalidates_old_success(tmp_path, monkeypatch):
    case = _case(tmp_path, monkeypatch)
    NS.main()                                                       # 先有一次成功
    monkeypatch.setattr(sys, "argv", ["ngis_sensitive.py", "--case", "c", "--no-geometry"])
    case = _case(tmp_path / "b", monkeypatch, token=lambda: (_ for _ in ()).throw(OSError("down")))
    with pytest.raises(SystemExit):
        NS.main()
    rec = json.loads((case / NS.RECORD_FILE).read_text(encoding="utf-8"))
    assert rec["批次狀態"] == "失敗" and "OSError" in rec["錯誤"]


def test_rerun_crash_leaves_in_progress_not_old_success(tmp_path, monkeypatch):
    case = _case(tmp_path, monkeypatch)
    NS.main()
    case = _case(tmp_path / "b", monkeypatch)
    NS.main()
    # 非 Exception 的中斷（Ctrl+C）：紀錄已先改成「進行中」，舊成功不再算數
    monkeypatch.setattr(NS, "_load_skill", lambda: (_ for _ in ()).throw(KeyboardInterrupt()))
    with pytest.raises(KeyboardInterrupt):
        NS.main()
    rec, ng = _check(case)
    assert rec["批次狀態"] == "進行中" and ng["狀態"] == "完成狀態不明"


def test_site_analyze_error_records_failure(tmp_path, monkeypatch):
    case = _case(tmp_path, monkeypatch, analyze=lambda: (_ for _ in ()).throw(ValueError("bad json")))
    with pytest.raises(SystemExit):
        NS.main()
    rec, ng = _check(case)
    assert rec["批次狀態"] == "完成"
    assert {r["狀態"] for r in rec["紀錄"]} == {"失敗"} and len(rec["紀錄"]) == 2
    assert ng["狀態"] == "完成狀態不明" and "查詢未完成" in ng["說明"]

# ── R6-3（2026-12-04）：基地附近的範圍讀不懂＝失敗，不可當零命中；離基地遠的照舊略過 ──────
_M0 = overlay.geo.tm2_to_merc(170000, 2540000)
_M1 = overlay.geo.tm2_to_merc(170100, 2540100)


def _sq(x0, y0, x1, y1):
    return [[x0, y0], [x0, y1], [x1, y1], [x1, y0], [x0, y0]]


@pytest.mark.parametrize("rings", [
    [[[_M0[0], _M0[1]], [_M1[0], _M1[1]]]],                              # 只有兩個點
    [[["a", "b"], ["c", "d"], ["e", "f"], ["a", "b"]]],                   # 座標不是數字
    [[[_M0[0], _M0[1]]] * 4],                                             # 面積為零
    "壞掉",                                                               # rings 型別錯
])
def test_unreadable_ring_near_site_fails_level(monkeypatch, rings):
    monkeypatch.setattr(ngis, "query_polygon", lambda token, r, levels, return_geometry:
                        {levels[0]: [{"layerName": "1-07自然保留區", "attributes": {}, "geometry": {"rings": rings}}]})
    res = overlay.analyze(SITE, token="t")
    st = res["levels"]["一級"]
    assert st["狀態"] == "失敗（幾何無法判讀）" and st["幾何無法判讀"] >= 1, st


def test_far_unreadable_ring_ignored_and_valid_hit_kept(monkeypatch):
    far = [[_M0[0] + 1e5, _M0[1]], [_M0[0] + 1e5 + 1, _M0[1] + 1]]       # 離基地 100 km 的壞環
    good = _sq(_M0[0] - 10, _M0[1] - 10, _M1[0] + 10, _M1[1] + 10)         # 涵蓋基地（ESRI 外環順時針）
    monkeypatch.setattr(ngis, "query_polygon", lambda token, r, levels, return_geometry:
                        {levels[0]: [{"layerName": "L", "attributes": {}, "geometry": {"rings": [far, good]}}]})
    st = overlay.analyze(SITE, token="t")["levels"]["一級"]
    assert st["狀態"] == "已查有命中" and st["幾何無法判讀"] == 0, st

def test_base_read_failure_invalidates_old_success(tmp_path, monkeypatch):
    """R10-1：讀基地 shp 失敗（內容未變、只是讀不出）也要讓舊成功紀錄失效。"""
    case = _case(tmp_path, monkeypatch)
    NS.main()
    import geopandas as gpd
    monkeypatch.setattr(gpd, "read_file", lambda *a, **k: (_ for _ in ()).throw(OSError("locked")))
    with pytest.raises(OSError):
        NS.main()
    rec, ng = _check(case)
    assert rec["批次狀態"] == "進行中" and ng["狀態"] == "完成狀態不明"
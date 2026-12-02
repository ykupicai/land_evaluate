# -*- coding: utf-8 -*-
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))
from run_case import (assessment_followups, execute_steps, find_from_index,
                      from_prereq_errors, plan_steps)
import run_case as rc  # noqa: E402


# ── QGIS 子程序一律隔離 user-site（2026-09-24） ──────────────────────────
def test_is_qgis_cmd_辨識QGIS啟動器():
    assert rc._is_qgis_cmd([rc.QGIS_BAT, "x.py"])
    assert rc._is_qgis_cmd([str(rc.QGIS_BAT).upper(), "x.py"])   # Windows 大小寫不敏感
    assert not rc._is_qgis_cmd([sys.executable, "x.py"])
    assert not rc._is_qgis_cmd([])


def _capture_run(monkeypatch):
    seen = {}

    class _R:
        returncode = 0

    def fake(cmd, cwd=None, env=None):
        seen["env"] = env
        return _R()
    monkeypatch.setattr(rc.subprocess, "run", fake)
    return seen


def test_run_對QGIS子程序帶PYTHONNOUSERSITE(monkeypatch):
    seen = _capture_run(monkeypatch)
    assert rc._run([rc.QGIS_BAT, "make_maps.py"], label="t")
    assert seen["env"]["PYTHONNOUSERSITE"] == "1"


def test_run_系統Python子程序維持原環境(monkeypatch):
    """env=None＝沿用父程序環境；不可一併隔離，系統 Python 的 user-site 不該被動到。"""
    seen = _capture_run(monkeypatch)
    assert rc._run([sys.executable, "-c", "pass"], label="t")
    assert seen["env"] is None


def test_assessment_followups_empty_case_lists_common_stages(tmp_path):
    pending = assessment_followups(tmp_path)
    assert "環境敏感套疊（ngis_sensitive.py）" in pending
    assert "國土功能分區逐筆核對（nluz_landzone.py）" in pending
    assert any(p.startswith("評估範圍確認") for p in pending)              # 2026-12-01：先確認範圍
    assert "逐案場統計（persite_stats.py）" in pending
    assert "案件狀態紀錄（STATE.md）" in pending
    assert "評估簡報與人工 QA" in pending


def test_assessment_followups_accepts_current_and_historical_artifacts(tmp_path):
    import scope_decision as sd
    for name in ("環境敏感套疊.csv", "國土功能分區.csv",
                 "逐案場統計.json", "STATE.md", "成果簡報.pptx"):
        (tmp_path / name).write_bytes(b"x")
    sd.save(str(tmp_path), sd.confirm({"候選基地": {"S1": ["A段1"]}}, "分別", "王", "照這樣", {}))
    assert assessment_followups(tmp_path) == ["禁止事由檢核（check_zones.py --all-units，逐分析單元）"]
    (tmp_path / "檢核" / "S1").mkdir(parents=True)
    (tmp_path / "檢核" / "S1" / "禁止事由檢核.json").write_bytes(b"x")
    assert assessment_followups(tmp_path) == []


def test_shp_first_run_stops_at_overview():
    # trust-shp 首跑：不比對(match)、不抽圖層(extract)，直接 meta→fishpv→總區位圖後停
    steps = plan_steps(mode_shp=True, resume=False, chosen_mode=None,
                       artifacts={"01": False, "02": False, "03_nonempty": False,
                                  "roadaccess": False, "overview": False})
    assert steps == ["meta", "roadaccess", "digest", "overview", "STOP_MODE"]
    assert "match" not in steps and "extract" not in steps


def test_shp_second_run_persite_renders_via_trust_extract():
    steps = plan_steps(True, False, "persite",
                       {"01": True, "02": False, "03_nonempty": False,
                        "roadaccess": True, "overview": True})
    assert steps == ["trust_extract_persite", "maps"]
    assert "match" not in steps


def test_shp_second_run_single_renders_via_trust_extract():
    steps = plan_steps(True, False, "single",
                       {"01": True, "02": False, "03_nonempty": False,
                        "roadaccess": True, "overview": True})
    assert steps == ["trust_extract_single", "maps"]


def test_shp_mode_persite_without_fishpv_autochains():
    steps = plan_steps(True, False, "persite",
                       {"01": True, "02": False, "03_nonempty": False,
                        "roadaccess": False, "overview": True})
    assert steps == ["roadaccess", "digest", "trust_extract_persite", "maps"]


def test_shp_mode_single_without_fishpv():
    steps = plan_steps(True, False, "single",
                       {"01": True, "02": False, "03_nonempty": False,
                        "roadaccess": False, "overview": True})
    assert steps == ["roadaccess", "digest", "trust_extract_single", "maps"]


def test_list_first_run_stops_at_check():
    steps = plan_steps(False, False, None,
                       {"01": False, "02": False, "03_nonempty": False,
                        "roadaccess": False, "overview": False})
    assert steps == ["parse", "STOP_CHECK"]


def test_list_resume_runs_match_and_fallback():
    steps = plan_steps(False, True, None,
                       {"01": True, "02": False, "03_nonempty": True,
                        "roadaccess": False, "overview": False})
    assert steps[:4] == ["match", "landno", "apply", "match2"]
    assert steps[-1] == "STOP_MODE"


def test_find_from_index_exact_match():
    assert find_from_index(["meta", "extract", "maps"], "extract") == 1


def test_find_from_index_match_aliases_match2():
    assert find_from_index(["extract", "roadaccess", "digest", "match2"], "match") == 3


def test_find_from_index_prefers_earlier_match_over_match2():
    assert find_from_index(["match", "extract", "match2"], "match") == 0


def test_find_from_index_not_found():
    assert find_from_index(["meta", "extract", "maps"], "overview") is None


def test_find_from_index_extract_aliases_trust_extract():
    # trust-shp 模式已無獨立 extract 步驟；--from extract 需能命中 trust_extract_*
    assert find_from_index(["roadaccess", "digest", "trust_extract_persite", "maps"],
                           "extract") == 2
    assert find_from_index(["roadaccess", "digest", "trust_extract_single", "maps"],
                           "extract") == 2


def test_dynamic_fallback_inserts_after_match():
    """critical 修正：match 後發現 03 非空時，fallback 補鏈要插在「當前位置之後」，
    不能 append 到 list 尾端——否則在含 STOP_MODE 的路徑會被 return 擋住而永不執行。"""
    steps = ["match", "extract", "roadaccess", "digest", "overview", "STOP_MODE"]
    state = {"03_nonempty": False}
    order = []

    def fake_runner(s):
        order.append(s)
        if s == "match":
            # 首次比對後才知道 03 非空（模擬 match_parcels.py 執行完的結果）
            state["03_nonempty"] = True
        return s == "STOP_MODE"

    def fake_art():
        return dict(state)

    executed = execute_steps(steps, fake_runner, fake_art)

    assert executed[:4] == ["match", "landno", "apply", "match2"]
    assert executed == ["match", "landno", "apply", "match2",
                        "extract", "roadaccess", "digest", "overview", "STOP_MODE"]
    # STOP_MODE 前補鏈（landno/apply/match2）已完成，而不是被 append 到尾端沒跑到
    assert order == executed
    assert order.index("STOP_MODE") == len(order) - 1


def test_execute_steps_skips_unknown_step_with_warning(capsys):
    executed = execute_steps(["meta", "no_such_step", "extract"],
                             runner=lambda s: False, art=lambda: {})
    assert executed == ["meta", "extract"]
    assert "no_such_step" in capsys.readouterr().out


# --- 清冊模式 plan_steps 各分支對齊 spec §4 --------------------------------

def test_list_resume_no_mode_empty03_omits_fallback():
    # resume 無 mode、03 為空：不預先排 fallback（動態插入交給 execute_steps）
    steps = plan_steps(False, True, None,
                       {"01": True, "02": False, "03_nonempty": False,
                        "roadaccess": False, "overview": False})
    assert steps == ["match", "extract", "roadaccess", "digest", "overview", "STOP_MODE"]
    assert "landno" not in steps


def test_list_mode_chosen_with_fishpv_renders_only():
    # resume 後選 mode、fishpv 已有：直接抽圖層→出圖（不重跑臨路）
    steps = plan_steps(False, True, "persite",
                       {"01": True, "02": True, "03_nonempty": False,
                        "roadaccess": True, "overview": True})
    assert steps == ["extract", "maps"]


def test_list_mode_chosen_without_fishpv_autochains():
    # resume 後選 mode、fishpv 缺：出圖前自動補跑 match/extract/fishpv/digest
    steps = plan_steps(False, True, "single",
                       {"01": True, "02": True, "03_nonempty": False,
                        "roadaccess": False, "overview": True})
    assert steps == ["match", "extract", "roadaccess", "digest", "maps"]


def test_main_list_resume_dispatches_fallback_chain(tmp_path, monkeypatch):
    """端到端接線：真的呼叫 run_case.main()（僅把 subprocess 與 fishpv 摘要
    邊界 stub 掉），證明 match 後偵測到非空 03 時，真實的 run_step closure 會被
    execute_steps 動態插入並依序派發 match→query_landno→apply_landno→match2，
    且排在 STOP_MODE 之前。"""
    import pandas as pd
    import run_case

    monkeypatch.setattr(run_case, "REPO", tmp_path)
    case = "itest"
    d = tmp_path / "outputs" / case
    d.mkdir(parents=True)
    # resume 前提：01 已存在、人工核對過；03 首跑前為空
    pd.DataFrame({"a": [1]}).to_excel(d / "01_中繼檔.xlsx", index=False)
    pd.DataFrame(columns=["地號"]).to_excel(d / "03_無法對應清單.xlsx", index=False)

    calls = []

    def fake_run(cmd, cwd=None, label="", allowed=(0,), crash_artifact=None,
                 fatal=True):
        calls.append(label)
        if label in ("match", "match2"):
            # 模擬 match_parcels 首跑後：有比不到的地號 → 產生非空 03
            pd.DataFrame({"地號": ["2535-1"]}).to_excel(
                d / "03_無法對應清單.xlsx", index=False)
        if label == "臨路評估(內建)":
            # 模擬 fishpv 成功產出（無 sites.shp 時 overview 會依 #1 降級短路）
            fp = d / "臨路評估"
            fp.mkdir(exist_ok=True)
            (fp / "sites.shp").write_bytes(b"x")
        return True

    monkeypatch.setattr(run_case, "_run", fake_run)
    monkeypatch.setattr(run_case, "digest_fishpv", lambda cd: calls.append("digest_fn"))
    monkeypatch.setattr(sys, "argv",
                        ["run_case.py", "--list", "x.xlsx", "--case", case, "--resume"])

    run_case.main()

    # 規劃時 03 為空 → 靜態步驟無 landno；match 執行後 03 轉非空 → 動態補鏈
    assert calls[:4] == ["match", "query_landno", "apply_landno", "match2"]
    # fallback 補鏈整段排在 STOP_MODE 之前（STOP_MODE 不經 _run，故不在 calls 中）
    assert "00_總區位圖" in calls and calls.index("match2") < calls.index("00_總區位圖")


# --- #1 CRITICAL：fishpv 失敗降級不中斷（spec §6：圖5/6缺、1-4照出） -------

def test_main_shp_fishpv_failure_degrades_and_flow_continues(tmp_path, monkeypatch,
                                                             capsys):
    """trust-shp 首跑：fishpv 子進程失敗（_run 回 False）時流程不可中斷——
    印降級警告、跳過 digest（無成果.xlsx）、跳過總區位圖（無 sites.shp），
    仍走到 STOP_MODE 停點並提示可直接選 --mode。"""
    import run_case

    monkeypatch.setattr(run_case, "REPO", tmp_path)
    calls = []

    def fake_run(cmd, cwd=None, label="", allowed=(0,), crash_artifact=None,
                 fatal=True):
        calls.append(label)
        if label == "臨路評估(內建)":
            assert fatal is False  # 臨路評估必須以非致命方式呼叫
            return False           # 模擬 road_access.py 非零 returncode
        return True

    monkeypatch.setattr(run_case, "_run", fake_run)
    monkeypatch.setattr(run_case, "digest_fishpv",
                        lambda cd: calls.append("digest_fn"))
    monkeypatch.setattr(sys, "argv",
                        ["run_case.py", "--shp", str(tmp_path / "基地.shp"),
                         "--case", "ftest"])

    run_case.main()  # 不可 SystemExit

    out = capsys.readouterr().out
    assert "shp_to_meta" in calls and "臨路評估(內建)" in calls
    assert "digest_fn" not in calls            # 無成果.xlsx → digest 跳過
    assert "00_總區位圖" not in calls           # 無 sites.shp → overview 短路不派 QGIS
    assert "臨路評估失敗" in out                # 明確降級警告
    assert "--mode single|persite" in out       # STOP_MODE 停點訊息照印


def test_main_shp_fishpv_ok_still_runs_digest_and_overview(tmp_path, monkeypatch):
    """對照組：fishpv 成功（產出成果.xlsx/sites.shp）時 digest/overview 照跑。"""
    import run_case

    monkeypatch.setattr(run_case, "REPO", tmp_path)
    case_dir = tmp_path / "outputs" / "ftest2"
    calls = []

    def fake_run(cmd, cwd=None, label="", allowed=(0,), crash_artifact=None,
                 fatal=True):
        calls.append(label)
        if label == "臨路評估(內建)":
            fp = case_dir / "臨路評估"
            fp.mkdir(parents=True, exist_ok=True)
            (fp / "成果.xlsx").write_bytes(b"x")
            (fp / "sites.shp").write_bytes(b"x")
        return True

    monkeypatch.setattr(run_case, "_run", fake_run)
    monkeypatch.setattr(run_case, "digest_fishpv",
                        lambda cd: calls.append("digest_fn"))
    monkeypatch.setattr(sys, "argv",
                        ["run_case.py", "--shp", str(tmp_path / "基地.shp"),
                         "--case", "ftest2"])
    run_case.main()
    assert "digest_fn" in calls and "00_總區位圖" in calls


# --- #3：--from 截斷起點的前置產物檢查 -------------------------------------

def test_from_prereq_maps_missing_gpkg_and_02(tmp_path):
    errs = from_prereq_errors("maps", False, tmp_path, None, None)
    joined = "\n".join(errs)
    assert "圖層.gpkg" in joined and "02_比對結果.xlsx" in joined
    assert "--from extract" in joined and "--from match" in joined


def test_from_prereq_maps_trust_persite_needs_sitemap_or_result(tmp_path):
    shp = tmp_path / "基地.shp"
    shp.write_bytes(b"x")
    (tmp_path / "圖層.gpkg").write_bytes(b"x")
    errs = from_prereq_errors("maps", True, tmp_path, str(shp), "persite")
    assert any("成果.xlsx" in e for e in errs)
    # 有 sitemap.csv 即補齊
    fp = tmp_path / "臨路評估"
    fp.mkdir()
    (fp / "sitemap.csv").write_text("地號,案場ID,案場名稱\n", encoding="utf-8-sig")
    assert from_prereq_errors("maps", True, tmp_path, str(shp), "persite") == []


def test_from_prereq_fishpv_list_mode_needs_gpkg(tmp_path):
    errs = from_prereq_errors("roadaccess", False, tmp_path, None, None)
    assert any("圖層.gpkg" in e for e in errs)
    (tmp_path / "圖層.gpkg").write_bytes(b"x")
    assert from_prereq_errors("roadaccess", False, tmp_path, None, None) == []


def test_from_prereq_overview_needs_sites_shp(tmp_path):
    errs = from_prereq_errors("overview", True, tmp_path, "x.shp", None)
    assert any("sites.shp" in e and "--from roadaccess" in e for e in errs)


def test_from_prereq_match_needs_01(tmp_path):
    errs = from_prereq_errors("match", False, tmp_path, None, None)
    assert any("01_中繼檔.xlsx" in e for e in errs)


def test_main_from_maps_without_gpkg_exits_with_message(tmp_path, monkeypatch):
    """端到端：--from maps 缺 圖層.gpkg → 開跑前就以中文訊息中止，
    不再等 QGIS 子進程丟 traceback 才知道。"""
    import run_case

    monkeypatch.setattr(run_case, "REPO", tmp_path)
    shp = tmp_path / "基地.shp"
    shp.write_bytes(b"x")
    monkeypatch.setattr(run_case, "_run",
                        lambda *a, **k: pytest.fail("不應執行任何步驟"))
    monkeypatch.setattr(sys, "argv",
                        ["run_case.py", "--shp", str(shp), "--case", "c1",
                         "--mode", "single", "--from", "maps"])
    with pytest.raises(SystemExit) as ei:
        run_case.main()
    msg = str(ei.value)
    assert "前置產物不足" in msg and "圖層.gpkg" in msg


# --- #4：QGIS returncode 豁免收斂（_run 由呼叫端明示） ----------------------

class _FakeProc:
    def __init__(self, rc):
        self.returncode = rc


def _patch_subprocess(monkeypatch, rc, side_effect=None):
    import run_case

    def fake(cmd, cwd=None, env=None):   # 簽名比照 subprocess.run；_run 會帶 env（qgis_env）
        if side_effect:
            side_effect()
        return _FakeProc(rc)

    monkeypatch.setattr(run_case.subprocess, "run", fake)


def test_run_default_nonzero_exits(monkeypatch):
    import run_case
    _patch_subprocess(monkeypatch, 1)
    with pytest.raises(SystemExit):
        run_case._run(["python", "x.py"], label="t")


def test_run_qgis_crash_code_no_longer_blanket_exempt(monkeypatch):
    """extract/overview 類步驟：0xC0000005 不再無條件放行（無產物 → 失敗）。"""
    import run_case
    _patch_subprocess(monkeypatch, 3221225477)
    with pytest.raises(SystemExit):
        run_case._run([r"C:\...\python-qgis-ltr.bat", "make_maps.py"], label="extract")


def test_run_crash_code_with_fresh_artifact_passes(tmp_path, monkeypatch, capsys):
    """崩潰碼 + 對應產物「本次剛寫出」→ 判為收尾崩潰，警告後放行。"""
    import run_case
    art = tmp_path / "圖層.gpkg"
    _patch_subprocess(monkeypatch, 3221225477,
                      side_effect=lambda: art.write_bytes(b"g"))
    assert run_case._run(["bat", "s"], label="extract gpkg",
                         crash_artifact=art) is True
    assert "收尾崩潰" in capsys.readouterr().out


def test_run_crash_code_with_stale_artifact_exits(tmp_path, monkeypatch):
    """產物是舊檔（本次沒寫出）→ 不放行，視為真失敗。"""
    import os
    import time as _t
    import run_case
    art = tmp_path / "圖層.gpkg"
    art.write_bytes(b"old")
    old = _t.time() - 3600
    os.utime(art, (old, old))
    _patch_subprocess(monkeypatch, 3221225477)
    with pytest.raises(SystemExit):
        run_case._run(["bat", "s"], label="extract gpkg", crash_artifact=art)


def test_run_maps_crash_codes_are_not_success(monkeypatch):
    """收尾已修復，maps 恢復只接受正常結束。"""
    import run_case
    _patch_subprocess(monkeypatch, 0)
    assert run_case._run(["bat", "make_maps.py"], label="六張圖+qgz") is True
    for rc in (5, 3221225477):
        _patch_subprocess(monkeypatch, rc)
        with pytest.raises(SystemExit):
            run_case._run(["bat", "make_maps.py"], label="六張圖+qgz")


def test_main_dispatches_maps_without_crash_exemption(tmp_path, monkeypatch):
    import run_case
    monkeypatch.setattr(run_case, 'REPO', tmp_path)
    calls = []

    def fake_run(cmd, cwd=None, label='', allowed=(0,), crash_artifact=None, fatal=True):
        if label == '六張圖+qgz':
            calls.append(label)
            assert allowed == (0,) and crash_artifact is None
        return True

    monkeypatch.setattr(run_case, '_run', fake_run)
    monkeypatch.setattr(sys, 'argv', ['run_case.py', '--shp', str(tmp_path / 'base.shp'),
                                   '--case', 'shutdown', '--mode', 'single'])
    run_case.main()
    assert calls == ['六張圖+qgz']


def test_run_fatal_false_returns_false_without_exit(monkeypatch, capsys):
    import run_case
    _patch_subprocess(monkeypatch, 2)
    assert run_case._run(["env.bat", "roadaccess"], label="臨路評估(內建)",
                         fatal=False) is False
    assert "不中斷" in capsys.readouterr().out


# ── ⓪a 前置（--fetch，2026-08-04 接上免登入主路徑）──────────────────────────

def test_norm_section_variants():
    from run_case import norm_section
    assert norm_section("番社段") == "番社段"
    assert norm_section("番社") == "番社段"
    assert norm_section("考試潭", "鹿寮") == "考試潭段鹿寮小段"
    assert norm_section("考試潭段", "鹿寮小段") == "考試潭段鹿寮小段"
    assert norm_section("nan", "") == ""          # pandas 空值字串化的殘影


def test_roster_groups_column_tolerance_and_dedup():
    import pandas as pd
    from run_case import roster_groups
    df = pd.DataFrame({"縣市名稱": ["台南市", "台南市", "台南市"],
                       "鄉鎮市區": ["龍崎區"] * 3,
                       "地段名稱": ["番社"] * 3,
                       "地號": ["56-4", "56-4", "58"]})   # 重複列只取一次
    g = roster_groups(df)
    assert g == [("臺南市", "龍崎區", "番社段", ["56-4", "58"])]   # 台→臺、補「段」


def test_roster_groups_missing_columns_raise():
    import pandas as pd
    import pytest
    from run_case import roster_groups
    with pytest.raises(ValueError, match="縣市"):
        roster_groups(pd.DataFrame({"地號": ["1"]}))


def test_fetch_roster_skips_when_shp_exists(tmp_path):
    """已有 cadastre/基地.shp → 直接沿用，不重抓（續跑行為）。"""
    from run_case import fetch_roster
    (tmp_path / "cadastre").mkdir()
    shp = tmp_path / "cadastre" / "基地.shp"
    shp.write_bytes(b"")
    assert fetch_roster(tmp_path / "不存在的清冊.csv", tmp_path) == shp


def test_cleanup_intermediate_removes_only_cache_dirs(tmp_path):
    """自動清理只刪圖磚快取與臨路評估 _work，成果圖、底圖 tif、qgz 引用檔都不可動。"""
    keep = [tmp_path / "底圖" / "001_正射.tif", tmp_path / "臨路評估" / "sites.shp",
            tmp_path / "圖檔_maxmap" / "a.png", tmp_path / "x_maxmap.qgz"]
    gone = [tmp_path / "底圖" / "_tilecache" / "17" / "1.png", tmp_path / "臨路評估" / "_work" / "landuse.tif"]
    for p in keep + gone:
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(b"x")
    removed = rc.cleanup_intermediate(tmp_path)
    assert sorted(n for _, n in removed) == [1, 1]
    assert all(p.exists() for p in keep)
    assert not (tmp_path / "底圖" / "_tilecache").exists()
    assert not (tmp_path / "臨路評估" / "_work").exists()
    assert rc.cleanup_intermediate(tmp_path) == []   # 重跑不報錯

def test_law_version_reads_kb_result_without_network(monkeypatch, tmp_path, capsys):
    """2026-12-01 起改讀知識庫比對結果：不可再啟動任何子程序連網；讀不到不擋產線。"""
    import subprocess
    called = []
    monkeypatch.setattr(subprocess, "Popen", lambda *a, **k: called.append(a))
    p = tmp_path / "法規修正日比對.csv"
    p.write_text("法規代碼,法規名稱,狀態,比對日期\nA1,甲法,一致,2026-12-01\nA2,乙法,官方已更新,2026-12-01\n",
                 encoding="utf-8-sig")
    r = rc.start_law_version_check(p)
    assert r == {"官方已更新": 1, "需人工核對": 0, "比對日期": "2026-12-01"}
    assert "乙法" in capsys.readouterr().out
    assert rc.start_law_version_check(tmp_path / "無此檔.csv") is None
    assert called == []

def test_nluz_stale_order(tmp_path):
    """2026-12-02 使用者定案：國土功能分區逐筆查詢排在出圖之前；覆蓋檔缺或比基地舊即須重查。"""
    import os, time
    import run_case as rc
    assert rc.nluz_is_stale(tmp_path) is False                 # 非 ⓪a 案件不適用
    (tmp_path / "cadastre").mkdir()
    base = tmp_path / "cadastre" / "基地.shp"; base.write_text("x")
    assert rc.nluz_is_stale(tmp_path) is True                  # 尚未查詢
    (tmp_path / "國土功能分區").mkdir()
    ov = tmp_path / "國土功能分區" / "逐筆覆蓋.gpkg"; ov.write_text("x")
    t = time.time()
    os.utime(base, (t - 100, t - 100)); os.utime(ov, (t, t))
    assert rc.nluz_is_stale(tmp_path) is False                 # 已查且較新
    os.utime(base, (t + 100, t + 100))
    assert rc.nluz_is_stale(tmp_path) is True                  # 基地更新後須重查

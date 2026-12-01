"""NAS 歸檔分流規則（2026-11-27 首次大批歸檔踩過的坑）。只寫 tmp_path，不碰 NAS。"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import archive_to_nas as A  # noqa: E402


def _mk(root: Path, rel: str, data: bytes = b"x") -> Path:
    p = root / rel
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_bytes(data)
    return p


def test_classify_main_buckets(tmp_path):
    s = tmp_path / "case"
    c = lambda rel, refs=frozenset(): A.classify(s, _mk(s, rel), set(refs), "")  # noqa: E731
    assert c("STATE.md") == Path("00_案件索引/STATE_產線進度與案件事實.md")
    assert c("x評估簡報.pptx") == Path("03_評估成果/x評估簡報.pptx")
    assert c("_backup_使用者手改版.pptx") == Path("05_評估歷程/backup_使用者手改版.pptx")
    assert c("圖檔_maxmap/001_權屬.png") == Path("03_評估成果/001_權屬.png")
    assert c("禁止事由檢核.json") == Path("03_評估成果/禁止事由檢核.json")
    assert c("臨路評估/成果.xlsx") == Path("03_評估成果/臨路評估成果.xlsx")
    assert c("案場定義/sites.shp") == Path("02_GIS工作/shp/sites_案場定義.shp")
    assert c("法規佐證/x.txt") == Path("01_原始資料/參考資料/x.txt")


def test_qgz_referenced_files_keep_relative_layout(tmp_path):
    s = tmp_path / "case"
    tif = _mk(s, "底圖/001_PHOTO2.tif")
    aux = _mk(s, "底圖/001_PHOTO2.tif.aux.xml")
    refs = {tif.resolve()}
    assert A.classify(s, tif, refs, "") == Path("02_GIS工作/底圖/001_PHOTO2.tif")
    assert A.classify(s, aux, refs, "") == Path("02_GIS工作/底圖/001_PHOTO2.tif.aux.xml")
    assert A.classify(s, tif, refs, "方案B") == Path("02_GIS工作/方案B/底圖/001_PHOTO2.tif")


def test_plan_excludes_work_files_and_skips_existing_duplicates(tmp_path):
    s = tmp_path / "outputs" / "case"
    _mk(s, "_make_x.py"); _mk(s, "05_出圖清單_maxmap.csv"); _mk(s, "a.pptx.dump.txt")
    _mk(s, "底圖/_tilecache/1.png"); _mk(s, "run.log")
    _mk(s, "評估簡報.pptx", b"deck")
    _mk(s, "禁止事由檢核.json", b"same")
    case = tmp_path / "nas_case"
    _mk(case, "03_評估成果/禁止事由檢核.json", b"same")      # 案內已有相同內容
    acts, stat = A.build_plan(s, case)
    names = sorted(x.name for _, x, _ in acts)
    assert names == ["評估簡報.pptx"]
    assert stat["已有相同"] == 1 and stat["不入案(工作檔)"] == 4   # 圖磚快取目錄先整個排除，不計入


def test_build_deck_goes_to_index_work_folder(tmp_path):
    # 使用者 2026-12-01 定案：只有 build_deck.py 入案，其他 .py 照舊不入案
    s = tmp_path / "outputs" / "case"
    _mk(s, "build_deck.py", b"deck-src"); _mk(s, "_other.py"); _mk(s, "sub/build_deck.py", b"x")
    acts, stat = A.build_plan(s, tmp_path / "nas_case")
    assert [y.relative_to(tmp_path / "nas_case") for _, _, y in acts] == \
        [Path("00_案件索引/產線工作檔/build_deck.py")]
    assert stat["不入案(工作檔)"] == 2


def _terms(names=(), codes=(), new_codes=()):
    return {"names": set(names), "codes": set(codes), "new_codes": set(new_codes)}


def test_same_subject_matches_resurveyed_case_by_content(tmp_path):
    # 友蚋案型：資料夾名寫地名，段名只在 sitemap／STATE 內；新段碼在新舊地號對照
    d = tmp_path / "20261022_EV-NUR-OTH-KEE-2026-001_基隆友蚋赤皮湖寵物生命紀念設施評估"
    _mk(d, "02_GIS工作/shp/sitemap_案場定義.csv", "段,地號\n友二東段,20\n".encode("utf-8"))
    _mk(d, "01_原始資料/土地清冊/01_新舊地號對照.csv",
        "舊地號,清冊使類,清冊面積,新段碼,新地號\n2,農牧用地,660.0,0208,20\n".encode("utf-8"))
    text, nc = A._case_info(d)
    assert nc == {"0208"}
    why = A.match_case(d, _terms(names={"友二東"}, new_codes={"0208"}), text, nc)
    assert any("段名「友二東」" in w for w in why) and any("新段碼 0208" in w for w in why)
    # 只靠新段碼也抓得到（本機段名查不到時）
    assert A.match_case(d, _terms(new_codes={"0208"}), text, nc)


def test_same_subject_bare_digits_do_not_match(tmp_path):
    d = tmp_path / "20260208_某案"
    _mk(d, "00_案件索引/整理紀錄.md", "2026-02-08 整理，共 0208 筆".encode("utf-8"))
    text, nc = A._case_info(d)
    assert A.match_case(d, _terms(names={"友二東"}, new_codes={"0208"}), text, nc) == []


def test_shp_set_conflict_renames_whole_set(tmp_path):
    s = tmp_path / "outputs" / "case"
    for ext, data in ((".shp", b"geom"), (".dbf", b"new-attr"), (".shx", b"idx")):
        _mk(s, f"cadastre/鄰地{ext}", data)
    case = tmp_path / "nas_case"
    _mk(case, "02_GIS工作/shp/鄰地.dbf", b"old-attr")          # 只有 .dbf 內容不同
    acts, _ = A.build_plan(s, case)
    dst = sorted(y.name for _, _, y in acts)
    assert dst == ["鄰地_本機最終版.dbf", "鄰地_本機最終版.shp", "鄰地_本機最終版.shx"]


def test_sub_plan_prefixes_non_gis_files(tmp_path):
    s = tmp_path / "outputs" / "case"
    _mk(s, "圖檔_maxmap/001_權屬.png")
    acts, _ = A.build_plan(s, tmp_path / "nas_case", sub="臨時暫置6筆")
    assert [y.name for _, _, y in acts] == ["臨時暫置6筆_001_權屬.png"]


# ── 簡報重產狀態（2026-12-01，Codex 複查修正）──────────────────────────
def _make_deck(case_dir):
    import deck_layout as D
    (case_dir / "build_deck.py").write_text("# 內容檔\n", encoding="utf-8")
    D.init(str(case_dir), "評估簡報.pptx")
    D.tb(D.new(), 0, 0, D.Inches(5), D.Inches(1), "封面")
    D.save()
    return case_dir / "評估簡報.pptx"


def test_states_untouched_is_not_claimed_reproducible(tmp_path):
    _make_deck(tmp_path)
    st = A.deck_states(tmp_path)
    assert st == [("評估簡報.pptx", "未偵測到變動", st[0][2])]
    note = A.deck_note(st, {}, "測試")
    assert "不等於已驗證可重產" in note and "不可用 build_deck.py 重產" not in note


def test_states_detect_font_size_change(tmp_path):
    """錯法鎖：舊指紋改字級／高度抓不到。"""
    from pptx import Presentation
    from pptx.util import Pt
    p = _make_deck(tmp_path)
    prs = Presentation(p)
    prs.slides[0].shapes[0].text_frame.paragraphs[0].runs[0].font.size = Pt(40)
    prs.save(p)
    st = A.deck_states(tmp_path)
    assert st[0][1] == "已修改"
    assert "不可用 build_deck.py 重產" in A.deck_note(st, {"評估簡報.pptx": "評估簡報_2.pptx"}, "測試")
    assert "評估簡報_2.pptx" in A.deck_note(st, {"評估簡報.pptx": "評估簡報_2.pptx"}, "測試")


def test_states_unknown_cases(tmp_path):
    (tmp_path / "build_deck.py").write_text("# x\n", encoding="utf-8")
    assert A.deck_states(tmp_path)[0][1] == "無法確認"                 # 有腳本沒簡報
    from pptx import Presentation
    Presentation().save(tmp_path / "舊案.pptx")
    (tmp_path / "舊案_備份.pptx").write_bytes((tmp_path / "舊案.pptx").read_bytes())
    st = A.deck_states(tmp_path)
    assert [(n, s) for n, s, _ in st] == [("舊案.pptx", "無法確認")]     # 無紀錄、備份不列


def test_states_no_deck_script(tmp_path):
    # Codex 第三輪 N8：有簡報沒內容檔要列「無法確認」，不可用空清單代表沒事；兩者都沒有才是空清單
    assert A.deck_states(tmp_path) == []
    (tmp_path / "x.pptx").write_bytes(b"")
    assert [(n, s) for n, s, _ in A.deck_states(tmp_path)] == [("x.pptx", "無法確認")]


def test_dedup_records_existing_nas_path(tmp_path):
    # Codex 第三輪 N9：案內已有相同內容（不同檔名）時，說明要指向既有檔的實際位置
    s = tmp_path / "outputs" / "case"
    _mk(s, "評估簡報.pptx", b"deck")
    case = tmp_path / "nas_case"
    old = _mk(case, "03_評估成果/方案A_評估簡報.pptx", b"deck")
    acts, stat = A.build_plan(s, case)
    assert acts == [] and stat["_dup_map"] == {s / "評估簡報.pptx": old}


def test_dedup_path_follows_same_batch_move(tmp_path):
    # Codex 第四輪 R4-7：b 與 NAS 舊 a 相同，但同批 a 較新、舊 a 被移到 05 → b 要指向 05 那份
    import os
    import time
    case = tmp_path / "nas_case"
    old = _mk(case, "03_評估成果/a.pptx", b"old")
    os.utime(old, (time.time() - 1000, time.time() - 1000))
    s = tmp_path / "outputs" / "case"
    _mk(s, "a.pptx", b"new"); _mk(s, "b.pptx", b"old")
    acts, stat = A.build_plan(s, case)
    assert ("舊版移05", old, case / "05_評估歷程" / "a.pptx") in acts
    assert stat["_dup_map"] == {s / "b.pptx": case / "05_評估歷程" / "a.pptx"}

def test_copy_no_overwrite_never_clobbers(tmp_path):
    # Codex 第五輪 R5-6：原名與 _2 都已存在時，不可覆寫既有檔
    src = _mk(tmp_path, "src/a.pptx", b"new")
    a = _mk(tmp_path, "dst/a.pptx", b"keep1"); a2 = _mk(tmp_path, "dst/a_2.pptx", b"keep2")
    got = A.copy_no_overwrite(src, tmp_path / "dst" / "a.pptx")
    assert got.name == "a_3.pptx" and got.read_bytes() == b"new"
    assert a.read_bytes() == b"keep1" and a2.read_bytes() == b"keep2"


def test_run_collision_moves_and_dedup_path(tmp_path, monkeypatch):
    # 歷程目的地已被占用：舊 a 寫到 05/a_2；去重的 b 說明要指向 05/a_2，且既有 05/a 不被覆寫
    import os
    import time
    monkeypatch.setattr(A, "REPO", tmp_path)
    case_rel = "02非都市土地/x/y/z"
    nas = tmp_path / "nas"
    monkeypatch.setattr(A, "NAS", nas)
    monkeypatch.setattr(A, "REQUIRE_UNC", False)
    case = nas / case_rel
    old = _mk(case, "03_評估成果/a.pptx", b"old")
    os.utime(old, (time.time() - 1000, time.time() - 1000))
    taken = _mk(case, "05_評估歷程/a.pptx", b"history")
    s = tmp_path / "outputs" / "case"
    _mk(s, "a.pptx", b"new"); _mk(s, "b.pptx", b"old")
    monkeypatch.setattr(A, "deck_states", lambda src: [("b.pptx", "無法確認", "測試")])
    rc = A.main(["run", "--case", "case", "--target", case_rel])
    assert rc == 0
    assert taken.read_bytes() == b"history"
    assert (case / "05_評估歷程" / "a_2.pptx").read_bytes() == b"old"
    note = (case / "00_案件索引" / "產線工作檔" / "簡報重產狀態.md").read_text(encoding="utf-8")
    assert "a_2.pptx" in note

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
    _mk(s, "build_deck.py"); _mk(s, "05_出圖清單_maxmap.csv"); _mk(s, "a.pptx.dump.txt")
    _mk(s, "底圖/_tilecache/1.png"); _mk(s, "run.log")
    _mk(s, "評估簡報.pptx", b"deck")
    _mk(s, "禁止事由檢核.json", b"same")
    case = tmp_path / "nas_case"
    _mk(case, "03_評估成果/禁止事由檢核.json", b"same")      # 案內已有相同內容
    acts, stat = A.build_plan(s, case)
    names = sorted(x.name for _, x, _ in acts)
    assert names == ["評估簡報.pptx"]
    assert stat["已有相同"] == 1 and stat["不入案(工作檔)"] == 4   # 圖磚快取目錄先整個排除，不計入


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

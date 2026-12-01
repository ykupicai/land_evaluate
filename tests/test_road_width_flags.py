"""road_access._width_flags：路寬人工覆核旗標（2026-12-01 左鎮光和段案補）。"""
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE / "fixtures"))
sys.path.insert(0, str(HERE.parent / "scripts"))
import fake_osgeo  # noqa: E402  不用真 GDAL
fake_osgeo.install_stub()
import road_access as ra  # noqa: E402


def test_narrow_median_hides_wide_road():
    """錯法鎖：中位數 3.16 m 判不足 8 m，但基地其實緊鄰台20線（左鎮案）。"""
    flags = ra._width_flags(3.16, 2.0, 15.0, 30, 40, n_parts=6)
    assert any("較寬道路" in f and "15.0m" in f for f in flags)
    assert any("分6塊" in f for f in flags)


def test_single_block_uniform_width_no_flags():
    assert ra._width_flags(6.0, 5.5, 6.5, 30, 40, n_parts=1) == []


def test_existing_dispersion_flag_kept():
    flags = ra._width_flags(22.48, 0.36, 23.11, 30, 40)       # 新化案高估
    assert "路寬量測離散(須人工覆核)" in flags


def test_median_already_wide_not_flagged_as_hidden():
    flags = ra._width_flags(10.0, 9.0, 12.0, 30, 40)
    assert not any("較寬道路" in f for f in flags)

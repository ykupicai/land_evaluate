# -*- coding: utf-8 -*-
"""簡報存檔時提醒「已產出但未引用的主題圖」（2026-12-02 龍崎案：國土利用調查、權屬圖沒進簡報）。"""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "scripts"))
import deck_layout as D     # noqa: E402


def test_unused_theme_maps(tmp_path):
    for n in ("S004_x_正射套疊.png", "S004_x_國土利用調查.png", "S004_x_權屬.png",
              "001_y_正射套疊.png", "001_y_區位圖.png"):
        (tmp_path / n).write_bytes(b"x")
    used = {str(tmp_path / "S004_x_正射套疊.png"), str(tmp_path / "001_y_區位圖.png")}
    assert D.unused_theme_maps(str(tmp_path), used) == ["S004_x_國土利用調查.png", "S004_x_權屬.png"]

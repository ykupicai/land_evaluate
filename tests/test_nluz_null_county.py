# -*- coding: utf-8 -*-
"""國土功能分區逐筆查詢：未登錄地無縣市不可送查；單一縣市失敗不可連坐（2026-12-02 龍崎案）。"""
import csv
import io
import os
import sys
import types

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "scripts"))
import nluz_landzone as nl          # noqa: E402


class _F(dict):
    def __getitem__(self, i):
        return dict.get(self, i)


def test_attr_treats_qgis_null_as_empty():
    f = _F({0: "NULL", 1: None, 2: " 番社段 ", 3: "nan"})
    assert nl._attr(f, 0) == "" and nl._attr(f, 1) == "" and nl._attr(f, 3) == ""
    assert nl._attr(f, 2) == "番社段"
    assert nl._attr(f, -1) == ""


def test_one_county_failure_keeps_others(tmp_path, monkeypatch):
    def cmd_query(ns):
        if ns.county == "高雄市":
            raise RuntimeError("取不到 layerToken")
        with io.open(ns.out, "w", encoding="utf-8-sig", newline="") as fh:
            w = csv.DictWriter(fh, fieldnames=["地段名稱", "地號", "國土功能分區"])
            w.writeheader()
            w.writerow({"地段名稱": "番社段", "地號": "56-4", "國土功能分區": "農業發展地區第二類"})
    monkeypatch.setattr(nl, "_load_nluz", lambda: types.SimpleNamespace(cmd_query=cmd_query))
    ps = [{"縣市": "臺南市", "鄉鎮市區": "龍崎區", "地段名稱": "番社段", "地號": "56-4", "標記": "基地"},
          {"縣市": "高雄市", "鄉鎮市區": "田寮區", "地段名稱": "某段", "地號": "1", "標記": "鄰地"}]
    merged = nl.query_nluz(ps, tmp_path, overwrite=False)
    assert merged[("番社段", "56-4")]["國土功能分區"] == "農業發展地區第二類"
    assert (tmp_path / "_nluz_roster_高雄市.csv").exists()      # 失敗者保留名冊供續查

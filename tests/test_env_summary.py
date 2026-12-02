# -*- coding: utf-8 -*-
"""環敏總表（env_summary.py）：免查初篩 × NGIS 合併的判定（2026-12-02 使用者定案）。"""
import csv
import io
import json
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "scripts"))
import env_summary as es          # noqa: E402
import check_zones as cz          # noqa: E402

F = [
    {"level": "第一級", "item_no": 7, "sub_name": "自然保留區", "question": "", "eland_status": "應查",
     "action": "應查 → 本機圖資（快照，可能較舊）套疊判斷：無交集（初步排除）", "authority": ""},
    {"level": "第二級", "item_no": 1, "sub_name": "地質敏感區（山崩與地滑）",
     "question": "是否位屬地質敏感地區（活動斷層、山崩與地滑、土石流）？", "eland_status": "應查",
     "action": "應查 → TGOS 現行圖資套疊判斷：有交集", "authority": ""},
    {"level": "第二級", "item_no": 1, "sub_name": "地質敏感區（活動斷層）",
     "question": "是否位屬地質敏感地區（活動斷層、山崩與地滑、土石流）？", "eland_status": "免查",
     "action": "免查，無需進一步比對", "authority": ""},
    {"level": "第二級", "item_no": 33, "sub_name": "山地管制區", "question": "", "eland_status": "應查",
     "action": "應查，查無對應圖資，需逕洽主管機關", "authority": "內政部警政署"},
    {"level": "第一級", "item_no": 9, "sub_name": "飲用水水源水質保護區", "question": "", "eland_status": "免查",
     "action": "免查，無需進一步比對", "authority": ""},
]


def _case(tmp_path, ngis_rows):
    d = tmp_path / "案"
    d.mkdir()
    (d / "環境敏感初篩.json").write_text(json.dumps({"findings": F}, ensure_ascii=False), encoding="utf-8")
    with io.open(d / "環敏NGIS.csv", "w", encoding="utf-8-sig", newline="") as fh:
        w = csv.writer(fh)
        w.writerow(["案場", "級別", "圖層名稱", "重疊面積_m2", "佔基地_pct", "基地面積_m2"])
        w.writerows(ngis_rows)
    return d


def test_keyword():
    assert es.ngis_keyword("2-01-2地質敏感區-山崩與地滑") == "山崩與地滑"
    assert es.ngis_keyword("1-07自然保留區") == "自然保留區"


def test_match_uses_sub_name_not_question():
    """同題號多子項：必須配到「山崩與地滑」而不是題目裡先出現的「活動斷層」。"""
    f = es.match(F, "二級", "山崩與地滑")
    assert f["sub_name"] == "地質敏感區（山崩與地滑）"


def test_summary_categories(tmp_path):
    d = _case(tmp_path, [["全案", "一級", "1-07自然保留區", "8.88", "0.0", "518752"],
                         ["全案", "一級", "1-09飲用水水源水質保護區", "100", "1.0", "518752"],
                         ["全案", "二級", "2-99不存在的圖層", "5", "0.1", "518752"]])
    rows = {r["子項"]: r["綜合結論"] for r in es.summarize(d)}
    assert rows["自然保留區"] == "涉及"                          # 初篩舊圖資無交集，但 NGIS 命中
    assert rows["地質敏感區（山崩與地滑）"] == "涉及"
    assert rows["地質敏感區（活動斷層）"] == "依法免查"
    assert rows["山地管制區"] == "須單一窗口查詢"                # 應查且沒有圖資
    assert rows["飲用水水源水質保護區"] == "★免查但NGIS命中"     # 真矛盾，不可淡化
    assert rows["2-99不存在的圖層"] == "NGIS命中_未對應項目"


def test_check_zones_env_items(tmp_path):
    d = _case(tmp_path, [["全案", "一級", "1-07自然保留區", "8.88", "0.0", "518752"]])
    with io.open(d / es.OUT_NAME, "w", encoding="utf-8-sig", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=es.COLS)
        w.writeheader()
        w.writerows(es.summarize(d))
    e1 = cz.env_items_for(["GEN-009"], str(d))
    assert e1.get("涉及") == ["自然保留區"] and "須單一窗口查詢" not in e1
    e2 = cz.env_items_for(["LUR-030-3"], str(d))
    assert e2.get("須單一窗口查詢") == ["山地管制區"]
    assert cz.env_items_for(["SW-002"], str(d)) == {}
    assert "_缺檔" in cz.env_items_for(["GEN-009"], str(tmp_path))


def test_ngis_layer_without_hit_counts_as_checked(tmp_path):
    """初篩無圖資、但 NGIS 有該圖層且未命中 → 初步未涉及；NGIS 也沒圖層 → 須單一窗口查詢。"""
    d = _case(tmp_path, [])
    extra = {"level": "第一級", "item_no": "23-1", "sub_name": "保安林", "question": "",
             "eland_status": "應查", "action": "應查，查無對應圖資，需逕洽主管機關", "authority": "林業署"}
    js = json.loads((d / "環境敏感初篩.json").read_text(encoding="utf-8"))
    js["findings"].append(extra)
    (d / "環境敏感初篩.json").write_text(json.dumps(js, ensure_ascii=False), encoding="utf-8")
    rows = {r["子項"]: r["綜合結論"] for r in es.summarize(d, [("一級", "1-23-1-2保安林")])}
    assert rows["保安林"] == "初步未涉及"
    assert rows["山地管制區"] == "須單一窗口查詢"
    assert es.ngis_keyword("1-23-1-1國有林事業區") == "國有林事業區"

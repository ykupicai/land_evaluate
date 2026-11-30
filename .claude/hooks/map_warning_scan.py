"""PostToolUse hook（Bash / PowerShell）：出圖類指令跑完後，掃輸出中的「圖可能是空的」警告。

龍崎案教訓：主題3 出成只有紅框的空白圖、05 清單卻寫「成功」。這類警告混在長輸出裡很容易被略過，
本 hook 把它們挑出來強制提醒（不擋、不改結果）。輸出若被導向 .log 檔，也會讀該檔尾段。
"""
import json
import re
import sys
from pathlib import Path

try:
    data = json.loads(sys.stdin.buffer.read().decode("utf-8"))
except Exception:
    sys.exit(0)

cmd = (data.get("tool_input") or {}).get("command", "") or ""
if not re.search(r"make_maps|run_case|make_env_map|make_extra_maps|make_locality_map|make_hazard_map|cadastre_neighbors", cmd):
    sys.exit(0)

def _strings(o):
    """遞迴收集 tool_response 內所有字串（Bash 為 stdout/stderr、PowerShell 結構不同，一律通吃）。"""
    if isinstance(o, str):
        yield o
    elif isinstance(o, dict):
        for v in o.values():
            yield from _strings(v)
    elif isinstance(o, list):
        for v in o:
            yield from _strings(v)


text = "\n".join(_strings(data.get("tool_response")))
# 指令把輸出導向 .log 時，一併讀該 log 尾段
for m in re.finditer(r"(?:\*?>{1,2}|Tee-Object\s+(?:-FilePath\s+)?)\s*[\"']?([^\"'\s>|;]+\.log)", cmd):
    p = Path(m.group(1))
    try:
        if p.exists():
            text += "\n" + p.read_text(encoding="utf-8", errors="replace")[-200000:]
    except Exception:
        pass

PATTERNS = [
    (r"主題3 將是空白圖|功能分區抽出 0 筆", "國土功能分區圖可能是空白圖"),
    (r"\(空白\)無地籍圖資|\(縣市欄空白\)", "縣市欄取不到值（基地 shp 欄名不相容？）→ 周邊地籍／功能分區會空白"),
    (r"無地籍圖資", "某縣市無地籍圖資，周邊地籍可能空白"),
    (r"底圖(?:下載|取得)失敗|勿當正射套疊圖交付", "底圖抓取失敗，正射／電子地圖底圖可能整片空白"),
    (r"0 筆（圖會是空的", "有圖層 0 筆，該主題圖未出或為空"),
    (r"失敗\s*[1-9]\d*\s*張", "有主題圖出圖失敗"),
    (r"線上取不到", "部分鄰地線上取不到，圖面會留白（須在交付說明）"),
    (r"Permission denied|WinError 32", "檔案被鎖（桌面 QGIS 開著同案？），底圖或圖層可能沒更新"),
    (r"臨路比對不一致", "LUIMAP 臨路判定與地籍（交通用地）不一致，交付前須以正射／地籍圖人工確認"),
]
hits = []
for pat, msg in PATTERNS:
    m = re.search(pat, text)
    if m and msg not in hits:
        line = text[max(0, text.rfind("\n", 0, m.start()) + 1): text.find("\n", m.end()) if text.find("\n", m.end()) > 0 else m.end() + 80]
        hits.append(f"- {msg}｜原文：{line.strip()[:160]}")

if hits:
    ctx = ("⚠ 出圖輸出含下列警告（「回報成功」不等於圖有內容）——交付前請開圖逐張確認，"
           "並在回報中說明：\n" + "\n".join(hits))
    out = {"hookSpecificOutput": {"hookEventName": "PostToolUse", "additionalContext": ctx}}
    sys.stdout.buffer.write(json.dumps(out, ensure_ascii=False).encode("utf-8"))
sys.exit(0)

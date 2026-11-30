"""PostToolUse hook（Edit / Write / MultiEdit）：改到檢核清單 YAML 時提醒兩件事。

1. 規則編號只能填規則庫快取已有、且已轉正者 → 跑 pytest tests/test_rule_ids.py
2. 知識庫規則閘門鎖定清單指紋 → commit 後要回訊知識庫工作階段「衍古知識庫nas」重跑盤點與角色覆核
"""
import json
import re
import sys

try:
    data = json.loads(sys.stdin.buffer.read().decode("utf-8"))
except Exception:
    sys.exit(0)

path = (data.get("tool_input") or {}).get("file_path", "") or ""
if not re.search(r"config[\\/]檢核清單[\\/][^\\/]+\.ya?ml$", path):
    sys.exit(0)

ctx = ("你改了檢核清單 YAML。收尾前：①跑 `python -X utf8 -m pytest tests/test_rule_ids.py -q`"
       "（規則編號須存在於 config/規則庫快取、且不可填 X<辦公室>- 開頭的未轉正編號）；"
       "②commit 之後要提醒使用者回訊知識庫工作階段「衍古知識庫nas」重跑盤點與角色覆核，"
       "否則知識庫規則閘門會擋下（清單指紋已鎖）。")
out = {"hookSpecificOutput": {"hookEventName": "PostToolUse", "additionalContext": ctx}}
sys.stdout.buffer.write(json.dumps(out, ensure_ascii=False).encode("utf-8"))
sys.exit(0)

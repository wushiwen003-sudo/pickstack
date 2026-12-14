#!/usr/bin/env python3
"""兼容 shim：工具实现已迁到 server/tools.py。

保留本文件只为不破坏仍写 `from mcp_tools import ...` 的调用方
（cli/、scripts/）。新代码请直接 `from tools import ...`。
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from tools import *  # noqa: E402,F401,F403
from tools import TOOLS, TOOL_NAMES, KEY_ONLY, call_tool  # noqa: E402,F401

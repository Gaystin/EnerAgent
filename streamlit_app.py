"""EnerAgent Streamlit entry point."""
from __future__ import annotations

import sys
from pathlib import Path

SRC_DIR = Path(__file__).resolve().parent / "src"
if str(SRC_DIR) not in sys.path:
    sys.path.insert(0, str(SRC_DIR))

from eneragent.web.app import main


def _run() -> None:
    try:
        from streamlit.runtime.scriptrunner import get_script_run_ctx
        has_context = get_script_run_ctx() is not None
    except Exception:
        has_context = False

    if not has_context:
        print("检测到当前不是 Streamlit 页面运行方式。")
        print("请在项目目录中使用以下命令启动：")
        print("  streamlit run streamlit_app.py")
        return
    main()


_run()

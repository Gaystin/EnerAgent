"""Validated configuration shared by Web, Case, Task, and city runs."""
from __future__ import annotations

from dataclasses import dataclass
import os
from pathlib import Path
import re


@dataclass(frozen=True)
class OptimizationConfig:
    idf_path: Path
    idd_path: Path
    api_key_path: Path
    epw_path: Path
    log_dir: Path
    optimization_dir: Path
    plot_dir: Path
    num_workflows: int = 1
    optimization_mode: str = "target"
    max_iterations: int = 5
    target_saving_pct: float = 50.0



@dataclass(frozen=True)
class WebConfig:
    idd_path: str = "Energy+v24.2.idd"
    epw_path: str = os.path.join("weather", "Beijing.epw")
    num_workflows: int = 2
    max_iterations: int = 5
    optimization_mode: str = "target"
    early_stop_target_saving_pct: float = 50.0
    auto_refresh_seconds: float = 0.5


@dataclass(frozen=True)
class BatchConfig:
    run_count: int = 1
    start_index: int = 1
    end_index: int | None = None


PROJECT_ROOT = Path(__file__).resolve().parents[2]
CURRENT_DIR = str(PROJECT_ROOT)
RUNTIME_DIR = str(PROJECT_ROOT / ".web_runtime")
WEB_RUNS_DIR = str(PROJECT_ROOT / "web")
WEATHER_DIR = str(PROJECT_ROOT / "weather")

WORKFLOW_REGEX = re.compile(r"workflow_(\d+)", flags=re.IGNORECASE)
ROUND_REGEX = re.compile(r"【第(\d+)轮/(\d+)】")
REASONING_HEADER_REGEX = re.compile(r"【LLM推理过程\s*-\s*(.*?)】")
PERCENT_REGEX = re.compile(r"([+-]?\d+(?:\.\d+)?)%")
LOG_LINE_START_REGEX = re.compile(r"(?<!\n)(\d{4}-\d{2}-\d{2}\s\d{2}:\d{2}:\d{2}\s-\s[A-Z]+\s-\s)")

DEFAULT_IDD_PATH = "Energy+v24.2.idd"
DEFAULT_EPW_PATH = os.path.join("weather", "Beijing.epw")
DEFAULT_LOG_DIR = os.path.join("web", "<timestamp>", "optimization_logs_web")
DEFAULT_MAX_ITERATIONS = 5
DEFAULT_EARLY_STOP_TARGET_SAVING_PCT = 50.0
DEFAULT_NUM_WORKFLOWS = 2
DEFAULT_OPTIMIZATION_MODE = "target"
MODE_TARGET = "target"
MODE_CONVERGENCE = "convergence"
DEFAULT_CONVERGENCE_MAX_ITERATIONS = 40
AUTO_REFRESH_SECONDS = 0.5
UI_ACTION_COOLDOWN_SECONDS = 0.5

CITY_ZH_MAP = {
    "beijing": "北京", "changsha": "长沙", "chengdu": "成都", "chongqing": "重庆",
    "guangzhou": "广州", "hangzhou": "杭州", "harbin": "哈尔滨", "hefei": "合肥",
    "kunming": "昆明", "lhasa": "拉萨", "nanchang": "南昌", "shanghai": "上海",
    "shenzhen": "深圳", "tianjin": "天津", "urumqi": "乌鲁木齐", "wuhan": "武汉",
}

WORKFLOW_PALETTE = [
    "#1F77B4", "#E67E22", "#2A9D8F", "#C8553D", "#7A5CFA",
    "#6C8A2B", "#D62728", "#17BECF", "#9467BD", "#8C564B",
    "#BCBD22", "#FF7F0E", "#4E79A7", "#F28E2B", "#59A14F",
    "#E15759", "#76B7B2", "#EDC948", "#B07AA1", "#FF9DA7",
]

"""Streamlit Web module extracted from the original UI."""
from __future__ import annotations

import html
import json
import logging
import os
import re
import threading
import time
from datetime import datetime
from typing import Any

import streamlit as st

from main import EnergyPlusWorkflow
from eneragent.config import CURRENT_DIR, DEFAULT_EARLY_STOP_TARGET_SAVING_PCT, DEFAULT_EPW_PATH, DEFAULT_IDD_PATH, DEFAULT_LOG_DIR, DEFAULT_OPTIMIZATION_MODE, LOG_LINE_START_REGEX, PERCENT_REGEX

__all__ = ['_real_to_display_iteration', '_real_to_display_max_iterations', '_build_default_capture_state', '_build_global_capture_state', '_build_empty_snapshot', '_write_snapshot', '_read_snapshot', '_fallback_global_summary_log', '_clean_summary_lines', '_format_reasoning_lines', '_upsert_iteration_payload', '_short_status', '_strip_log_prefix', '_normalize_timestamp_log_lines', '_split_timestamp_log_lines', '_format_record_lines', '_clean_parameter_detail_lines', '_prepare_parameter_details_for_view', '_extract_parallel_curve_saved_line', '_replace_last_curve_saved_line', '_build_timestamp_log_html', '_render_timestamp_log_block', '_extract_int_after_label', '_parse_plan_metrics_line', '_simplify_iteration_history', '_compose_snapshot']

def _real_to_display_iteration(real_iteration: int) -> int:
    return max(int(real_iteration or 0), 0)

def _real_to_display_max_iterations(real_max_iterations: int) -> int:
    return max(int(real_max_iterations or 0), 0)

def _build_default_capture_state() -> dict[str, Any]:
    return {
        "current_iteration": 0,
        "max_iterations": 5,
        "latest_reasoning": None,
        "latest_summary": None,
        "reasoning_history": [],
        "summary_history": [],
        "latest_plan_metrics": None,
        "plan_metrics_history": [],
        "latest_round_stats": None,
        "round_stats_history": [],
        "latest_parameter_details": None,
        "parameter_details_history": [],
        "baseline_log": None,
        "baseline_log_history": [],
        "early_stopped": False,
        "latest_status": "等待启动",
        "status_updated_at": None,
        "collecting_summary": False,
        "summary_lines": [],
        "collecting_parameter_details": False,
        "parameter_detail_lines": [],
        "collecting_baseline_log": False,
        "baseline_log_lines": [],
    }

def _build_global_capture_state() -> dict[str, Any]:
    return {
        "summary_log": None,
        "summary_log_lines": [],
        "updated_at": None,
        "collecting_summary_log": False,
    }

def _build_empty_snapshot(config: dict[str, Any] | None = None, status: str = "idle", error: str | None = None) -> dict[str, Any]:
    config = config or {}
    max_iterations = int(config.get("max_iterations", 5) or 5)
    optimization_rounds = int(config.get("optimization_rounds", _real_to_display_max_iterations(max_iterations)) or _real_to_display_max_iterations(max_iterations))
    max_iterations_cap = int(config.get("max_iterations_cap", optimization_rounds) or optimization_rounds)
    early_stop_target_total_saving_pct = float(
        config.get("early_stop_target_total_saving_pct", DEFAULT_EARLY_STOP_TARGET_SAVING_PCT)
        or DEFAULT_EARLY_STOP_TARGET_SAVING_PCT
    )
    num_workflows = int(config.get("num_workflows", 2) or 2)
    workflows = {
        f"workflow_{index + 1}": {
            "current_iteration": 0,
            "max_iterations": optimization_rounds,
            "progress": 0.0,
            "latest_reasoning": None,
            "latest_summary": None,
            "reasoning_history": [],
            "summary_history": [],
            "latest_plan_metrics": None,
            "plan_metrics_history": [],
            "latest_round_stats": None,
            "round_stats_history": [],
            "latest_parameter_details": None,
            "parameter_details_history": [],
            "baseline_log": None,
            "baseline_log_history": [],
            "early_stopped": False,
            "latest_status": "等待启动",
            "status_updated_at": None,
            "iteration_history": [],
            "best_metrics": None,
            "best_iteration": 0,
            "suggestion_object_frequency": {},
            "suggestion_field_frequency": {},
        }
        for index in range(num_workflows)
    }
    return {
        "status": status,
        "error": error,
        "started_at": None,
        "finished_at": None,
        "updated_at": None,
        "config": {
            "idf_path": config.get("idf_path", "in.idf"),
            "idd_path": config.get("idd_path", DEFAULT_IDD_PATH),
            "api_key_path": config.get("api_key_path", "api_key.txt"),
            "epw_path": config.get("epw_path", DEFAULT_EPW_PATH),
            "log_dir": config.get("log_dir", DEFAULT_LOG_DIR),
            "optimization_dir": config.get("optimization_dir"),
            "plot_dir": config.get("plot_dir"),
            "max_iterations": max_iterations,
            "optimization_rounds": optimization_rounds,
            "max_iterations_cap": max_iterations_cap,
            "early_stop_target_total_saving_pct": early_stop_target_total_saving_pct,
            "optimization_mode": str(config.get("optimization_mode", DEFAULT_OPTIMIZATION_MODE) or DEFAULT_OPTIMIZATION_MODE),
            "num_workflows": num_workflows,
        },
        "global_summary_log": None,
        "workflows": workflows,
    }

def _write_snapshot(snapshot_path: str, snapshot: dict[str, Any]) -> None:
    os.makedirs(os.path.dirname(snapshot_path), exist_ok=True)
    payload = json.dumps(snapshot, ensure_ascii=False, indent=2)
    last_error = None

    for attempt in range(10):
        temp_path = f"{snapshot_path}.{os.getpid()}.{threading.get_ident()}.{attempt}.tmp"
        try:
            with open(temp_path, "w", encoding="utf-8") as file_obj:
                file_obj.write(payload)
                file_obj.flush()
                os.fsync(file_obj.fileno())
            os.replace(temp_path, snapshot_path)
            return
        except PermissionError as exc:
            last_error = exc
            try:
                if os.path.exists(temp_path):
                    os.remove(temp_path)
            except OSError:
                pass
            time.sleep(0.05 * (attempt + 1))
        except OSError as exc:
            last_error = exc
            try:
                if os.path.exists(temp_path):
                    os.remove(temp_path)
            except OSError:
                pass
            time.sleep(0.03 * (attempt + 1))

    # 回退为非原子写，确保后台线程不因临时文件锁冲突崩溃。
    try:
        with open(snapshot_path, "w", encoding="utf-8") as file_obj:
            file_obj.write(payload)
    except OSError:
        if last_error:
            raise last_error
        raise

def _read_snapshot(snapshot_path: str | None, fallback: dict[str, Any] | None = None) -> dict[str, Any]:
    if not snapshot_path or not os.path.exists(snapshot_path):
        if isinstance(fallback, dict):
            return json.loads(json.dumps(fallback, ensure_ascii=False))
        return _build_empty_snapshot()

    last_error: Exception | None = None
    for attempt in range(5):
        try:
            with open(snapshot_path, "r", encoding="utf-8") as file_obj:
                return json.load(file_obj)
        except (PermissionError, OSError, json.JSONDecodeError) as exc:
            last_error = exc
            time.sleep(0.05 * (attempt + 1))

    if isinstance(fallback, dict):
        snapshot_copy = json.loads(json.dumps(fallback, ensure_ascii=False))
        if last_error is not None:
            snapshot_copy["_read_error"] = str(last_error)
        return snapshot_copy
    return _build_empty_snapshot()

def _fallback_global_summary_log(snapshot: dict[str, Any]) -> dict[str, Any] | None:
    if snapshot.get("global_summary_log"):
        return snapshot.get("global_summary_log")

    # Do not read old log files when no run has been started yet.
    if str(snapshot.get("status", "idle") or "idle") == "idle":
        return None

    config = snapshot.get("config", {}) or {}
    log_dir = str(config.get("log_dir", DEFAULT_LOG_DIR) or DEFAULT_LOG_DIR)
    log_dir_path = os.path.join(CURRENT_DIR, log_dir)
    if not os.path.isdir(log_dir_path):
        return None

    candidates = [name for name in os.listdir(log_dir_path) if name.lower().endswith(".log")]
    if not candidates:
        return None

    latest_log = max(candidates, key=lambda name: os.path.getmtime(os.path.join(log_dir_path, name)))
    latest_log_path = os.path.join(log_dir_path, latest_log)

    try:
        with open(latest_log_path, "r", encoding="utf-8", errors="ignore") as log_file:
            lines = [line.rstrip("\n") for line in log_file]
    except OSError:
        return None

    if not lines:
        return None

    end_index = None
    for index in range(len(lines) - 1, -1, -1):
        line = lines[index]
        if "【总】" in line and "【并行优化循环完成】" in line:
            end_index = index
            break

    if end_index is None:
        return None

    start_index = None
    for index in range(end_index, -1, -1):
        line = lines[index]
        if "【总】" in line and "【Token使用统计】" in line:
            start_index = index
            break

    if start_index is None:
        for index in range(end_index, -1, -1):
            line = lines[index]
            if "【总】" in line and "【全局耗时统计】" in line:
                start_index = index
                break

    if start_index is None:
        for index in range(end_index, -1, -1):
            line = lines[index]
            if "【总】" in line and ("并行流程总耗时" in line or "总Token消耗" in line):
                start_index = index
                break

    if start_index is None:
        return None

    block_lines = lines[start_index : end_index + 1]
    if not any("总Token消耗" in line for line in block_lines):
        return None

    updated_at = datetime.now().strftime("%H:%M:%S")
    for line in reversed(block_lines):
        timestamp_match = re.match(r"^(\d{4}-\d{2}-\d{2}\s\d{2}:\d{2}:\d{2})", line)
        if timestamp_match:
            updated_at = timestamp_match.group(1).split(" ", 1)[1]
            break

    return {
        "updated_at": updated_at,
        "text": _normalize_timestamp_log_lines("\n".join(block_lines)),
    }

def _clean_summary_lines(lines: list[str]) -> str:
    cleaned = []
    prev_blank = False
    for line in lines:
        stripped = line.strip()
        raw_for_check = _strip_log_prefix(stripped)
        if raw_for_check.startswith("=") or raw_for_check.startswith("-"):
            continue
        if raw_for_check == "【修改摘要】汇总 - 快速查看修改概览":
            continue
        if raw_for_check.startswith("[计划修改]") or raw_for_check.startswith("[文本替换"):
            continue
        if "警告" in raw_for_check or raw_for_check.startswith("⚠"):
            continue
        if not raw_for_check:
            if cleaned and not prev_blank:
                cleaned.append("")
                prev_blank = True
            continue

        if raw_for_check.startswith("▶") and cleaned and not prev_blank:
            cleaned.append("")

        cleaned.append(stripped)
        prev_blank = False

    while cleaned and cleaned[-1] == "":
        cleaned.pop()

    return "\n".join(cleaned)

def _format_reasoning_lines(text: str) -> str:
    normalized_text = str(text or "")
    # Some responses contain escaped newlines as literal \n characters.
    normalized_text = normalized_text.replace("\\r\\n", "\n").replace("\\n", "\n")
    normalized_text = normalized_text.replace("\r\n", "\n").replace("\r", "\n").strip()
    if not normalized_text:
        return ""

    marker_matches = list(re.finditer(r"(?<!\d)(\d+[\.、\)）])", normalized_text))
    if len(marker_matches) >= 2:
        segmented_items = []
        for index, match in enumerate(marker_matches):
            start = match.start()
            end = marker_matches[index + 1].start() if index + 1 < len(marker_matches) else len(normalized_text)
            segment = normalized_text[start:end].strip()
            segment = re.sub(r"\s+", " ", segment)
            if segment:
                segmented_items.append(segment)
        if segmented_items:
            return "\n".join(segmented_items)

    raw_lines = [line.strip() for line in normalized_text.splitlines() if line.strip()]
    items = []
    for line in raw_lines:
        if re.match(r"^\d+[\.、\)）]\s*", line):
            line = re.sub(r"\s+", " ", line)
            items.append(line)
            continue
        content = re.sub(r"^\d+[\.、\)）]\s*", "", line).strip()
        if content:
            items.append(f"{len(items) + 1}. {content}")

    return "\n".join(items)

def _upsert_iteration_payload(history: list[dict[str, Any]], payload: dict[str, Any]) -> None:
    iteration = int(payload.get("iteration", 0) or 0)
    for index, item in enumerate(history):
        if int(item.get("iteration", 0) or 0) == iteration:
            history[index] = payload
            return
    history.append(payload)
    history.sort(key=lambda item: int(item.get("iteration", 0) or 0))

def _short_status(message: str) -> str:
    text = (message or "").strip()
    if not text:
        return "等待日志输出"
    first_line = text.splitlines()[0].strip()
    if len(first_line) > 72:
        return f"{first_line[:72]}..."
    return first_line

def _strip_log_prefix(line: str) -> str:
    return re.sub(r"^\d{4}-\d{2}-\d{2}\s\d{2}:\d{2}:\d{2}\s-\s[A-Z]+\s-\s", "", str(line or "")).strip()

def _normalize_timestamp_log_lines(text: str) -> str:
    normalized = str(text or "").replace("\r\n", "\n").replace("\r", "\n")
    normalized = LOG_LINE_START_REGEX.sub(r"\n\1", normalized)
    return normalized.lstrip("\n")

def _split_timestamp_log_lines(text: str) -> list[str]:
    return _normalize_timestamp_log_lines(text).split("\n")

def _format_record_lines(record: logging.LogRecord, message: str) -> list[str]:
    ts = datetime.fromtimestamp(record.created).strftime("%Y-%m-%d %H:%M:%S")
    level = str(record.levelname or "INFO").upper()
    lines = str(message or "").splitlines() or [str(message or "")]
    return [f"{ts} - {level} - {line}" if line else f"{ts} - {level} - " for line in lines]

def _clean_parameter_detail_lines(lines: list[str]) -> str:
    cleaned = []
    prev_blank = False
    for line in lines:
        raw = _strip_log_prefix(line)
        if not raw:
            if cleaned and not prev_blank:
                cleaned.append("")
                prev_blank = True
            continue
        if raw.startswith("【计时】") or raw.startswith("【最终汇总报告") or raw.startswith("全局最佳"):
            continue
        cleaned.append(line.strip())
        prev_blank = False

    while cleaned and cleaned[-1] == "":
        cleaned.pop()
    return _normalize_timestamp_log_lines("\n".join(cleaned))

def _prepare_parameter_details_for_view(text: str, keep_total_summary_block: bool) -> str:
    filtered: list[str] = []
    in_suggestion_frequency_block = False
    for line in _split_timestamp_log_lines(text):
        raw = _strip_log_prefix(line)
        if raw == "":
            if in_suggestion_frequency_block:
                in_suggestion_frequency_block = False
            filtered.append("")
            continue

        # 建议频率已在独立区域展示，这里去重，避免结束阶段重复渲染导致卡顿。
        if (
            "【优化建议对象出现频率（仅最终执行建议）】" in raw
            or "【优化建议字段出现频率（仅最终执行建议）】" in raw
        ):
            in_suggestion_frequency_block = True
            continue
        if in_suggestion_frequency_block:
            if raw.startswith("【"):
                in_suggestion_frequency_block = False
            else:
                continue

        is_total_block_line = (
            raw.startswith("【总】")
            or raw.startswith("【各工作流最优能耗对比】")
            or raw.startswith("────────────────")
        )
        is_global_plain_line = (
            bool(re.match(r"^workflow_\d+\s+\d+\s+", raw))
            or "【🏆 全局最优方案】" in raw
            or raw.startswith("最优IDF文件:")
        )

        if keep_total_summary_block:
            # 汇总页保留【总】块，去掉未标记【总】的全局摘要噪声行。
            if is_global_plain_line and not raw.startswith("【总】"):
                continue
        else:
            # 工作流页去掉总览块，仅保留对象修改详情与最终曲线保存行。
            if is_total_block_line or is_global_plain_line:
                continue

        filtered.append(line)

    while filtered and filtered[-1] == "":
        filtered.pop()
    return _normalize_timestamp_log_lines("\n".join(filtered))

def _extract_parallel_curve_saved_line(summary_log_payload: dict[str, Any] | None) -> str | None:
    if not summary_log_payload or not summary_log_payload.get("text"):
        return None
    for line in reversed(_split_timestamp_log_lines(str(summary_log_payload.get("text", "")))):
        raw = _strip_log_prefix(line)
        if "【总】" in raw and "已保存并行汇总能耗曲线:" in raw:
            return line
    return None

def _replace_last_curve_saved_line(text: str, replacement_line: str | None) -> str:
    lines = _split_timestamp_log_lines(text)
    filtered = [line for line in lines if "已保存单工作流能耗曲线:" not in _strip_log_prefix(line)]
    while filtered and filtered[-1] == "":
        filtered.pop()
    if replacement_line and replacement_line.strip():
        filtered.append(replacement_line)
    return _normalize_timestamp_log_lines("\n".join(filtered))

@st.cache_data(show_spinner=False, max_entries=256)
def _build_timestamp_log_html(text: str) -> str:
    line_html = []
    for line in _split_timestamp_log_lines(text):
        if line == "":
            line_html.append("<div class='mono-log-line mono-log-line-blank'>&nbsp;</div>")
        else:
            line_html.append(f"<div class='mono-log-line'>{html.escape(line)}</div>")
    return "".join(line_html)

def _render_timestamp_log_block(text: str) -> None:
    body_html = _build_timestamp_log_html(str(text or ""))
    st.markdown(
        f"<div class='glass scroll-block mono-log-block'>{body_html}</div>",
        unsafe_allow_html=True,
    )

def _extract_int_after_label(text: str, label: str) -> int | None:
    pattern = re.escape(label) + r"\s*(\d+)"
    match = re.search(pattern, text)
    if not match:
        return None
    return int(match.group(1))

def _parse_plan_metrics_line(message: str) -> dict[str, Any]:
    unique_fields = _extract_int_after_label(message, "字段类别")
    object_categories = _extract_int_after_label(message, "对象类别:")
    overlap_match = re.search(r"\((\d+)/(\d+)\)", message)
    overlap_count = None
    overlap_total = None
    if overlap_match:
        overlap_count = int(overlap_match.group(1))
        overlap_total = int(overlap_match.group(2))

    similarity_pct = None
    percent_match = PERCENT_REGEX.search(message)
    if percent_match:
        similarity_pct = float(percent_match.group(1))

    return {
        "unique_fields": unique_fields,
        "object_categories": object_categories,
        "similarity_pct": similarity_pct,
        "overlap_count": overlap_count,
        "overlap_total": overlap_total,
        "line": message.strip(),
    }

def _simplify_iteration_history(iteration_history: list[dict[str, Any]]) -> list[dict[str, Any]]:
    rows = []
    for item in iteration_history or []:
        metrics = item.get("metrics", {}) or {}
        rows.append(
            {
                "iteration": _real_to_display_iteration(int(item.get("iteration", 0) or 0)),
                "metrics": {
                    "total_site_energy_kwh": float(metrics.get("total_site_energy_kwh", 0) or 0),
                    "eui_kwh_per_m2": float(metrics.get("eui_kwh_per_m2", 0) or 0),
                    "total_cooling_kwh": float(metrics.get("total_cooling_kwh", 0) or 0),
                    "total_heating_kwh": float(metrics.get("total_heating_kwh", 0) or 0),
                },
                "idf_path": item.get("idf_path"),
                "plan_description": item.get("plan_description"),
            }
        )
    return rows

def _compose_snapshot(
    optimizer: EnergyPlusWorkflow | None,
    capture_state: dict[str, Any],
    config: dict[str, Any],
    status: str,
    started_at: str | None,
    finished_at: str | None,
    error: str | None,
) -> dict[str, Any]:
    snapshot = _build_empty_snapshot(config=config, status=status, error=error)
    snapshot["started_at"] = started_at
    snapshot["finished_at"] = finished_at
    snapshot["updated_at"] = datetime.now().strftime("%Y-%m-%d %H:%M:%S")

    if not optimizer:
        return snapshot

    global_capture = capture_state.get("__global__", _build_global_capture_state())
    global_payload = global_capture.get("summary_log")
    global_lines = global_capture.get("summary_log_lines", []) or []
    if global_payload and global_payload.get("text"):
        snapshot["global_summary_log"] = global_payload
    elif global_lines:
        snapshot["global_summary_log"] = {
            "updated_at": global_capture.get("updated_at") or datetime.now().strftime("%H:%M:%S"),
            "text": _normalize_timestamp_log_lines("\n".join(global_lines)),
        }

    for workflow_id in sorted(optimizer.workflows.keys()):
        workflow_data = optimizer.workflows.get(workflow_id, {}) or {}
        raw_history = workflow_data.get("iteration_history", []) or []
        history = _simplify_iteration_history(raw_history)
        capture = capture_state.get(workflow_id, _build_default_capture_state())
        current_iteration_real = int(capture.get("current_iteration", 0) or 0)
        if not current_iteration_real and raw_history:
            current_iteration_real = int(raw_history[-1].get("iteration", 0) or 0)
        max_iterations_real = int(capture.get("max_iterations", config.get("max_iterations", 5)) or config.get("max_iterations", 5))
        current_iteration = _real_to_display_iteration(current_iteration_real)
        max_iterations = _real_to_display_max_iterations(max_iterations_real)
        snapshot["workflows"][workflow_id] = {
            "current_iteration": current_iteration,
            "max_iterations": max_iterations,
            "progress": (current_iteration / max_iterations) if max_iterations else 0.0,
            "latest_reasoning": capture.get("latest_reasoning"),
            "latest_summary": capture.get("latest_summary"),
            "reasoning_history": capture.get("reasoning_history", []),
            "summary_history": capture.get("summary_history", []),
            "latest_plan_metrics": capture.get("latest_plan_metrics"),
            "plan_metrics_history": capture.get("plan_metrics_history", []),
            "latest_round_stats": capture.get("latest_round_stats"),
            "round_stats_history": capture.get("round_stats_history", []),
            "latest_parameter_details": capture.get("latest_parameter_details"),
            "parameter_details_history": capture.get("parameter_details_history", []),
            "baseline_log": capture.get("baseline_log"),
            "baseline_log_history": capture.get("baseline_log_history", []),
            "early_stopped": bool(capture.get("early_stopped", False)),
            "latest_status": capture.get("latest_status", "等待日志输出"),
            "status_updated_at": capture.get("status_updated_at"),
            "iteration_history": history,
            "best_metrics": workflow_data.get("best_metrics"),
            "best_iteration": _real_to_display_iteration(int(workflow_data.get("best_iteration", 0) or 0)),
            "suggestion_object_frequency": {
                str(k): int(v)
                for k, v in (workflow_data.get("suggestion_object_frequency", {}) or {}).items()
                if int(v or 0) > 0
            },
            "suggestion_field_frequency": {
                str(k): int(v)
                for k, v in (workflow_data.get("suggestion_field_frequency", {}) or {}).items()
                if int(v or 0) > 0
            },
        }

        if not snapshot["workflows"][workflow_id].get("latest_parameter_details"):
            pending_lines = capture.get("parameter_detail_lines", []) or []
            if pending_lines:
                pending_text = _clean_parameter_detail_lines(pending_lines)
                if pending_text:
                    snapshot["workflows"][workflow_id]["latest_parameter_details"] = {
                        "updated_at": datetime.now().strftime("%H:%M:%S"),
                        "iteration": current_iteration,
                        "text": pending_text,
                    }

        if not snapshot["workflows"][workflow_id].get("baseline_log"):
            baseline_lines = capture.get("baseline_log_lines", []) or []
            if baseline_lines:
                baseline_text = "\n".join(baseline_lines).strip()
                if baseline_text:
                    snapshot["workflows"][workflow_id]["baseline_log"] = {
                        "updated_at": datetime.now().strftime("%H:%M:%S"),
                        "iteration": 0,
                        "text": baseline_text,
                    }

    return snapshot

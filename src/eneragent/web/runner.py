"""Streamlit Web module extracted from the original UI."""
from __future__ import annotations

import json
import logging
import os
import re
import threading
from datetime import datetime
from typing import Any


from main import EnergyPlusWorkflow
from eneragent.config import DEFAULT_EARLY_STOP_TARGET_SAVING_PCT, DEFAULT_MAX_ITERATIONS, DEFAULT_OPTIMIZATION_MODE, REASONING_HEADER_REGEX, ROUND_REGEX, WORKFLOW_REGEX
from .snapshot import _build_default_capture_state, _build_empty_snapshot, _build_global_capture_state, _clean_parameter_detail_lines, _clean_summary_lines, _compose_snapshot, _extract_int_after_label, _format_record_lines, _normalize_timestamp_log_lines, _parse_plan_metrics_line, _real_to_display_iteration, _short_status, _strip_log_prefix, _upsert_iteration_payload, _write_snapshot

__all__ = ['WebCaptureHandler', '_attach_capture_handler', '_detach_capture_handler', '_suppress_console_logs', '_snapshot_pump', '_run_optimizer_in_thread', '_save_uploaded_file']

class WebCaptureHandler(logging.Handler):
    def __init__(self, capture_state: dict[str, Any], capture_lock: threading.Lock):
        super().__init__()
        self.capture_state = capture_state
        self.capture_lock = capture_lock

    def emit(self, record: logging.LogRecord) -> None:
        try:
            message = record.getMessage()
        except Exception:
            return

        start_global_summary = ("【Token使用统计】" in message) or ("【全局耗时统计】" in message)
        with self.capture_lock:
            global_state = self.capture_state.setdefault("__global__", _build_global_capture_state())
            collecting_global_summary = bool(global_state.get("collecting_summary_log"))
            is_global_summary_line = collecting_global_summary or ("【总】" in message and start_global_summary)
            if start_global_summary and not collecting_global_summary:
                global_state["collecting_summary_log"] = True
                global_state["summary_log_lines"] = []
                is_global_summary_line = True

            if is_global_summary_line and "【总】" in message:
                global_state.setdefault("summary_log_lines", []).extend(_format_record_lines(record, message))
                global_state["updated_at"] = datetime.now().strftime("%H:%M:%S")
                global_state["summary_log"] = {
                    "updated_at": global_state["updated_at"],
                    "text": _normalize_timestamp_log_lines("\n".join(global_state.get("summary_log_lines", []))),
                }
                if "【并行优化循环完成】" in message:
                    global_state["collecting_summary_log"] = False
                return

        workflow_id = self._resolve_workflow_id(record, message)
        if not workflow_id:
            return

        with self.capture_lock:
            workflow_state = self.capture_state.setdefault(workflow_id, _build_default_capture_state())
            if "早停" in message:
                workflow_state["early_stopped"] = True
            workflow_state["latest_status"] = _short_status(message)
            workflow_state["status_updated_at"] = datetime.now().strftime("%H:%M:%S")
            formatted_lines = _format_record_lines(record, message)

            round_match = ROUND_REGEX.search(message)
            if round_match:
                workflow_state["current_iteration"] = int(round_match.group(1))
                workflow_state["max_iterations"] = int(round_match.group(2))

            if "【模拟】initial_baseline" in message:
                workflow_state["collecting_baseline_log"] = True
                workflow_state["baseline_log_lines"] = []

            if workflow_state.get("collecting_baseline_log"):
                stop_match = ROUND_REGEX.search(message)
                if stop_match and int(stop_match.group(1)) >= 1:
                    baseline_text = "\n".join(workflow_state.get("baseline_log_lines", [])).strip()
                    if baseline_text:
                        payload = {
                            "updated_at": datetime.now().strftime("%H:%M:%S"),
                            "iteration": 0,
                            "text": baseline_text,
                        }
                        workflow_state["baseline_log"] = payload
                        _upsert_iteration_payload(workflow_state.setdefault("baseline_log_history", []), payload)
                    workflow_state["collecting_baseline_log"] = False
                    workflow_state["baseline_log_lines"] = []
                else:
                    workflow_state["baseline_log_lines"].extend(formatted_lines)

            reasoning_match = REASONING_HEADER_REGEX.search(message)
            if reasoning_match and "最终采用方案" in reasoning_match.group(1):
                lines = [line for line in message.splitlines()[1:] if line.strip()]
                reasoning_text = "\n".join(lines).strip()
                if reasoning_text:
                    reasoning_payload = {
                        "updated_at": datetime.now().strftime("%H:%M:%S"),
                        "iteration": _real_to_display_iteration(workflow_state.get("current_iteration", 0)),
                        "text": reasoning_text,
                    }
                    workflow_state["latest_reasoning"] = reasoning_payload
                    _upsert_iteration_payload(workflow_state.setdefault("reasoning_history", []), reasoning_payload)

            if "【建议指标】" in message:
                metrics_payload = {
                    "updated_at": datetime.now().strftime("%H:%M:%S"),
                    "iteration": _real_to_display_iteration(workflow_state.get("current_iteration", 0)),
                    **_parse_plan_metrics_line(message),
                }
                workflow_state["latest_plan_metrics"] = metrics_payload
                _upsert_iteration_payload(workflow_state.setdefault("plan_metrics_history", []), metrics_payload)

            if "【本轮修改统计】" in message:
                stats_payload = {
                    "updated_at": datetime.now().strftime("%H:%M:%S"),
                    "iteration": _real_to_display_iteration(workflow_state.get("current_iteration", 0)),
                    "modified_objects": None,
                    "modified_fields": None,
                }
                workflow_state["latest_round_stats"] = stats_payload
                _upsert_iteration_payload(workflow_state.setdefault("round_stats_history", []), stats_payload)

            if "修改对象总数:" in message or "修改字段总数:" in message:
                stats_payload = dict(workflow_state.get("latest_round_stats") or {})
                stats_payload["updated_at"] = datetime.now().strftime("%H:%M:%S")
                stats_payload["iteration"] = _real_to_display_iteration(workflow_state.get("current_iteration", 0))
                if "修改对象总数:" in message:
                    stats_payload["modified_objects"] = _extract_int_after_label(message, "修改对象总数:")
                if "修改字段总数:" in message:
                    stats_payload["modified_fields"] = _extract_int_after_label(message, "修改字段总数:")
                workflow_state["latest_round_stats"] = stats_payload
                _upsert_iteration_payload(workflow_state.setdefault("round_stats_history", []), stats_payload)

            if "【修改摘要】" in message:
                workflow_state["collecting_summary"] = True
                workflow_state["summary_lines"] = []
                return

            if workflow_state.get("collecting_summary"):
                if "【计划修改】" in message:
                    summary_text = _clean_summary_lines(workflow_state.get("summary_lines", []))
                    if summary_text:
                        summary_payload = {
                            "updated_at": datetime.now().strftime("%H:%M:%S"),
                            "iteration": _real_to_display_iteration(workflow_state.get("current_iteration", 0)),
                            "text": summary_text,
                        }
                        workflow_state["latest_summary"] = summary_payload
                        _upsert_iteration_payload(workflow_state.setdefault("summary_history", []), summary_payload)
                    workflow_state["collecting_summary"] = False
                    workflow_state["summary_lines"] = []
                else:
                    workflow_state["summary_lines"].extend(formatted_lines)

            if "【参数修改详情】" in message:
                workflow_state["collecting_parameter_details"] = True
                workflow_state["parameter_detail_lines"] = []

            if workflow_state.get("collecting_parameter_details"):
                workflow_state["parameter_detail_lines"].extend(formatted_lines)
                raw_message = _strip_log_prefix(message)
                should_finalize = (
                    "已保存单工作流能耗曲线" in raw_message
                    or raw_message.startswith("启动")
                )
                if should_finalize:
                    detail_text = _clean_parameter_detail_lines(workflow_state.get("parameter_detail_lines", []))
                    if detail_text:
                        payload = {
                            "updated_at": datetime.now().strftime("%H:%M:%S"),
                            "iteration": _real_to_display_iteration(workflow_state.get("current_iteration", 0)),
                            "text": detail_text,
                        }
                        workflow_state["latest_parameter_details"] = payload
                        _upsert_iteration_payload(workflow_state.setdefault("parameter_details_history", []), payload)
                    workflow_state["collecting_parameter_details"] = False
                    workflow_state["parameter_detail_lines"] = []

    def _resolve_workflow_id(self, record: logging.LogRecord, message: str) -> str | None:
        logger_name = str(getattr(record, "name", "") or "")
        match = WORKFLOW_REGEX.search(logger_name)
        if match:
            return f"workflow_{match.group(1)}"

        workflow_prefix = str(getattr(record, "workflow_prefix", "") or "")
        match = re.search(r"工作流(\d+)", workflow_prefix)
        if match:
            return f"workflow_{match.group(1)}"

        match = WORKFLOW_REGEX.search(message)
        if match:
            return f"workflow_{match.group(1)}"

        return None

def _attach_capture_handler(optimizer: EnergyPlusWorkflow, capture_state: dict[str, Any], capture_lock: threading.Lock) -> logging.Handler:
    handler = WebCaptureHandler(capture_state, capture_lock)
    handler.setLevel(logging.INFO)
    optimizer.logger.addHandler(handler)
    for workflow_data in optimizer.workflows.values():
        workflow_logger = workflow_data.get("logger")
        if workflow_logger:
            workflow_logger.addHandler(handler)
    return handler

def _detach_capture_handler(optimizer: EnergyPlusWorkflow, handler: logging.Handler) -> None:
    try:
        optimizer.logger.removeHandler(handler)
    except Exception:
        pass
    for workflow_data in optimizer.workflows.values():
        workflow_logger = workflow_data.get("logger")
        if not workflow_logger:
            continue
        try:
            workflow_logger.removeHandler(handler)
        except Exception:
            pass

def _suppress_console_logs(logger_obj: logging.Logger) -> None:
    for handler in list(logger_obj.handlers):
        if isinstance(handler, logging.StreamHandler) and not isinstance(handler, logging.FileHandler):
            handler.setLevel(logging.CRITICAL + 1)

def _snapshot_pump(
    stop_event: threading.Event,
    optimizer: EnergyPlusWorkflow,
    capture_state: dict[str, Any],
    capture_lock: threading.Lock,
    snapshot_path: str,
    config: dict[str, Any],
    runtime_state: dict[str, Any],
) -> None:
    while not stop_event.wait(0.8):
        with capture_lock:
            capture_copy = json.loads(json.dumps(capture_state, ensure_ascii=False))
        snapshot = _compose_snapshot(
            optimizer=optimizer,
            capture_state=capture_copy,
            config=config,
            status=runtime_state.get("status", "running"),
            started_at=runtime_state.get("started_at"),
            finished_at=runtime_state.get("finished_at"),
            error=runtime_state.get("error"),
        )
        try:
            _write_snapshot(snapshot_path, snapshot)
        except Exception as exc:
            runtime_state["last_snapshot_error"] = str(exc)

def _run_optimizer_in_thread(
    snapshot_path: str,
    config: dict[str, Any],
    runtime_state: dict[str, Any],
    api_key: str,
) -> None:
    capture_state: dict[str, Any] = {
        f"workflow_{index + 1}": _build_default_capture_state()
        for index in range(int(config.get("num_workflows", 2) or 2))
    }
    capture_state["__global__"] = _build_global_capture_state()
    capture_lock = threading.Lock()
    stop_event = threading.Event()
    optimizer = None
    capture_handler = None
    snapshot_thread = None

    runtime_state["status"] = "running"
    runtime_state["started_at"] = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    runtime_state["finished_at"] = None
    runtime_state["error"] = None
    _write_snapshot(snapshot_path, _build_empty_snapshot(config=config, status="running"))

    try:
        optimizer = EnergyPlusWorkflow(
            idf_path=config["idf_path"],
            api_key=api_key,
            epw_path=config["epw_path"],
            log_dir=config["log_dir"],
            optimization_dir=config["optimization_dir"],
            plot_dir=config["plot_dir"],
            num_workflows=int(config["num_workflows"]),
            optimization_mode=str(config.get("optimization_mode", DEFAULT_OPTIMIZATION_MODE) or DEFAULT_OPTIMIZATION_MODE),
            target_saving_pct=float(
                config.get("early_stop_target_total_saving_pct", DEFAULT_EARLY_STOP_TARGET_SAVING_PCT)
            ),
            auxiliary_file_paths=list(config.get("auxiliary_file_paths", []) or []),
        )
        _suppress_console_logs(optimizer.logger)
        capture_handler = _attach_capture_handler(optimizer, capture_state, capture_lock)

        snapshot_thread = threading.Thread(
            target=_snapshot_pump,
            args=(stop_event, optimizer, capture_state, capture_lock, snapshot_path, config, runtime_state),
            daemon=True,
        )
        snapshot_thread.start()

        optimizer.max_iterations_cap = int(config.get("max_iterations_cap", config.get("optimization_rounds", DEFAULT_MAX_ITERATIONS)) or DEFAULT_MAX_ITERATIONS)
        optimizer.run_optimization_loop(max_iterations=int(config["max_iterations"]))
        failed_baselines = [
            workflow_id
            for workflow_id, workflow_data in optimizer.workflows.items()
            if not (workflow_data.get("iteration_history") or [])
        ]
        if failed_baselines:
            runtime_state["status"] = "error"
            runtime_state["error"] = (
                f"基准模拟失败（{', '.join(failed_baselines)}）：未产生第 0 轮能耗指标，请查看基准模拟日志。"
            )
        else:
            runtime_state["status"] = "finished"
        runtime_state["finished_at"] = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    except Exception as exc:
        runtime_state["status"] = "error"
        runtime_state["error"] = str(exc)
        runtime_state["finished_at"] = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    finally:
        stop_event.set()
        if snapshot_thread:
            snapshot_thread.join(timeout=1.5)
        if optimizer and capture_handler:
            _detach_capture_handler(optimizer, capture_handler)
        with capture_lock:
            capture_copy = json.loads(json.dumps(capture_state, ensure_ascii=False))
        final_snapshot = _compose_snapshot(
            optimizer=optimizer,
            capture_state=capture_copy,
            config=config,
            status=runtime_state.get("status", "finished"),
            started_at=runtime_state.get("started_at"),
            finished_at=runtime_state.get("finished_at"),
            error=runtime_state.get("error"),
        )
        _write_snapshot(snapshot_path, final_snapshot)

def _save_uploaded_file(uploaded_file, save_dir: str) -> str:
    os.makedirs(save_dir, exist_ok=True)
    target_path = os.path.join(save_dir, uploaded_file.name)
    with open(target_path, "wb") as out_file:
        out_file.write(uploaded_file.getbuffer())
    return target_path

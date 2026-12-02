"""Streamlit Web module extracted from the original UI."""
from __future__ import annotations

import html
import time
from typing import Any

import pandas as pd
import streamlit as st

from .charts import _build_all_workflows_progressive_curve, _build_all_workflows_total_energy_curve, _export_summary_curve_images, _render_summary_curve_header, _render_summary_total_energy_curve_header
from eneragent.config import DEFAULT_MAX_ITERATIONS, DEFAULT_NUM_WORKFLOWS
from .snapshot import _extract_parallel_curve_saved_line, _fallback_global_summary_log, _format_reasoning_lines, _normalize_timestamp_log_lines, _prepare_parameter_details_for_view, _render_timestamp_log_block, _replace_last_curve_saved_line, _split_timestamp_log_lines, _strip_log_prefix
from .state import _on_view_nav_click

__all__ = ['_render_workflow_overview', '_render_text_panel', '_render_workflow_best_section', '_render_summary_page', '_render_iteration_buttons', '_render_plan_metrics_panel', '_render_round_stats_panel', '_render_baseline_panel', '_pick_iteration_payload', '_render_runtime_hint']

def _render_workflow_overview(snapshot: dict[str, Any], selected_view: str) -> None:
    cards = []
    workflows = snapshot.get("workflows") or {}
    workflow_ids = _visible_workflow_ids(snapshot)
    snapshot_status = str(snapshot.get("status", "idle") or "idle")
    is_running = snapshot_status in {"running", "starting"}
    complete_keywords = ("优化完成", "并行优化循环完成", "优化完成汇总")
    for workflow_id in workflow_ids:
        workflow = workflows.get(workflow_id, {})
        current_iteration = int(workflow.get("current_iteration", 0) or 0)
        max_iterations = int(workflow.get("max_iterations", 0) or 0)
        progress_pct = int((float(workflow.get("progress", 0.0) or 0.0)) * 100)
        latest_status = str(workflow.get("latest_status", "") or "")
        early_stopped = bool(workflow.get("early_stopped", False))

        status_label = "Not started"
        badge_class = "badge-idle"

        if snapshot_status == "finished":
            status_label = "Complete"
            badge_class = "badge-finished"
        elif early_stopped or ("早停" in latest_status):
            status_label = "Stopped early"
            badge_class = "badge-stopped"
        elif any(keyword in latest_status for keyword in complete_keywords) or progress_pct >= 100:
            status_label = "Complete"
            badge_class = "badge-finished"
        elif is_running:
            status_label = "Running"
            badge_class = "badge-running"

        card_html = (
            f"<div class='workflow-card-body'>"
            f"<div class='workflow-card-header'>"
            f"<strong>{workflow_id}</strong>"
            f"<span class='workflow-status-badge {badge_class}'>{html.escape(status_label)}</span>"
            f"</div>"
            f"<div>Progress: iteration {current_iteration}/{max_iterations}</div>"
            f"<div>Complete: {progress_pct}%</div></div>"
        )
        cards.append((workflow_id, card_html))
    if cards:
        overview_cols = st.columns(len(cards), gap="small")
        for overview_col, (workflow_id, card_html) in zip(overview_cols, cards):
            workflow_card = overview_col.container(border=True)
            workflow_card.markdown(card_html, unsafe_allow_html=True)
            button_col = workflow_card.columns([5, 1], gap="small")[1]
            with button_col:
                st.button(
                    "↗",
                    key=f"view_nav_{workflow_id}",
                    help=f"View {workflow_id}",
                    type="primary" if selected_view == workflow_id else "secondary",
                    width="stretch",
                    on_click=_on_view_nav_click,
                    args=(workflow_id, workflow_ids[0]),
                )

def _render_text_panel(
    title: str,
    payload: dict[str, Any] | None,
    placeholder: str,
    numbered: bool = False,
    normalize_log_lines: bool = False,
) -> None:
    st.markdown(f"### {title}")
    if not payload or not payload.get("text"):
        st.markdown(f"<div class='glass'>{placeholder}</div>", unsafe_allow_html=True)
        return

    if payload.get("iteration") is None:
        caption = f"Updated {payload.get('updated_at', '-')}"
    else:
        caption = f"Updated {payload.get('updated_at', '-')} | Iteration {payload.get('iteration', 0)}"
    st.caption(caption)
    text = str(payload.get("text", ""))
    if numbered:
        text = _format_reasoning_lines(text)
        _render_timestamp_log_block(text)
        return
    if normalize_log_lines:
        _render_timestamp_log_block(text)
        return
    content = html.escape(text)
    st.markdown(f"<div class='glass scroll-block'><pre class='mono-block'>{content}</pre></div>", unsafe_allow_html=True)

def _render_workflow_best_section(
    workflow_id: str,
    workflow_snapshot: dict[str, Any],
    keep_total_summary_block: bool = False,
    details_title: str = "Final Parameter Changes",
    summary_log_payload: dict[str, Any] | None = None,
) -> None:
    details_payload = workflow_snapshot.get("latest_parameter_details")
    has_details = bool(details_payload and details_payload.get("text"))
    if not has_details:
        details_history = workflow_snapshot.get("parameter_details_history", []) or []
        for item in reversed(details_history):
            if item and item.get("text"):
                details_payload = item
                has_details = True
                break

    best_iteration = _pick_best_iteration(workflow_snapshot)
    if best_iteration <= 0 and not has_details:
        st.markdown("<div class='glass'>This workflow has not produced a comparable best iteration yet.</div>", unsafe_allow_html=True)
        return

    best_metrics = _best_metrics_from_history(workflow_snapshot) or {}
    best_idf = _best_idf_from_history(workflow_snapshot, best_iteration) if best_iteration > 0 else None
    history = workflow_snapshot.get("iteration_history", []) or []
    baseline_metrics = (history[0].get("metrics", {}) if history else {})

    def _pct_str(best_value: float, baseline_value: float) -> str:
        baseline_num = float(baseline_value or 0)
        best_num = float(best_value or 0)
        pct = ((baseline_num - best_num) / baseline_num * 100.0) if baseline_num else 0.0
        return f"{pct:+.2f}%"

    st.markdown("### Best Workflow Result")
    if best_iteration > 0:
        st.markdown(
            f"""
            <div class='glass workflow-best-summary'>
                <strong>{workflow_id} best iteration:</strong> {best_iteration}<br/>
                <strong>Best IDF path:</strong> {html.escape(str(best_idf or '-'))}
            </div>
            """,
            unsafe_allow_html=True,
        )
    else:
        st.markdown(
            f"""
            <div class='glass workflow-best-summary'>
                <strong>{workflow_id} best iteration:</strong> Calculating<br/>
                <strong>Best IDF path:</strong> -
            </div>
            """,
            unsafe_allow_html=True,
        )

    if best_metrics:
        c1, c2, c3, c4 = st.columns(4)
        with c1:
            _render_metric_card(
                "Best Total Site Energy (kWh)",
                f"{float(best_metrics.get('total_site_energy_kwh', 0) or 0):.2f}",
                _pct_str(best_metrics.get('total_site_energy_kwh', 0), baseline_metrics.get('total_site_energy_kwh', 0)),
            )
        with c2:
            _render_metric_card(
                "Best EUI (kWh/m²)",
                f"{float(best_metrics.get('eui_kwh_per_m2', 0) or 0):.2f}",
                _pct_str(best_metrics.get('eui_kwh_per_m2', 0), baseline_metrics.get('eui_kwh_per_m2', 0)),
            )
        with c3:
            _render_metric_card(
                "Best Cooling Energy (kWh/m²)",
                f"{float(best_metrics.get('total_cooling_kwh', 0) or 0):.4f}",
                _pct_str(best_metrics.get('total_cooling_kwh', 0), baseline_metrics.get('total_cooling_kwh', 0)),
            )
        with c4:
            _render_metric_card(
                "Best Heating Energy (kWh/m²)",
                f"{float(best_metrics.get('total_heating_kwh', 0) or 0):.4f}",
                _pct_str(best_metrics.get('total_heating_kwh', 0), baseline_metrics.get('total_heating_kwh', 0)),
            )

    details_for_view = details_payload
    if details_payload and details_payload.get("text"):
        details_for_view = dict(details_payload)
        prepared_text = _prepare_parameter_details_for_view(
            str(details_payload.get("text", "")),
            keep_total_summary_block=keep_total_summary_block,
        )
        if keep_total_summary_block:
            prepared_text = _replace_last_curve_saved_line(
                prepared_text,
                _extract_parallel_curve_saved_line(summary_log_payload),
            )
        details_for_view["text"] = prepared_text

    # 频率统计与参数详情部分：隔离在独立的容器中防止自动刷新时重复渲染。
    with st.container():
        if not keep_total_summary_block:
            object_freq = {
                str(k): int(v)
                for k, v in (workflow_snapshot.get("suggestion_object_frequency", {}) or {}).items()
                if int(v or 0) > 0
            }
            field_freq = {
                str(k): int(v)
                for k, v in (workflow_snapshot.get("suggestion_field_frequency", {}) or {}).items()
                if int(v or 0) > 0
            }

            if object_freq or field_freq:
                st.markdown("### Suggested Object and Field Frequency")
                st.markdown("#### Object Frequency")
                if object_freq:
                    object_df = pd.DataFrame(
                        [
                            {"Object": key, "Count": count}
                            for key, count in sorted(object_freq.items(), key=lambda x: (-x[1], x[0]))
                        ]
                    )
                    _render_html_table(_stringify_dataframe(object_df))
                else:
                    st.markdown("<div class='glass'>No object frequency records yet.</div>", unsafe_allow_html=True)

                st.markdown("#### Field Frequency")
                if field_freq:
                    field_df = pd.DataFrame(
                        [
                            {"Field": key, "Count": count}
                            for key, count in sorted(field_freq.items(), key=lambda x: (-x[1], x[0]))
                        ]
                    )
                    _render_html_table(_stringify_dataframe(field_df))
                else:
                    st.markdown("<div class='glass'>No field frequency records yet.</div>", unsafe_allow_html=True)

        _render_text_panel(
            details_title,
            details_for_view,
            "No final parameter changes have been captured for this workflow yet.",
            normalize_log_lines=True,
        )

def _render_summary_page(snapshot: dict[str, Any], running: bool = False) -> None:
    st.subheader("Viewing: Parallel Workflow Summary")
    all_workflows = snapshot.get("workflows") or {}
    visible_ids = _visible_workflow_ids(snapshot)
    workflows = {workflow_id: all_workflows.get(workflow_id, {}) for workflow_id in visible_ids}
    plot_dir = str(snapshot.get("config", {}).get("plot_dir") or "")
    if not workflows:
        _render_notice("No data is available to summarize.")
        return

    # 运行中时汇总页保持初始化静态视图，避免与单工作流页面内容交替渲染。
    if running:
        st.markdown("### Parallel Workflow Energy Curves")
        _render_notice("Running: the summary is held in its initial view until all workflows finish.")
        _render_text_panel(
            "System Configuration Usage",
            None,
            "Running: summary results are not updated yet.",
            normalize_log_lines=True,
        )
        st.markdown("### Best Iteration Comparison")
        _render_notice("Running: this section is not updated yet.")
        st.markdown("### Best Parallel Workflow Parameters")
        st.markdown(
            "<div class='glass'>Running: final results will appear here when all workflows finish.</div>",
            unsafe_allow_html=True,
        )
        return

    # Fast path for initial/empty state: render only template placeholders and
    # skip all chart/table preparation to keep the first summary-tab click instant.
    has_any_history = any((wf.get("iteration_history") or []) for wf in workflows.values())
    if not has_any_history:
        st.markdown("### Parallel Workflow Energy Curves")
        _render_notice("No iteration data is available yet. Curves will appear automatically after starting.")
        _render_text_panel(
            "System Configuration Usage",
            None,
            "Waiting for parallel summary logs.",
            normalize_log_lines=True,
        )
        st.markdown("### Best Iteration Comparison")
        _render_notice("There are no best iteration results to compare yet.")
        return

    # Only pass minimal numeric fields needed by the chart builder.
    # Strips plan_description / idf_path / other large strings so the
    # cache-key hash is near-instant on every refresh.
    curve_input = {
        wf_id: {"iteration_history": [
            {
                "iteration": item.get("iteration", 0),
                "metrics": {
                    "total_cooling_kwh": float((item.get("metrics") or {}).get("total_cooling_kwh", 0) or 0),
                    "total_heating_kwh": float((item.get("metrics") or {}).get("total_heating_kwh", 0) or 0),
                },
            }
            for item in wf.get("iteration_history", [])
        ]}
        for wf_id, wf in workflows.items()
    }
    summary_curve = _build_all_workflows_progressive_curve(curve_input)
    if summary_curve is not None:
        st.markdown("### Parallel Workflow Energy Curves")
        _render_summary_curve_header(sorted(workflows.keys()))
        st.altair_chart(summary_curve, width='stretch')
    else:
        _render_notice("Preparing parallel summary curve data. The chart will appear automatically when ready.")

    summary_total_energy_curve = _build_all_workflows_total_energy_curve(workflows)
    if summary_total_energy_curve is not None:
        st.markdown("### Parallel Workflow Total Site Energy")
        _render_summary_total_energy_curve_header(sorted(workflows.keys()))
        st.altair_chart(summary_total_energy_curve, width='stretch')
    else:
        _render_notice("Preparing parallel total energy curve data. The chart will appear automatically when ready.")

    _export_summary_curve_images(plot_dir, workflows)

    summary_log_payload = _fallback_global_summary_log(snapshot)
    _render_text_panel(
        "System Configuration Usage",
        summary_log_payload,
        "Waiting for parallel summary logs.",
        normalize_log_lines=True,
    )

    rows = []
    for workflow_id, workflow_snapshot in sorted(workflows.items()):
        best_iteration = _pick_best_iteration(workflow_snapshot)
        best_metrics = _best_metrics_from_history(workflow_snapshot) or {}
        history = workflow_snapshot.get("iteration_history", []) or []
        baseline_metrics = (history[0].get("metrics", {}) if history else {})

        def _fmt_with_pct(value: float, baseline: float) -> str:
            value_num = float(value or 0)
            baseline_num = float(baseline or 0)
            pct = ((baseline_num - value_num) / baseline_num * 100.0) if baseline_num else 0.0
            return f"{value_num:.4f} ({pct:+.2f}%)"

        rows.append(
            {
                "Workflow": workflow_id,
                "Best Iteration": best_iteration,
                "Total Site Energy (kWh)": _fmt_with_pct(best_metrics.get("total_site_energy_kwh", 0), baseline_metrics.get("total_site_energy_kwh", 0)),
                "EUI (kWh/m²)": _fmt_with_pct(best_metrics.get("eui_kwh_per_m2", 0), baseline_metrics.get("eui_kwh_per_m2", 0)),
                "Cooling Energy (kWh/m²)": _fmt_with_pct(best_metrics.get("total_cooling_kwh", 0), baseline_metrics.get("total_cooling_kwh", 0)),
                "Heating Energy (kWh/m²)": _fmt_with_pct(best_metrics.get("total_heating_kwh", 0), baseline_metrics.get("total_heating_kwh", 0)),
            }
        )

    summary_df = pd.DataFrame(rows)
    if summary_df.empty:
        _render_notice("No data is available to summarize.")
        return

    valid_rows = []
    for workflow_id, workflow_snapshot in sorted(workflows.items()):
        best_metrics = _best_metrics_from_history(workflow_snapshot) or {}
        total = float(best_metrics.get("total_site_energy_kwh", 0) or 0)
        if total > 0:
            valid_rows.append((workflow_id, total))

    global_best_workflow = None
    if valid_rows:
        global_best_workflow = min(valid_rows, key=lambda item: item[1])[0]

    if global_best_workflow:
        summary_df["Global Best"] = summary_df["Workflow"].apply(lambda wf: "Best" if wf == global_best_workflow else "")
    else:
        summary_df["Global Best"] = ""

    summary_df = summary_df[
        [
            "Workflow",
            "Best Iteration",
            "Total Site Energy (kWh)",
            "EUI (kWh/m²)",
            "Cooling Energy (kWh/m²)",
            "Heating Energy (kWh/m²)",
            "Global Best",
        ]
    ]

    st.markdown("### Best Iteration Comparison")
    summary_display_df = _stringify_dataframe(summary_df)
    _render_html_table(summary_display_df)

    if global_best_workflow:
        st.markdown(f"<div class='best-workflow-banner'>Global Best Workflow: {global_best_workflow}</div>", unsafe_allow_html=True)
        workflow_snapshot = workflows.get(global_best_workflow, {})
        # Only show detailed best-workflow section when finished; during running
        # it shows the same heavy content as individual workflow pages which is
        # both confusing and slow to render on every auto-refresh.
        if not running:
            _render_workflow_best_section(
                global_best_workflow,
                workflow_snapshot,
                keep_total_summary_block=True,
                details_title="Best Parallel Workflow Parameters",
                summary_log_payload=summary_log_payload,
            )
    else:
        _render_notice("The global best workflow cannot be determined yet.")

def _render_iteration_buttons(selected_workflow: str, workflow_snapshot: dict[str, Any], selected_iteration: int | None) -> int | None:
    max_iterations = int(workflow_snapshot.get("max_iterations", 0) or 0)
    current_iteration = int(workflow_snapshot.get("current_iteration", 0) or 0)
    if max_iterations < 0:
        return selected_iteration

    st.markdown("### Iteration Selection")
    total_buttons = max_iterations + 1  # 包含第0轮基准
    cols = st.columns(total_buttons)
    result = selected_iteration
    for i in range(0, total_buttons):
        done = i <= current_iteration
        label = f"{'🔵' if done else '🔴'} {i}"
        with cols[i]:
            clicked = st.button(
                label,
                key=f"iter_btn_{selected_workflow}_{i}",
                disabled=(not done),
                width="stretch",
            )
            if clicked:
                result = i
                st.session_state[f"iter_pick_{selected_workflow}"] = i
                web_state = st.session_state.get("web_ui_state")
                if isinstance(web_state, dict):
                    web_state["last_ui_action_ts"] = time.time()

    st.markdown(
        "<div class='status-legend'><span class='status-pill done'>Available iteration data (iteration 0 is the baseline)</span><span class='status-pill pending'>Not reached yet</span></div>",
        unsafe_allow_html=True,
    )
    return result

def _render_plan_metrics_panel(payload: dict[str, Any] | None) -> None:
    st.markdown("### Suggestion Metrics")
    if not payload:
        st.markdown("<div class='glass'>Waiting for this iteration's suggestion metrics.</div>", unsafe_allow_html=True)
        return

    lines = []
    if payload.get("unique_fields") is not None:
        lines.append(f"Unique object.field pairs: {payload['unique_fields']}")
    if payload.get("object_categories") is not None:
        lines.append(f"Object categories: {payload['object_categories']}")
    if payload.get("similarity_pct") is not None:
        lines.append(f"Field overlap with the previous iteration: {payload['similarity_pct']:.1f}%")
    if payload.get("overlap_count") is not None and payload.get("overlap_total") is not None:
        lines.append(f"Overlapping fields: {payload['overlap_count']}/{payload['overlap_total']}")
    if not lines and payload.get("line"):
        lines.append(str(payload["line"]))

    content = "<br/>".join(html.escape(line) for line in lines)
    st.caption(f"Updated {payload.get('updated_at', '-')} | Iteration {payload.get('iteration', 0)}")
    st.markdown(f"<div class='glass metrics-bold-block'>{content}</div>", unsafe_allow_html=True)

def _render_round_stats_panel(payload: dict[str, Any] | None) -> None:
    st.markdown("### Iteration Change Statistics")
    if not payload:
        st.markdown("<div class='glass'>Waiting for this iteration's change statistics.</div>", unsafe_allow_html=True)
        return

    obj_count = payload.get("modified_objects")
    field_count = payload.get("modified_fields")
    st.caption(f"Updated {payload.get('updated_at', '-')} | Iteration {payload.get('iteration', 0)}")
    st.markdown(
        """
        <div class='glass'>
            <div class='metric-box'><div class='metric-box-title'>Modified Objects</div><div class='metric-box-value'>{obj}</div></div>
            <div class='metric-box'><div class='metric-box-title'>Modified Fields</div><div class='metric-box-value'>{field}</div></div>
        </div>
        """.format(
            obj=(obj_count if obj_count is not None else "-"),
            field=(field_count if field_count is not None else "-"),
        ),
        unsafe_allow_html=True,
    )

def _render_baseline_panel(workflow_snapshot: dict[str, Any]) -> None:
    st.markdown("### Iteration 0 (Baseline Simulation)")
    baseline_payload = workflow_snapshot.get("baseline_log")
    if not baseline_payload or not baseline_payload.get("text"):
        st.markdown("<div class='glass'>Waiting for baseline simulation logs (initial_baseline).</div>", unsafe_allow_html=True)
        return

    st.caption(f"Updated {baseline_payload.get('updated_at', '-')} | Iteration 0")
    baseline_text = str(baseline_payload.get("text", ""))
    baseline_lines = _split_timestamp_log_lines(baseline_text)
    if baseline_lines and _strip_log_prefix(baseline_lines[0]) == "":
        baseline_text = _normalize_timestamp_log_lines("\n".join(baseline_lines[1:]))
    _render_timestamp_log_block(baseline_text)

def _pick_iteration_payload(history: list[dict[str, Any]], iteration: int) -> dict[str, Any] | None:
    for item in history:
        if int(item.get("iteration", 0) or 0) == int(iteration):
            return item
    return None

def _render_runtime_hint(status: str, workflow_snapshot: dict[str, Any]) -> None:
    if status == "idle":
        _render_notice("Waiting to start: upload IDF and EPW files, enter an API key, then start optimization.")
        return
    if status == "starting":
        _render_notice("Preparing: initializing parallel workflows and log capture.")
        return
    if status == "error":
        _render_notice("Run interrupted: review the error above and start again.", kind="error")
        return

    current_iteration = int(workflow_snapshot.get("current_iteration", 0) or 0)
    max_iterations = int(workflow_snapshot.get("max_iterations", DEFAULT_MAX_ITERATIONS) or DEFAULT_MAX_ITERATIONS)
    latest_status = str(workflow_snapshot.get("latest_status", "Processing...") or "Processing...")
    status_time = workflow_snapshot.get("status_updated_at")
    prefix = f"Iteration {current_iteration} of {max_iterations} (stops early when conditions are met)"
    if status_time:
        _render_notice(f"{prefix} | {latest_status} | Updated {status_time}")
    else:
        _render_notice(f"{prefix} | {latest_status}")


def _table_column_config(dataframe: pd.DataFrame) -> dict[str, Any]:
    config = {}
    for column in dataframe.columns:
        if column in {"Iteration", "Best Iteration", "Workflow", "Global Best", "Best Iteration Marker"}:
            width = "small"
        elif "Path" in column:
            width = "large"
        else:
            width = "medium"
        config[column] = st.column_config.Column(column, width=width)
    return config


def _stringify_dataframe(dataframe: pd.DataFrame) -> pd.DataFrame:
    rendered = dataframe.copy()
    for column in rendered.columns:
        rendered[column] = rendered[column].apply(lambda value: "" if value is None else str(value))
    return rendered


def _render_html_table(dataframe: pd.DataFrame) -> None:
    html_table = dataframe.to_html(index=False, escape=False, classes="custom-html-table")
    st.markdown(f"<div class='table-wrap'>{html_table}</div>", unsafe_allow_html=True)


def _render_notice(message: str, kind: str = "info") -> None:
    css_class = "notice-info" if kind == "info" else "notice-error"
    st.markdown(f"<div class='notice-banner {css_class}'>{html.escape(str(message))}</div>", unsafe_allow_html=True)


def _render_metric_card(title: str, value: str, delta: str | None = None) -> None:
    delta_class = ""
    if delta:
        delta_text = str(delta).strip()
        if delta_text.startswith("+"):
            delta_class = " pos"
        elif delta_text.startswith("-"):
            delta_class = " neg"
        else:
            delta_class = " neutral"
    delta_html = f"<div class='metric-card-delta{delta_class}'>{html.escape(delta)}</div>" if delta else ""
    st.markdown(
        f"""
        <div class='metric-card'>
            <div class='metric-card-title'>{html.escape(title)}</div>
            <div class='metric-card-value'>{html.escape(value)}</div>
            {delta_html}
        </div>
        """,
        unsafe_allow_html=True,
    )


def _visible_workflow_ids(snapshot: dict[str, Any]) -> list[str]:
    workflows = snapshot.get("workflows") or {}
    snapshot_status = str(snapshot.get("status", "idle") or "idle")
    session_count = int(st.session_state.get("cfg_num_workflows", 0) or 0)
    fallback_count = len(workflows) if workflows else DEFAULT_NUM_WORKFLOWS
    configured_count = session_count if session_count > 0 else int(snapshot.get("config", {}).get("num_workflows", fallback_count) or fallback_count)
    if configured_count <= 0:
        return sorted(workflows.keys())

    # 在未启动时，直接按当前配置显示对应数量的工作流模块。
    if snapshot_status == "idle":
        return [f"workflow_{index + 1}" for index in range(configured_count)]

    if not workflows:
        return []

    preferred = [f"workflow_{index + 1}" for index in range(configured_count) if f"workflow_{index + 1}" in workflows]
    if preferred:
        return preferred
    return sorted(workflows.keys())[:configured_count]


def _pick_best_iteration(workflow_snapshot: dict[str, Any]) -> int:
    best_iteration = int(workflow_snapshot.get("best_iteration", 0) or 0)
    if best_iteration > 0:
        return best_iteration

    history = workflow_snapshot.get("iteration_history", []) or []
    if not history:
        return 0

    best_item = min(
        history,
        key=lambda item: float((item.get("metrics") or {}).get("total_site_energy_kwh", float("inf")) or float("inf")),
    )
    return int(best_item.get("iteration", 0) or 0)


def _best_metrics_from_history(workflow_snapshot: dict[str, Any]) -> dict[str, Any] | None:
    best_metrics = workflow_snapshot.get("best_metrics")
    if isinstance(best_metrics, dict) and best_metrics:
        return best_metrics

    best_iteration = _pick_best_iteration(workflow_snapshot)
    history = workflow_snapshot.get("iteration_history", []) or []
    for item in history:
        if int(item.get("iteration", 0) or 0) == best_iteration:
            return (item.get("metrics") or {})
    return None


def _best_idf_from_history(workflow_snapshot: dict[str, Any], best_iteration: int) -> str | None:
    history = workflow_snapshot.get("iteration_history", []) or []
    for item in history:
        if int(item.get("iteration", 0) or 0) == best_iteration:
            return item.get("idf_path")
    return None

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

        status_label = "未运行"
        badge_class = "badge-idle"

        if snapshot_status == "finished":
            status_label = "已完成"
            badge_class = "badge-finished"
        elif early_stopped or ("早停" in latest_status):
            status_label = "已早停"
            badge_class = "badge-stopped"
        elif any(keyword in latest_status for keyword in complete_keywords) or progress_pct >= 100:
            status_label = "已完成"
            badge_class = "badge-finished"
        elif is_running:
            status_label = "运行中"
            badge_class = "badge-running"

        card_html = (
            f"<div class='workflow-card-body'>"
            f"<div style='display:flex;justify-content:space-between;align-items:center'>"
            f"<strong>{workflow_id}</strong>"
            f"<span class='workflow-status-badge {badge_class}'>{html.escape(status_label)}</span>"
            f"</div>"
            f"<div>进度：第 {current_iteration}/{max_iterations} 轮</div>"
            f"<div>完成度：{progress_pct}%</div></div>"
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
                    help=f"查看 {workflow_id}",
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
        caption = f"更新时间 {payload.get('updated_at', '-')}"
    else:
        caption = f"更新时间 {payload.get('updated_at', '-')} | 第{payload.get('iteration', 0)}轮"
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
    details_title: str = "本工作流最终参数修改详情",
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
        st.markdown("<div class='glass'>当前工作流尚未产生可比较的最优轮次。</div>", unsafe_allow_html=True)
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

    st.markdown("### 当前工作流最优结果")
    if best_iteration > 0:
        st.markdown(
            f"""
            <div class='glass workflow-best-summary'>
                <strong>{workflow_id} 最优轮次：</strong> 第 {best_iteration} 轮<br/>
                <strong>最优IDF路径：</strong> {html.escape(str(best_idf or '-'))}
            </div>
            """,
            unsafe_allow_html=True,
        )
    else:
        st.markdown(
            f"""
            <div class='glass workflow-best-summary'>
                <strong>{workflow_id} 最优轮次：</strong> 计算中<br/>
                <strong>最优IDF路径：</strong> -
            </div>
            """,
            unsafe_allow_html=True,
        )

    if best_metrics:
        c1, c2, c3, c4 = st.columns(4)
        with c1:
            _render_metric_card(
                "最优总建筑能耗(kWh)",
                f"{float(best_metrics.get('total_site_energy_kwh', 0) or 0):.2f}",
                _pct_str(best_metrics.get('total_site_energy_kwh', 0), baseline_metrics.get('total_site_energy_kwh', 0)),
            )
        with c2:
            _render_metric_card(
                "最优EUI(kWh/m²)",
                f"{float(best_metrics.get('eui_kwh_per_m2', 0) or 0):.2f}",
                _pct_str(best_metrics.get('eui_kwh_per_m2', 0), baseline_metrics.get('eui_kwh_per_m2', 0)),
            )
        with c3:
            _render_metric_card(
                "最优制冷能耗(kWh/m²)",
                f"{float(best_metrics.get('total_cooling_kwh', 0) or 0):.4f}",
                _pct_str(best_metrics.get('total_cooling_kwh', 0), baseline_metrics.get('total_cooling_kwh', 0)),
            )
        with c4:
            _render_metric_card(
                "最优供暖能耗(kWh/m²)",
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
                st.markdown("### 本工作流优化建议对象/字段出现频率")
                st.markdown("#### 对象出现频率")
                if object_freq:
                    object_df = pd.DataFrame(
                        [
                            {"对象": key, "出现次数": count}
                            for key, count in sorted(object_freq.items(), key=lambda x: (-x[1], x[0]))
                        ]
                    )
                    _render_html_table(_stringify_dataframe(object_df))
                else:
                    st.markdown("<div class='glass'>暂无对象频率记录。</div>", unsafe_allow_html=True)

                st.markdown("#### 字段出现频率")
                if field_freq:
                    field_df = pd.DataFrame(
                        [
                            {"字段": key, "出现次数": count}
                            for key, count in sorted(field_freq.items(), key=lambda x: (-x[1], x[0]))
                        ]
                    )
                    _render_html_table(_stringify_dataframe(field_df))
                else:
                    st.markdown("<div class='glass'>暂无字段频率记录。</div>", unsafe_allow_html=True)

        _render_text_panel(
            details_title,
            details_for_view,
            "当前还没有抓取到本工作流最终参数修改详情。",
            normalize_log_lines=True,
        )

def _render_summary_page(snapshot: dict[str, Any], running: bool = False) -> None:
    st.subheader("当前查看：并行工作流汇总")
    all_workflows = snapshot.get("workflows") or {}
    visible_ids = _visible_workflow_ids(snapshot)
    workflows = {workflow_id: all_workflows.get(workflow_id, {}) for workflow_id in visible_ids}
    plot_dir = str(snapshot.get("config", {}).get("plot_dir") or "")
    if not workflows:
        _render_notice("暂无可汇总数据。")
        return

    # 运行中时汇总页保持初始化静态视图，避免与单工作流页面内容交替渲染。
    if running:
        st.markdown("### 并行工作流汇总可视化曲线")
        _render_notice("运行中：汇总页已锁定为初始化视图，待全部工作流完成后统一更新。")
        _render_text_panel(
            "系统配置消耗量",
            None,
            "运行中：汇总结果区域暂不更新。",
            normalize_log_lines=True,
        )
        st.markdown("### 各工作流最优轮次对比")
        _render_notice("运行中：该区域暂不更新。")
        st.markdown("### 并行工作流最佳优化参数详情")
        st.markdown(
            "<div class='glass'>运行中：该区域暂不更新，全部工作流完成后统一显示最终结果。</div>",
            unsafe_allow_html=True,
        )
        return

    # Fast path for initial/empty state: render only template placeholders and
    # skip all chart/table preparation to keep the first summary-tab click instant.
    has_any_history = any((wf.get("iteration_history") or []) for wf in workflows.values())
    if not has_any_history:
        st.markdown("### 并行工作流汇总可视化曲线")
        _render_notice("尚未产生可汇总的迭代数据。启动后将自动显示曲线。")
        _render_text_panel(
            "系统配置消耗量",
            None,
            "等待并行汇总日志输出。",
            normalize_log_lines=True,
        )
        st.markdown("### 各工作流最优轮次对比")
        _render_notice("尚无可对比的最优轮次结果。")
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
        st.markdown("### 并行工作流汇总可视化曲线")
        _render_summary_curve_header(sorted(workflows.keys()))
        st.altair_chart(summary_curve, width='stretch')
    else:
        _render_notice("正在准备并行汇总曲线数据，生成后会自动显示完整图像。")

    summary_total_energy_curve = _build_all_workflows_total_energy_curve(workflows)
    if summary_total_energy_curve is not None:
        st.markdown("### 并行工作流总建筑能耗可视化曲线")
        _render_summary_total_energy_curve_header(sorted(workflows.keys()))
        st.altair_chart(summary_total_energy_curve, width='stretch')
    else:
        _render_notice("正在准备并行总建筑能耗曲线数据，生成后会自动显示完整图像。")

    _export_summary_curve_images(plot_dir, workflows)

    summary_log_payload = _fallback_global_summary_log(snapshot)
    _render_text_panel(
        "系统配置消耗量",
        summary_log_payload,
        "等待并行汇总日志输出。",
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
                "工作流": workflow_id,
                "最优轮次": best_iteration,
                "总建筑能耗(kWh)": _fmt_with_pct(best_metrics.get("total_site_energy_kwh", 0), baseline_metrics.get("total_site_energy_kwh", 0)),
                "EUI(kWh/m²)": _fmt_with_pct(best_metrics.get("eui_kwh_per_m2", 0), baseline_metrics.get("eui_kwh_per_m2", 0)),
                "制冷能耗(kWh/m²)": _fmt_with_pct(best_metrics.get("total_cooling_kwh", 0), baseline_metrics.get("total_cooling_kwh", 0)),
                "供暖能耗(kWh/m²)": _fmt_with_pct(best_metrics.get("total_heating_kwh", 0), baseline_metrics.get("total_heating_kwh", 0)),
            }
        )

    summary_df = pd.DataFrame(rows)
    if summary_df.empty:
        _render_notice("暂无可汇总数据。")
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
        summary_df["全局最佳标识"] = summary_df["工作流"].apply(lambda wf: "✅" if wf == global_best_workflow else "")
    else:
        summary_df["全局最佳标识"] = ""

    summary_df = summary_df[
        [
            "工作流",
            "最优轮次",
            "总建筑能耗(kWh)",
            "EUI(kWh/m²)",
            "制冷能耗(kWh/m²)",
            "供暖能耗(kWh/m²)",
            "全局最佳标识",
        ]
    ]

    st.markdown("### 各工作流最优轮次对比")
    summary_display_df = _stringify_dataframe(summary_df)
    _render_html_table(summary_display_df)

    if global_best_workflow:
        st.markdown(f"<div class='best-workflow-banner'>全局最佳工作流：{global_best_workflow}</div>", unsafe_allow_html=True)
        workflow_snapshot = workflows.get(global_best_workflow, {})
        # Only show detailed best-workflow section when finished; during running
        # it shows the same heavy content as individual workflow pages which is
        # both confusing and slow to render on every auto-refresh.
        if not running:
            _render_workflow_best_section(
                global_best_workflow,
                workflow_snapshot,
                keep_total_summary_block=True,
                details_title="并行工作流最佳优化参数详情",
                summary_log_payload=summary_log_payload,
            )
    else:
        _render_notice("尚无法判断全局最佳工作流（可能仍在运行初期）。")

def _render_iteration_buttons(selected_workflow: str, workflow_snapshot: dict[str, Any], selected_iteration: int | None) -> int | None:
    max_iterations = int(workflow_snapshot.get("max_iterations", 0) or 0)
    current_iteration = int(workflow_snapshot.get("current_iteration", 0) or 0)
    if max_iterations < 0:
        return selected_iteration

    st.markdown("### 迭代轮次切换")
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
        "<div style='margin-top:6px'><span class='status-pill done'>🔵 已产生该轮数据（第0轮为基准模拟）</span><span class='status-pill pending'>🔴 尚未到该轮</span></div>",
        unsafe_allow_html=True,
    )
    return result

def _render_plan_metrics_panel(payload: dict[str, Any] | None) -> None:
    st.markdown("### 建议指标")
    if not payload:
        st.markdown("<div class='glass'>等待本轮输出建议指标（丰富度/对象类别/相似度）。</div>", unsafe_allow_html=True)
        return

    lines = []
    if payload.get("unique_fields") is not None:
        lines.append(f"字段类别（对象.字段去重）：{payload['unique_fields']} 项")
    if payload.get("object_categories") is not None:
        lines.append(f"对象类别：{payload['object_categories']} 个")
    if payload.get("similarity_pct") is not None:
        lines.append(f"与上一轮字段重复率：{payload['similarity_pct']:.1f}%")
    if payload.get("overlap_count") is not None and payload.get("overlap_total") is not None:
        lines.append(f"重复字段计数：{payload['overlap_count']}/{payload['overlap_total']}")
    if not lines and payload.get("line"):
        lines.append(str(payload["line"]))

    content = "<br/>".join(html.escape(line) for line in lines)
    st.caption(f"更新时间 {payload.get('updated_at', '-')} | 第{payload.get('iteration', 0)}轮")
    st.markdown(f"<div class='glass metrics-bold-block'>{content}</div>", unsafe_allow_html=True)

def _render_round_stats_panel(payload: dict[str, Any] | None) -> None:
    st.markdown("### 本轮修改统计")
    if not payload:
        st.markdown("<div class='glass'>等待本轮修改统计（修改对象总数/修改字段总数）。</div>", unsafe_allow_html=True)
        return

    obj_count = payload.get("modified_objects")
    field_count = payload.get("modified_fields")
    st.caption(f"更新时间 {payload.get('updated_at', '-')} | 第{payload.get('iteration', 0)}轮")
    st.markdown(
        """
        <div class='glass'>
            <div class='metric-box'><div class='metric-box-title'>修改对象总数</div><div class='metric-box-value'>{obj}</div></div>
            <div class='metric-box'><div class='metric-box-title'>修改字段总数</div><div class='metric-box-value'>{field}</div></div>
        </div>
        """.format(
            obj=(obj_count if obj_count is not None else "-"),
            field=(field_count if field_count is not None else "-"),
        ),
        unsafe_allow_html=True,
    )

def _render_baseline_panel(workflow_snapshot: dict[str, Any]) -> None:
    st.markdown("### 第0轮（基准模拟）")
    baseline_payload = workflow_snapshot.get("baseline_log")
    if not baseline_payload or not baseline_payload.get("text"):
        st.markdown("<div class='glass'>等待基准模拟日志输出（initial_baseline）。</div>", unsafe_allow_html=True)
        return

    st.caption(f"更新时间 {baseline_payload.get('updated_at', '-')} | 第0轮")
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
        _render_notice("等待启动：请先上传 IDF 与 API 文件，然后点击启动按钮。")
        return
    if status == "starting":
        _render_notice("准备中：正在初始化并行工作流与日志捕获。")
        return
    if status == "error":
        _render_notice("运行中断：可查看上方错误信息并重新启动。", kind="error")
        return

    current_iteration = int(workflow_snapshot.get("current_iteration", 0) or 0)
    max_iterations = int(workflow_snapshot.get("max_iterations", DEFAULT_MAX_ITERATIONS) or DEFAULT_MAX_ITERATIONS)
    latest_status = str(workflow_snapshot.get("latest_status", "正在处理中...") or "正在处理中...")
    status_time = workflow_snapshot.get("status_updated_at")
    prefix = f"第 {current_iteration} 轮（最大 {max_iterations} 轮，早停自动结束）"
    if status_time:
        _render_notice(f"{prefix} | {latest_status} | 更新时间 {status_time}")
    else:
        _render_notice(f"{prefix} | {latest_status}")


def _table_column_config(dataframe: pd.DataFrame) -> dict[str, Any]:
    config = {}
    for column in dataframe.columns:
        if column in {"轮次", "最优轮次", "工作流", "全局最佳标识", "最优迭代标识"}:
            width = "small"
        elif "路径" in column:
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


def _left_align_dataframe(dataframe: pd.DataFrame):
    return dataframe.style.hide(axis="index").set_properties(**{"text-align": "left"}).set_table_styles(
        [
            {"selector": "th", "props": [("text-align", "left"), ("font-size", "13px"), ("font-weight", "500"), ("color", "#69777E")]},
            {"selector": "td", "props": [("text-align", "left"), ("font-size", "13px"), ("font-weight", "400"), ("color", "#26343B")]},
        ]
    )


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

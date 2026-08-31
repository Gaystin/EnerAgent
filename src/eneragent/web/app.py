"""Streamlit Web module extracted from the original UI."""
from __future__ import annotations

import html
import os
import threading
import time
from datetime import datetime

import pandas as pd
import streamlit as st

from .charts import _build_all_workflows_progressive_curve, _build_metrics_dataframe, _build_progressive_curve, _build_total_energy_curve, _export_workflow_curve_images
from eneragent.config import AUTO_REFRESH_SECONDS, CITY_ZH_MAP, DEFAULT_CONVERGENCE_MAX_ITERATIONS, DEFAULT_EARLY_STOP_TARGET_SAVING_PCT, DEFAULT_EPW_PATH, DEFAULT_IDD_PATH, DEFAULT_MAX_ITERATIONS, DEFAULT_NUM_WORKFLOWS, DEFAULT_OPTIMIZATION_MODE, MODE_CONVERGENCE, MODE_TARGET, RUNTIME_DIR, WEATHER_DIR, WEB_RUNS_DIR
from .runner import _run_optimizer_in_thread, _save_uploaded_file
from .snapshot import _build_empty_snapshot, _read_snapshot, _write_snapshot
from .state import _init_page_state, _install_summary_finish_watcher, _on_mode_button_click, _on_view_nav_click
from .styles import _render_style
from .views import _pick_best_iteration, _pick_iteration_payload, _render_baseline_panel, _render_html_table, _render_iteration_buttons, _render_metric_card, _render_notice, _render_plan_metrics_panel, _render_round_stats_panel, _render_runtime_hint, _render_summary_page, _render_text_panel, _render_workflow_best_section, _render_workflow_overview, _stringify_dataframe, _visible_workflow_ids

__all__ = ['_list_weather_city_options', 'main']


def _build_web_run_id(started_at: datetime) -> str:
    return started_at.strftime("%Y%m%d_%H%M%S_%f")

@st.cache_data(show_spinner=False, max_entries=8)
def _list_weather_city_options() -> list[dict[str, str]]:
    options: list[dict[str, str]] = []
    if os.path.isdir(WEATHER_DIR):
        for filename in sorted(os.listdir(WEATHER_DIR)):
            if not filename.lower().endswith(".epw"):
                continue
            stem = os.path.splitext(filename)[0]
            city_key = stem.strip().lower()
            city_zh = CITY_ZH_MAP.get(city_key)
            if not city_zh:
                # 兜底：未命中字典时，仍展示文件名，避免不可选。
                city_zh = stem
            options.append(
                {
                    "label": f"{city_zh} ({stem})",
                    "path": os.path.join(WEATHER_DIR, filename),
                }
            )

    if not options:
        options.append({"label": "默认天气文件", "path": DEFAULT_EPW_PATH})
    return options

def main() -> None:
    st.set_page_config(page_title="EnergyPlus 并行工作流可视化", layout="wide")
    _init_page_state()
    _render_style()

    page_state = st.session_state["web_ui_state"]
    snapshot = _read_snapshot(page_state.get("snapshot_path"), fallback=page_state.get("snapshot_cache"))
    page_state["snapshot_cache"] = snapshot
    status = snapshot.get("status", "idle")
    running = status in {"running", "starting"}
    _install_summary_finish_watcher(
        snapshot_path=page_state.get("snapshot_path"),
        selected_view=str(page_state.get("selected_view", "workflow_1")),
        running=running,
    )

    title_col, api_key_col = st.columns([1.35, 0.65], gap="large", vertical_alignment="center")
    with title_col:
        st.title("EnerAgent")
    with api_key_col:
        api_key_label_col, api_key_input_col, api_key_visibility_col = st.columns([0.22, 0.58, 0.2], gap="small", vertical_alignment="center")
        with api_key_label_col:
            st.markdown("<div class='inline-control-label'>API Key</div>", unsafe_allow_html=True)
        with api_key_input_col:
            api_key = st.text_input(
                "API Key",
                type="default" if st.session_state.get("show_api_key", False) else "password",
                key="api_key_input",
                help="必填。直接粘贴可用的 API Key。",
                label_visibility="collapsed",
            )
        with api_key_visibility_col:
            if st.button(
                "隐藏" if st.session_state.get("show_api_key", False) else "显示",
                key="toggle_api_key_visibility",
                width="stretch",
            ):
                st.session_state["show_api_key"] = not st.session_state.get("show_api_key", False)
                st.rerun()

    with st.container():
        weather_options = _list_weather_city_options()
        weather_label_map = {item["path"]: item["label"] for item in weather_options}
        weather_paths = [item["path"] for item in weather_options]
        default_epw_path = str(snapshot.get("config", {}).get("epw_path", weather_paths[0]) or weather_paths[0])
        if default_epw_path not in weather_label_map:
            default_epw_path = weather_paths[0]
        if st.session_state.get("cfg_epw_path") not in weather_label_map:
            st.session_state["cfg_epw_path"] = default_epw_path

        if "cfg_optimization_mode" not in st.session_state:
            st.session_state["cfg_optimization_mode"] = DEFAULT_OPTIMIZATION_MODE
        if "cfg_target_max_iterations" not in st.session_state:
            snapshot_max_iterations = int(snapshot.get("config", {}).get("max_iterations_cap", DEFAULT_MAX_ITERATIONS) or DEFAULT_MAX_ITERATIONS)
            st.session_state["cfg_target_max_iterations"] = min(snapshot_max_iterations, DEFAULT_CONVERGENCE_MAX_ITERATIONS)
        if "cfg_target_saving_pct" not in st.session_state:
            st.session_state["cfg_target_saving_pct"] = float(snapshot.get("config", {}).get("early_stop_target_total_saving_pct", DEFAULT_EARLY_STOP_TARGET_SAVING_PCT) or DEFAULT_EARLY_STOP_TARGET_SAVING_PCT)

        upload_area, config_area = st.columns([0.9, 1.1], gap="large")
        upload_card = upload_area.container(border=True, key="upload_config_card")
        config_card = config_area.container(border=True, key="optimization_config_card")

        idf_label_col, idf_upload_col = upload_card.columns([0.3, 0.7], gap="small", vertical_alignment="center")
        with idf_label_col:
            st.markdown("<div class='inline-control-label'>上传 IDF 模型文件</div>", unsafe_allow_html=True)
        with idf_upload_col:
            uploaded_idf = st.file_uploader(
                "上传 IDF 模型文件",
                type=["idf"],
                key="idf_uploader",
                help="必填。上传后将自动复制到运行目录，不改动原始算法逻辑。",
                label_visibility="collapsed",
            )

        mode_options = [MODE_CONVERGENCE, MODE_TARGET]
        mode_labels = {
            MODE_CONVERGENCE: "早停收敛模式（最多 40 轮，不限节能目标）",
            MODE_TARGET: "节能目标模式（按设定目标，尽快达标）",
        }

        upload_card.markdown("<div class='config-section-label'>气象数据</div>", unsafe_allow_html=True)
        weather_controls = upload_card.columns([0.85, 1.15], gap="small")
        with weather_controls[0]:
            with st.popover("选择城市气象数据", use_container_width=False):
                st.radio(
                    "选择城市",
                    options=weather_paths,
                    format_func=lambda path: weather_label_map.get(path, path),
                    key="cfg_epw_path",
                )
        selected_epw_path = str(st.session_state.get("cfg_epw_path", default_epw_path) or default_epw_path)
        with weather_controls[1]:
            st.markdown(
                f"<div class='weather-caption-chip'>当前城市：{html.escape(weather_label_map.get(selected_epw_path, selected_epw_path))}</div>",
                unsafe_allow_html=True,
            )

        config_card.markdown("### 优化配置")
        config_card.markdown("<div class='config-section-label'>优化模式</div>", unsafe_allow_html=True)
        mode_cols = config_card.columns(2, gap="small")

        for idx, mode in enumerate(mode_options):
            is_mode_active = st.session_state.get("cfg_optimization_mode", DEFAULT_OPTIMIZATION_MODE) == mode
            mode_button_label = f"▶ {mode_labels.get(mode, mode)}" if is_mode_active else mode_labels.get(mode, mode)
            with mode_cols[idx]:
                st.button(
                    mode_button_label,
                    key=f"cfg_mode_btn_{mode}",
                    width="stretch",
                    on_click=_on_mode_button_click,
                    args=(mode,),
                )
        selected_optimization_mode = str(st.session_state.get("cfg_optimization_mode", DEFAULT_OPTIMIZATION_MODE) or DEFAULT_OPTIMIZATION_MODE)

        if selected_optimization_mode == MODE_TARGET:
            config_card.markdown("<div class='config-section-label'>节能目标参数</div>", unsafe_allow_html=True)
            target_iteration_col, target_saving_col = config_card.columns(2, gap="large")
            with target_iteration_col:
                max_iterations_cap = st.slider(
                    "最大优化迭代轮次",
                    min_value=1,
                    max_value=DEFAULT_CONVERGENCE_MAX_ITERATIONS,
                    step=1,
                    key="cfg_target_max_iterations",
                )
            with target_saving_col:
                early_stop_target_total_saving_pct = st.slider(
                    "最大节能幅度目标（%）",
                    min_value=0.0,
                    max_value=100.0,
                    step=0.5,
                    key="cfg_target_saving_pct",
                )
        else:
            max_iterations_cap = DEFAULT_CONVERGENCE_MAX_ITERATIONS
            early_stop_target_total_saving_pct = DEFAULT_EARLY_STOP_TARGET_SAVING_PCT

        status_map = {"idle": "未运行", "starting": "准备中", "running": "运行中", "finished": "已完成", "error": "异常中断"}
        run_card = st.container(border=True)
        workflow_col, execution_col = run_card.columns([1, 3], gap="large")
        with workflow_col:
            workflow_label_col, workflow_input_col = st.columns([0.62, 0.38], gap="small", vertical_alignment="center")
            with workflow_label_col:
                st.markdown("<div class='inline-control-label'>并行工作流数量</div>", unsafe_allow_html=True)
            with workflow_input_col:
                num_workflows = st.number_input(
                    "并行工作流数量",
                    min_value=1,
                    value=int(snapshot.get("config", {}).get("num_workflows", DEFAULT_NUM_WORKFLOWS) or DEFAULT_NUM_WORKFLOWS),
                    step=1,
                    key="cfg_num_workflows",
                    width="stretch",
                    label_visibility="collapsed",
                )

        with execution_col:
            status_col_1, status_col_2, status_col_3, status_col_4 = st.columns(4, gap="small")
            with status_col_1:
                _render_metric_card("当前状态", status_map.get(status, status))
            with status_col_2:
                _render_metric_card("开始时间", str(snapshot.get("started_at") or "-"))
            with status_col_3:
                _render_metric_card("结束时间", str(snapshot.get("finished_at") or "-"))
            with status_col_4:
                _render_metric_card("当前工作流数", str(num_workflows))

            start_disabled = running or (page_state.get("runner_thread") is not None and page_state["runner_thread"].is_alive())
            start_clicked = st.button(
                "启动并行优化与可视化",
                type="primary",
                disabled=start_disabled,
                width="stretch",
            )

        if start_clicked:
            if not uploaded_idf or not api_key.strip():
                _render_notice("请先上传 IDF 文件并输入 API Key。", kind="error")
                return

            os.makedirs(RUNTIME_DIR, exist_ok=True)
            run_id = _build_web_run_id(datetime.now())
            run_root = os.path.join(WEB_RUNS_DIR, run_id)
            snapshot_path = os.path.join(run_root, "dashboard_snapshot.json")
            upload_dir = os.path.join(run_root, "uploads")
            idf_path = _save_uploaded_file(uploaded_idf, upload_dir)
            log_dir = os.path.join(run_root, "optimization_logs_web")
            optimization_dir = os.path.join(run_root, "optimization_results_web")
            plot_dir = os.path.join(run_root, "optimization_plot_web")
            config = {
                "idf_path": idf_path,
                "idd_path": DEFAULT_IDD_PATH,
                "epw_path": selected_epw_path,
                "log_dir": log_dir,
                "optimization_dir": optimization_dir,
                "plot_dir": plot_dir,
                "max_iterations": int(max_iterations_cap),
                "optimization_rounds": int(max_iterations_cap),
                "max_iterations_cap": int(max_iterations_cap),
                "early_stop_target_total_saving_pct": float(early_stop_target_total_saving_pct),
                "optimization_mode": selected_optimization_mode,
                "num_workflows": int(num_workflows),
            }
            runtime_state = {"status": "starting", "started_at": None, "finished_at": None, "error": None}
            _write_snapshot(snapshot_path, _build_empty_snapshot(config=config, status="starting"))
            runner_thread = threading.Thread(
                target=_run_optimizer_in_thread,
                args=(snapshot_path, config, runtime_state, api_key.strip()),
                daemon=True,
            )
            page_state["snapshot_path"] = snapshot_path
            page_state["runner_thread"] = runner_thread
            page_state["runtime_state"] = runtime_state
            page_state["selected_workflow"] = "workflow_1"
            runner_thread.start()
            st.rerun()

    if snapshot.get("error"):
        _render_notice(f"运行失败：{snapshot['error']}", kind="error")

    workflow_keys = _visible_workflow_ids(snapshot)
    if not workflow_keys:
        st.markdown("### 工作流总览")
        _render_notice("点击上方按钮后，页面会实时显示每条工作流的推理过程、修改摘要、进度和能耗曲线。")
        return

    view_options = list(workflow_keys) + ["summary"]

    if status in {"finished", "error"}:
        finish_marker = snapshot.get("finished_at") or status
        if page_state.get("auto_summary_marker") != finish_marker:
            page_state["selected_view"] = "summary"
            page_state["auto_summary_marker"] = finish_marker

    if page_state.get("selected_view") not in view_options:
        page_state["selected_view"] = workflow_keys[0]

    overview_title_col, summary_nav_col = st.columns([4, 1], gap="small", vertical_alignment="bottom")
    with overview_title_col:
        st.markdown("### 工作流总览")
    with summary_nav_col:
        summary_is_active = page_state.get("selected_view") == "summary"
        st.button(
            "▶ 汇总" if summary_is_active else "汇总",
            key="view_nav_summary",
            width="stretch",
            on_click=_on_view_nav_click,
            args=("summary", workflow_keys[0]),
        )

    _render_workflow_overview(snapshot, selected_view=str(page_state.get("selected_view")))

    # ── 缓存预热 ────────────────────────────────────────────────────────────
    # 每次刷新都以精简格式预先计算汇总图（仅数值字段，哈希极快），
    # 确保用户首次点击 "汇总" 标签时直接命中缓存，零延迟。
    _wf_map_prewarm = snapshot.get("workflows") or {}
    has_prewarm_data = any((_wf_map_prewarm.get(_wf_id, {}).get("iteration_history") or []) for _wf_id in workflow_keys)
    if has_prewarm_data:
        _prewarm_curve_input = {
            _wf_id: {"iteration_history": [
                {
                    "iteration": _it.get("iteration", 0),
                    "metrics": {
                        "total_cooling_kwh": float((_it.get("metrics") or {}).get("total_cooling_kwh", 0) or 0),
                        "total_heating_kwh": float((_it.get("metrics") or {}).get("total_heating_kwh", 0) or 0),
                    },
                }
                for _it in _wf_map_prewarm.get(_wf_id, {}).get("iteration_history", [])
            ]}
            for _wf_id in workflow_keys
        }
        _build_all_workflows_progressive_curve(_prewarm_curve_input)
    # ────────────────────────────────────────────────────────────────────────

    if page_state.get("selected_view") == "summary":
        _render_summary_page(snapshot, running=running)
        return

    # 仅当明确不是汇总页面时，才进入工作流页面逻辑
    if page_state.get("selected_view") == "summary":
        # 这是一个双重检查，防止任何情况下工作流代码被执行
        return

    selected_workflow = str(page_state.get("selected_view"))
    if selected_workflow not in workflow_keys:
        selected_workflow = workflow_keys[0]
        page_state["selected_view"] = selected_workflow
    workflow_snapshot = (snapshot.get("workflows") or {}).get(selected_workflow, {}) or {}
    plot_dir = str(snapshot.get("config", {}).get("plot_dir") or "")

    st.subheader(f"当前查看：{selected_workflow}")
    round_text = f"第 {workflow_snapshot.get('current_iteration', 0)} 轮（最大 {workflow_snapshot.get('max_iterations', 0)} 轮）"
    st.markdown(f"<div class='progress-round-label'>{html.escape(round_text)}</div>", unsafe_allow_html=True)
    st.progress(min(max(float(workflow_snapshot.get("progress", 0.0) or 0.0), 0.0), 1.0))

    _render_runtime_hint(status, workflow_snapshot)

    reasoning_history = workflow_snapshot.get("reasoning_history", []) or []
    summary_history = workflow_snapshot.get("summary_history", []) or []
    plan_metrics_history = workflow_snapshot.get("plan_metrics_history", []) or []
    round_stats_history = workflow_snapshot.get("round_stats_history", []) or []
    parameter_details_history = workflow_snapshot.get("parameter_details_history", []) or []
    baseline_log_history = workflow_snapshot.get("baseline_log_history", []) or []
    history_iterations = sorted(
        {
            int(item.get("iteration", 0) or 0)
            for item in reasoning_history + summary_history + plan_metrics_history + round_stats_history + parameter_details_history + baseline_log_history
            if int(item.get("iteration", 0) or 0) >= 0
        }
    )

    if not history_iterations:
        history_iterations = sorted({int(item.get("iteration", 0) or 0) for item in workflow_snapshot.get("iteration_history", []) if int(item.get("iteration", 0) or 0) >= 0})

    selected_iteration = 0
    if history_iterations:
        iteration_key = f"iter_pick_{selected_workflow}"
        if iteration_key not in st.session_state or int(st.session_state[iteration_key]) not in history_iterations:
            st.session_state[iteration_key] = history_iterations[-1]

        selected_iteration = _render_iteration_buttons(
            selected_workflow,
            workflow_snapshot,
            int(st.session_state.get(iteration_key, history_iterations[-1])),
        )
        if selected_iteration not in history_iterations:
            selected_iteration = history_iterations[-1]
            st.session_state[iteration_key] = selected_iteration

        selected_reasoning = _pick_iteration_payload(reasoning_history, int(selected_iteration))
        selected_summary = _pick_iteration_payload(summary_history, int(selected_iteration))
        selected_plan_metrics = _pick_iteration_payload(plan_metrics_history, int(selected_iteration))
        selected_round_stats = _pick_iteration_payload(round_stats_history, int(selected_iteration))
        selected_baseline_log = _pick_iteration_payload(baseline_log_history, int(selected_iteration))
    else:
        selected_reasoning = workflow_snapshot.get("latest_reasoning")
        selected_summary = workflow_snapshot.get("latest_summary")
        selected_plan_metrics = workflow_snapshot.get("latest_plan_metrics")
        selected_round_stats = workflow_snapshot.get("latest_round_stats")
        selected_baseline_log = workflow_snapshot.get("baseline_log")

    if int(selected_iteration or 0) == 0:
        _render_baseline_panel({"baseline_log": selected_baseline_log})
    else:
        _render_text_panel("LLM推理过程", selected_reasoning, "等待当前工作流产出最终采用的 LLM 推理过程。", numbered=True)
        _render_text_panel(
            "修改摘要",
            selected_summary,
            "等待当前工作流产出成功执行后的修改摘要。",
            normalize_log_lines=True,
        )
        metrics_left, metrics_right = st.columns(2)
        with metrics_left:
            _render_plan_metrics_panel(selected_plan_metrics)
        with metrics_right:
            _render_round_stats_panel(selected_round_stats)

    iteration_history = workflow_snapshot.get("iteration_history", []) or []
    dataframe = _build_metrics_dataframe(iteration_history)

    st.markdown("### 实时可视化曲线")
    progressive_chart = _build_progressive_curve(dataframe, selected_workflow)
    if progressive_chart is not None:
        st.markdown(
            f"""
            <div class='chart-shell-header'>
                <div></div>
                <div class='chart-shell-title'>{html.escape(selected_workflow)} 冷暖能耗迭代曲线</div>
                <div class='chart-shell-legend'>
                    <span class='chart-shell-legend-item'><span class='chart-shell-legend-line chart-shell-legend-cooling'></span>制冷能耗</span>
                    <span class='chart-shell-legend-item'><span class='chart-shell-legend-line chart-shell-legend-heating'></span>供暖能耗</span>
                </div>
            </div>
            """,
            unsafe_allow_html=True,
        )
        st.altair_chart(progressive_chart, width='stretch')
    elif running:
        _render_notice("正在准备曲线图数据，生成后会自动显示完整图像。")
    else:
        _render_notice("尚未开始运行，启动后将在此显示实时曲线。")

    st.markdown("### 总建筑能耗变化曲线")
    total_energy_chart = _build_total_energy_curve(dataframe, selected_workflow)
    if total_energy_chart is not None:
        st.markdown(
            f"""
            <div class='chart-shell-header'>
                <div></div>
                <div class='chart-shell-title'>{html.escape(selected_workflow)} 总建筑能耗迭代曲线</div>
                <div class='chart-shell-legend'>
                    <span class='chart-shell-legend-item'><span class='chart-shell-legend-line' style='border-top: 3px solid #2A9D8F;'></span>总建筑能耗</span>
                </div>
            </div>
            """,
            unsafe_allow_html=True,
        )
        st.altair_chart(total_energy_chart, width='stretch')
    elif running:
        _render_notice("正在准备总建筑能耗曲线数据，生成后会自动显示完整图像。")
    else:
        _render_notice("尚未开始运行，启动后将在此显示总建筑能耗曲线。")

    _export_workflow_curve_images(plot_dir, selected_workflow, dataframe)

    st.markdown("### 各项能耗指标与节能变化")
    if dataframe.empty:
        _render_notice("第一轮模拟完成后，这里会自动出现四个核心指标数据。")
    else:
        selected_rows = dataframe[dataframe["轮次"] == int(selected_iteration or 0)]
        current_row = selected_rows.iloc[-1] if not selected_rows.empty else dataframe.iloc[-1]
        best_iteration = _pick_best_iteration(workflow_snapshot)
        metric_1, metric_2, metric_3, metric_4 = st.columns(4)
        with metric_1:
            _render_metric_card("总建筑能耗(kWh)", f"{current_row['总建筑能耗(kWh)']:.2f}", f"{current_row['总建筑能耗节能幅度(%)']:+.2f}%")
        with metric_2:
            _render_metric_card("EUI(kWh/m²)", f"{current_row['EUI(kWh/m²)']:.2f}", f"{current_row['EUI节能幅度(%)']:+.2f}%")
        with metric_3:
            _render_metric_card("制冷能耗(kWh/m²)", f"{current_row['制冷能耗(kWh/m²)']:.2f}", f"{current_row['制冷节能幅度(%)']:+.2f}%")
        with metric_4:
            _render_metric_card("供暖能耗(kWh/m²)", f"{current_row['供暖能耗(kWh/m²)']:.2f}", f"{current_row['供暖节能幅度(%)']:+.2f}%")

        display_df = dataframe.copy()
        display_df["总建筑能耗(含节能幅度)"] = display_df.apply(lambda row: f"{row['总建筑能耗(kWh)']:.2f} ({row['总建筑能耗节能幅度(%)']:+.2f}%)", axis=1)
        display_df["EUI(含节能幅度)"] = display_df.apply(lambda row: f"{row['EUI(kWh/m²)']:.2f} ({row['EUI节能幅度(%)']:+.2f}%)", axis=1)
        display_df["制冷能耗(含节能幅度)"] = display_df.apply(lambda row: f"{row['制冷能耗(kWh/m²)']:.2f} ({row['制冷节能幅度(%)']:+.2f}%)", axis=1)
        display_df["供暖能耗(含节能幅度)"] = display_df.apply(lambda row: f"{row['供暖能耗(kWh/m²)']:.2f} ({row['供暖节能幅度(%)']:+.2f}%)", axis=1)
        display_df["最优迭代标识"] = display_df["轮次"].apply(lambda value: "✅" if int(value) == int(best_iteration) else "")
        display_df = display_df[
            [
                "轮次",
                "总建筑能耗(含节能幅度)",
                "EUI(含节能幅度)",
                "制冷能耗(含节能幅度)",
                "供暖能耗(含节能幅度)",
                "最优迭代标识",
            ]
        ]
        number_columns = [column for column in display_df.columns if column != "轮次"]
        if number_columns:
            for column in number_columns:
                if pd.api.types.is_numeric_dtype(display_df[column]):
                    display_df[column] = display_df[column].round(4)
        display_df = _stringify_dataframe(display_df)
        _render_html_table(display_df)

    _render_workflow_best_section(selected_workflow, workflow_snapshot, keep_total_summary_block=False)

    if running:
        time.sleep(AUTO_REFRESH_SECONDS)
        st.rerun()

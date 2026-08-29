"""Streamlit Web module extracted from the original UI."""
from __future__ import annotations

import time

import streamlit as st

from eneragent.config import AUTO_REFRESH_SECONDS
from .snapshot import _read_snapshot

__all__ = ['_init_page_state', '_on_view_nav_click', '_on_mode_button_click', '_install_summary_finish_watcher']

def _init_page_state() -> None:
    if "web_ui_state" not in st.session_state:
        st.session_state["web_ui_state"] = {
            "snapshot_path": None,
            "snapshot_cache": None,
            "runner_thread": None,
            "selected_workflow": "workflow_1",
            "selected_view": "workflow_1",
            "runtime_state": None,
            "uploaded_idf": None,
            "uploaded_api": None,
            "last_ui_action_ts": 0.0,
            "auto_summary_marker": None,
            "summary_live_marker": None,
            "summary_last_rerun_ts": 0.0,
        }

def _on_view_nav_click(view_name: str, default_workflow: str) -> None:
    page_state = st.session_state.get("web_ui_state")
    if not isinstance(page_state, dict):
        return
    page_state["selected_view"] = view_name
    if view_name != "summary":
        page_state["selected_workflow"] = view_name
    else:
        page_state["selected_workflow"] = page_state.get("selected_workflow", default_workflow)
    page_state["last_ui_action_ts"] = time.time()

def _on_mode_button_click(mode_name: str) -> None:
    st.session_state["cfg_optimization_mode"] = mode_name

def _install_summary_finish_watcher(snapshot_path: str | None, selected_view: str, running: bool) -> None:
    """When user stays on summary, refresh only when snapshot changes.

    - While running/starting: rerun only if snapshot updated_at changed, so top overview
      can keep progressing without forcing constant reruns.
    - When finished/error: trigger one final rerun to render complete summary content.
    """
    if not snapshot_path or selected_view != "summary" or not running:
        return

    # 不再使用 st.fragment(run_every=...)，避免全量 rerun 后旧 fragment 定时回调报错：
    # "The fragment with id ... does not exist anymore"。
    state = st.session_state.get("web_ui_state")
    if not isinstance(state, dict):
        return

    latest_snapshot = _read_snapshot(snapshot_path, fallback=state.get("snapshot_cache"))
    state["snapshot_cache"] = latest_snapshot
    latest_status = str(latest_snapshot.get("status", "idle") or "idle")

    if latest_status in {"running", "starting"}:
        live_marker = latest_snapshot.get("updated_at") or latest_status
        if state.get("summary_live_marker") != live_marker:
            state["summary_live_marker"] = live_marker

        now_ts = time.time()
        last_rerun_ts = state.get("summary_last_rerun_ts", 0.0) or 0.0
        interval = max(float(AUTO_REFRESH_SECONDS), 0.8)
        if now_ts - last_rerun_ts >= interval:
            state["summary_last_rerun_ts"] = now_ts
            time.sleep(0.05)
            st.rerun()
        return

    if latest_status in {"finished", "error"}:
        finish_marker = latest_snapshot.get("finished_at") or latest_status
        if state.get("auto_summary_marker") == finish_marker:
            return

        state["selected_view"] = "summary"
        state["auto_summary_marker"] = finish_marker
        st.rerun()

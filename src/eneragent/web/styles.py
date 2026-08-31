"""Streamlit presentation styles for the web dashboard."""
from __future__ import annotations

import streamlit as st


__all__ = ["_render_style"]


def _render_style() -> None:
    st.markdown(
        """
        <style>
        :root {
            --font-sans: sans-serif;
            --bg: #f6f7f8;
            --surface: #ffffff;
            --surface-muted: #f8fafb;
            --border: #dde3e7;
            --border-strong: #cbd4da;
            --text: #26343b;
            --text-muted: #69777e;
            --accent: #39758a;
            --accent-hover: #2f6578;
            --accent-soft: #edf5f7;
            --success: #3f7b68;
            --success-soft: #edf6f2;
            --warning: #9a6d32;
            --warning-soft: #faf4e9;
            --danger: #a64b4b;
            --danger-soft: #fbefef;
            --radius: 8px;
        }

        html, body, .stApp, .stApp *,
        [data-baseweb="popover"] *, [data-baseweb="menu"] *, [role="listbox"] * {
            font-family: var(--font-sans) !important;
        }

        .stApp [data-testid="stIconMaterial"],
        .stApp [data-testid="stIconMaterial"] * {
            font-family: "Material Symbols Rounded", "Material Symbols Outlined" !important;
        }

        .stApp {
            background: var(--bg);
            color: var(--text);
            font-size: 14px;
            font-weight: 400;
            line-height: 1.5;
        }

        [data-testid="stHeader"] { background: transparent; }
        [data-testid="stToolbar"], #MainMenu, footer { display: none !important; }

        .stale-element, [data-testid="staleElement"], .stApp [data-stale="true"] {
            opacity: 1 !important;
            filter: none !important;
        }

        .block-container {
            max-width: 100%;
            padding: 1.25rem 2rem 2.5rem !important;
        }

        [data-testid="stVerticalBlock"] { gap: 0.65rem; }

        h1, h2, h3, h4, h5, h6,
        .stMarkdown h1, .stMarkdown h2, .stMarkdown h3 {
            color: var(--text);
            letter-spacing: -0.01em;
        }

        h1, .stMarkdown h1 {
            margin: 0 0 0.5rem !important;
            font-size: 2rem !important;
            font-weight: 600 !important;
            line-height: 1.15 !important;
        }

        h2, .stMarkdown h2 {
            margin: 0.8rem 0 0.3rem !important;
            font-size: 1.35rem !important;
            font-weight: 600 !important;
            line-height: 1.25 !important;
        }

        h3, .stMarkdown h3 {
            margin: 0 0 0.25rem !important;
            font-size: 1.05rem !important;
            font-weight: 600 !important;
            line-height: 1.3 !important;
        }

        h4, .stMarkdown h4 { font-size: 0.95rem !important; font-weight: 500 !important; }
        p, .stMarkdown p { margin-bottom: 0.4rem; }

        [data-testid="stCaptionContainer"], [data-testid="stCaptionContainer"] * {
            color: var(--text-muted) !important;
            font-size: 12px !important;
            font-weight: 400 !important;
        }

        [data-testid="stVerticalBlockBorderWrapper"] {
            background: var(--surface);
            border-color: var(--border) !important;
            border-radius: var(--radius) !important;
            box-shadow: 0 1px 2px rgba(22, 35, 42, 0.03);
        }

        div[data-testid="stHorizontalBlock"]:has(.st-key-upload_config_card) {
            align-items: stretch;
        }

        div[data-testid="stHorizontalBlock"]:has(.st-key-upload_config_card)
        > div[data-testid="stColumn"] {
            display: flex;
        }

        .st-key-upload_config_card,
        .st-key-optimization_config_card,
        .st-key-upload_config_card [data-testid="stVerticalBlockBorderWrapper"],
        .st-key-optimization_config_card [data-testid="stVerticalBlockBorderWrapper"] {
            width: 100%;
            height: 100%;
            box-sizing: border-box;
        }

        [data-testid="stWidgetLabel"], [data-testid="stWidgetLabel"] *,
        div[data-testid="stFileUploader"] label,
        div[data-testid="stNumberInput"] label,
        div[data-testid="stSlider"] label,
        div[data-testid="stRadio"] label {
            color: var(--text) !important;
            font-size: 13px !important;
            font-weight: 500 !important;
        }

        .inline-control-label {
            color: var(--text);
            font-size: 13px;
            font-weight: 500;
            line-height: 1.3;
            white-space: nowrap;
        }

        [data-testid="stFileUploaderDropzone"] {
            height: 52px !important;
            min-height: 52px !important;
            max-height: 52px !important;
            padding: 0.35rem 0.6rem !important;
            background: var(--surface-muted) !important;
            border: 1px dashed var(--border-strong) !important;
            border-radius: var(--radius) !important;
            overflow: hidden !important;
        }

        [data-testid="stFileUploaderDropzone"] > div {
            width: 100%;
            gap: 0.4rem !important;
            align-items: center !important;
            flex-wrap: nowrap !important;
            overflow: hidden !important;
        }

        [data-testid="stFileUploaderDropzone"] p,
        [data-testid="stFileUploaderDropzone"] span,
        [data-testid="stFileUploaderDropzone"] small {
            color: var(--text-muted) !important;
            font-size: 12px !important;
            font-weight: 400 !important;
            line-height: 1.2 !important;
            white-space: nowrap !important;
            overflow: hidden !important;
            text-overflow: ellipsis !important;
        }

        [data-testid="stFileUploaderDropzone"] svg {
            width: 20px !important;
            height: 20px !important;
            color: var(--text-muted) !important;
            flex: 0 0 auto !important;
        }

        [data-testid="stFileUploaderDropzone"] button {
            flex: 0 0 auto !important;
            white-space: nowrap !important;
        }

        .stButton button, div[data-testid="stButton"] button,
        [data-testid="stFileUploaderDropzone"] button,
        [data-testid="stPopover"] > button {
            min-height: 36px !important;
            padding: 0.35rem 0.75rem !important;
            background: var(--surface) !important;
            border: 1px solid var(--border-strong) !important;
            border-radius: var(--radius) !important;
            box-shadow: none !important;
            color: var(--text) !important;
            font-size: 13px !important;
            font-weight: 500 !important;
            transition: background-color 120ms ease, border-color 120ms ease !important;
        }

        .stButton button:hover, div[data-testid="stButton"] button:hover,
        [data-testid="stFileUploaderDropzone"] button:hover,
        [data-testid="stPopover"] > button:hover {
            background: var(--accent-soft) !important;
            border-color: var(--accent) !important;
            color: var(--accent-hover) !important;
        }

        .stButton button:focus, div[data-testid="stButton"] button:focus,
        [data-testid="stPopover"] > button:focus {
            box-shadow: 0 0 0 2px rgba(57, 117, 138, 0.14) !important;
        }

        .stButton button[kind="primary"], div[data-testid="stButton"] button[kind="primary"] {
            background: var(--accent) !important;
            border-color: var(--accent) !important;
            color: #ffffff !important;
        }

        .stButton button[kind="primary"] *, div[data-testid="stButton"] button[kind="primary"] * {
            color: #ffffff !important;
        }

        .stButton button[kind="primary"]:hover,
        div[data-testid="stButton"] button[kind="primary"]:hover {
            background: var(--accent-hover) !important;
            border-color: var(--accent-hover) !important;
        }

        .stButton button:disabled, div[data-testid="stButton"] button:disabled {
            background: #eef1f3 !important;
            border-color: var(--border) !important;
            color: #97a2a8 !important;
            opacity: 1 !important;
        }

        div[data-testid="stNumberInput"] [data-baseweb="input"],
        div[data-testid="stTextInput"] [data-baseweb="input"],
        div[data-testid="stSelectbox"] [data-baseweb="select"] > div {
            min-height: 36px !important;
            background: var(--surface) !important;
            border-color: var(--border-strong) !important;
            border-radius: var(--radius) !important;
            box-shadow: none !important;
        }

        div[data-testid="stNumberInput"] input, div[data-testid="stTextInput"] input {
            color: var(--text) !important;
            font-size: 13px !important;
            font-weight: 400 !important;
        }

        div[data-testid="stNumberInput"] button,
        div[data-testid="stNumberInput"] [role="button"] {
            background: transparent !important;
            border: 0 !important;
            color: var(--text-muted) !important;
            box-shadow: none !important;
        }

        div[data-testid="stSlider"] { padding: 0.1rem 0 0.25rem; }
        div[data-testid="stSlider"] [role="slider"] {
            background: var(--surface) !important;
            border: 2px solid var(--accent) !important;
            box-shadow: none !important;
        }
        div[data-testid="stSlider"] [data-testid="stThumbValue"] {
            color: var(--accent-hover) !important;
            font-size: 12px !important;
            font-weight: 500 !important;
        }

        div[data-testid="stRadio"] [role="radiogroup"] { gap: 0.4rem; }
        [data-baseweb="popover"] {
            background: var(--surface) !important;
            border: 1px solid var(--border) !important;
            border-radius: var(--radius) !important;
            box-shadow: 0 8px 24px rgba(25, 40, 48, 0.08) !important;
        }

        .config-section-label {
            margin: 0.25rem 0 0.3rem;
            color: var(--text-muted);
            font-size: 12px;
            font-weight: 500;
            letter-spacing: 0.02em;
        }

        .weather-caption-chip, .progress-round-label {
            display: flex;
            min-height: 36px;
            align-items: center;
            color: var(--text-muted);
            font-size: 12px;
            font-weight: 400;
        }

        [data-testid="stProgress"] > div > div {
            height: 6px !important;
            background: var(--accent) !important;
            border-radius: 99px !important;
        }

        .metric-card {
            box-sizing: border-box;
            min-height: 84px;
            margin-bottom: 0.65rem;
            padding: 0.85rem 1rem;
            background: var(--surface);
            border: 1px solid var(--border);
            border-radius: var(--radius);
        }
        .metric-card-title { color: var(--text-muted); font-size: 12px; font-weight: 500; }
        .metric-card-value {
            margin-top: 0.25rem;
            color: var(--text);
            font-size: 1.45rem;
            font-weight: 600;
            line-height: 1.2;
        }
        .metric-card-delta { margin-top: 0.25rem; font-size: 12px; font-weight: 500; }
        .metric-card-delta.pos { color: var(--success); }
        .metric-card-delta.neg { color: var(--danger); }
        .metric-card-delta.neutral { color: var(--text-muted); }

        .workflow-card-body {
            color: var(--text-muted);
            font-size: 12px;
            line-height: 1.55;
        }
        .workflow-card-body strong { color: var(--text); font-size: 14px; font-weight: 600; }

        .workflow-status-badge, .status-pill {
            display: inline-flex;
            align-items: center;
            padding: 0.18rem 0.45rem;
            border-radius: 99px;
            font-size: 11px;
            font-weight: 500;
        }
        .badge-idle, .status-pill.pending { background: #f0f2f3; color: var(--text-muted); }
        .badge-running { background: var(--accent-soft); color: var(--accent-hover); }
        .badge-finished, .status-pill.done { background: var(--success-soft); color: var(--success); }
        .badge-stopped { background: var(--warning-soft); color: var(--warning); }
        .status-pill + .status-pill { margin-left: 0.4rem; }

        .glass {
            padding: 0.8rem 0.9rem;
            background: var(--surface);
            border: 1px solid var(--border);
            border-radius: var(--radius);
            color: var(--text);
            font-size: 13px;
            font-weight: 400;
        }
        .scroll-block { max-height: 420px; overflow: auto; }
        .mono-block, .mono-log-block, .mono-log-line {
            margin: 0;
            color: var(--text);
            font-family: var(--font-sans) !important;
            font-size: 12px;
            font-weight: 400;
            line-height: 1.55;
            white-space: pre-wrap;
            word-break: break-word;
        }
        .mono-log-line-blank { min-height: 0.7rem; }
        .metrics-bold-block { font-weight: 500; }

        .metric-box {
            display: inline-flex;
            min-width: 150px;
            flex-direction: column;
            gap: 0.15rem;
            margin-right: 1.5rem;
        }
        .metric-box-title { color: var(--text-muted); font-size: 12px; font-weight: 400; }
        .metric-box-value { color: var(--text); font-size: 1.25rem; font-weight: 600; }
        .workflow-best-summary { line-height: 1.7; }
        .workflow-best-summary strong { font-weight: 600; }

        .best-workflow-banner {
            margin: 0.75rem 0;
            padding: 0.65rem 0.85rem;
            background: var(--success-soft);
            border: 1px solid #cfe3da;
            border-radius: var(--radius);
            color: var(--success);
            font-size: 13px;
            font-weight: 500;
        }

        .notice-banner {
            margin: 0.5rem 0;
            padding: 0.6rem 0.8rem;
            border: 1px solid;
            border-radius: var(--radius);
            font-size: 13px;
            font-weight: 400;
        }
        .notice-info { background: var(--accent-soft); border-color: #cfe1e7; color: var(--accent-hover); }
        .notice-error { background: var(--danger-soft); border-color: #edcccc; color: var(--danger); }

        .chart-shell-header {
            display: grid;
            grid-template-columns: 1fr auto 1fr;
            align-items: center;
            gap: 0.75rem;
            margin: 0.6rem 0 0.2rem;
        }
        .chart-shell-title {
            grid-column: 2;
            color: var(--text);
            font-size: 15px;
            font-weight: 500;
            text-align: center;
        }
        .chart-shell-legend, .chart-shell-legend-row {
            display: flex;
            align-items: center;
            gap: 0.75rem;
            color: var(--text-muted);
            font-size: 11px;
            font-weight: 400;
        }
        .chart-shell-legend { grid-column: 3; justify-self: end; }
        .chart-shell-legend-stack { display: flex; flex-direction: column; gap: 0.3rem; }
        .chart-shell-legend-item {
            display: inline-flex;
            align-items: center;
            gap: 0.3rem;
            white-space: nowrap;
        }
        .chart-shell-legend-swatch { width: 9px; height: 9px; border-radius: 2px; }
        .chart-shell-legend-line { width: 20px; border-top: 2px solid currentColor; }
        .chart-shell-legend-cooling { color: #39758a; }
        .chart-shell-legend-heating { color: #b47747; }

        .table-wrap {
            width: 100%;
            overflow-x: auto;
            background: var(--surface);
            border: 1px solid var(--border);
            border-radius: var(--radius);
        }
        .custom-html-table {
            width: 100%;
            border-collapse: collapse;
            color: var(--text);
            font-size: 12px;
        }
        .custom-html-table th, .custom-html-table td {
            padding: 0.6rem 0.7rem;
            border-bottom: 1px solid var(--border);
            text-align: left;
            vertical-align: top;
        }
        .custom-html-table th {
            background: var(--surface-muted);
            color: var(--text-muted);
            font-weight: 500;
            white-space: nowrap;
        }
        .custom-html-table td { font-weight: 400; }
        .custom-html-table tr:last-child td { border-bottom: 0; }

        div[data-testid="stDataFrame"], div[data-testid="stTable"] {
            border: 1px solid var(--border);
            border-radius: var(--radius);
            overflow: hidden;
        }
        div[data-testid="stDataFrame"] [role="columnheader"],
        div[data-testid="stDataFrame"] [role="gridcell"] {
            color: var(--text) !important;
            font-size: 12px !important;
            font-weight: 400 !important;
        }
        div[data-testid="stDataFrame"] [role="columnheader"] {
            background: var(--surface-muted) !important;
            color: var(--text-muted) !important;
            font-weight: 500 !important;
        }

        ::-webkit-scrollbar { width: 8px; height: 8px; }
        ::-webkit-scrollbar-thumb {
            background: #c6d0d5;
            border: 2px solid transparent;
            border-radius: 99px;
            background-clip: padding-box;
        }
        ::-webkit-scrollbar-track { background: transparent; }

        @media (max-width: 900px) {
            .block-container { padding: 0.9rem 0.85rem 1.5rem !important; }
            .st-key-upload_config_card,
            .st-key-optimization_config_card,
            .st-key-upload_config_card [data-testid="stVerticalBlockBorderWrapper"],
            .st-key-optimization_config_card [data-testid="stVerticalBlockBorderWrapper"] {
                height: auto;
            }
            .chart-shell-header { grid-template-columns: 1fr; }
            .chart-shell-title, .chart-shell-legend {
                grid-column: 1;
                justify-self: start;
                text-align: left;
            }
        }
        </style>
        """,
        unsafe_allow_html=True,
    )

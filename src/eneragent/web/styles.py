"""Streamlit Web module extracted from the original UI."""
from __future__ import annotations


import streamlit as st
import streamlit.components.v1 as components


__all__ = ['_render_style', '_render_number_input_focus_fix']

def _render_style() -> None:
    st.markdown(
        """
        <style>
        @import url('https://fonts.googleapis.com/css2?family=Noto+Sans+SC:wght@400;500;700&display=swap');
        :root {
            --web-text-font: 'Times New Roman', 'Noto Sans SC', serif;
        }
        .stApp {
            background:
                radial-gradient(920px 380px at 0% 0%, rgba(127, 203, 190, 0.24), rgba(127, 203, 190, 0) 60%),
                radial-gradient(820px 420px at 100% 0%, rgba(255, 183, 128, 0.22), rgba(255, 183, 128, 0) 60%),
                linear-gradient(180deg, #F7F5F0 0%, #EFE8DB 100%);
            color: #2C3A3F;
            font-family: var(--web-text-font);
            line-height: 1.55;
        }
        /* Times New Roman handles Latin text; Chinese characters fall back to Noto Sans SC. */
        .stApp *,
        [data-baseweb="popover"] *,
        [data-baseweb="menu"] *,
        [role="listbox"] * {
            font-family: var(--web-text-font) !important;
        }
        /* Preserve Streamlit's icon glyph font after applying the global text font. */
        .stApp [data-testid="stIconMaterial"],
        .stApp [data-testid="stIconMaterial"] * {
            font-family: 'Material Symbols Rounded', 'Material Symbols Outlined' !important;
        }
        /* Keep rerun updates visually stable: disable Streamlit stale-element dimming. */
        .stale-element,
        [data-testid="staleElement"] {
            opacity: 1 !important;
            filter: none !important;
        }
        .stApp [data-stale="true"],
        .stApp [class*="stale"],
        .stApp [class*="Stale"] {
            opacity: 1 !important;
            filter: none !important;
        }
        /* Disable mount/fade transitions that become obvious on heavy sections. */
        .stApp [data-testid="stVerticalBlock"],
        .stApp [data-testid="element-container"],
        .stApp [data-testid="stMarkdownContainer"],
        .stApp [data-testid="stDataFrame"],
        .stApp [data-testid="stVegaLiteChart"],
        .stApp [data-testid="stTable"] {
            transition: none !important;
            animation: none !important;
        }
        html, body {
            margin: 0 !important;
            padding: 0 !important;
        }
        header[data-testid="stHeader"] {
            display: none !important;
            background: transparent !important;
            border-bottom: none !important;
            box-shadow: none !important;
        }
        /* Keep helper iframe from intercepting clicks/wheel in any viewport region. */
        [data-testid="stIFrame"] iframe,
        iframe[title="st.iframe"] {
            pointer-events: none !important;
        }
        div[data-testid="stToolbar"] {
            background: transparent !important;
        }
        [data-testid="stToolbar"] button,
        [data-testid="stToolbar"] a,
        [data-testid="stToolbar"] [role="button"],
        [data-testid="stStatusWidget"] button,
        [data-testid="stStatusWidget"] [role="button"] {
            color: #000000 !important;
            font-size: 15px !important;
            font-weight: 700 !important;
        }
        [data-testid="stToolbar"] button span,
        [data-testid="stToolbar"] a span,
        [data-testid="stToolbar"] [role="button"] span,
        [data-testid="stStatusWidget"] button span,
        [data-testid="stStatusWidget"] [role="button"] span {
            color: #000000 !important;
            font-size: 15px !important;
            font-weight: 700 !important;
        }
        [data-testid="stStatusWidget"] svg,
        [data-testid="stStatusWidget"] img {
            filter: brightness(0.42) contrast(1.12);
        }
        .stApp :lang(zh),
        .stApp [lang="zh"],
        .stApp h1,
        .stApp h2,
        .stApp h3,
        .stApp h4,
        .stApp h5,
        .stApp h6 {
            font-family: var(--web-text-font);
        }
        .stMarkdown p, .stCaption, label, .stRadio label, .stSelectbox label, .stFileUploader label {
            color: #2C3A3F !important;
        }
        .stCaption {
            font-size: 16px !important;
            font-weight: 700 !important;
        }
        [data-testid="stCaptionContainer"],
        [data-testid="stCaptionContainer"] p,
        [data-testid="stCaptionContainer"] span {
            font-size: 16px !important;
            font-weight: 700 !important;
            color: #2C3A3F !important;
        }
        div[data-testid="stExpander"] {
            background: rgba(255, 255, 255, 0.88);
            border: 1px solid rgba(52, 103, 115, 0.16);
            border-radius: 12px;
        }
        div[data-testid="stExpander"] summary,
        div[data-testid="stExpander"] summary * {
            color: #1F3942 !important;
            background: transparent !important;
            font-size: 21px !important;
            font-weight: 700 !important;
        }
        div[data-testid="stExpanderDetails"] {
            background: rgba(255, 255, 255, 0.92) !important;
            color: #2C3A3F !important;
        }
        div[data-testid="stFileUploader"] label,
        div[data-testid="stNumberInput"] label,
        div[data-testid="stTextInput"] label,
        div[data-testid="stSelectbox"] label,
        div[data-testid="stRadio"] label,
        div[data-testid="stCheckbox"] label {
            font-size: 18px !important;
            font-weight: 700 !important;
        }
        [data-testid="stWidgetLabel"],
        [data-testid="stWidgetLabel"] *,
        [data-testid="stFileUploader"] [data-testid="stWidgetLabel"],
        [data-testid="stNumberInput"] [data-testid="stWidgetLabel"] {
            font-size: 18px !important;
            font-weight: 700 !important;
            color: #1F3942 !important;
        }
        div[data-testid="stFileUploaderDropzone"] {
            background: #F6F1E4 !important;
            border: 1px dashed #A38A5A !important;
        }
        div[data-testid="stFileUploaderDropzone"] p,
        div[data-testid="stFileUploaderDropzone"] span,
        div[data-testid="stFileUploaderDropzone"] small,
        div[data-testid="stFileUploaderDropzone"] label {
            color: #2F2413 !important;
        }
        div[data-testid="stFileUploaderDropzone"] svg {
            fill: #2F2413 !important;
            color: #2F2413 !important;
        }
        div[data-testid="stFileUploader"] {
            background: rgba(255, 255, 255, 0.9) !important;
            border-radius: 12px;
        }
        /* NumberInput panel: same yellow style as workflow buttons. */
        div[data-testid="stNumberInput"] {
            background: #F6F3EC !important;
            border: 1px solid #C5B79A !important;
            border-radius: 12px !important;
            padding: 5px 7px !important;
            display: flex !important;
            align-items: center !important;
            gap: 4px !important;
            flex-wrap: nowrap !important;
        }
        div[data-testid="stNumberInput"] > div {
            background: transparent !important;
            border: none !important;
            box-shadow: none !important;
        }
        div[data-testid="stNumberInput"] * {
            background-color: transparent !important;
        }
        /* NumberInput: suppress sticky focus ring on +/- steppers after click. */
        div[data-testid="stNumberInput"] button,
        div[data-testid="stNumberInput"] button:focus,
        div[data-testid="stNumberInput"] button:focus-visible,
        div[data-testid="stNumberInput"] button:active,
        div[data-testid="stNumberInput"] [role="button"],
        div[data-testid="stNumberInput"] [role="button"]:focus,
        div[data-testid="stNumberInput"] [role="button"]:focus-visible,
        div[data-testid="stNumberInput"] [role="button"]:active {
            outline: none !important;
            box-shadow: none !important;
            border-color: #C5B79A !important;
        }
        div[data-testid="stNumberInput"] input,
        div[data-testid="stNumberInput"] input:focus,
        div[data-testid="stNumberInput"] input:focus-visible,
        div[data-testid="stNumberInput"] input:active {
            outline: none !important;
            box-shadow: none !important;
            border-color: #C5B79A !important;
        }
        div[data-testid="stNumberInput"] [data-baseweb="input"],
        div[data-testid="stNumberInput"] [data-baseweb="input"]:focus-within,
        div[data-testid="stNumberInput"] div:focus-within {
            outline: none !important;
            box-shadow: none !important;
            border-color: #C5B79A !important;
        }
        div[data-testid="stNumberInput"] [data-baseweb="input"] {
            background: transparent !important;
            border: none !important;
            border-radius: 12px !important;
            flex: 0 0 auto !important;
            width: 148px !important;
            min-width: 148px !important;
            max-width: 148px !important;
        }
        div[data-testid="stNumberInput"] [data-baseweb="input"] > div {
            background: transparent !important;
            border: none !important;
            box-shadow: none !important;
        }
        div[data-testid="stNumberInput"] [data-baseweb="input"] [class*="control"],
        div[data-testid="stNumberInput"] [data-baseweb="input"] [class*="Controls"],
        div[data-testid="stNumberInput"] [data-baseweb="input"] [class*="Stepper"],
        div[data-testid="stNumberInput"] [data-baseweb="input"] [class*="Adornment"] {
            background: #F6F3EC !important;
            border: none !important;
            box-shadow: none !important;
            gap: 0 !important;
            margin-left: -4px !important;
            padding-left: 0 !important;
        }
        div[data-testid="stNumberInput"] [data-baseweb="input"] input {
            background: transparent !important;
            color: #2C3A3F !important;
            -webkit-text-fill-color: #2C3A3F !important;
            font-weight: 800 !important;
            font-size: 18px !important;
            padding-right: 2px !important;
        }
        div[data-testid="stNumberInput"] [data-baseweb="input"] input:disabled,
        div[data-testid="stNumberInput"] input:disabled,
        div[data-testid="stNumberInput"] [disabled] {
            background: transparent !important;
            color: #2C3A3F !important;
            -webkit-text-fill-color: #2C3A3F !important;
            opacity: 1 !important;
        }
        div[data-testid="stNumberInput"] button,
        div[data-testid="stNumberInput"] [role="button"] {
            background: #F6F3EC !important;
            color: #2C3A3F !important;
            -webkit-text-fill-color: #2C3A3F !important;
            border-color: #C5B79A !important;
            margin-left: 0 !important;
            margin-right: 0 !important;
            padding-left: 1px !important;
            padding-right: 1px !important;
            font-weight: 800 !important;
            font-size: 18px !important;
        }
        div[data-testid="stNumberInput"] button:hover,
        div[data-testid="stNumberInput"] [role="button"]:hover {
            background: #EFE7D8 !important;
            border-color: #B8A784 !important;
        }
        div[data-testid="stFileUploader"] button,
        div[data-testid="stFileUploader"] [role="button"] {
            background: #F2E8D5 !important;
            border: 1px solid #9C7A40 !important;
            color: #2F2413 !important;
        }
        div[data-testid="stFileUploader"] button:hover,
        div[data-testid="stFileUploader"] [role="button"]:hover {
            background: #EAD8B8 !important;
            border-color: #7D5E2C !important;
            color: #20170C !important;
        }
        div[data-testid="stFileUploader"] [data-testid="stFileUploaderFile"] *,
        div[data-testid="stFileUploader"] [data-testid="stFileUploaderFileName"],
        div[data-testid="stFileUploader"] [data-testid="stFileUploaderFileName"] * {
            color: #111111 !important;
        }
        div[data-testid="stFileUploader"] [data-testid="stFileUploaderFile"] svg,
        div[data-testid="stFileUploader"] [data-testid="stFileUploaderFileName"] svg {
            fill: #111111 !important;
            color: #111111 !important;
        }
        .stButton button {
            background: #F6F3EC;
            border: 1px solid #C5B79A;
            color: #2C3A3F;
            border-radius: 12px;
            font-weight: 700;
            font-size: 17px;
        }
        div[data-testid="stButton"] button,
        div[data-testid="stButton"] button *,
        [data-testid^="stBaseButton-"] {
            font-size: 17px !important;
            font-weight: 700 !important;
        }
        .stButton button:hover {
            border-color: #6A8D92;
            color: #1E3D47;
            background: #EFE7D8;
        }
        .stButton button:disabled,
        .stButton button:disabled *,
        div[data-testid="stButton"] button:disabled,
        div[data-testid="stButton"] button:disabled * {
            color: #111111 !important;
            -webkit-text-fill-color: #111111 !important;
            opacity: 1 !important;
        }
        .stButton button[kind="primary"] {
            background: linear-gradient(135deg, #2D6A8E, #3E8CB5);
            color: #FFFFFF;
            border-color: #2D6A8E;
        }
        .metric-card {
            background: rgba(255, 255, 255, 0.78);
            border: 1px solid rgba(52, 103, 115, 0.18);
            border-radius: 12px;
            padding: 10px 12px;
            min-height: 118px;
        }
        .metric-card-title {
            font-size: 21px;
            font-weight: 800;
            color: #1E3D47;
            line-height: 1.25;
        }
        .metric-card-value {
            font-size: 33px;
            font-weight: 800;
            color: #2C3A3F;
            margin-top: 2px;
            line-height: 1.15;
        }
        .metric-card-delta {
            font-size: 20px;
            font-weight: 800;
            margin-top: 3px;
            color: #1F3942;
        }
        .metric-card-delta.pos {
            color: #1F8A4C;
            border-left: 4px solid #1F8A4C;
            padding-left: 8px;
        }
        .metric-card-delta.neg {
            color: #BE3D37;
            border-left: 4px solid #BE3D37;
            padding-left: 8px;
        }
        .metric-card-delta.neutral {
            color: #1F3942;
            border-left: 4px solid #6F8792;
            padding-left: 8px;
        }
        div[data-testid="stMetric"] {
            background: rgba(255, 255, 255, 0.7);
            border: 1px solid rgba(52, 103, 115, 0.15);
            border-radius: 12px;
            padding: 10px 12px;
        }
        div[data-testid="stMetric"] label,
        div[data-testid="stMetric"] div {
            color: #2C3A3F !important;
        }
        div[data-testid="stMetricLabel"] *,
        div[data-testid="stMetricLabel"] label {
            font-size: 21px !important;
            font-weight: 700 !important;
        }
        div[data-testid="stMetricLabel"] p,
        div[data-testid="stMetricLabel"] div,
        div[data-testid="stMetricLabel"] span {
            font-size: 21px !important;
            font-weight: 700 !important;
        }
        div[data-testid="stMetricValue"] {
            font-size: 33px !important;
            font-weight: 700 !important;
            line-height: 1.2 !important;
        }
        div[data-testid="stMetricDelta"] {
            font-size: 20px !important;
            font-weight: 700 !important;
        }
        div[data-testid="stMetric"] small,
        div[data-testid="stMetric"] p {
            font-size: 16px !important;
        }
        h1, h2, h3 {
            font-family: var(--web-text-font);
            letter-spacing: 0.4px;
            color: #1E3D47;
        }
        .glass {
            border: 1px solid rgba(52, 103, 115, 0.18);
            background: rgba(255, 255, 255, 0.84);
            border-radius: 18px;
            padding: 16px 18px;
            box-shadow: 0 12px 30px rgba(0, 0, 0, 0.06);
            backdrop-filter: blur(2px);
        }
        .flow-grid {
            display: grid;
            grid-template-columns: repeat(6, 1fr);
            gap: 10px;
            margin-top: 10px;
        }
        .flow-item {
            border-radius: 12px;
            padding: 10px;
            min-height: 72px;
            background: linear-gradient(135deg, #E9D8A6, #FAEDCD);
            border: 1px solid rgba(202, 103, 2, 0.18);
            font-size: 14px;
            font-weight: 700;
        }
        .flow-item strong {
            display: block;
            margin-bottom: 6px;
            font-size: 17px;
        }
        .workflow-chip-row {
            display: grid;
            grid-template-columns: repeat(auto-fit, minmax(170px, 1fr));
            gap: 10px;
        }
        .workflow-chip {
            border-radius: 14px;
            padding: 14px;
            background: rgba(255,255,255,0.82);
            border: 1px solid rgba(0, 95, 115, 0.14);
            font-size: 17px;
            font-weight: 700;
            line-height: 1.45;
        }
        .workflow-chip strong {
            display: block;
            font-size: 19px;
            font-weight: 700;
            margin-bottom: 6px;
        }
        .workflow-status-badge {
            display: inline-block;
            padding: 4px 8px;
            border-radius: 12px;
            font-size: 12px;
            font-weight: 700;
            color: #ffffff;
            margin-left: 8px;
        }
        .workflow-status-badge.badge-stopped { background: #ff7a45; }
        .workflow-status-badge.badge-running { background: #0b84ff; }
        .workflow-status-badge.badge-finished { background: #2ea44f; }
        .workflow-status-badge.badge-idle { background: #95a5a6; }
        .mono-block {
            white-space: pre-wrap;
            font-size: 13px;
            line-height: 1.55;
            margin: 0;
        }
        .mono-log-block {
            font-size: 13px;
            line-height: 1.55;
            font-family: var(--web-text-font);
        }
        .mono-log-line {
            white-space: pre-wrap;
            margin: 0;
            padding: 0;
        }
        .mono-log-line-blank {
            min-height: 0.95em;
        }
        .metrics-bold-block {
            font-size: 22px !important;
            font-weight: 800 !important;
            line-height: 1.7 !important;
            color: #1F2F36 !important;
        }
        .scroll-block {
            max-height: 560px;
            overflow-y: scroll !important;
            padding-right: 6px;
        }
        .chart-shell-header {
            display: grid;
            grid-template-columns: 1fr auto 1fr;
            align-items: center;
            background: #FFFFFF;
            border: 1px solid #C8D3DE;
            border-bottom: none;
            border-radius: 16px 16px 0 0;
            padding: 10px 16px 6px 16px;
            margin-bottom: 0;
        }
        .chart-shell-title {
            grid-column: 2;
            justify-self: center;
            font-size: 26px;
            font-weight: 700;
            color: #163342;
            text-align: center;
            line-height: 1.2;
        }
        .chart-shell-legend {
            grid-column: 3;
            justify-self: end;
            display: flex;
            gap: 14px;
            align-items: center;
            font-size: 16px;
            font-weight: 700;
            color: #203746;
        }
        .chart-shell-legend-stack {
            flex-direction: column;
            align-items: flex-end;
            gap: 6px;
        }
        .chart-shell-legend-row {
            display: flex;
            gap: 14px;
            align-items: center;
            justify-content: flex-end;
            flex-wrap: wrap;
        }
        .chart-shell-legend-item {
            display: inline-flex;
            align-items: center;
            gap: 7px;
            white-space: nowrap;
        }
        .chart-shell-legend-swatch {
            display: inline-block;
            width: 14px;
            height: 14px;
            border-radius: 4px;
            border: 1px solid rgba(22, 51, 66, 0.18);
        }
        .chart-shell-legend-line {
            display: inline-block;
            width: 18px;
            height: 0;
            border-top-width: 3px;
        }
        .chart-shell-legend-cooling {
            border-top: 3px solid #1F77B4;
        }
        .chart-shell-legend-heating {
            border-top: 3px dashed #E67E22;
        }
        div[data-testid="stVegaLiteChart"] {
            background: #FFFFFF;
            border: 1px solid #C8D3DE;
            border-top: none;
            border-radius: 0 0 16px 16px;
            padding-top: 2px;
            margin-top: 0 !important;
        }
        .scroll-block::-webkit-scrollbar,
        section[data-testid="stMain"]::-webkit-scrollbar {
            width: 11px;
            height: 11px;
        }
        .scroll-block::-webkit-scrollbar-thumb,
        section[data-testid="stMain"]::-webkit-scrollbar-thumb {
            background: #5E6A75;
            border-radius: 8px;
            border: 2px solid #DDE5EB;
        }
        .scroll-block::-webkit-scrollbar-track,
        section[data-testid="stMain"]::-webkit-scrollbar-track {
            background: #DDE5EB;
        }
        .scroll-block {
            scrollbar-width: auto;
            scrollbar-color: #5E6A75 #DDE5EB;
        }
        section[data-testid="stMain"] {
            scrollbar-width: auto;
            scrollbar-color: #5E6A75 #DDE5EB;
        }
        div[data-testid="stAlert"] {
            background: #EAF2F8 !important;
            border: 1px solid #8FB3CC !important;
            border-radius: 10px !important;
            color: #18435A !important;
        }
        div[data-testid="stAlert"] * {
            color: #18435A !important;
            font-size: 16px !important;
            font-weight: 600 !important;
        }
        .notice-banner {
            border-radius: 10px;
            padding: 10px 12px;
            margin-top: 8px;
            margin-bottom: 10px;
            font-weight: 700;
            font-size: 16px;
        }
        .notice-info {
            background: #EAF2F8;
            border: 1px solid #8FB3CC;
            color: #18435A;
        }
        .notice-error {
            background: #FCEDEC;
            border: 1px solid #D79A96;
            color: #8B2E28;
        }
        .metric-box {
            border-radius: 14px;
            border: 1px solid rgba(40, 86, 98, 0.18);
            background: rgba(255, 255, 255, 0.82);
            padding: 10px 12px;
            margin-bottom: 10px;
            font-size: 17px;
        }
        .metric-box-title {
            font-size: 22px;
            font-weight: 800;
            color: #1F3942;
            line-height: 1.25;
        }
        .metric-box-value {
            font-size: 32px;
            font-weight: 800;
            color: #1E3D47;
            line-height: 1.2;
            margin-top: 4px;
        }
        .config-card {
            margin-top: 8px;
            margin-bottom: 18px;
            font-size: 17px;
            font-weight: 700;
            line-height: 1.55;
        }
        .config-card strong {
            font-size: 19px;
            font-weight: 700;
        }
        .status-pill {
            display: inline-block;
            border-radius: 999px;
            padding: 6px 12px;
            margin-right: 8px;
            font-size: 15px;
            font-weight: 700;
            border: 1px solid #98A9AD;
            background: #F8F6F2;
            color: #274047;
        }
        .status-pill.done {
            border-color: #3E8CB5;
            background: #E7F2F9;
            color: #1E5F86;
        }
        .status-pill.pending {
            border-color: #C65D57;
            background: #FCEDEC;
            color: #9E2F2A;
        }
        .best-workflow-banner {
            background: #EAF2F8;
            border: 1px solid #8FB3CC;
            color: #18435A;
            border-radius: 10px;
            padding: 10px 12px;
            margin-top: 8px;
            margin-bottom: 10px;
            font-weight: 700;
            font-size: 17px;
        }
        .workflow-best-summary {
            font-size: 17px;
            font-weight: 700;
            line-height: 1.6;
        }
        .glass strong {
            font-size: 19px;
        }
        .glass {
            font-size: 16px;
        }
        div[data-testid="stDataFrame"] [role="columnheader"],
        div[data-testid="stDataFrame"] [role="gridcell"] {
            justify-content: flex-start !important;
            text-align: left !important;
        }
        div[data-testid="stDataFrame"] [data-testid="stDataFrameResizable"] {
            justify-content: flex-start !important;
        }
        div[data-testid="stDataFrame"] [role="gridcell"] > div,
        div[data-testid="stDataFrame"] [role="columnheader"] > div {
            text-align: left !important;
            justify-content: flex-start !important;
        }
        div[data-testid="stDataFrame"] [role="gridcell"],
        div[data-testid="stDataFrame"] [role="columnheader"],
        div[data-testid="stDataFrame"] [role="gridcell"] *,
        div[data-testid="stDataFrame"] [role="columnheader"] * {
            font-size: 16px !important;
            font-weight: 700 !important;
            color: #1F2F36 !important;
        }
        div[data-testid="stDataFrame"] [role="columnheader"] {
            background: #EAF2F8 !important;
        }
        div[data-testid="stDataFrame"] [role="gridcell"] {
            background: #FFFFFF !important;
        }
        div[data-testid="stTable"] table,
        div[data-testid="stTable"] th,
        div[data-testid="stTable"] td,
        .stTable table,
        .stTable th,
        .stTable td {
            color: #1F2F36 !important;
            background: #FFFFFF !important;
            text-align: left !important;
            font-size: 17px !important;
            font-weight: 800 !important;
        }
        div[data-testid="stTable"] th,
        .stTable th {
            background: #EAF2F8 !important;
        }
        .progress-round-label {
            font-size: 20px;
            font-weight: 800;
            color: #1E3D47;
            margin-bottom: 6px;
        }
        .table-wrap {
            margin-top: 14px;
            overflow-x: auto;
        }
        .table-wrap .custom-html-table {
            width: 100%;
            border-collapse: collapse;
            background: #FFFFFF;
            border: 1px solid #D6E0E8;
            border-radius: 8px;
            overflow: hidden;
        }
        .table-wrap .custom-html-table th,
        .table-wrap .custom-html-table td {
            text-align: left;
            font-size: 22px;
            font-weight: 800;
            color: #1F2F36;
            padding: 10px 12px;
            border-bottom: 1px solid #E2E8EE;
            white-space: nowrap;
        }
        .table-wrap .custom-html-table th {
            background: #EAF2F8;
        }
        .table-wrap .custom-html-table tbody tr:nth-child(even) {
            background: #F8FBFD;
        }
        @media (max-width: 900px) {
            .flow-grid {
                grid-template-columns: repeat(2, 1fr);
            }
        }
        /* Popover trigger + panel: single yellow box style like workflow buttons. */
        [data-testid="stPopover"] {
            background: transparent !important;
            border: none !important;
            box-shadow: none !important;
        }
        [data-testid="stPopover"] > div {
            background: transparent !important;
            border: none !important;
            box-shadow: none !important;
            padding: 0 !important;
        }
        [data-testid="stPopover"] button {
            background: #F6F3EC !important;
            border: 1px solid #C5B79A !important;
            color: #2C3A3F !important;
            -webkit-text-fill-color: #2C3A3F !important;
            border-radius: 12px !important;
            font-size: 17px !important;
            font-weight: 800 !important;
            white-space: nowrap !important;
            flex-wrap: nowrap !important;
            min-width: max-content !important;
        }
        [data-testid="stPopover"] button * {
            border: none !important;
            box-shadow: none !important;
            background: transparent !important;
            white-space: nowrap !important;
            font-weight: 800 !important;
        }
        [data-testid="stPopover"] button:hover {
            background: #EFE7D8 !important;
            border-color: #6A8D92 !important;
            color: #1E3D47 !important;
            -webkit-text-fill-color: #1E3D47 !important;
        }
        [data-testid="stPopover"] button:active,
        [data-testid="stPopover"] button:focus,
        [data-testid="stPopover"] button:focus-visible {
            background: #EFE7D8 !important;
            border-color: #6A8D92 !important;
            color: #1E3D47 !important;
            -webkit-text-fill-color: #1E3D47 !important;
        }
        [data-baseweb="popover"] {
            background: transparent !important;
            border: none !important;
            box-shadow: none !important;
        }
        [data-baseweb="popover"] > div,
        [data-testid="stPopoverContent"] {
            background: #F6F3EC !important;
            border: 1px solid #C5B79A !important;
            border-radius: 12px !important;
            box-shadow: 0 12px 30px rgba(0, 0, 0, 0.08) !important;
            padding: 8px 0 8px 10px !important;
            overflow-y: auto !important;
            overflow-x: hidden !important;
            scrollbar-gutter: auto !important;
        }
        [data-baseweb="popover"] > div,
        [data-baseweb="popover"] > div > div,
        [data-testid="stPopoverContent"],
        [data-testid="stPopoverContent"] > div {
            padding-right: 0 !important;
            margin-right: 0 !important;
        }
        [data-testid="stPopoverContent"] > div,
        [data-testid="stPopoverContent"] [role="radiogroup"] {
            margin-right: 0 !important;
            padding-right: 0 !important;
        }
        [data-baseweb="popover"] > div::-webkit-scrollbar,
        [data-testid="stPopoverContent"]::-webkit-scrollbar {
            width: 12px !important;
        }
        [data-baseweb="popover"] > div::-webkit-scrollbar-thumb,
        [data-testid="stPopoverContent"]::-webkit-scrollbar-thumb {
            background: #8FA6B2 !important;
            border-radius: 8px !important;
            border: 0 !important;
        }
        [data-baseweb="popover"] > div::-webkit-scrollbar-track,
        [data-testid="stPopoverContent"]::-webkit-scrollbar-track {
            background: #F6F3EC !important;
        }
        /* Popover panel text stays dark in light theme. */
        [data-testid="stPopoverContent"] [data-testid="stWidgetLabel"],
        [data-testid="stPopoverContent"] [data-testid="stWidgetLabel"] *,
        [data-testid="stPopoverContent"] label,
        [data-testid="stPopoverContent"] label *,
        [data-testid="stPopoverContent"] [role="radiogroup"] *,
        [data-testid="stPopoverContent"] [role="radio"] * {
            color: #2C3A3F !important;
            -webkit-text-fill-color: #2C3A3F !important;
        }
        [data-baseweb="popover"] [data-testid="stWidgetLabel"],
        [data-baseweb="popover"] [data-testid="stWidgetLabel"] *,
        [data-baseweb="popover"] .stRadio [data-testid="stWidgetLabel"],
        [data-baseweb="popover"] .stRadio [data-testid="stWidgetLabel"] *,
        [data-baseweb="popover"] fieldset legend,
        [data-baseweb="popover"] fieldset legend *,
        [data-baseweb="popover"] label,
        [data-baseweb="popover"] label * {
            color: #2C3A3F !important;
            -webkit-text-fill-color: #2C3A3F !important;
        }
        [data-testid="stPopoverContent"] div[data-testid="stRadio"] input[type="radio"] {
            accent-color: #8FB3CC !important;
        }
        [data-testid="stPopoverContent"] div[data-testid="stRadio"] [data-baseweb="radio"],
        [data-testid="stPopoverContent"] div[data-testid="stRadio"] [data-baseweb="radio"] * {
            color: #8FB3CC !important;
            fill: #8FB3CC !important;
            stroke: #8FB3CC !important;
        }
        [data-testid="stPopoverContent"] div[data-testid="stRadio"] [data-baseweb="radio"] svg,
        [data-testid="stPopoverContent"] div[data-testid="stRadio"] [data-baseweb="radio"] circle,
        [data-testid="stPopoverContent"] div[data-testid="stRadio"] [data-baseweb="radio"] path {
            fill: none !important;
            stroke: #8FB3CC !important;
        }
        [data-testid="stPopoverContent"] div[data-testid="stRadio"] [aria-checked="false"] svg,
        [data-testid="stPopoverContent"] div[data-testid="stRadio"] [aria-checked="false"] circle,
        [data-testid="stPopoverContent"] div[data-testid="stRadio"] [aria-checked="false"] path {
            fill: none !important;
            stroke: #8FB3CC !important;
            color: #8FB3CC !important;
        }
        [data-testid="stPopoverContent"] div[data-testid="stRadio"] [aria-checked="false"] [fill="black"],
        [data-testid="stPopoverContent"] div[data-testid="stRadio"] [aria-checked="false"] [fill="#000"],
        [data-testid="stPopoverContent"] div[data-testid="stRadio"] [aria-checked="false"] [fill="#000000"],
        [data-testid="stPopoverContent"] div[data-testid="stRadio"] [aria-checked="true"] [fill="black"],
        [data-testid="stPopoverContent"] div[data-testid="stRadio"] [aria-checked="true"] [fill="#000"],
        [data-testid="stPopoverContent"] div[data-testid="stRadio"] [aria-checked="true"] [fill="#000000"] {
            fill: none !important;
            stroke: #8FB3CC !important;
        }
        [data-testid="stPopoverContent"] div[data-testid="stRadio"] [role="radio"][aria-checked="false"],
        [data-testid="stPopoverContent"] div[data-testid="stRadio"] [role="radio"][aria-checked="false"] * {
            color: #8FB3CC !important;
            -webkit-text-fill-color: #8FB3CC !important;
        }
        [data-testid="stPopoverContent"] div[data-testid="stRadio"] [role="radio"][aria-checked="false"] {
            border: 1.5px solid #8FB3CC !important;
            background: transparent !important;
            border-radius: 50% !important;
        }
        [data-testid="stPopoverContent"] div[data-testid="stRadio"] [role="radio"][aria-checked="false"] svg,
        [data-testid="stPopoverContent"] div[data-testid="stRadio"] [role="radio"][aria-checked="false"] path,
        [data-testid="stPopoverContent"] div[data-testid="stRadio"] [role="radio"][aria-checked="false"] circle,
        [data-testid="stPopoverContent"] div[data-testid="stRadio"] [role="radio"][aria-checked="true"] svg,
        [data-testid="stPopoverContent"] div[data-testid="stRadio"] [role="radio"][aria-checked="true"] path,
        [data-testid="stPopoverContent"] div[data-testid="stRadio"] [role="radio"][aria-checked="true"] circle {
            fill: none !important;
            stroke: #8FB3CC !important;
        }
        [data-testid="stPopoverContent"] div[data-testid="stRadio"] [role="radio"] svg *,
        [data-testid="stPopoverContent"] div[data-testid="stRadio"] [role="radio"] [style*="fill: rgb(0, 0, 0)"],
        [data-testid="stPopoverContent"] div[data-testid="stRadio"] [role="radio"] [style*="fill:#000"],
        [data-testid="stPopoverContent"] div[data-testid="stRadio"] [role="radio"] [style*="fill: #000"] {
            fill: none !important;
            stroke: #8FB3CC !important;
        }
        [data-testid="stPopoverContent"] div[data-testid="stRadio"] [role="radio"] circle {
            stroke-width: 2px !important;
        }
        div[data-testid="stNumberInput"] [data-testid="stWidgetLabel"] {
            margin: 0 !important;
            min-height: auto !important;
            padding: 0 !important;
            flex: 0 0 auto !important;
        }
        div[data-testid="stNumberInput"] [data-testid="stWidgetLabel"] p {
            margin: 0 !important;
            white-space: nowrap !important;
            font-size: 18px !important;
            font-weight: 800 !important;
            color: #2C3A3F !important;
            line-height: 1.2 !important;
        }
        .weather-caption-chip {
            display: inline-flex;
            align-items: center;
            padding: 8px 12px;
            border-radius: 12px;
            background: #F6F3EC;
            border: 1px solid #C5B79A;
            color: #2C3A3F;
            font-size: 16px;
            font-weight: 700;
            line-height: 1.3;
            white-space: nowrap;
            flex-wrap: nowrap;
        }
        .inline-setting-label {
            display: inline-flex;
            align-items: center;
            min-height: 42px;
            padding: 8px 12px;
            border-radius: 12px;
            background: #F6F3EC;
            border: 1px solid #C5B79A;
            color: #2C3A3F;
            font-size: 16px;
            font-weight: 700;
            line-height: 1.2;
            white-space: nowrap;
        }

        /* Compact visual layer: retain every component while reducing visual weight. */
        .stApp {
            background: linear-gradient(180deg, #F7F7F4 0%, #F1F0EC 100%);
            font-size: 14px;
            line-height: 1.4;
        }
        section[data-testid="stMain"] > div[data-testid="stMainBlockContainer"],
        section[data-testid="stMain"] .block-container {
            max-width: 1480px;
            padding: 1.1rem 1.75rem 2.25rem !important;
        }
        div[data-testid="stVerticalBlock"] {
            gap: 0.65rem !important;
        }
        div[data-testid="stHorizontalBlock"] {
            gap: 0.7rem !important;
        }
        h1 {
            font-size: 2rem !important;
            line-height: 1.15 !important;
            margin: 0 0 0.35rem !important;
            letter-spacing: 0.1px !important;
        }
        h2 {
            font-size: 1.4rem !important;
            line-height: 1.2 !important;
            margin: 0.6rem 0 0.25rem !important;
            letter-spacing: 0 !important;
        }
        h3 {
            font-size: 1.08rem !important;
            line-height: 1.25 !important;
            margin: 0.45rem 0 0.2rem !important;
            letter-spacing: 0 !important;
        }
        h4, h5, h6 {
            line-height: 1.25 !important;
            margin: 0.4rem 0 0.2rem !important;
        }
        .stMarkdown p {
            margin-bottom: 0.45rem;
        }
        .stCaption,
        [data-testid="stCaptionContainer"],
        [data-testid="stCaptionContainer"] p,
        [data-testid="stCaptionContainer"] span {
            font-size: 13px !important;
            font-weight: 500 !important;
        }
        div[data-testid="stExpander"] {
            border-radius: 8px !important;
            box-shadow: none !important;
        }
        div[data-testid="stExpander"] summary {
            min-height: 40px !important;
            padding: 0.35rem 0.75rem !important;
        }
        div[data-testid="stExpander"] summary,
        div[data-testid="stExpander"] summary * {
            font-size: 15px !important;
            font-weight: 600 !important;
        }
        div[data-testid="stExpanderDetails"] {
            padding: 0.4rem 0.75rem 0.75rem !important;
        }
        div[data-testid="stFileUploader"] label,
        div[data-testid="stNumberInput"] label,
        div[data-testid="stTextInput"] label,
        div[data-testid="stSelectbox"] label,
        div[data-testid="stRadio"] label,
        div[data-testid="stCheckbox"] label,
        [data-testid="stWidgetLabel"],
        [data-testid="stWidgetLabel"] * {
            font-size: 14px !important;
            font-weight: 600 !important;
        }
        div[data-testid="stFileUploader"] {
            border-radius: 8px !important;
        }
        [data-testid="stFileUploaderDropzone"] {
            height: 56px !important;
            min-height: 56px !important;
            max-height: 56px !important;
            padding: 0.35rem 0.55rem !important;
            border-radius: 7px !important;
            background: #F8F5EE !important;
            border: 1px dashed #B9A982 !important;
            box-sizing: border-box !important;
        }
        [data-testid="stFileUploaderDropzone"] > div {
            gap: 0.35rem !important;
            min-height: 0 !important;
            align-items: center !important;
        }
        [data-testid="stFileUploaderDropzone"] p,
        [data-testid="stFileUploaderDropzone"] span,
        [data-testid="stFileUploaderDropzone"] small,
        [data-testid="stFileUploaderDropzone"] label {
            color: #3A3328 !important;
            font-size: 13px !important;
            line-height: 1.15 !important;
            margin: 0 !important;
        }
        [data-testid="stFileUploaderDropzone"] small {
            font-size: 11px !important;
            color: #746B5C !important;
        }
        [data-testid="stFileUploaderDropzone"] svg {
            width: 24px !important;
            height: 24px !important;
            color: #667983 !important;
            fill: #667983 !important;
        }
        [data-testid="stFileUploaderDropzone"] button,
        [data-testid="stFileUploaderDropzone"] [role="button"] {
            height: 32px !important;
            min-height: 32px !important;
            max-height: 32px !important;
            padding: 0.2rem 0.65rem !important;
            border-radius: 7px !important;
            font-size: 13px !important;
        }
        .config-section-label {
            margin: 0.2rem 0 0.35rem;
            color: #29434B;
            font-size: 14px;
            font-weight: 700;
            line-height: 1.2;
        }
        div[data-testid="stNumberInput"] {
            border-radius: 8px !important;
            padding: 3px 5px !important;
            gap: 3px !important;
        }
        div[data-testid="stNumberInput"] [data-baseweb="input"] {
            width: 112px !important;
            min-width: 112px !important;
            max-width: 112px !important;
            border-radius: 7px !important;
        }
        div[data-testid="stNumberInput"] [data-baseweb="input"] input,
        div[data-testid="stNumberInput"] button,
        div[data-testid="stNumberInput"] [role="button"],
        div[data-testid="stNumberInput"] [data-testid="stWidgetLabel"] p {
            font-size: 14px !important;
            font-weight: 600 !important;
        }
        .stButton button,
        div[data-testid="stButton"] button,
        div[data-testid="stButton"] button *,
        [data-testid^="stBaseButton-"],
        [data-testid="stPopover"] button {
            height: 36px !important;
            min-height: 36px !important;
            max-height: 36px !important;
            border-radius: 8px !important;
            padding: 0.3rem 0.7rem !important;
            font-size: 14px !important;
            font-weight: 600 !important;
            box-shadow: none !important;
        }
        div[data-testid="stButton"] {
            height: auto !important;
            min-height: 0 !important;
        }
        div[data-testid="stButton"] button p,
        [data-testid^="stBaseButton-"] p {
            line-height: 1.15 !important;
            margin: 0 !important;
        }
        /* Mode selectors and workflow navigation stay full-width, but no longer look like tall cards. */
        [class*="st-key-cfg_mode_btn_"] button {
            height: 40px !important;
            min-height: 40px !important;
            max-height: 40px !important;
            padding: 0.25rem 0.55rem !important;
            font-size: 13px !important;
            white-space: nowrap !important;
        }
        [class*="st-key-cfg_mode_btn_"] button p,
        [class*="st-key-cfg_mode_btn_"] button span {
            font-size: 13px !important;
            white-space: nowrap !important;
            line-height: 1 !important;
        }
        [class*="st-key-view_nav_"] button {
            height: 36px !important;
            min-height: 36px !important;
            max-height: 36px !important;
            padding: 0.2rem 0.65rem !important;
        }
        /* The primary action sizes to its label instead of expanding into a large panel. */
        .stButton button[kind="primary"],
        [data-testid="stBaseButton-primary"] {
            width: 100% !important;
            min-width: 0 !important;
            height: 40px !important;
            min-height: 40px !important;
            max-height: 40px !important;
            padding: 0.3rem 1rem !important;
            background: linear-gradient(135deg, #2D6A8E, #3E8CB5) !important;
            border-color: #2D6A8E !important;
            color: #FFFFFF !important;
            -webkit-text-fill-color: #FFFFFF !important;
            white-space: nowrap !important;
        }
        .stButton button[kind="primary"] p,
        .stButton button[kind="primary"] span,
        [data-testid="stBaseButton-primary"] p,
        [data-testid="stBaseButton-primary"] span {
            white-space: nowrap !important;
            line-height: 1 !important;
        }
        .stButton button[kind="primary"]:hover,
        [data-testid="stBaseButton-primary"]:hover {
            background: linear-gradient(135deg, #285F80, #367FA5) !important;
            border-color: #285F80 !important;
            color: #FFFFFF !important;
            -webkit-text-fill-color: #FFFFFF !important;
        }
        .stButton button[kind="primary"]:disabled,
        .stButton button[kind="primary"]:disabled *,
        [data-testid="stBaseButton-primary"]:disabled,
        [data-testid="stBaseButton-primary"]:disabled * {
            background: #8FAFC1 !important;
            border-color: #8FAFC1 !important;
            color: #F7FAF9 !important;
            -webkit-text-fill-color: #F7FAF9 !important;
        }
        /* Keep the three inline parameter controls aligned with the new compact buttons. */
        div[data-testid="stNumberInput"] {
            height: 40px !important;
            min-height: 40px !important;
            max-height: 40px !important;
            padding: 4px 6px !important;
            box-sizing: border-box !important;
            position: relative !important;
            border: none !important;
            align-items: center !important;
            overflow: visible !important;
        }
        div[data-testid="stNumberInput"]::after {
            content: "";
            position: absolute;
            inset: 0;
            z-index: 20;
            pointer-events: none;
            border: 1px solid #C5B79A;
            border-radius: 8px;
            box-sizing: border-box;
        }
        div[data-testid="stNumberInput"] > div,
        div[data-testid="stNumberInput"] [data-testid="stWidgetLabel"] {
            height: 30px !important;
            min-height: 30px !important;
            max-height: 30px !important;
            display: flex !important;
            align-items: center !important;
            margin-top: 0 !important;
            margin-bottom: 0 !important;
        }
        div[data-testid="stNumberInput"] [data-baseweb="input"] {
            height: 30px !important;
            min-height: 30px !important;
            max-height: 30px !important;
            display: flex !important;
            align-items: center !important;
        }
        div[data-testid="stNumberInput"] [data-baseweb="input"] input,
        div[data-testid="stNumberInput"] button,
        div[data-testid="stNumberInput"] [role="button"] {
            height: 26px !important;
            min-height: 26px !important;
            max-height: 26px !important;
            padding-top: 0 !important;
            padding-bottom: 0 !important;
            line-height: 1 !important;
            align-self: center !important;
        }
        div[data-testid="stNumberInput"] button,
        div[data-testid="stNumberInput"] [role="button"] {
            display: inline-flex !important;
            align-items: center !important;
            justify-content: center !important;
            border: none !important;
            border-radius: 0 !important;
            background: transparent !important;
        }
        div[data-testid="stNumberInput"] [data-testid="stWidgetLabel"] p,
        div[data-testid="stNumberInput"] [data-baseweb="input"] input {
            line-height: 1.1 !important;
            margin-top: 0 !important;
            margin-bottom: 0 !important;
        }
        .weather-caption-chip,
        .inline-setting-label {
            min-height: 36px;
            padding: 0.35rem 0.65rem;
            border-radius: 8px;
            font-size: 13px;
            font-weight: 600;
        }
        .notice-banner,
        div[data-testid="stAlert"] * {
            font-size: 13px !important;
            font-weight: 500 !important;
        }
        .notice-banner {
            border-radius: 7px;
            padding: 0.45rem 0.65rem;
            margin: 0.3rem 0 0.45rem;
        }
        div[data-testid="stAlert"] {
            border-radius: 7px !important;
            padding: 0.4rem 0.65rem !important;
        }
        .metric-card {
            min-height: 78px;
            padding: 0.55rem 0.7rem;
            border-radius: 8px;
        }
        .metric-card-title {
            font-size: 14px;
            font-weight: 600;
        }
        .metric-card-value {
            font-size: 22px;
            font-weight: 700;
            margin-top: 1px;
        }
        .metric-card-delta {
            font-size: 13px;
            font-weight: 600;
            margin-top: 2px;
        }
        .metric-card-delta.pos,
        .metric-card-delta.neg,
        .metric-card-delta.neutral {
            border-left-width: 2px;
            padding-left: 5px;
        }
        div[data-testid="stMetric"] {
            padding: 0.55rem 0.7rem;
            border-radius: 8px;
        }
        div[data-testid="stMetricLabel"] *,
        div[data-testid="stMetricLabel"] label,
        div[data-testid="stMetricLabel"] p,
        div[data-testid="stMetricLabel"] div,
        div[data-testid="stMetricLabel"] span {
            font-size: 14px !important;
            font-weight: 600 !important;
        }
        div[data-testid="stMetricValue"] {
            font-size: 22px !important;
            line-height: 1.1 !important;
        }
        div[data-testid="stMetricDelta"] {
            font-size: 13px !important;
        }
        div[data-testid="stMetric"] small,
        div[data-testid="stMetric"] p {
            font-size: 13px !important;
        }
        .glass {
            border-radius: 9px;
            padding: 0.7rem 0.8rem;
            box-shadow: 0 3px 12px rgba(24, 44, 54, 0.04);
            backdrop-filter: none;
            font-size: 14px;
        }
        .glass strong {
            font-size: 15px;
        }
        .flow-grid {
            gap: 6px;
            margin-top: 6px;
        }
        .flow-item {
            min-height: 0;
            padding: 0.45rem 0.55rem;
            border-radius: 8px;
            background: #F5F0E4;
            font-size: 12px;
            font-weight: 500;
        }
        .flow-item strong {
            margin-bottom: 3px;
            font-size: 14px;
            font-weight: 600;
        }
        .workflow-chip-row {
            gap: 6px;
        }
        .workflow-chip {
            padding: 0.55rem 0.65rem;
            border-radius: 8px;
            font-size: 13px;
            font-weight: 500;
            line-height: 1.35;
        }
        .workflow-chip strong {
            font-size: 15px;
            font-weight: 600;
            margin-bottom: 3px;
        }
        .workflow-status-badge {
            padding: 2px 6px;
            border-radius: 8px;
            font-size: 11px;
            margin-left: 5px;
        }
        .mono-block,
        .mono-log-block {
            font-size: 12px;
            line-height: 1.4;
        }
        .metrics-bold-block {
            font-size: 15px !important;
            font-weight: 600 !important;
            line-height: 1.5 !important;
        }
        .scroll-block {
            max-height: 380px;
            padding-right: 4px;
        }
        .chart-shell-header {
            border-radius: 9px 9px 0 0;
            padding: 0.45rem 0.7rem 0.35rem;
        }
        .chart-shell-title {
            font-size: 18px;
            font-weight: 600;
        }
        .chart-shell-legend,
        .chart-shell-legend-row {
            gap: 8px;
            font-size: 12px;
            font-weight: 500;
        }
        .chart-shell-legend-stack {
            gap: 3px;
        }
        .chart-shell-legend-item {
            gap: 4px;
        }
        .chart-shell-legend-swatch {
            width: 10px;
            height: 10px;
            border-radius: 2px;
        }
        .chart-shell-legend-line {
            width: 14px;
            border-top-width: 2px;
        }
        .chart-shell-legend-cooling {
            border-top-width: 2px;
        }
        .chart-shell-legend-heating {
            border-top-width: 2px;
        }
        div[data-testid="stVegaLiteChart"] {
            border-radius: 0 0 9px 9px;
        }
        .metric-box {
            border-radius: 8px;
            padding: 0.55rem 0.65rem;
            margin-bottom: 0.45rem;
            font-size: 13px;
        }
        .metric-box-title {
            font-size: 15px;
            font-weight: 600;
        }
        .metric-box-value {
            font-size: 22px;
            font-weight: 700;
            margin-top: 2px;
        }
        .config-card {
            margin: 0.35rem 0 0.7rem;
            font-size: 13px;
            font-weight: 500;
            line-height: 1.4;
        }
        .config-card strong {
            font-size: 14px;
            font-weight: 600;
        }
        .status-pill {
            padding: 3px 7px;
            margin-right: 4px;
            font-size: 12px;
            font-weight: 600;
        }
        .best-workflow-banner {
            border-radius: 7px;
            padding: 0.45rem 0.65rem;
            margin: 0.3rem 0 0.45rem;
            font-size: 14px;
            font-weight: 600;
        }
        .workflow-best-summary {
            font-size: 13px;
            font-weight: 500;
            line-height: 1.45;
        }
        .progress-round-label {
            font-size: 14px;
            font-weight: 600;
            margin-bottom: 3px;
        }
        div[data-testid="stProgress"] > div {
            height: 7px !important;
        }
        .table-wrap {
            margin-top: 0.55rem;
        }
        .table-wrap .custom-html-table th,
        .table-wrap .custom-html-table td {
            font-size: 14px;
            font-weight: 600;
            padding: 0.4rem 0.55rem;
        }
        div[data-testid="stDataFrame"] [role="gridcell"],
        div[data-testid="stDataFrame"] [role="columnheader"],
        div[data-testid="stDataFrame"] [role="gridcell"] *,
        div[data-testid="stDataFrame"] [role="columnheader"] * {
            font-size: 13px !important;
            font-weight: 500 !important;
        }
        div[data-testid="stTable"] table,
        div[data-testid="stTable"] th,
        div[data-testid="stTable"] td,
        .stTable table,
        .stTable th,
        .stTable td {
            font-size: 13px !important;
            font-weight: 600 !important;
        }
        [data-baseweb="popover"] > div,
        [data-testid="stPopoverContent"] {
            border-radius: 8px !important;
            box-shadow: 0 6px 18px rgba(24, 44, 54, 0.08) !important;
            padding: 5px 0 5px 7px !important;
        }
        .scroll-block::-webkit-scrollbar,
        section[data-testid="stMain"]::-webkit-scrollbar,
        [data-baseweb="popover"] > div::-webkit-scrollbar,
        [data-testid="stPopoverContent"]::-webkit-scrollbar {
            width: 8px !important;
            height: 8px !important;
        }
        @media (max-width: 900px) {
            section[data-testid="stMain"] > div[data-testid="stMainBlockContainer"],
            section[data-testid="stMain"] .block-container {
                padding: 0.8rem 0.8rem 1.5rem !important;
            }
            .chart-shell-header {
                grid-template-columns: 1fr;
                gap: 5px;
            }
            .chart-shell-title,
            .chart-shell-legend {
                grid-column: 1;
                justify-self: start;
            }
        }
        </style>
        """,
        unsafe_allow_html=True,
    )

def _render_number_input_focus_fix() -> None:
    components.html(
        """
        <script>
        (function () {
            // Keep NumberInput focus behavior native so users can click value and type directly.
        })();
        </script>
        """,
        height=0,
    )

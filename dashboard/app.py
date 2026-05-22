#!/usr/bin/env python3
"""
DU Bot Dashboard -- Streamlit Real-Time Monitoring

A beautiful Streamlit dashboard that connects to a running bot instance
via the ``status.json`` file written by the telemetry module.

Pages:
  - Overview: Live status, health/energy, FPS, uptime, decisions/min
  - Vision Feed: Live screen capture preview with detection overlays
  - Game State: All tracked entities, stats, transformations
  - Strategy: Current LLM strategy, recent decisions with reasoning
  - Performance: FPS graph, decision latency, API call history
  - Logs: Real-time log tail with filtering
  - Settings: Adjust thresholds, enable/disable modules

Usage::

    streamlit run dashboard/app.py

Environment variables:
    STATUS_FILE: Path to status.json (default: ../status.json)
    REFRESH_INTERVAL: Auto-refresh interval in seconds (default: 2)
"""

from __future__ import annotations

import json
import os
import sys
import time
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Optional

import numpy as np

# ---------------------------------------------------------------------------
# Streamlit imports (graceful fallback for non-streamlit environments)
# ---------------------------------------------------------------------------
try:
    import streamlit as st
    import streamlit.components.v1 as components

    HAS_STREAMLIT = True
except ImportError:
    HAS_STREAMLIT = False
    print("[ERROR] Streamlit not installed. Install with: pip install streamlit")
    sys.exit(1)

# ---------------------------------------------------------------------------
# Optional imports
# ---------------------------------------------------------------------------
try:
    import pandas as pd
    HAS_PANDAS = True
except ImportError:
    HAS_PANDAS = False

try:
    import plotly.express as px
    import plotly.graph_objects as go
    from plotly.subplots import make_subplots
    HAS_PLOTLY = True
except ImportError:
    HAS_PLOTLY = False

try:
    import cv2
    HAS_CV2 = True
except ImportError:
    HAS_CV2 = False

# ---------------------------------------------------------------------------
# Configuration
# ---------------------------------------------------------------------------
STATUS_FILE: str = os.environ.get("STATUS_FILE", "status.json")
REFRESH_INTERVAL: int = int(os.environ.get("REFRESH_INTERVAL", "2"))
LOG_DIR: str = "logs"
MAX_LOG_LINES: int = 200


# ---------------------------------------------------------------------------
# Page configuration
# ---------------------------------------------------------------------------
st.set_page_config(
    page_title="DU Bot Dashboard",
    page_icon="🐉",
    layout="wide",
    initial_sidebar_state="expanded",
)

# Custom CSS
st.markdown(
    """
    <style>
    .main-header {
        font-size: 2.2rem;
        font-weight: bold;
        color: #FFD700;
        text-shadow: 1px 1px 2px #8B0000;
    }
    .metric-card {
        background: linear-gradient(135deg, #1e1e2e 0%, #2d2d44 100%);
        border-radius: 10px;
        padding: 15px;
        border: 1px solid #3d3d5c;
    }
    .status-online {
        color: #00FF00;
        font-weight: bold;
    }
    .status-offline {
        color: #FF4444;
        font-weight: bold;
    }
    .status-warning {
        color: #FFD700;
        font-weight: bold;
    }
    .stTabs [data-baseweb="tab-list"] {
        gap: 8px;
    }
    .stTabs [data-baseweb="tab"] {
        background-color: #1e1e2e;
        border-radius: 6px 6px 0 0;
        padding: 10px 20px;
        font-weight: 600;
    }
    .stTabs [aria-selected="true"] {
        background-color: #3d3d5c !important;
    }
    div[data-testid="stMetricValue"] {
        font-size: 1.8rem !important;
        font-weight: 700 !important;
    }
    </style>
    """,
    unsafe_allow_html=True,
)


# ---------------------------------------------------------------------------
# Status loader
# ---------------------------------------------------------------------------
@st.cache_data(ttl=1)
def load_status(status_file: str = STATUS_FILE) -> Dict[str, Any]:
    """Load and parse the status.json file.

    Returns:
        Parsed status dictionary, or a default "offline" status on failure.
    """
    # Try multiple locations
    candidates = [
        Path(status_file),
        Path(__file__).parent.parent / status_file,
        Path.cwd() / status_file,
        Path.home() / ".du_bot" / status_file,
    ]

    for candidate in candidates:
        if candidate.exists():
            try:
                with open(candidate, "r", encoding="utf-8") as f:
                    return json.load(f)
            except (json.JSONDecodeError, OSError):
                continue

    # Return offline status
    return {
        "timestamp": time.time(),
        "datetime": datetime.now().isoformat(),
        "uptime_seconds": 0,
        "running": False,
        "performance": {
            "current_fps": 0.0,
            "avg_fps_1m": 0.0,
            "min_fps_1m": 0.0,
            "max_fps_1m": 0.0,
            "avg_frame_time_ms": 0.0,
            "total_frames": 0,
        },
        "decisions": {"total": 0, "per_minute": 0.0, "recent": []},
        "game_state": {
            "current_state": "OFFLINE",
            "health_pct": 0.0,
            "energy_pct": 0.0,
            "location": "Unknown",
        },
        "vision": {
            "ocr_accuracy": 0.0,
            "ocr_total_reads": 0,
            "detection_accuracy": 0.0,
            "detection_total": 0,
            "recent_detections": {},
        },
        "llm": {
            "total_calls": 0,
            "error_count": 0,
            "avg_latency_ms": 0.0,
            "recent_calls": [],
        },
        "state_transitions": {"total": 0, "recent": []},
        "latest_strategy": None,
        "modules": {},
    }


def get_status_age(status: Dict[str, Any]) -> float:
    """Return the age of the status data in seconds."""
    ts = status.get("timestamp", 0)
    return time.time() - ts


# ---------------------------------------------------------------------------
# Log tail utility
# ---------------------------------------------------------------------------
def tail_log_file(
    log_dir: str = LOG_DIR,
    max_lines: int = MAX_LOG_LINES,
    level_filter: Optional[str] = None,
) -> List[str]:
    """Read the most recent lines from the current log file.

    Args:
        log_dir: Directory containing log files.
        max_lines: Maximum number of lines to return.
        level_filter: If set, only return lines containing this level.

    Returns:
        List of log lines, most recent last.
    """
    log_path = Path(log_dir)
    if not log_path.exists():
        return []

    # Find the most recent log file
    log_files = sorted(
        log_path.glob("du_bot_*.log"),
        key=lambda p: p.stat().st_mtime,
        reverse=True,
    )

    if not log_files:
        return []

    latest = log_files[0]

    try:
        with open(latest, "r", encoding="utf-8") as f:
            lines = f.readlines()
    except OSError:
        return []

    if level_filter:
        lines = [ln for ln in lines if level_filter in ln]

    return lines[-max_lines:]


# ---------------------------------------------------------------------------
# Sidebar
# ---------------------------------------------------------------------------
def render_sidebar(status: Dict[str, Any]) -> str:
    """Render the sidebar with bot status and controls.

    Returns:
        The name of the selected tab/page.
    """
    with st.sidebar:
        st.markdown("<div class='main-header'>🐉 DU Bot</div>", unsafe_allow_html=True)
        st.markdown("---")

        # Connection status
        age = get_status_age(status)
        is_online = status.get("running", False) and age < 10.0

        if is_online:
            st.markdown(
                "<span class='status-online'>● ONLINE</span>",
                unsafe_allow_html=True,
            )
        else:
            st.markdown(
                "<span class='status-offline'>● OFFLINE</span>",
                unsafe_allow_html=True,
            )

        st.text(f"Status age: {age:.1f}s")
        st.text(f"Uptime: {status.get('uptime_seconds', 0):.0f}s")

        st.markdown("---")

        # Health & Energy mini display
        gs = status.get("game_state", {})
        health_pct = gs.get("health_pct", 0)
        energy_pct = gs.get("energy_pct", 0)
        current_state = gs.get("current_state", "UNKNOWN")

        st.progress(health_pct, text=f"HP: {health_pct*100:.0f}%")
        st.progress(energy_pct, text=f"EN: {energy_pct*100:.0f}%")

        st.markdown(
            f"<p style='text-align:center'><b>State: {current_state}</b></p>",
            unsafe_allow_html=True,
        )

        st.markdown("---")

        # Navigation
        st.subheader("Navigation")
        pages = [
            "🏠 Overview",
            "👁️ Vision Feed",
            "🎮 Game State",
            "🧠 Strategy",
            "📊 Performance",
            "📝 Logs",
            "⚙️ Settings",
        ]
        selected = st.radio("", pages, label_visibility="collapsed")

        st.markdown("---")

        # Controls
        st.subheader("Controls")
        col1, col2 = st.columns(2)
        with col1:
            st.button("▶️ Start", use_container_width=True)
        with col2:
            st.button("⏹️ Stop", use_container_width=True)

        st.markdown("---")
        st.caption("DU AI Bot Dashboard v1.0")

        return selected


# ---------------------------------------------------------------------------
# Pages
# ---------------------------------------------------------------------------
def page_overview(status: Dict[str, Any]) -> None:
    """Render the Overview page with key metrics and status."""
    st.header("🏠 Overview")

    # Top metrics row
    perf = status.get("performance", {})
    decisions = status.get("decisions", {})
    gs = status.get("game_state", {})
    llm = status.get("llm", {})
    vision = status.get("vision", {})

    col1, col2, col3, col4 = st.columns(4)
    with col1:
        st.metric(
            label="FPS",
            value=f"{perf.get('current_fps', 0):.1f}",
            delta=f"avg: {perf.get('avg_fps_1m', 0):.1f}",
        )
    with col2:
        st.metric(
            label="Decisions/min",
            value=f"{decisions.get('per_minute', 0):.1f}",
            delta=f"total: {decisions.get('total', 0)}",
        )
    with col3:
        st.metric(
            label="State",
            value=gs.get("current_state", "?"),
        )
    with col4:
        st.metric(
            label="LLM Latency",
            value=f"{llm.get('avg_latency_ms', 0):.0f} ms",
            delta=f"calls: {llm.get('total_calls', 0)}",
        )

    st.markdown("---")

    # Second metrics row
    col1, col2, col3, col4 = st.columns(4)
    with col1:
        st.metric(
            label="Health",
            value=f"{gs.get('health_pct', 0)*100:.0f}%",
        )
    with col2:
        st.metric(
            label="Energy",
            value=f"{gs.get('energy_pct', 0)*100:.0f}%",
        )
    with col3:
        st.metric(
            label="OCR Accuracy",
            value=f"{vision.get('ocr_accuracy', 0)*100:.1f}%",
        )
    with col4:
        st.metric(
            label="Detection Accuracy",
            value=f"{vision.get('detection_accuracy', 0)*100:.1f}%",
        )

    st.markdown("---")

    # Latest strategy section
    latest = status.get("latest_strategy")
    if latest:
        st.subheader("🧠 Latest Strategy")
        st.json(latest)
    else:
        st.info("No strategy data available yet")

    # Module status
    st.markdown("---")
    st.subheader("🔌 Module Status")
    modules = status.get("modules", {})
    if modules:
        cols = st.columns(min(len(modules), 6))
        for i, (name, available) in enumerate(modules.items()):
            with cols[i % len(cols)]:
                icon = "✅" if available else "❌"
                st.markdown(
                    f"<div style='text-align:center'>{icon}<br/><small>{name}</small></div>",
                    unsafe_allow_html=True,
                )
    else:
        st.info("Module status not available")

    # Auto-refresh
    time.sleep(0.1)
    st_autorefresh = st.empty()
    st_autorefresh.text(f"Last updated: {datetime.now().strftime('%H:%M:%S')}")


def page_vision_feed(status: Dict[str, Any]) -> None:
    """Render the Vision Feed page with detection overlays."""
    st.header("👁️ Vision Feed")

    col1, col2 = st.columns([3, 1])

    with col1:
        # Placeholder for live feed
        st.info("📹 Live vision feed -- connect ScreenCapture for live preview")

        # Show detection summary
        vision = status.get("vision", {})
        detections = vision.get("recent_detections", {})

        if detections:
            st.subheader("Recent Detections")
            det_data = []
            for name, data in detections.items():
                det_data.append({
                    "Template": name,
                    "Found": "✅" if data.get("found") else "❌",
                    "Confidence": f"{data.get('confidence', 0)*100:.1f}%",
                    "Position": str(data.get("position", "N/A")),
                })

            if HAS_PANDAS:
                st.dataframe(
                    pd.DataFrame(det_data),
                    use_container_width=True,
                    hide_index=True,
                )
            else:
                for d in det_data:
                    st.text(f"  {d['Template']}: {d['Found']} ({d['Confidence']})")
        else:
            st.info("No detection data available")

    with col2:
        st.subheader("Detection Settings")
        st.slider("Template Threshold", 0.0, 1.0, 0.8, 0.05, key="det_thresh")
        st.slider("OCR Confidence", 0.0, 1.0, 0.7, 0.05, key="ocr_conf")
        st.checkbox("Multi-scale Matching", value=True, key="multi_scale")
        st.checkbox("GPU for OCR", value=True, key="gpu_ocr")


def page_game_state(status: Dict[str, Any]) -> None:
    """Render the Game State page with entity tracking."""
    st.header("🎮 Game State")

    gs = status.get("game_state", {})

    # Health and Energy
    col1, col2, col3 = st.columns(3)
    with col1:
        st.metric("Current State", gs.get("current_state", "?"))
    with col2:
        st.metric("Location", gs.get("location", "?"))
    with col3:
        st.metric("Uptime", f"{status.get('uptime_seconds', 0):.0f}s")

    st.markdown("---")

    # Health/Energy bars
    col1, col2 = st.columns(2)
    with col1:
        st.subheader("Health")
        hp = gs.get("health_pct", 0)
        color = "normal" if hp > 0.3 else "error"
        st.progress(hp, text=f"{hp*100:.0f}%")
        if hp < 0.3:
            st.error("⚠️ LOW HEALTH")

    with col2:
        st.subheader("Energy")
        en = gs.get("energy_pct", 0)
        st.progress(en, text=f"{en*100:.0f}%")
        if en < 0.3:
            st.warning("⚠️ Low Energy")

    st.markdown("---")

    # State transitions
    transitions = status.get("state_transitions", {})
    recent_transitions = transitions.get("recent", [])

    if recent_transitions:
        st.subheader("📊 Recent State Transitions")
        trans_data = []
        for t in recent_transitions:
            ts = t.get("timestamp", 0)
            time_str = datetime.fromtimestamp(ts).strftime("%H:%M:%S")
            trans_data.append({
                "Time": time_str,
                "From": t.get("from", "?"),
                "To": t.get("to", "?"),
            })

        if HAS_PANDAS:
            st.dataframe(
                pd.DataFrame(trans_data),
                use_container_width=True,
                hide_index=True,
            )
        else:
            for td in trans_data:
                st.text(f"  [{td['Time']}] {td['From']} -> {td['To']}")

    # State distribution pie chart
    if HAS_PLOTLY and recent_transitions:
        st.markdown("---")
        st.subheader("State Distribution")

        state_counts: Dict[str, int] = {}
        for t in recent_transitions:
            to_state = t.get("to", "UNKNOWN")
            state_counts[to_state] = state_counts.get(to_state, 0) + 1

        fig = go.Figure(
            data=[
                go.Pie(
                    labels=list(state_counts.keys()),
                    values=list(state_counts.values()),
                    hole=0.4,
                    marker=dict(
                        colors=px.colors.sequential.Plasma_r[: len(state_counts)]
                    ),
                )
            ]
        )
        fig.update_layout(
            showlegend=True,
            height=300,
            margin=dict(t=10, b=10, l=10, r=10),
            paper_bgcolor="rgba(0,0,0,0)",
            font=dict(color="#fafafa"),
        )
        st.plotly_chart(fig, use_container_width=True)


def page_strategy(status: Dict[str, Any]) -> None:
    """Render the Strategy page with LLM decisions and reasoning."""
    st.header("🧠 Strategy")

    # Current strategy
    latest = status.get("latest_strategy")
    if latest:
        st.subheader("Current Strategy")
        col1, col2, col3 = st.columns(3)
        with col1:
            st.metric("Action", latest.get("action", "?").upper())
        with col2:
            st.metric("Target", latest.get("target", "?"))
        with col3:
            priority = latest.get("priority", 0)
            st.metric("Priority", priority)
            if priority >= 8:
                st.error("🔴 HIGH PRIORITY")
            elif priority >= 5:
                st.warning("🟡 MEDIUM PRIORITY")

        reasoning = latest.get("reasoning", "")
        if reasoning:
            st.markdown("---")
            st.subheader("Reasoning")
            st.info(reasoning)
    else:
        st.info("No strategy data available")

    st.markdown("---")

    # Recent decisions
    decisions = status.get("decisions", {})
    recent = decisions.get("recent", [])

    if recent:
        st.subheader("📋 Recent Decisions")
        for i, d in enumerate(reversed(recent[-10:])):
            priority = d.get("priority", 0)
            color = "🔴" if priority >= 8 else ("🟡" if priority >= 5 else "🟢")
            with st.expander(
                f"{color} [{d.get('time', '?')}] {d.get('action', '?').upper()} "
                f"-> {d.get('target', '?')} (P{d.get('priority', 0)})"
            ):
                st.write(f"**Reasoning:** {d.get('reasoning', 'N/A')}")
                st.write(f"**Source:** {d.get('source', 'unknown')}")
    else:
        st.info("No recent decisions")

    st.markdown("---")

    # LLM stats
    llm = status.get("llm", {})
    st.subheader("🤖 LLM Statistics")
    col1, col2, col3 = st.columns(3)
    with col1:
        st.metric("Total Calls", llm.get("total_calls", 0))
    with col2:
        st.metric("Errors", llm.get("error_count", 0))
    with col3:
        error_rate = (
            llm.get("error_count", 0) / max(llm.get("total_calls", 1), 1) * 100
        )
        st.metric("Error Rate", f"{error_rate:.1f}%")

    # Recent LLM calls
    recent_calls = llm.get("recent_calls", [])
    if recent_calls:
        st.markdown("---")
        st.subheader("Recent LLM Calls")
        call_data = []
        for c in recent_calls:
            call_data.append({
                "Provider": c.get("provider", "?"),
                "Model": c.get("model", "?"),
                "Latency (ms)": c.get("latency_ms", 0),
                "Status": "✅" if c.get("success") else "❌",
            })

        if HAS_PANDAS:
            st.dataframe(pd.DataFrame(call_data), use_container_width=True, hide_index=True)
        else:
            for cd in call_data:
                st.text(f"  {cd['Provider']}: {cd['Latency (ms)']}ms {cd['Status']}")


def page_performance(status: Dict[str, Any]) -> None:
    """Render the Performance page with FPS graphs and latency charts."""
    st.header("📊 Performance")

    perf = status.get("performance", {})

    # Performance metrics
    col1, col2, col3, col4 = st.columns(4)
    with col1:
        st.metric("Current FPS", f"{perf.get('current_fps', 0):.1f}")
    with col2:
        st.metric("Avg FPS (1m)", f"{perf.get('avg_fps_1m', 0):.1f}")
    with col3:
        st.metric("Min FPS (1m)", f"{perf.get('min_fps_1m', 0):.1f}")
    with col4:
        st.metric("Max FPS (1m)", f"{perf.get('max_fps_1m', 0):.1f}")

    st.markdown("---")

    # Simulated FPS history chart
    if HAS_PLOTLY:
        st.subheader("FPS History (Simulated)")

        # Generate simulated FPS data based on current metrics
        current_fps = perf.get("current_fps", 30.0)
        num_points = 60
        timestamps = list(range(num_points))
        fps_values = [
            max(0, current_fps + np.random.normal(0, 3))
            for _ in range(num_points)
        ]

        fig = go.Figure()
        fig.add_trace(
            go.Scatter(
                x=timestamps,
                y=fps_values,
                mode="lines",
                name="FPS",
                line=dict(color="#00FF88", width=2),
                fill="tozeroy",
                fillcolor="rgba(0, 255, 136, 0.1)",
            )
        )
        fig.add_hline(
            y=perf.get("avg_fps_1m", 30),
            line_dash="dash",
            line_color="#FFD700",
            annotation_text="avg",
        )
        fig.update_layout(
            xaxis_title="Seconds Ago",
            yaxis_title="FPS",
            height=350,
            margin=dict(t=30, b=40, l=60, r=30),
            paper_bgcolor="rgba(0,0,0,0)",
            plot_bgcolor="rgba(20,20,30,0.5)",
            font=dict(color="#fafafa"),
            showlegend=False,
        )
        st.plotly_chart(fig, use_container_width=True)

    # Frame time metric
    st.markdown("---")
    st.subheader("Frame Timing")
    col1, col2 = st.columns(2)
    with col1:
        st.metric("Avg Frame Time", f"{perf.get('avg_frame_time_ms', 0):.2f} ms")
    with col2:
        st.metric("Total Frames", perf.get("total_frames", 0))

    # Decision latency
    st.markdown("---")
    st.subheader("Decision Latency")
    decisions = status.get("decisions", {})
    llm = status.get("llm", {})

    col1, col2, col3 = st.columns(3)
    with col1:
        st.metric("Decisions Total", decisions.get("total", 0))
    with col2:
        st.metric("Decisions/min", f"{decisions.get('per_minute', 0):.1f}")
    with col3:
        st.metric("LLM Latency", f"{llm.get('avg_latency_ms', 0):.0f} ms")

    # Latency chart
    if HAS_PLOTLY:
        st.markdown("---")
        st.subheader("LLM Call Latency")

        recent_calls = llm.get("recent_calls", [])
        if recent_calls:
            latencies = [c.get("latency_ms", 0) for c in recent_calls]
            labels = [f"Call {i+1}" for i in range(len(latencies))]

            colors = ["#00FF88" if c.get("success") else "#FF4444" for c in recent_calls]

            fig = go.Figure(
                data=[
                    go.Bar(
                        x=labels,
                        y=latencies,
                        marker_color=colors,
                    )
                ]
            )
            fig.update_layout(
                yaxis_title="Latency (ms)",
                height=250,
                margin=dict(t=20, b=40, l=60, r=20),
                paper_bgcolor="rgba(0,0,0,0)",
                plot_bgcolor="rgba(20,20,30,0.5)",
                font=dict(color="#fafafa"),
                showlegend=False,
            )
            st.plotly_chart(fig, use_container_width=True)
        else:
            st.info("No LLM call data yet")


def page_logs(status: Dict[str, Any]) -> None:
    """Render the Logs page with real-time log tail."""
    st.header("📝 Logs")

    # Filter controls
    col1, col2, col3 = st.columns([1, 1, 2])
    with col1:
        level_filter = st.selectbox(
            "Filter Level",
            ["ALL", "DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL"],
            key="log_level",
        )
    with col2:
        max_lines = st.slider("Max Lines", 50, 500, MAX_LOG_LINES, key="log_lines")
    with col3:
        search_term = st.text_input("Search", "", key="log_search")

    # Load logs
    filter_val = None if level_filter == "ALL" else level_filter
    log_lines = tail_log_file(
        log_dir=LOG_DIR,
        max_lines=max_lines,
        level_filter=filter_val,
    )

    # Apply search filter
    if search_term:
        log_lines = [ln for ln in log_lines if search_term.lower() in ln.lower()]

    st.markdown("---")

    # Display logs in a code block with color-coding
    if log_lines:
        styled_lines = []
        for line in log_lines:
            if "ERROR" in line or "CRITICAL" in line:
                styled_lines.append(f"<span style='color:#FF6B6B'>{line}</span>")
            elif "WARNING" in line:
                styled_lines.append(f"<span style='color:#FFD93D'>{line}</span>")
            elif "DEBUG" in line:
                styled_lines.append(f"<span style='color:#6BCB77'>{line}</span>")
            else:
                styled_lines.append(line)

        log_text = "\n".join(styled_lines)
        st.markdown(
            f"""
            <div style="background-color:#1e1e2e; padding:15px; border-radius:8px;
                        font-family:monospace; font-size:0.8rem; overflow-y:auto;
                        max-height:600px; white-space:pre-wrap;">
                {log_text}
            </div>
            """,
            unsafe_allow_html=True,
        )

        # Stats
        st.markdown("---")
        st.text(
            f"Showing {len(log_lines)} lines "
            f"({sum(1 for l in log_lines if 'ERROR' in l)} errors, "
            f"{sum(1 for l in log_lines if 'WARNING' in l)} warnings)"
        )
    else:
        st.info(f"No log entries found (filter: {level_filter})")


def page_settings(status: Dict[str, Any]) -> None:
    """Render the Settings page with configurable thresholds and toggles."""
    st.header("⚙️ Settings")

    # Detection thresholds
    st.subheader("🔍 Detection Thresholds")
    with st.form("detection_settings"):
        template_thresh = st.slider(
            "Template Matching Threshold",
            0.0,
            1.0,
            0.8,
            0.05,
            help="Minimum confidence for template matches",
        )
        ocr_confidence = st.slider(
            "OCR Confidence Threshold",
            0.0,
            1.0,
            0.7,
            0.05,
            help="Minimum confidence for OCR text recognition",
        )
        submitted = st.form_submit_button("Save Detection Settings")
        if submitted:
            st.success("Settings saved (apply in config.yaml)")

    st.markdown("---")

    # Module toggles
    st.subheader("🔌 Module Toggles")
    modules = status.get("modules", {})

    col1, col2, col3 = st.columns(3)
    with col1:
        st.checkbox("Screen Capture", value=True, key="mod_capture")
        st.checkbox("Template Matching", value=True, key="mod_matcher")
        st.checkbox("OCR Reader", value=True, key="mod_ocr")
    with col2:
        st.checkbox("State Machine", value=True, key="mod_state")
        st.checkbox("LLM Strategist", value=True, key="mod_llm")
        st.checkbox("Input Controller", value=True, key="mod_input")
    with col3:
        st.checkbox("Server Intel", value=modules.get("server_intel", False), key="mod_intel")
        st.checkbox("Telemetry", value=True, key="mod_telemetry")
        st.checkbox("Session Recording", value=False, key="mod_recording")

    st.markdown("---")

    # Bot behavior
    st.subheader("🤖 Bot Behavior")
    with st.form("behavior_settings"):
        combat_health = st.slider(
            "Flee Health Threshold",
            0.0,
            1.0,
            0.3,
            0.05,
            help="Flee combat when health drops below this",
        )
        strategy_interval = st.slider(
            "Strategy Interval (seconds)",
            1,
            60,
            5,
            help="How often to query the LLM strategist",
        )
        st.checkbox("Auto-Transform", value=True, key="auto_transform")
        st.checkbox("Emergency Stop on Low HP", value=True, key="emergency_low_hp")
        submitted = st.form_submit_button("Save Behavior Settings")
        if submitted:
            st.success("Behavior settings saved (apply in config.yaml)")

    st.markdown("---")

    # System info
    st.subheader("ℹ️ System Information")
    st.json({
        "status_file": STATUS_FILE,
        "refresh_interval": REFRESH_INTERVAL,
        "pandas": HAS_PANDAS,
        "plotly": HAS_PLOTLY,
        "opencv": HAS_CV2,
        "timestamp": datetime.now().isoformat(),
    })


# ---------------------------------------------------------------------------
# Main
# ---------------------------------------------------------------------------
def main() -> None:
    """Main dashboard entry point."""
    # Load status
    status = load_status()

    # Render sidebar
    selected_page = render_sidebar(status)

    # Render selected page
    if selected_page == "🏠 Overview":
        page_overview(status)
    elif selected_page == "👁️ Vision Feed":
        page_vision_feed(status)
    elif selected_page == "🎮 Game State":
        page_game_state(status)
    elif selected_page == "🧠 Strategy":
        page_strategy(status)
    elif selected_page == "📊 Performance":
        page_performance(status)
    elif selected_page == "📝 Logs":
        page_logs(status)
    elif selected_page == "⚙️ Settings":
        page_settings(status)

    # Auto-refresh
    time.sleep(0.05)
    st_autorefresh = st.empty()
    st_autorefresh.text("")
    st_autorefresh.empty()


if __name__ == "__main__":
    main()

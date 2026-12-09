"""Componentes visuales reutilizables de la interfaz Streamlit."""

from __future__ import annotations

import html
from datetime import datetime
from typing import Any

import pandas as pd
import streamlit as st

from ..clock import from_iso

PRIMARY = "#1D4ED8"

CSS = """
<style>
:root { --et-primary: #1D4ED8; --et-border: #E2E8F0; --et-muted: #64748B; --et-soft: #F8FAFC; }
.block-container { padding-top: 1.6rem; padding-bottom: 3rem; max-width: 1400px; }
h1, h2, h3 { letter-spacing: -0.01em; }
.et-header { display:flex; justify-content:space-between; align-items:flex-end; gap:1rem;
             border-bottom:1px solid var(--et-border); padding-bottom:.8rem; margin-bottom:1.2rem; }
.et-header h1 { font-size:1.65rem; margin:0; color:#0F172A; }
.et-header p { margin:.2rem 0 0 0; color:var(--et-muted); font-size:.92rem; }
.et-meta { text-align:right; color:var(--et-muted); font-size:.82rem; line-height:1.5; }
.et-card { background:#FFFFFF; border:1px solid var(--et-border); border-radius:12px; padding:1rem 1.1rem;
           height:100%; box-shadow:0 1px 2px rgba(15,23,42,.04); }
.et-kpi-label { color:var(--et-muted); font-size:.78rem; text-transform:uppercase; letter-spacing:.04em; }
.et-kpi-value { color:#0F172A; font-size:1.75rem; font-weight:650; margin-top:.15rem; }
.et-kpi-help { color:var(--et-muted); font-size:.8rem; margin-top:.1rem; }
.et-badge { display:inline-block; padding:.12rem .55rem; border-radius:999px; font-size:.75rem; font-weight:600; }
.et-blue { background:#DBEAFE; color:#1E40AF; } .et-green { background:#DCFCE7; color:#166534; }
.et-amber { background:#FEF3C7; color:#92400E; } .et-red { background:#FEE2E2; color:#991B1B; }
.et-gray { background:#F1F5F9; color:#334155; }
.et-source-title { font-weight:600; color:#0F172A; margin-bottom:.15rem; }
.et-small { color:var(--et-muted); font-size:.82rem; }
.et-alert { border-left:4px solid var(--et-primary); background:var(--et-soft); border-radius:8px;
            padding:.7rem .9rem; margin-bottom:.6rem; }
.et-alert.alta { border-left-color:#DC2626; } .et-alert.media { border-left-color:#D97706; }
.et-alert.info { border-left-color:#2563EB; }
.et-alert b { color:#0F172A; }
.et-brand { font-size:1.35rem; font-weight:700; color:var(--et-primary); }
.et-brand-sub { color:var(--et-muted); font-size:.8rem; margin-top:-.2rem; }
</style>
"""

STATUS_COLORS = {
    "Entregada a tiempo": "background-color:#DCFCE7;color:#166534",
    "Entregada tarde": "background-color:#FEF3C7;color:#92400E",
    "Pendiente (plazo abierto)": "background-color:#DBEAFE;color:#1E40AF",
    "Sin entrega registrada": "background-color:#F1F5F9;color:#475569",
    "available": "background-color:#DCFCE7;color:#166534",
    "occupied": "background-color:#DBEAFE;color:#1E40AF",
    "maintenance": "background-color:#FEE2E2;color:#991B1B",
    "alto": "background-color:#FEE2E2;color:#991B1B",
    "medio": "background-color:#FEF3C7;color:#92400E",
    "bajo": "background-color:#DCFCE7;color:#166534",
}

RESOURCE_LABELS = {"available": "Disponible", "occupied": "Ocupado", "maintenance": "Mantenimiento", "sin datos": "Sin datos"}
SOURCE_LABELS = {"lms": "LMS", "academic": "Académico", "iot": "IoT"}
_MONTHS = ["ene", "feb", "mar", "abr", "may", "jun", "jul", "ago", "sep", "oct", "nov", "dic"]


def inject_css() -> None:
    st.markdown(CSS, unsafe_allow_html=True)


def fmt_dt(value: Any, with_time: bool = True) -> str:
    if value in (None, ""):
        return "—"
    dt = from_iso(value) if isinstance(value, str) else value
    if not isinstance(dt, datetime):
        return str(value)
    text = f"{dt.day:02d} {_MONTHS[dt.month - 1]} {dt.year}"
    return f"{text} {dt.hour:02d}:{dt.minute:02d}" if with_time else text


def fmt_num(value: Any, decimals: int = 1) -> str:
    if value is None:
        return "Sin registro"
    return f"{value:.{decimals}f}".replace(".", ",")


def header(title: str, subtitle: str, meta_lines: list[str]) -> None:
    meta = "<br>".join(html.escape(m) for m in meta_lines)
    st.markdown(
        f'<div class="et-header"><div><h1>{html.escape(title)}</h1><p>{html.escape(subtitle)}</p></div>'
        f'<div class="et-meta">{meta}</div></div>',
        unsafe_allow_html=True,
    )


def kpi(label: str, value: Any, help_text: str = "") -> None:
    st.markdown(
        f'<div class="et-card"><div class="et-kpi-label">{html.escape(label)}</div>'
        f'<div class="et-kpi-value">{html.escape(str(value))}</div>'
        f'<div class="et-kpi-help">{html.escape(help_text)}</div></div>',
        unsafe_allow_html=True,
    )


def badge(text: str, color: str = "blue") -> str:
    return f'<span class="et-badge et-{color}">{html.escape(text)}</span>'


def status_badge(status: str) -> str:
    color = {
        "applied": "green", "no_change": "gray", "duplicate": "amber", "rejected": "red",
    }.get(status, "blue")
    label = {
        "applied": "Aplicado", "no_change": "Aceptado sin cambios", "duplicate": "Duplicado", "rejected": "Rechazado",
    }.get(status, status)
    return badge(label, color)


def card(inner_html: str) -> None:
    st.markdown(f'<div class="et-card">{inner_html}</div>', unsafe_allow_html=True)


def alert(severity: str, title: str, message: str, rationale: str = "") -> None:
    extra = f'<div class="et-small" style="margin-top:.3rem">{html.escape(rationale)}</div>' if rationale else ""
    st.markdown(
        f'<div class="et-alert {html.escape(severity)}"><b>{html.escape(title)}</b><br>'
        f'<span>{html.escape(message)}</span>{extra}</div>',
        unsafe_allow_html=True,
    )


def table(data: pd.DataFrame | list[dict[str, Any]], styled_columns: list[str] | None = None, **kwargs: Any) -> None:
    """Muestra una tabla a todo el ancho, compatible con versiones nuevas y anteriores de Streamlit."""
    df = data if isinstance(data, pd.DataFrame) else pd.DataFrame(data)
    shown: Any = df
    if styled_columns:
        cols = [c for c in styled_columns if c in df.columns]
        if cols:
            shown = df.style.map(lambda v: STATUS_COLORS.get(v, ""), subset=cols)
    try:
        st.dataframe(shown, hide_index=True, width="stretch", **kwargs)
    except Exception:  # versiones anteriores sin width="stretch"
        st.dataframe(shown, hide_index=True, use_container_width=True, **kwargs)


def section(title: str, caption: str = "") -> None:
    st.markdown(f"#### {title}")
    if caption:
        st.caption(caption)

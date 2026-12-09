"""Punto de entrada de la interfaz web de EduTwin.

Ejecutar con:  streamlit run app.py
"""

from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
if str(ROOT / "src") not in sys.path:  # permite ejecutar sin instalar el paquete
    sys.path.insert(0, str(ROOT / "src"))

import streamlit as st  # noqa: E402

from edutwin.security import ROLES, PermissionDenied, Principal  # noqa: E402
from edutwin.services import EduTwinService  # noqa: E402
from edutwin.ui import components as ui  # noqa: E402
from edutwin.ui import pages  # noqa: E402

DATA_DIR = ROOT / "data"
DB_PATH = DATA_DIR / "edutwin.db"
MODEL_PATH = DATA_DIR / "models" / "risk_model.joblib"

st.set_page_config(page_title="EduTwin", page_icon="🎓", layout="wide")
ui.inject_css()


@st.cache_resource(show_spinner="Cargando la experiencia educativa simulada…")
def get_service() -> EduTwinService:
    service = EduTwinService(DB_PATH, MODEL_PATH)
    service.initialize()
    return service


svc = get_service()

PAGES = {
    "Panel general": pages.page_overview,
    "Gemelo digital": pages.page_twin,
    "Analítica predictiva": pages.page_analytics,
    "Eventos y trazabilidad": pages.page_trace,
}
PAGES_BY_ROLE = {
    "docente": ["Panel general", "Gemelo digital", "Analítica predictiva", "Eventos y trazabilidad"],
    "investigador": ["Panel general", "Gemelo digital", "Analítica predictiva", "Eventos y trazabilidad"],
    "simulacion": ["Panel general", "Gemelo digital", "Eventos y trazabilidad"],
    "estudiante": ["Mi progreso"],
}

with st.sidebar:
    st.markdown('<div class="et-brand">EduTwin</div><div class="et-brand-sub">Gemelo digital educativo · prueba de concepto</div>', unsafe_allow_html=True)
    st.divider()
    role = st.selectbox("Perfil", list(ROLES), index=3, format_func=lambda r: ROLES[r])
    student_id = None
    if role == "estudiante":
        student_id = st.selectbox(
            "Estudiante ficticio",
            [s.student_id for s in svc.exp.students],
            format_func=lambda sid: f"{sid} · {svc.exp.student(sid).name}",
        )
    principal = Principal(role, student_id)
    st.caption("Perfil simulado para la demostración: el prototipo no autentica usuarios. Los permisos se verifican en los servicios.")

    options = PAGES_BY_ROLE[role]
    page = st.radio("Navegación", options, label_visibility="collapsed") if len(options) > 1 else options[0]

    if role == "investigador":
        st.divider()
        with st.expander("Administración"):
            fmt = st.radio(
                "Formato del LMS (adaptador)",
                ["moodle", "xapi"],
                index=0 if svc.lms_format == "moodle" else 1,
                format_func=lambda f: {"moodle": "Registro tipo Moodle (v1)", "xapi": "Sentencias tipo xAPI (v2)"}[f],
                help="Sustituye solo el adaptador del LMS. El núcleo, la analítica y la interfaz no cambian.",
            )
            if fmt != svc.lms_format and st.button("Aplicar cambio de adaptador"):
                svc.set_lms_format(principal, fmt)
                st.session_state["flash"] = ("success", f"Adaptador del LMS sustituido por «{fmt}».")
                st.rerun()
            seed = st.number_input("Semilla de la experiencia", min_value=1, max_value=99999, value=svc.seed, step=1)
            if st.button("Reiniciar la simulación"):
                svc.reset(principal, int(seed))
                st.session_state.pop("sim_result", None)
                st.session_state["flash"] = ("success", f"Simulación reiniciada con la semilla {int(seed)}.")
                st.rerun()

    st.divider()
    st.caption(f"Simulación: {ui.fmt_dt(svc.sim_now())}\n\nVersión del estado: {svc.core.version()}")
    st.caption("Todos los datos son sintéticos.")

try:
    if page == "Mi progreso":
        pages.page_student(svc, principal)
    else:
        PAGES[page](svc, principal)
except PermissionDenied as exc:
    st.error(f"Acceso denegado: {exc}")

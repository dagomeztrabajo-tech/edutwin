"""Pantallas de EduTwin.

Las pantallas solo llaman a ``EduTwinService``: no contienen reglas del
gemelo ni consultas SQL. Las acciones guardan su resultado en
``st.session_state`` y luego llaman ``st.rerun()``, para que el estado que se
muestra siempre sea el posterior a la acción.
"""

from __future__ import annotations

import html
from typing import Any

import pandas as pd
import streamlit as st

from ..analytics.risk import DISCLAIMER
from ..experience import TARGET_ACTIVITY
from ..security import PERMISSIONS, PermissionDenied, Principal
from ..services import PHASE_CLOSED, EduTwinService, ServiceError
from ..simulation.generator import INVALID_KINDS, SCENARIOS, ScenarioError
from . import components as ui

INTERVENTION_KINDS = ["Contacto de acompañamiento", "Recordatorio de entrega", "Asesoría académica"]


def _val(value: Any) -> str:
    """Valor de un cambio de estado para mostrar: «—» cuando no había valor."""
    return "—" if value is None else str(value)


def can(principal: Principal, operation: str) -> bool:
    """Solo decide qué controles mostrar. La autorización real está en los servicios."""
    return principal.role in PERMISSIONS.get(operation, frozenset())


def _phase_label(svc: EduTwinService) -> str:
    return f"Plazo de {TARGET_ACTIVITY} cerrado" if svc.phase == PHASE_CLOSED else f"Plazo de {TARGET_ACTIVITY} abierto"


def _flash() -> None:
    """Muestra el mensaje de la última acción (si existe)."""
    message = st.session_state.pop("flash", None)
    if message:
        kind, text = message
        getattr(st, kind)(text)


def _run(action, success: str | None = None) -> Any:
    try:
        result = action()
    except PermissionDenied as exc:
        st.session_state["flash"] = ("error", f"Acceso denegado: {exc}")
        return None
    except (ServiceError, ScenarioError, ValueError) as exc:
        st.session_state["flash"] = ("warning", str(exc))
        return None
    if success:
        st.session_state["flash"] = ("success", success)
    return result


# ======================================================================
# 1. Panel general
# ======================================================================
def page_overview(svc: EduTwinService, principal: Principal) -> None:
    data = svc.overview(principal)
    exp = data["experiencia"]
    ui.header(
        f"{exp['asignatura']} · {exp['periodo']}",
        f"Experiencia educativa simulada {exp['id']} · {exp['docente']}",
        [f"Momento de la simulación: {ui.fmt_dt(data['sim_now'])}", f"Versión del estado: {data['version']}", _phase_label(svc)],
    )
    _flash()

    cols = st.columns(6)
    with cols[0]:
        ui.kpi("Estudiantes inscritos", f"{data['inscritos']}/{data['estudiantes']}", "ficticios")
    with cols[1]:
        ui.kpi("Actividades", data["actividades"], "en la asignatura")
    with cols[2]:
        ui.kpi("Entregas", data["entregas"], f"{data['entregas_a_tiempo']} a tiempo")
    with cols[3]:
        ui.kpi("Promedio de notas", ui.fmt_num(data["promedio_notas"], 2), f"{data['notas_registradas']} notas registradas")
    with cols[4]:
        ui.kpi("Eventos aceptados", data["eventos"], f"{data['eventos_aplicados']} cambiaron el estado")
    with cols[5]:
        ui.kpi("Eventos rechazados", data["rechazados"], "por validación")

    st.write("")
    left, right = st.columns([1, 1.25])
    with left:
        ui.section("Estado de las fuentes", "Cada fuente llega en su propio formato y entra por su adaptador.")
        for s in data["fuentes"]:
            active = ui.badge("Con datos", "green") if s["aceptados"] else ui.badge("Sin datos", "gray")
            ui.card(
                f'<div class="et-source-title">{html.escape(s["fuente"])} {active}</div>'
                f'<div class="et-small">Adaptador: {html.escape(s["adaptador"])}</div>'
                f'<div class="et-small">Aceptados: <b>{s["aceptados"]}</b> · Rechazados: <b>{s["rechazados"]}</b>'
                f' · Último evento: {ui.fmt_dt(s["ultimo_evento"])}</div>'
            )
            st.write("")
    with right:
        ui.section("Entregas por actividad", "Calculado a partir del estado actual del gemelo.")
        chart = pd.DataFrame(
            {
                "A tiempo": [a["a_tiempo"] for a in data["actividades_resumen"]],
                "Tarde": [a["tarde"] for a in data["actividades_resumen"]],
                "Pendientes": [a["pendientes"] for a in data["actividades_resumen"]],
                "Sin registro": [a["sin_registro"] for a in data["actividades_resumen"]],
            },
            index=[a["activity_id"] for a in data["actividades_resumen"]],
        )
        st.bar_chart(chart, color=["#1D4ED8", "#F59E0B", "#93C5FD", "#CBD5E1"], height=300)

    ui.section("Actividades")
    ui.table(_activity_table(data["actividades_resumen"]))

    ui.section("Eventos recientes")
    ui.table(_events_table(data["recientes"]))


def _activity_table(summary: list[dict[str, Any]]) -> pd.DataFrame:
    return pd.DataFrame(
        [
            {
                "Actividad": f"{a['activity_id']} · {a['actividad']}",
                "Fecha límite": ui.fmt_dt(a["fecha_limite"]),
                "Plazo": a["plazo"],
                "Laboratorio": "Sí" if a["laboratorio"] else "No",
                "A tiempo": a["a_tiempo"],
                "Tarde": a["tarde"],
                "Pendientes": a["pendientes"],
                "Sin entrega registrada": a["sin_registro"],
                "Notas registradas": a["notas_registradas"],
                "Promedio": ui.fmt_num(a["promedio"], 2),
            }
            for a in summary
        ]
    )


def _events_table(events: list[dict[str, Any]]) -> pd.DataFrame:
    return pd.DataFrame(
        [
            {
                "#": e["seq"],
                "Fuente": ui.SOURCE_LABELS.get(e["source"], e["source"]),
                "Tipo": e["event_type"],
                "Entidad": e["entity_id"],
                "Ocurrió": ui.fmt_dt(e["occurred_at"]),
                "Aplicado": "Sí" if e["applied"] else "No",
                "Versión": e["state_version"],
                "Nota": e["note"] or "",
            }
            for e in events
        ]
    )


# ======================================================================
# 2. Gemelo digital
# ======================================================================
def page_twin(svc: EduTwinService, principal: Principal) -> None:
    state = svc.twin_state(principal)
    meta = state["meta"]
    ui.header(
        "Gemelo digital",
        "Representación actualizable de la experiencia educativa Programación I",
        [
            f"Versión del estado: {meta.get('version', 0)}",
            f"Última actualización (tiempo del evento): {ui.fmt_dt(meta.get('updated_at'))}",
            f"Momento de la simulación: {ui.fmt_dt(state['sim_now'])}",
        ],
    )
    _flash()

    if can(principal, "ingest_events"):
        _simulator_panel(svc, principal)

    tabs = st.tabs(["Estudiantes", "Actividades", "Participación", "Laboratorio", "Cambios recientes", "Identidades"])
    with tabs[0]:
        st.caption(
            "«Pendiente» significa que el plazo sigue abierto. «Sin entrega registrada» significa que no llegó ningún "
            "evento de entrega: el gemelo no afirma que el estudiante haya incumplido. «Sin registro» en una nota "
            "indica que el sistema académico no ha enviado la calificación."
        )
        rows = []
        for r in state["estudiantes"]:
            row = {"ID": r["student_id"], "Estudiante": r["nombre"]}
            for a in ("A01", "A02", "A03", "A04"):
                row[a] = r[f"{a}_estado"]
                row[f"Nota {a}"] = ui.fmt_num(r[f"{a}_nota"])
            rows.append(row)
        ui.table(rows, styled_columns=["A01", "A02", "A03", "A04"], height=560)
    with tabs[1]:
        ui.table(_activity_table(state["actividades"]))
    with tabs[2]:
        part = pd.DataFrame(
            [
                {
                    "ID": r["student_id"],
                    "Estudiante": r["nombre"],
                    "Consultas de material": r["consultas"],
                    "Participaciones en foro": r["participaciones"],
                    "Última actividad": ui.fmt_dt(r["ultima_actividad"]),
                }
                for r in state["estudiantes"]
            ]
        )
        st.bar_chart(part.set_index("ID")[["Consultas de material", "Participaciones en foro"]], color=["#1D4ED8", "#93C5FD"], height=280)
        ui.table(part)
    with tabs[3]:
        cols = st.columns(len(state["recursos"]))
        colors = {"available": "green", "occupied": "blue", "maintenance": "red"}
        for col, r in zip(cols, state["recursos"]):
            with col:
                ui.card(
                    f'<div class="et-source-title">{html.escape(r["resource_id"])}</div>'
                    f'{ui.badge(ui.RESOURCE_LABELS.get(r["estado"], r["estado"]), colors.get(r["estado"], "gray"))}'
                    f'<div class="et-small" style="margin-top:.4rem">Actividad: {html.escape(r["actividad"] or "—")}</div>'
                    f'<div class="et-small">Desde: {ui.fmt_dt(r["desde"])}</div>'
                )
        st.caption("Los eventos IoT se vinculan con recursos y actividades, nunca con el rendimiento de un estudiante.")
    with tabs[4]:
        ui.table(
            [
                {
                    "Versión": c["version"],
                    "Fuente": ui.SOURCE_LABELS.get(c["source"], c["source"]),
                    "Evento": c["event_type"],
                    "Entidad": c["entity_id"],
                    "Campo": c["field"],
                    "Antes": "—" if c["old_value"] is None else str(c["old_value"]),
                    "Después": str(c["new_value"]),
                    "ID del evento": c["event_id"][:8],
                }
                for c in state["cambios"]
            ]
        )
    with tabs[5]:
        st.caption("Correspondencia de identificadores: cada fuente usa su propio código para el mismo estudiante ficticio.")
        ui.table(
            [{"Canónico": r["canonico"], "LMS": r["lms"], "Sistema académico": r["academico"]} for r in state["identidades"]]
        )


def _simulator_panel(svc: EduTwinService, principal: Principal) -> None:
    with st.container(border=True):
        st.markdown("**Simulador de eventos**")
        st.caption(f"Formato actual del LMS: {svc.lms_format}. Los registros se generan en el formato propio de cada fuente.")
        students = [s.student_id for s in svc.exp.students]
        activities = [a.activity_id for a in svc.exp.activities]
        tab_ok, tab_bad, tab_time = st.tabs(["Escenario válido", "Evento inválido", "Avanzar la simulación"])

        with tab_ok:
            c1, c2, c3 = st.columns([2, 1, 1])
            scenario = c1.selectbox("Escenario", list(SCENARIOS), format_func=lambda k: SCENARIOS[k], key="sc_name")
            student = c2.selectbox("Estudiante", students, index=4, key="sc_student")
            activity = c3.selectbox("Actividad", activities, index=3, key="sc_activity")
            if st.button("Generar y procesar", type="primary", key="sc_run"):
                result = _run(lambda: svc.run_scenario(principal, scenario, student, activity))
                if result is not None:
                    st.session_state["sim_result"] = result
                st.rerun()

        with tab_bad:
            c1, c2 = st.columns([2, 1])
            kind = c1.selectbox("Tipo de error", list(INVALID_KINDS), format_func=lambda k: INVALID_KINDS[k], key="inv_kind")
            student_bad = c2.selectbox("Estudiante", students, index=4, key="inv_student")
            if st.button("Enviar evento inválido", key="inv_run"):
                result = _run(lambda: svc.run_invalid(principal, kind, student_bad))
                if result is not None:
                    st.session_state["sim_result"] = result
                st.rerun()

        with tab_time:
            interventions = svc.interventions()
            st.write(
                f"Avanza el reloj de la simulación hasta después del vencimiento de {TARGET_ACTIVITY}. "
                + ("El simulador tendrá en cuenta la intervención registrada por el docente." if len(interventions) == 1
                 else f"El simulador tendrá en cuenta las {len(interventions)} intervenciones registradas por el docente.")
            )
            disabled = svc.phase == PHASE_CLOSED or not can(principal, "advance_simulation")
            if st.button(f"Cerrar el plazo de {TARGET_ACTIVITY}", disabled=disabled, key="close_a04"):
                results = _run(lambda: svc.close_target_activity(principal))
                if results is not None:
                    applied = sum(1 for r in results if r.status == "applied")
                    st.session_state["flash"] = ("success", f"Plazo cerrado: {len(results)} eventos recibidos, {applied} aplicados.")
                st.rerun()

        result = st.session_state.get("sim_result")
        if result:
            st.markdown("**Resultado del último procesamiento**")
            for record, res in result:
                with st.expander(f"{record.description or record.source} · {ui.SOURCE_LABELS.get(record.source)}", expanded=True):
                    st.markdown(ui.status_badge(res.status), unsafe_allow_html=True)
                    if res.stage:
                        st.error(f"Rechazado en la etapa «{res.stage}»: {res.reason}")
                    if res.note:
                        st.info(res.note)
                    c1, c2, c3 = st.columns(3)
                    with c1:
                        st.caption("1 · Registro original de la fuente")
                        st.json(record.raw)
                    with c2:
                        st.caption("2 · Evento normalizado (modelo común)")
                        if res.event is not None:
                            st.json(res.event.model_dump(mode="json"))
                        else:
                            st.write("—")
                    with c3:
                        st.caption("3 · Cambios en el estado")
                        if res.changes:
                            ui.table([{"Campo": c.field, "Entidad": c.entity_id, "Antes": _val(c.old), "Después": _val(c.new)} for c in res.changes])
                            st.caption(f"Nueva versión del estado: {res.version}")
                        else:
                            st.write("Sin cambios en el estado.")


# ======================================================================
# 3. Analítica predictiva
# ======================================================================
def page_analytics(svc: EduTwinService, principal: Principal) -> None:
    ui.header(
        "Analítica predictiva",
        f"Riesgo simulado de no entregar a tiempo {TARGET_ACTIVITY} · regresión logística interpretable",
        [f"Momento de la simulación: {ui.fmt_dt(svc.sim_now())}", _phase_label(svc)],
    )
    _flash()
    st.warning(DISCLAIMER)

    model = svc.model_info()
    with st.expander("Modelo y evaluación", expanded=model is None):
        if model is None:
            st.info("Todavía no hay un modelo entrenado. Se entrenará con cohortes sintéticas (tarda unos segundos).")
        else:
            m = model.metrics
            c = st.columns(5)
            with c[0]:
                ui.kpi("Exactitud", ui.fmt_num(m["exactitud"], 3))
            with c[1]:
                ui.kpi("Precisión", ui.fmt_num(m["precision"], 3))
            with c[2]:
                ui.kpi("Exhaustividad", ui.fmt_num(m["exhaustividad"], 3))
            with c[3]:
                ui.kpi("ROC-AUC", ui.fmt_num(m["roc_auc"], 3) if m["roc_auc"] is not None else "—")
            with c[4]:
                ui.kpi("Muestras", f"{m['n_entrenamiento']}/{m['n_prueba']}", "entrenamiento / prueba")
            st.write("")
            left, right = st.columns(2)
            with left:
                cm = m["matriz_confusion"]
                st.caption(f"Matriz de confusión (umbral {m['umbral']}) en cohortes de prueba no vistas")
                ui.table(
                    pd.DataFrame(
                        {"Real: entrega a tiempo": [cm["vn"], cm["fp"]], "Real: no a tiempo": [cm["fn"], cm["vp"]]},
                        index=["Predicho: a tiempo", "Predicho: no a tiempo"],
                    ).reset_index(names="")
                )
            with right:
                st.caption("Coeficientes (variables estandarizadas)")
                from ..analytics.features import FEATURE_LABELS

                ui.table([{"Variable": FEATURE_LABELS[k], "Coeficiente": ui.fmt_num(v, 4)} for k, v in model.coefficients.items()])
            st.caption(
                f"Versión {model.version} · entrenado {ui.fmt_dt(model.trained_at)} · división por cohortes completas "
                f"({len(m['cohortes_entrenamiento'])} de entrenamiento, {len(m['cohortes_prueba'])} de prueba). "
                "Métricas altas con datos sintéticos no implican validez con datos reales."
            )
        if can(principal, "run_analytics") and st.button("Entrenar / reentrenar modelo", key="train"):
            with st.spinner("Generando cohortes sintéticas y entrenando…"):
                _run(lambda: svc.train(principal), "Modelo entrenado.")
            st.rerun()

    run = svc.latest_run()
    state_version = svc.core.version()
    c1, c2 = st.columns([1, 3])
    with c1:
        disabled = svc.phase == PHASE_CLOSED or not can(principal, "run_analytics")
        if st.button("Ejecutar estimación", type="primary", disabled=disabled, key="predict"):
            with st.spinner("Calculando variables desde el estado del gemelo…"):
                _run(lambda: svc.run_predictions(principal), "Estimación ejecutada.")
            st.rerun()
    with c2:
        if run:
            stale = " · el estado cambió desde esta estimación" if run["state_version"] != state_version and svc.phase != PHASE_CLOSED else ""
            st.caption(
                f"Última estimación #{run['run_id']} sobre la versión {run['state_version']} del estado, "
                f"con datos hasta {ui.fmt_dt(run['as_of'])} · modelo {run['model_version']}{stale}"
            )
        else:
            st.caption("Aún no se ha ejecutado ninguna estimación.")

    predictions = svc.predictions(principal) if run else []
    if not predictions:
        _alerts_and_interventions(svc, principal, [])
        return

    closed = svc.phase == PHASE_CLOSED
    ui.section("Estimaciones por estudiante", "Solo se estiman los estudiantes que aún no habían entregado A04 a tiempo.")
    rows = []
    for p in predictions:
        row = {
            "ID": p["student_id"],
            "Estudiante": p["nombre"],
            "Probabilidad": round(p["probability"], 3),
            "Nivel": p["level"],
            "Factor principal": p["factors"][0]["descripcion"],
            "Intervención": "Sí" if p["intervencion"] else "No",
        }
        if closed:
            row[f"Resultado observado {TARGET_ACTIVITY}"] = p["resultado_a04"]
        rows.append(row)
    ui.table(
        rows,
        styled_columns=["Nivel", f"Resultado observado {TARGET_ACTIVITY}"],
        column_config={"Probabilidad": st.column_config.ProgressColumn("Probabilidad", min_value=0.0, max_value=1.0, format="%.2f")},
    )

    ui.section("Factores de una estimación")
    options = {p["student_id"]: p for p in predictions}
    sid = st.selectbox("Estudiante", list(options), format_func=lambda k: f"{k} · {options[k]['nombre']}", key="factor_student")
    chosen = options[sid]
    left, right = st.columns([1.1, 1])
    with left:
        contrib = pd.DataFrame({"Contribución (log-odds)": [f["contribucion"] for f in chosen["factors"]]}, index=[f["descripcion"] for f in chosen["factors"]])
        st.bar_chart(contrib, horizontal=True, color="#1D4ED8", height=240)
    with right:
        st.markdown(f"**Probabilidad estimada: {chosen['probability'] * 100:.0f} % · nivel {chosen['level']}**")
        for f in chosen["factors"]:
            st.markdown(f"- {f.get('explicacion') or f['descripcion']}")
        st.caption("Contribución positiva: aumenta la estimación. Negativa: la reduce. Cálculo exacto del modelo lineal.")

    if closed:
        ui.section(
            "Estimación frente a resultado observado",
            "Las intervenciones registradas modifican el resultado, así que esta tabla no es una evaluación limpia del modelo.",
        )
        comp = pd.DataFrame(predictions)
        comp["Resultado"] = comp["resultado_a04"]
        summary = comp.groupby(["level", "Resultado"]).size().unstack(fill_value=0)
        summary = summary.reindex([lv for lv in ("alto", "medio", "bajo") if lv in summary.index])
        summary.index.name = "Nivel estimado"
        ui.table(summary.reset_index())

    _alerts_and_interventions(svc, principal, predictions)


def _alerts_and_interventions(svc: EduTwinService, principal: Principal, predictions: list[dict[str, Any]]) -> None:
    left, right = st.columns([1.4, 1])
    with left:
        ui.section("Alertas y recomendaciones para el docente", "Recomendaciones de revisión: la decisión es del docente.")
        alerts = svc.teacher_alerts(principal)
        if not alerts:
            st.info("No hay alertas.")
        for a in alerts[:15]:
            ui.alert(a["severity"], a["title"], a["message"], a["rationale"])
        if len(alerts) > 15:
            st.caption(f"… y {len(alerts) - 15} alertas más.")
    with right:
        ui.section("Intervenciones registradas", "Cierran el ciclo: el simulador las tiene en cuenta al avanzar.")
        interventions = svc.interventions()
        if interventions:
            ui.table(
                [
                    {"Estudiante": i["student_id"], "Tipo": i["kind"], "Nota": i["note"] or "", "Momento": ui.fmt_dt(i["sim_time"])}
                    for i in interventions
                ]
            )
        else:
            st.caption("Sin intervenciones.")
        if can(principal, "register_intervention") and svc.phase != PHASE_CLOSED:
            with st.form("intervention", clear_on_submit=True):
                ids = [p["student_id"] for p in predictions] or [s.student_id for s in svc.exp.students]
                sid = st.selectbox("Estudiante", ids)
                kind = st.selectbox("Tipo de intervención", INTERVENTION_KINDS)
                note = st.text_input("Nota (opcional)", max_chars=300)
                if st.form_submit_button("Registrar intervención"):
                    _run(lambda: svc.register_intervention(principal, sid, kind, note), f"Intervención registrada para {sid}.")
                    st.rerun()
        elif principal.role == "investigador":
            st.caption("Solo el perfil Docente puede registrar intervenciones.")


# ======================================================================
# 4. Eventos y trazabilidad
# ======================================================================
def page_trace(svc: EduTwinService, principal: Principal) -> None:
    ui.header(
        "Eventos y trazabilidad",
        "Recorrido de cada registro: fuente → adaptador → evento normalizado → cambios en el estado",
        [f"Versión del estado: {svc.core.version()}", f"Formato del LMS: {svc.lms_format}"],
    )
    _flash()
    tab_events, tab_rejected, tab_audit = st.tabs(["Eventos aceptados", "Eventos rechazados", "Auditoría de accesos"])

    with tab_events:
        c1, c2, c3 = st.columns([1, 1, 1])
        source = c1.selectbox("Fuente", ["Todas", "lms", "academic", "iot"], format_func=lambda s: ui.SOURCE_LABELS.get(s, s))
        applied_opt = c2.selectbox("Aplicación", ["Todos", "Aplicados", "No aplicados"])
        limit = c3.selectbox("Mostrar", [50, 200, 1000], index=1)
        applied = {"Todos": None, "Aplicados": True, "No aplicados": False}[applied_opt]
        events = svc.events(principal, None if source == "Todas" else source, applied, limit)
        ui.table(_events_table(events), height=320)
        st.caption("«No aplicado»: el evento es válido, pero no cambió el estado (fuera de orden, repetido en contenido o sin efecto).")
        if events:
            labels = {e["event_id"]: f"#{e['seq']} · {e['event_type']} · {e['entity_id']}" for e in events}
            event_id = st.selectbox("Ver el detalle de un evento", list(labels), format_func=lambda k: labels[k])
            detail = svc.event_detail(principal, event_id)
            if detail:
                st.markdown(
                    f"{ui.badge(ui.SOURCE_LABELS.get(detail['source'], detail['source']))} "
                    f"{ui.badge('Aplicado' if detail['applied'] else 'No aplicado', 'green' if detail['applied'] else 'gray')} "
                    f"<span class='et-small'>Ocurrió {ui.fmt_dt(detail['occurred_at'])} · recibido {ui.fmt_dt(detail['received_at'])} "
                    f"· versión {detail['state_version']}</span>",
                    unsafe_allow_html=True,
                )
                c1, c2, c3 = st.columns(3)
                with c1:
                    st.caption("Registro original")
                    st.json(detail["raw"])
                with c2:
                    st.caption("Evento normalizado")
                    st.json(
                        {
                            "event_id": detail["event_id"],
                            "source": detail["source"],
                            "source_record_id": detail["source_record_id"],
                            "event_type": detail["event_type"],
                            "entity_type": detail["entity_type"],
                            "entity_id": detail["entity_id"],
                            "occurred_at": detail["occurred_at"],
                            "received_at": detail["received_at"],
                            "payload": detail["payload"],
                            "trace": detail["trace"],
                        }
                    )
                with c3:
                    st.caption("Actualizaciones producidas")
                    if detail["cambios"]:
                        ui.table([{"Campo": c["field"], "Entidad": c["entity_id"], "Antes": _val(c["old_value"]), "Después": _val(c["new_value"])} for c in detail["cambios"]])
                    else:
                        st.write(detail["note"] or "Sin cambios.")

    with tab_rejected:
        rejected = svc.rejected(principal)
        if not rejected:
            st.info("No hay eventos rechazados. Pruebe el simulador de eventos inválidos en la pantalla Gemelo digital.")
        else:
            ui.table(
                [
                    {"#": r["id"], "Fuente": ui.SOURCE_LABELS.get(r["source"], r["source"]), "Etapa": r["stage"], "Motivo": r["reason"], "Recibido": ui.fmt_dt(r["received_at"])}
                    for r in rejected
                ]
            )
            chosen = st.selectbox("Registro rechazado", [r["id"] for r in rejected])
            st.json(next(r["raw"] for r in rejected if r["id"] == chosen))

    with tab_audit:
        st.caption("Intentos de operación por perfil. Los denegados son evidencia de las restricciones de acceso.")
        log = svc.audit_log(principal)
        ui.table(
            [{"Momento": ui.fmt_dt(r["at"]), "Perfil": r["role"], "Operación": r["operation"], "Permitido": "Sí" if r["allowed"] else "No", "Detalle": r["detail"] or ""} for r in log],
            height=320,
        )


# ======================================================================
# Vista del estudiante
# ======================================================================
def page_student(svc: EduTwinService, principal: Principal) -> None:
    assert principal.student_id is not None
    data = svc.student_progress(principal, principal.student_id)
    ui.header(
        f"Mi progreso · {data['nombre']}",
        f"{svc.exp.course_name} · {svc.exp.period} · {data['student_id']} (estudiante ficticio)",
        [f"Momento de la simulación: {ui.fmt_dt(svc.sim_now())}"],
    )
    _flash()
    acts = data["actividades"]
    grades = [a["nota"] for a in acts if a["nota"] is not None]
    cols = st.columns(4)
    with cols[0]:
        ui.kpi("A tiempo", sum(1 for a in acts if a["estado"] == "Entregada a tiempo"), f"de {len(acts)} actividades")
    with cols[1]:
        ui.kpi("Pendientes", sum(1 for a in acts if a["estado"] == "Pendiente (plazo abierto)"), "con plazo abierto")
    with cols[2]:
        ui.kpi("Promedio", ui.fmt_num(sum(grades) / len(grades), 2) if grades else "Sin registro", f"{len(grades)} notas registradas")
    with cols[3]:
        ui.kpi("Interacciones", data["consultas"] + data["participaciones"], "en el LMS")
    st.write("")
    ui.section("Mis actividades")
    ui.table(
        [
            {
                "Actividad": f"{a['activity_id']} · {a['actividad']}",
                "Fecha límite": ui.fmt_dt(a["fecha_limite"]),
                "Estado": a["estado"],
                "Entregada": ui.fmt_dt(a["fecha_entrega"]),
                "Nota": ui.fmt_num(a["nota"]),
            }
            for a in acts
        ],
        styled_columns=["Estado"],
    )
    ui.section("Retroalimentación", "Basada en hechos registrados (entregas, plazos y notas). No incluye estimaciones de riesgo.")
    for f in data["retroalimentacion"]:
        ui.alert(f["severity"], f["title"], f["message"], f["rationale"])

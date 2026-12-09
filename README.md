# EduTwin

Implementación de referencia del trabajo de grado **«Patrón de arquitectura para gemelos digitales en experiencias educativas de educación superior»** (Ingeniería de Sistemas, UTS).

EduTwin representa digitalmente una experiencia educativa ficticia, la asignatura **Programación I (2026-2)**, con 20 estudiantes, 4 actividades y 5 computadores de laboratorio. Integra tres fuentes sintéticas con formatos distintos (un LMS, un sistema académico y un laboratorio IoT), mantiene un estado versionado y trazable, estima con un modelo interpretable el riesgo simulado de no entregar a tiempo la actividad A04 y genera retroalimentación para docente y estudiante.

> Todos los datos son sintéticos. Ningún componente se conecta con sistemas institucionales reales.

---

## 1. Requisitos

- **Python 3.12** (recomendado; funciona desde 3.11).
- Git.
- Visual Studio Code (opcional).

Comprobar la versión de Python:

| macOS (Terminal) | Windows (PowerShell) |
|---|---|
| `python3 --version` | `py --version` |

## 2. Instalación

**macOS (Terminal)**

```bash
cd edutwin
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
```

**Windows (PowerShell)**

```powershell
cd edutwin
py -m venv .venv
.venv\Scripts\Activate.ps1
pip install -r requirements.txt
```

> En Windows, si PowerShell bloquea la activación, ejecute una sola vez:
> `Set-ExecutionPolicy -Scope CurrentUser RemoteSigned`

## 3. Ejecutar la aplicación

Con el entorno virtual activado (en los dos sistemas):

```bash
streamlit run app.py
```

Se abre en `http://localhost:8501`. La primera vez se crea `data/edutwin.db` con la historia del curso. La primera estimación de riesgo entrena el modelo, lo que tarda unos segundos.

## 4. Ejecutar las pruebas

```bash
python -m pytest
```

Para guardar el resultado como evidencia:

```bash
python -m pytest --junitxml=docs/evidencias/pruebas.xml
```

## 5. Medir la capacidad de respuesta (HU-19)

```bash
python scripts/benchmark.py
```

Guarda un CSV en `docs/evidencias/` con la mediana y el percentil 95 de cada operación, junto con los datos del equipo. Los tiempos dependen del computador, así que deben medirse en el equipo donde se reportarán.

## 5.1 Generar todas las evidencias de una vez

```bash
python scripts/evidencias.py
```

Ejecuta las pruebas, evalúa el modelo (métricas, validación cruzada por cohortes y coeficientes) y mide la capacidad de respuesta. Deja todo en `docs/evidencias/<fecha>/` y lo comprime en `docs/evidencias/evidencias-<fecha>.zip`. Ese es el archivo que se anexa al informe. Con `--rapido` corre una versión corta para probar que todo funciona.

---

## 6. Guion de demostración

1. **Panel general** (perfil *Investigador*): resumen calculado desde el estado del gemelo, estado de las tres fuentes y entregas por actividad.
2. **Gemelo digital → Simulador de eventos:** escenario *Actividad normal*, estudiante E005, actividad A04, y luego **Generar y procesar**. Se ven el registro original, el evento normalizado y los cambios en el estado, con la nueva versión.
3. Repetir con *Calificación registrada* (otra fuente) y *Recurso ocupado* (IoT).
4. **Evento inválido:** por ejemplo, *Calificación 7,5*. Se rechaza en la etapa «contrato» y el estado no cambia. *Duplicado* muestra la idempotencia.
5. **Analítica predictiva** (perfil *Docente*): **Ejecutar estimación**, revisar los factores de un estudiante y las alertas, y registrar una intervención.
6. **Gemelo digital → Avanzar la simulación** (perfil *Responsable de simulación*): **Cerrar el plazo de A04**. El simulador tiene en cuenta las intervenciones registradas: así se cierra el ciclo de retroalimentación supervisada.
7. **Analítica predictiva:** comparar la estimación con el resultado observado.
8. **Eventos y trazabilidad:** recorrido completo de cualquier evento, los rechazos y la auditoría de accesos.
9. **Modificabilidad** (perfil *Investigador → Administración*): cambiar el formato del LMS a *xAPI*, aplicar y volver a generar eventos. Solo cambió el adaptador.
10. Perfil **Estudiante:** vista de progreso propio, sin probabilidades de riesgo.

---

## 7. Arquitectura

```
Generadores sintéticos ─► Adaptadores ─► Contrato común ─► Validación ─► Núcleo del gemelo ─► Analítica ─► Retroalimentación
  (simulation/)            (adapters/)    (contracts.py)    (validation)  (twin/core.py)       (analytics/)  (feedback/)
                                                                             │
                                                              SQLite: bitácora, estado, cambios (storage/)
                                                                             ▲
                                     Interfaz Streamlit (ui/) ─► Servicios + autorización (services.py, security.py)
```

| Módulo | Responsabilidad |
|---|---|
| `simulation/` | Experiencia ficticia y generación de registros LMS (tipo Moodle o xAPI), académicos e IoT con semilla reproducible. |
| `adapters/` | Un adaptador por fuente. Traduce el formato propio al contrato común y resuelve identificadores. No conoce el núcleo. |
| `contracts.py` | `NormalizedEvent` v1.0 (Pydantic): campos obligatorios, catálogo de tipos por fuente y esquema de cada tipo. |
| `validation.py` | Reglas semánticas: estudiante, actividad o recurso existentes y experiencia correcta. |
| `pipeline.py` | Fuente → adaptador → contrato → semántica → núcleo. Guarda los rechazos con su etapa y su motivo. |
| `twin/core.py` | Estado de la experiencia: idempotencia, versión, eventos fuera de orden y cambios ligados a su evento. |
| `analytics/` | Variables desde el estado, regresión logística, explicación exacta por variable y entrenamiento por cohortes. |
| `feedback/` | Alertas para el docente y retroalimentación para el estudiante, separadas de la estimación. |
| `security.py` | Permisos por perfil, aplicados en los servicios, y auditoría de intentos. |
| `services.py` | Fachada para la interfaz. |
| `ui/` | Pantallas Streamlit sin lógica de negocio. |

### Decisiones relevantes

- **Estado:** bitácora de eventos (solo se agrega) más un estado proyectado con versión. Cada cambio guarda el `event_id` que lo produjo.
- **Duplicados:** `event_id` determinista (UUID5 de fuente + id original). Un reenvío no modifica el estado.
- **Orden:** en entregas, calificaciones y recursos gana el `occurred_at` más reciente. Un evento más antiguo se registra con `applied = 0`.
- **Identidades:** cada fuente usa su propio código (`user_1005`, `UTS-26-005`) y la experiencia los traduce al canónico (`E005`).
- **Sin inferencias entre fuentes:** una entrega nunca crea una nota. «Sin entrega registrada» no se presenta como «incumplida».
- **Modelo:** objetivo = no entregar A04 a tiempo. Las variables se calculan antes del vencimiento. Entrenamiento y prueba se dividen por cohortes completas, y las semillas de entrenamiento son distintas de la de demostración.
- **Ciclo de retroalimentación:** las intervenciones del docente alteran el comportamiento simulado posterior, y su efecto se observa en nuevos eventos.

### Limitaciones conocidas

- No hay autenticación: el perfil se elige en la interfaz. La autorización sí se aplica en los servicios y se comprueba con pruebas negativas.
- Las métricas del modelo describen qué tan bien recupera las reglas del simulador. **No** tienen validez sobre estudiantes reales.
- El compromiso latente de cada estudiante ficticio solo lo usa el simulador. El gemelo nunca lo lee.

## 8. Estructura

```
edutwin/
├── app.py                  # interfaz (streamlit run app.py)
├── src/edutwin/            # lógica del sistema
├── tests/                  # pruebas automatizadas (pytest)
├── scripts/benchmark.py    # mediciones de capacidad de respuesta
├── docs/evidencias/        # resultados de pruebas y mediciones
├── data/                   # base de datos y modelo (se generan; no se suben a Git)
├── .streamlit/config.toml  # tema visual
├── pyproject.toml
└── requirements.txt
```

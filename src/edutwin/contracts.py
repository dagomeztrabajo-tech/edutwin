"""Modelo común de datos: contrato del evento normalizado (versión 1.0).

Todo adaptador debe producir instancias de ``NormalizedEvent``. El núcleo del
gemelo solo conoce este contrato, nunca los formatos originales de las fuentes.
"""

from __future__ import annotations

from datetime import timedelta
from typing import Any, Literal

from pydantic import (
    AwareDatetime,
    BaseModel,
    ConfigDict,
    Field,
    ValidationError,
    model_validator,
)

SCHEMA_VERSION = "1.0"

Source = Literal["lms", "academic", "iot"]

# Catálogo cerrado de tipos de evento por fuente.
EVENT_TYPES_BY_SOURCE: dict[str, frozenset[str]] = {
    "lms": frozenset({"lms.resource_viewed", "lms.participation", "lms.submission"}),
    "academic": frozenset({"academic.enrollment", "academic.grade"}),
    "iot": frozenset({"iot.resource_status"}),
}

ENTITY_TYPE_BY_EVENT: dict[str, str] = {
    "lms.resource_viewed": "interaction",
    "lms.participation": "interaction",
    "lms.submission": "submission",
    "academic.enrollment": "enrollment",
    "academic.grade": "grade",
    "iot.resource_status": "resource",
}

# Tolerancia para pequeñas diferencias de reloj entre fuente y receptor.
CLOCK_TOLERANCE = timedelta(minutes=5)


# --- esquemas específicos de cada tipo de evento -------------------------
class _Payload(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class ResourceViewedPayload(_Payload):
    student_id: str = Field(min_length=1)
    resource_ref: str = Field(min_length=1)


class ParticipationPayload(_Payload):
    student_id: str = Field(min_length=1)
    kind: Literal["forum_post"]
    activity_id: str | None = None


class SubmissionPayload(_Payload):
    student_id: str = Field(min_length=1)
    activity_id: str = Field(min_length=1)
    submitted_at: AwareDatetime


class EnrollmentPayload(_Payload):
    student_id: str = Field(min_length=1)
    course_code: str = Field(min_length=1)


class GradePayload(_Payload):
    student_id: str = Field(min_length=1)
    activity_id: str = Field(min_length=1)
    grade: float = Field(ge=0.0, le=5.0)


class ResourceStatusPayload(_Payload):
    resource_id: str = Field(min_length=1)
    status: Literal["available", "occupied", "maintenance"]
    activity_id: str | None = None


PAYLOAD_MODELS: dict[str, type[_Payload]] = {
    "lms.resource_viewed": ResourceViewedPayload,
    "lms.participation": ParticipationPayload,
    "lms.submission": SubmissionPayload,
    "academic.enrollment": EnrollmentPayload,
    "academic.grade": GradePayload,
    "iot.resource_status": ResourceStatusPayload,
}


class Trace(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    adapter: str
    adapter_version: str
    raw_hash: str = Field(pattern=r"^sha256:[0-9a-f]{64}$")


class NormalizedEvent(BaseModel):
    """Evento expresado en el modelo común, independiente de su fuente."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    event_id: str = Field(min_length=1)
    schema_version: Literal["1.0"] = SCHEMA_VERSION
    source: Source
    source_record_id: str = Field(min_length=1, max_length=120)
    event_type: str
    experience_id: str = Field(min_length=1)
    entity_type: str
    entity_id: str = Field(min_length=1)
    occurred_at: AwareDatetime
    received_at: AwareDatetime
    payload: dict[str, Any]
    trace: Trace

    @model_validator(mode="after")
    def _semantic_rules(self) -> "NormalizedEvent":
        if self.event_type not in EVENT_TYPES_BY_SOURCE[self.source]:
            raise ValueError(
                f"el tipo de evento '{self.event_type}' no está permitido para la fuente '{self.source}'"
            )
        expected_entity = ENTITY_TYPE_BY_EVENT[self.event_type]
        if self.entity_type != expected_entity:
            raise ValueError(
                f"entity_type debe ser '{expected_entity}' para '{self.event_type}'"
            )
        if self.occurred_at > self.received_at + CLOCK_TOLERANCE:
            raise ValueError("occurred_at es posterior a received_at (evento con fecha futura)")
        try:
            PAYLOAD_MODELS[self.event_type].model_validate(self.payload)
        except ValidationError as exc:
            details = "; ".join(
                f"{'.'.join(str(p) for p in err['loc']) or 'payload'}: {mensaje_es(err)}"
                for err in exc.errors()
            )
            raise ValueError(f"payload inválido para {self.event_type}: {details}") from None
        return self

    def typed_payload(self) -> _Payload:
        return PAYLOAD_MODELS[self.event_type].model_validate(self.payload)


_MENSAJES_ES = {
    "missing": "campo obligatorio ausente",
    "less_than_equal": "debe ser menor o igual a {le}",
    "less_than": "debe ser menor que {lt}",
    "greater_than_equal": "debe ser mayor o igual a {ge}",
    "greater_than": "debe ser mayor que {gt}",
    "string_type": "debe ser un texto",
    "int_type": "debe ser un número entero",
    "int_parsing": "debe ser un número entero",
    "float_type": "debe ser un número",
    "float_parsing": "debe ser un número",
    "bool_type": "debe ser verdadero o falso",
    "datetime_type": "debe ser una fecha y hora",
    "datetime_parsing": "no es una fecha y hora válida",
    "datetime_from_date_parsing": "no es una fecha y hora válida",
    "string_too_short": "es demasiado corto",
    "string_too_long": "es demasiado largo",
    "literal_error": "debe ser uno de: {expected}",
    "enum": "debe ser uno de: {expected}",
    "extra_forbidden": "campo no permitido",
    "dict_type": "debe ser un objeto",
}


def _fmt_ctx(value: object) -> str:
    if isinstance(value, float):
        return str(int(value)) if value.is_integer() else str(value).replace(".", ",")
    return str(value)


def mensaje_es(err: dict) -> str:
    """Traduce un error de Pydantic al español; si no hay traducción, conserva el original."""
    plantilla = _MENSAJES_ES.get(err.get("type", ""))
    if plantilla:
        try:
            return plantilla.format(**{k: _fmt_ctx(v) for k, v in (err.get("ctx") or {}).items()})
        except (KeyError, IndexError):
            pass
    return str(err.get("msg", "")).removeprefix("Value error, ")


def describe_validation_error(exc: ValidationError) -> str:
    """Convierte un error de Pydantic en un texto legible para la bitácora."""
    parts = []
    for err in exc.errors():
        loc = ".".join(str(p) for p in err["loc"])
        msg = mensaje_es(err)
        parts.append(f"{loc}: {msg}" if loc else msg)
    return "; ".join(parts)

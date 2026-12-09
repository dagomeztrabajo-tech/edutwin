"""Adaptador alternativo del LMS en formato de sentencias tipo xAPI (versión 2).

Existe para demostrar modificabilidad: si el LMS cambia de formato, solo se
sustituye este adaptador; el núcleo, la analítica y la interfaz no cambian.

Formato de entrada (ejemplo)::

    {"id": "stmt-0001",
     "actor": {"account": {"name": "user_1005"}},
     "verb": {"id": "http://activitystrea.ms/schema/1.0/submit"},
     "object": {"id": "urn:edutwin:PROG1:A02", "definition": {"type": "assignment"}},
     "context": {"extensions": {"activity": null}},
     "timestamp": "2026-09-14T20:00:00-05:00"}
"""

from __future__ import annotations

from collections.abc import Mapping
from datetime import datetime
from typing import Any

from ..contracts import NormalizedEvent
from .base import AdapterError, IdentityResolver, build_event, require, resolve_student

VERB_VIEWED = "http://id.tincanapi.com/verb/viewed"
VERB_COMMENTED = "http://adlnet.gov/expapi/verbs/commented"
VERB_SUBMIT = "http://activitystrea.ms/schema/1.0/submit"

_VERBS = {
    VERB_VIEWED: "lms.resource_viewed",
    VERB_COMMENTED: "lms.participation",
    VERB_SUBMIT: "lms.submission",
}


class XapiStatementAdapter:
    source = "lms"
    name = "lms-xapi"
    version = "2.0"

    def __init__(self, experience_id: str, course_code: str, resolver: IdentityResolver) -> None:
        self.experience_id = experience_id
        self.course_code = course_code
        self.resolver = resolver
        self._prefix = f"urn:edutwin:{course_code}:"

    def to_event(self, raw: Mapping[str, Any], received_at: datetime) -> NormalizedEvent:
        require(raw, "id", "actor", "verb", "object", "timestamp")
        try:
            account = raw["actor"]["account"]["name"]
            verb = raw["verb"]["id"]
            object_id = raw["object"]["id"]
        except (KeyError, TypeError):
            raise AdapterError("estructura xAPI incompleta (actor.account.name, verb.id u object.id)") from None
        event_type = _VERBS.get(verb)
        if event_type is None:
            raise AdapterError(f"verbo xAPI no soportado: {verb}")
        if not str(object_id).startswith(self._prefix):
            raise AdapterError(f"el objeto '{object_id}' no pertenece al curso {self.course_code}")
        try:
            occurred_at = datetime.fromisoformat(str(raw["timestamp"]))
        except ValueError:
            raise AdapterError("timestamp no está en formato ISO 8601") from None
        if occurred_at.tzinfo is None:
            raise AdapterError("timestamp debe incluir zona horaria")

        student_id = resolve_student(self.resolver, "lms", account)
        obj = str(object_id).removeprefix(self._prefix)
        extensions = (raw.get("context") or {}).get("extensions") or {}

        if event_type == "lms.resource_viewed":
            payload = {"student_id": student_id, "resource_ref": obj}
            entity_id = student_id
        elif event_type == "lms.participation":
            payload = {"student_id": student_id, "kind": "forum_post", "activity_id": extensions.get("activity")}
            entity_id = student_id
        else:
            payload = {"student_id": student_id, "activity_id": obj, "submitted_at": occurred_at}
            entity_id = f"{student_id}:{obj}"

        return build_event(
            adapter=self,
            raw=raw,
            source_record_id=str(raw["id"]),
            event_type=event_type,
            experience_id=self.experience_id,
            entity_id=entity_id,
            occurred_at=occurred_at,
            received_at=received_at,
            payload=payload,
        )

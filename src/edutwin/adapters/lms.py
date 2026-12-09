"""Adaptador del LMS simulado en formato de registro tipo Moodle (versión 1).

Formato de entrada (ejemplo)::

    {"log_id": "lms-000123", "userid": "user_1005", "courseid": "PROG1",
     "component": "assign", "action": "submitted", "objectid": "A02",
     "timecreated": 1757876400, "other": {}}
"""

from __future__ import annotations

from collections.abc import Mapping
from datetime import datetime
from typing import Any

from ..clock import BOGOTA
from ..contracts import NormalizedEvent
from .base import AdapterError, IdentityResolver, build_event, require, resolve_student

_ACTIONS = {
    ("resource", "viewed"): "lms.resource_viewed",
    ("forum", "posted"): "lms.participation",
    ("assign", "submitted"): "lms.submission",
}


class MoodleLogAdapter:
    source = "lms"
    name = "lms-moodle-log"
    version = "1.0"

    def __init__(self, experience_id: str, course_code: str, resolver: IdentityResolver) -> None:
        self.experience_id = experience_id
        self.course_code = course_code
        self.resolver = resolver

    def to_event(self, raw: Mapping[str, Any], received_at: datetime) -> NormalizedEvent:
        require(raw, "log_id", "userid", "courseid", "component", "action", "objectid", "timecreated")
        if raw["courseid"] != self.course_code:
            raise AdapterError(f"curso '{raw['courseid']}' no reconocido por el adaptador")
        event_type = _ACTIONS.get((raw["component"], raw["action"]))
        if event_type is None:
            raise AdapterError(f"acción LMS no soportada: {raw['component']}.{raw['action']}")
        timestamp = raw["timecreated"]
        if not isinstance(timestamp, int) or isinstance(timestamp, bool):
            raise AdapterError("timecreated debe ser un entero (segundos Unix)")
        occurred_at = datetime.fromtimestamp(timestamp, tz=BOGOTA)
        student_id = resolve_student(self.resolver, "lms", raw["userid"])
        obj = str(raw["objectid"])
        other = raw.get("other") or {}

        if event_type == "lms.resource_viewed":
            payload = {"student_id": student_id, "resource_ref": obj}
            entity_id = student_id
        elif event_type == "lms.participation":
            payload = {"student_id": student_id, "kind": "forum_post", "activity_id": other.get("activity")}
            entity_id = student_id
        else:
            payload = {"student_id": student_id, "activity_id": obj, "submitted_at": occurred_at}
            entity_id = f"{student_id}:{obj}"

        return build_event(
            adapter=self,
            raw=raw,
            source_record_id=str(raw["log_id"]),
            event_type=event_type,
            experience_id=self.experience_id,
            entity_id=entity_id,
            occurred_at=occurred_at,
            received_at=received_at,
            payload=payload,
        )

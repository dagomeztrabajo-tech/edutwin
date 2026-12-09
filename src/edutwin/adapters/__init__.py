"""Registro de adaptadores disponibles."""

from __future__ import annotations

from ..experience import Experience
from .academic import AcademicRecordAdapter
from .base import AdapterError, SourceAdapter
from .iot import LabIotAdapter
from .lms import MoodleLogAdapter
from .lms_xapi import XapiStatementAdapter

LMS_FORMATS = {"moodle": MoodleLogAdapter, "xapi": XapiStatementAdapter}


def build_adapters(experience: Experience, lms_format: str = "moodle") -> dict[str, SourceAdapter]:
    """Crea un adaptador por fuente. Cambiar ``lms_format`` sustituye solo el del LMS."""
    if lms_format not in LMS_FORMATS:
        raise ValueError(f"formato LMS desconocido: {lms_format}")
    resolver = experience.resolve_identity
    return {
        "lms": LMS_FORMATS[lms_format](experience.experience_id, experience.course_code, resolver),
        "academic": AcademicRecordAdapter(experience.experience_id, experience.course_code, resolver),
        "iot": LabIotAdapter(experience.experience_id, experience.course_code),
    }


__all__ = ["AdapterError", "SourceAdapter", "build_adapters", "LMS_FORMATS"]

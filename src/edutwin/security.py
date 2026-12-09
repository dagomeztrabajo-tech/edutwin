"""Controles mínimos de seguridad: autorización por perfil y auditoría.

La autorización se aplica en la capa de servicios, sobre cada operación
protegida, y no en la interfaz. Por eso puede comprobarse con pruebas
negativas sin abrir la aplicación.

Limitación: el prototipo no autentica usuarios (no hay contraseñas ni
cuentas). El perfil se elige en la interfaz para la demostración. En una
implementación real, ``Principal`` debería provenir de un mecanismo de
autenticación.
"""

from __future__ import annotations

from dataclasses import dataclass

from .clock import real_now, to_iso
from .storage import Database

ROLES = {
    "docente": "Docente",
    "estudiante": "Estudiante",
    "simulacion": "Responsable de simulación",
    "investigador": "Investigador",
}

PERMISSIONS: dict[str, frozenset[str]] = {
    "ingest_events": frozenset({"simulacion", "investigador"}),
    "view_experience": frozenset({"docente", "simulacion", "investigador"}),
    "view_trace": frozenset({"docente", "simulacion", "investigador"}),
    "run_analytics": frozenset({"docente", "investigador"}),
    "view_predictions": frozenset({"docente", "investigador"}),
    "register_intervention": frozenset({"docente"}),
    "view_student_progress": frozenset({"docente", "investigador", "estudiante"}),
    "advance_simulation": frozenset({"simulacion", "investigador"}),
    "admin": frozenset({"investigador"}),
}


class PermissionDenied(PermissionError):
    pass


@dataclass(frozen=True)
class Principal:
    role: str
    student_id: str | None = None

    def __post_init__(self) -> None:
        if self.role not in ROLES and self.role != "sistema":
            raise ValueError(f"perfil desconocido: {self.role}")
        if self.role == "estudiante" and not self.student_id:
            raise ValueError("un estudiante debe tener student_id")


SYSTEM = Principal("sistema")


class Authorizer:
    def __init__(self, db: Database) -> None:
        self.db = db

    def _log(self, principal: Principal, operation: str, allowed: bool, detail: str | None) -> None:
        if principal.role == "sistema":
            return
        self.db.execute(
            "INSERT INTO audit_log (at, role, operation, allowed, detail) VALUES (?, ?, ?, ?, ?)",
            (to_iso(real_now()), principal.role, operation, int(allowed), detail),
        )

    def require(self, principal: Principal, operation: str, target_student: str | None = None) -> None:
        if principal.role == "sistema":
            return
        allowed_roles = PERMISSIONS.get(operation)
        if allowed_roles is None:
            self._log(principal, operation, False, "operación no registrada")
            raise PermissionDenied(f"operación no registrada: {operation}")
        allowed = principal.role in allowed_roles
        detail = None
        # Un estudiante solo puede consultar su propio progreso.
        if allowed and principal.role == "estudiante" and target_student != principal.student_id:
            allowed = False
            detail = f"intento de consultar a {target_student}"
        self._log(principal, operation, allowed, detail)
        if not allowed:
            raise PermissionDenied(f"el perfil '{ROLES.get(principal.role, principal.role)}' no puede ejecutar '{operation}'")

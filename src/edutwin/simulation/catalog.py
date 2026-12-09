"""Construcción de la experiencia educativa ficticia de Programación I."""

from __future__ import annotations

import random

from ..clock import bogota
from ..experience import Activity, Experience, LabResource, Student

FIRST_NAMES = [
    "Valentina", "Santiago", "Camila", "Mateo", "Isabella", "Samuel", "Mariana", "Sebastián",
    "Daniela", "Nicolás", "Laura", "Alejandro", "Sofía", "Tomás", "Gabriela", "Andrés",
    "Paula", "Julián", "Natalia", "Felipe", "Juliana", "David", "Sara", "Esteban",
]
LAST_NAMES = [
    "Rojas", "Pardo", "Mantilla", "Serrano", "Gómez", "Ardila", "Quintero", "Villamizar",
    "Duarte", "Rueda", "Becerra", "Jaimes", "Prada", "Ortiz", "Cáceres", "Niño",
    "Barrera", "Mendoza", "Salazar", "Torres",
]

DEFAULT_SEED = 2026
N_STUDENTS = 20


def build_experience(seed: int = DEFAULT_SEED, n_students: int = N_STUDENTS) -> Experience:
    """Crea la experiencia ficticia. La misma semilla produce la misma experiencia."""
    rng = random.Random(seed)
    names: set[str] = set()
    students = []
    for n in range(1, n_students + 1):
        name = f"{rng.choice(FIRST_NAMES)} {rng.choice(LAST_NAMES)}"
        while name in names:
            name = f"{rng.choice(FIRST_NAMES)} {rng.choice(LAST_NAMES)}"
        names.add(name)
        students.append(
            Student(
                student_id=f"E{n:03d}",
                name=name,
                lms_user=f"user_{1000 + n}",
                academic_code=f"UTS-26-{n:03d}",
            )
        )

    activities = (
        Activity("A01", "Taller 1 · Variables y condicionales", bogota(2026, 8, 24, 23, 59), 0.20, False),
        Activity("A02", "Taller 2 · Ciclos", bogota(2026, 9, 14, 23, 59), 0.20, True),
        Activity("A03", "Parcial práctico 1", bogota(2026, 10, 5, 23, 59), 0.25, True),
        Activity("A04", "Proyecto final · Funciones y listas", bogota(2026, 11, 23, 23, 59), 0.35, True),
    )
    resources = tuple(LabResource(f"LAB-{i:02d}", f"Computador {i:02d}") for i in range(1, 6))

    return Experience(
        experience_id="PROG1-2026-2",
        course_code="PROG1",
        course_name="Programación I",
        period="2026-2",
        teacher_name="Docente simulado (D001)",
        students=tuple(students),
        activities=activities,
        resources=resources,
        start_at=bogota(2026, 8, 3, 6, 0),
    )

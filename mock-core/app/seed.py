"""Identidades y billeteras de ejemplo del simulador (mismos UUID que las fixtures de GA/Backoffice). Idempotente."""

from __future__ import annotations

from datetime import timedelta
from decimal import Decimal
from uuid import uuid4

from werkzeug.security import generate_password_hash

from .clock import now_utc
from .db import db
from .models import Notification, User
from .routes_neighbors import dataset
from .service import post_tx

MOCK_PASSWORD = "Uade2026!"
TEACHER_PERMISSIONS = [
    "wallet:read:self",
    "wallet:credit:self",
    "teacher:courses:read",
    "teacher:courses:write",
    "notifications:read:self",
]
STUDENT_PERMISSIONS = ["wallet:read:self", "wallet:credit:self", "notifications:read:self"]
ADMIN_ID = "a0000000-0000-4000-8000-000000000001"
TEACHER_OPENING_BALANCE = Decimal("15000.00")

# Notificaciones que otros módulos le habrían mandado a un docente (forma de POST /internal/v1/notifications).
TEACHER_DEMO_NOTIFICATIONS = [
    (
        "ACADEMIC_EXAM_TURN_PUBLISHED",
        "academic",
        "Turno de examen final publicado",
        "Gestión Académica publicó el turno final de diciembre (1 al 15/12). Inscripción del 10/11 al 25/11.",
        2,
    ),
    (
        "EVENT_PUBLISHED",
        "events",
        "Nuevo evento: Jornada de Ingeniería",
        "Se abrió la inscripción a la Jornada de Ingeniería del 12/11 en el Aula Magna de Monserrat.",
        26,
    ),
    (
        "DINING_RESERVATION_CONFIRMED",
        "dining",
        "Reserva de comedor confirmada",
        "Tu turno de comedor en Sede Monserrat quedó confirmado.",
        50,
    ),
    (
        "WALLET_TOP_UP_POSTED",
        "core",
        "Carga de saldo acreditada",
        "Se acreditaron $15.000 en tu cuenta institucional.",
        98,
    ),
]


def load_seed(dataset_name: str = "demo") -> int:
    fixtures = dataset(dataset_name)
    pwd = generate_password_hash(MOCK_PASSWORD)
    people: list[tuple[str, str, str, str, list[str], list[str]]] = []
    for p in fixtures.TEACHER_PROFILES.values():
        people.append(
            (p.student_id, p.email or "", p.first_name, p.last_name, ["TEACHER"], TEACHER_PERMISSIONS)
        )
    for sid, p in fixtures.PROFILES.items():
        if sid not in fixtures.TEACHER_PROFILES:
            people.append((sid, p.email or "", p.first_name, p.last_name, ["STUDENT"], STUDENT_PERMISSIONS))
    people.append(
        (
            ADMIN_ID,
            "secretaria.academica@uade.edu.ar",
            "Laura",
            "Suárez",
            ["ACADEMIC_ADMIN"],
            ["wallet:read:self"],
        )
    )
    created = 0
    for uid, email, first, last, roles, perms in people:
        if db.session.get(User, uid) is not None:
            continue
        db.session.add(
            User(
                id=uid,
                email=email,
                password_hash=pwd,
                first_name=first,
                last_name=last,
                roles=roles,
                permissions=perms,
                career_ids=["a77c1e40-0000-4000-8000-000000000001"] if "STUDENT" in roles else [],
                status="ACTIVE",
            )
        )
        db.session.flush()
        if "TEACHER" in roles:
            post_tx(
                uid,
                type_="CREDIT",
                concept="TOP_UP",
                amount=TEACHER_OPENING_BALANCE,
                source_module="core",
                external_reference=f"seed/{uid}",
            )
            _seed_teacher_notifications(uid)
        created += 1
    db.session.commit()
    return created


def _seed_teacher_notifications(user_id: str) -> None:
    now = now_utc()
    for i, (type_, module, title, message, hours_ago) in enumerate(TEACHER_DEMO_NOTIFICATIONS):
        db.session.add(
            Notification(
                id=str(uuid4()),
                user_id=user_id,
                type=type_,
                title=title,
                message=message,
                source_module=module,
                source_reference=f"seed/{user_id}/{i}",
                read=i >= 2,
                read_at=now if i >= 2 else None,
                created_at=now - timedelta(hours=hours_ago),
            )
        )

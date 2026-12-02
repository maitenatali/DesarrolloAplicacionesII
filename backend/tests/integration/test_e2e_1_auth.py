"""E2E 1/3 — Autenticación y autorización del teacher-service con JWT RS256 reales.

CORE vive fuera de este servicio: acá se firman tokens con una clave de test y se verifica lo que le toca al
portal: firma/expiración/tipo de token, rol docente, pertenencia del curso y tokens de servicio en /results.
El login, el refresh, la billetera y las notificaciones se prueban en `mock-core/tests`.
"""

from __future__ import annotations

from uuid import uuid4

import jwt as pyjwt
from freezegun import freeze_time

from tests.conftest import ADMIN_ID, OTHER_TEACHER_ID, SERVICE_TOKEN, STUDENT_ID, TEACHER_ID, mint_token


def bearer(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


def test_e2e_authentication_and_authorization(e2e_app, seeded_with_acta, core_key):
    c = e2e_app.test_client()
    teacher = mint_token(core_key, sub=TEACHER_ID, roles=("TEACHER",), permissions=("teacher:courses:read",))

    # ── público, sin auth ─────────────────────────────────────────────────────────────
    assert c.get("/api/v1/health").status_code == 200

    # ── el token de CORE alcanza para operar (sub = UUID de Backoffice = docenteId de GA) ─
    me = c.get("/api/v1/me", headers=bearer(teacher)).get_json()
    assert me["userId"] == TEACHER_ID and me["teacherIds"] == [TEACHER_ID]
    assert me["fullName"] == "María Gómez" and me["fileNumber"] == "D-1001"  # directorio de Backoffice

    # ── problemas de token → 401 ─────────────────────────────────────────────────────
    assert c.get("/api/v1/courses").get_json()["code"] == "TOKEN_INVALID"
    assert c.get("/api/v1/courses", headers=bearer("not-a-jwt")).status_code == 401
    tampered = teacher[:-4] + ("AAAA" if not teacher.endswith("AAAA") else "BBBB")
    assert c.get("/api/v1/courses", headers=bearer(tampered)).status_code == 401
    with freeze_time("2026-10-19 16:00:00"):  # el access token vive 15 min
        expired = c.get("/api/v1/courses", headers=bearer(teacher))
        assert expired.status_code == 401 and expired.get_json()["code"] == "TOKEN_EXPIRED"
    # firmado con otra clave (no es de CORE)
    from cryptography.hazmat.primitives.asymmetric import rsa

    foreign = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    forged = mint_token(foreign, sub=TEACHER_ID, roles=("TEACHER",))
    assert c.get("/api/v1/courses", headers=bearer(forged)).status_code == 401
    # un refresh token nunca vale como access token
    refresh = mint_token(core_key, sub=TEACHER_ID, roles=("TEACHER",), typ="refresh")
    assert c.get("/api/v1/me", headers=bearer(refresh)).status_code == 401
    assert pyjwt.get_unverified_header(teacher)["alg"] == "RS256"

    # ── autorización: rol + pertenencia del curso ────────────────────────────────────
    assert c.get("/api/v1/courses", headers=bearer(teacher)).status_code == 200
    student = mint_token(core_key, sub=STUDENT_ID, roles=("STUDENT",))
    forbidden = c.get("/api/v1/courses", headers=bearer(student))
    assert forbidden.status_code == 403 and forbidden.get_json()["code"] == "FORBIDDEN"
    other = mint_token(core_key, sub=OTHER_TEACHER_ID, roles=("TEACHER",))
    not_mine = c.get("/api/v1/courses/42", headers=bearer(other))
    assert not_mine.status_code == 403 and not_mine.get_json()["code"] == "COURSE_NOT_ASSIGNED"
    assert c.get("/api/v1/courses/43", headers=bearer(other)).status_code == 200
    admin = mint_token(core_key, sub=ADMIN_ID, roles=("ACADEMIC_ADMIN",))
    assert c.get("/api/v1/courses/42", headers=bearer(admin)).status_code == 200  # lectura de soporte

    # ── servicio a servicio (/results es del Portal del Alumno) ──────────────────────
    svc = mint_token(core_key, sub="student-service", kind="service", service="student")
    results = c.get(f"/api/v1/students/{STUDENT_ID}/results", headers=bearer(svc))
    assert results.status_code == 200
    assert results.get_json()[0]["result"] == "APROBADO" and results.get_json()[0]["actaNumber"] == "2026-001"
    assert c.get("/api/v1/courses/42/results", headers=bearer(svc)).status_code == 200
    assert c.get(f"/api/v1/students/{STUDENT_ID}/results", headers=bearer(teacher)).status_code == 403
    assert c.get(f"/api/v1/students/{STUDENT_ID}/results", headers=bearer(SERVICE_TOKEN)).status_code == 200
    # un módulo no habilitado no entra
    stranger = mint_token(core_key, sub="library-service", kind="service", service="library")
    assert c.get(f"/api/v1/students/{STUDENT_ID}/results", headers=bearer(stranger)).status_code == 403
    # token de servicio con la forma REAL de CORE: sin `kind`, sub=service:<módulo>, roles=[] (I-15)
    real_svc = mint_token(core_key, sub="service:student", kind="", service="student")
    assert c.get(f"/api/v1/students/{STUDENT_ID}/results", headers=bearer(real_svc)).status_code == 200
    only_sub = mint_token(core_key, sub="service:student", kind="")
    assert c.get(f"/api/v1/students/{STUDENT_ID}/results", headers=bearer(only_sub)).status_code == 200
    # el propio alumno lee sus resultados por el gateway; otro alumno no
    me = mint_token(core_key, sub=STUDENT_ID, roles=("STUDENT",))
    assert c.get(f"/api/v1/students/{STUDENT_ID}/results", headers=bearer(me)).status_code == 200
    other_student = mint_token(core_key, sub=str(uuid4()), roles=("STUDENT",))
    assert c.get(f"/api/v1/students/{STUDENT_ID}/results", headers=bearer(other_student)).status_code == 403
    # un token de servicio no es un docente
    assert c.get("/api/v1/courses", headers=bearer(svc)).status_code == 403

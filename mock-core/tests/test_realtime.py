"""Notificaciones en tiempo real por Socket.IO (namespace /notifications, evento notification.created)."""

from __future__ import annotations

from app.realtime import EVENT_CREATED, NAMESPACE, socketio

from .conftest import JUAN, MARIA, bearer, user_token
from .conftest import service_token as _service_token

STUDENT_CLIENT = ("student-service", "student-secret")


def service_token(client) -> str:
    """Un módulo con notifications:write (teacher-service no lo tiene, como en CORE real)."""
    return _service_token(client, STUDENT_CLIENT)


def _note(user_id: str, ref: str) -> dict:
    return {
        "userId": user_id,
        "type": "ACADEMIC_EXAM_TURN_PUBLISHED",
        "title": "Turno publicado",
        "message": "Hay un turno nuevo",
        "actionUrl": "/examenes",
        "sourceModule": "academic",
        "sourceReference": ref,
    }


def _connect(app, token: str | None):
    auth = {"token": token} if token else None
    return socketio.test_client(app, namespace=NAMESPACE, auth=auth)


def test_user_receives_only_their_notifications_in_real_time(app, client):
    maria = _connect(app, user_token(client, "maria.gomez@uade.edu.ar"))
    juan = _connect(app, user_token(client, "juan.perez@uade.edu.ar"))
    assert maria.is_connected(NAMESPACE) and juan.is_connected(NAMESPACE)
    maria.get_received(NAMESPACE)  # descarta lo que llegó al conectar
    juan.get_received(NAMESPACE)

    svc = bearer(service_token(client))
    assert client.post("/internal/v1/notifications", json=_note(MARIA, "a/1"), headers=svc).status_code == 201

    got = maria.get_received(NAMESPACE)
    assert [m["name"] for m in got] == [EVENT_CREATED]
    payload = got[0]["args"][0]
    assert (
        payload["userId"] == MARIA
        and payload["title"] == "Turno publicado"
        and payload["actionUrl"] == "/examenes"
    )
    assert juan.get_received(NAMESPACE) == []  # cada usuario solo recibe lo suyo

    assert client.post("/internal/v1/notifications", json=_note(JUAN, "a/2"), headers=svc).status_code == 201
    assert [m["name"] for m in juan.get_received(NAMESPACE)] == [EVENT_CREATED]
    assert maria.get_received(NAMESPACE) == []


def test_duplicate_notification_is_not_pushed_twice(app, client):
    maria = _connect(app, user_token(client, "maria.gomez@uade.edu.ar"))
    maria.get_received(NAMESPACE)
    svc = bearer(service_token(client))
    assert client.post("/internal/v1/notifications", json=_note(MARIA, "a/9"), headers=svc).status_code == 201
    assert client.post("/internal/v1/notifications", json=_note(MARIA, "a/9"), headers=svc).status_code == 409
    assert len(maria.get_received(NAMESPACE)) == 1


def test_connection_is_refused_without_a_valid_user_token(app, client):
    assert not _connect(app, None).is_connected(NAMESPACE)
    assert not _connect(app, "no-es-un-jwt").is_connected(NAMESPACE)
    assert not _connect(app, service_token(client)).is_connected(NAMESPACE)  # un servicio no es un usuario

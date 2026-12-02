"""Login, refresh con rotación, logout, JWKS y tokens de servicio (contrato de CORE)."""

from __future__ import annotations

import jwt as pyjwt

from .conftest import JUAN, MARIA, STUDENT_CLIENT, bearer, login, service_token


def test_login_failures_are_problem_json(client):
    bad = client.post("/api/v1/auth/login", json={"email": "maria.gomez@uade.edu.ar", "password": "x"})
    assert bad.status_code == 401 and bad.mimetype == "application/problem+json"
    assert bad.get_json()["code"] == "AUTH_INVALID_CREDENTIALS"
    assert client.post("/api/v1/auth/login", json={"email": "maria.gomez@uade.edu.ar"}).status_code == 400


def test_login_shape_cookie_and_jwt(client):
    r = login(client, "maria.gomez@uade.edu.ar")
    body = r.get_json()
    assert body["expiresIn"] == 900 and body["user"]["id"] == MARIA
    assert body["user"]["roles"] == ["TEACHER"] and body["user"]["status"] == "ACTIVE"
    cookie = r.headers.get("Set-Cookie", "")
    assert "refreshToken=" in cookie and "HttpOnly" in cookie
    jwks = client.get("/.well-known/jwks.json").get_json()
    token = body["accessToken"]
    assert pyjwt.get_unverified_header(token)["kid"] == jwks["keys"][0]["kid"]
    claims = pyjwt.decode(token, options={"verify_signature": False})
    assert claims["sub"] == MARIA and claims["kind"] == "user" and claims["typ"] == "access"
    me = client.get("/api/v1/auth/me", headers=bearer(token)).get_json()
    assert me["id"] == MARIA and "wallet:read:self" in me["permissions"]


def test_refresh_rotation_and_logout(app):
    c = app.test_client()
    login(c, "maria.gomez@uade.edu.ar")
    old = c.get_cookie("refreshToken", path="/api/v1/auth").value
    rr = c.post("/api/v1/auth/refresh")
    assert rr.status_code == 200
    other = app.test_client()
    other.set_cookie("refreshToken", old, path="/api/v1/auth")
    assert other.post("/api/v1/auth/refresh").get_json()["code"] == "AUTH_REFRESH_INVALID"  # un solo uso
    token = rr.get_json()["accessToken"]
    # un refresh token nunca vale como access token
    assert c.get("/api/v1/auth/me", headers=bearer(old)).status_code == 401
    assert c.post("/api/v1/auth/logout", headers=bearer(token)).status_code == 204
    assert c.post("/api/v1/auth/refresh").status_code == 401


def test_service_token_and_internal_routes_need_it(client):
    assert (
        client.post(
            "/internal/v1/service-auth/token", json={"clientId": STUDENT_CLIENT[0], "clientSecret": "nope"}
        ).status_code
        == 401
    )
    svc = service_token(client, STUDENT_CLIENT)
    claims = pyjwt.decode(svc, options={"verify_signature": False})
    # forma real de CORE: sin `kind`, sub=service:<módulo>, roles vacíos
    assert "kind" not in claims and claims["service"] == "student" and claims["sub"] == "service:student"
    assert claims["roles"] == []
    user = login(client, "juan.perez@uade.edu.ar").get_json()["accessToken"]
    note = {
        "userId": JUAN,
        "type": "T",
        "title": "t",
        "message": "m",
        "sourceModule": "student",
        "sourceReference": "x/1",
    }
    assert client.post("/internal/v1/notifications", json=note, headers=bearer(user)).status_code == 403
    assert client.post("/internal/v1/notifications", json=note).status_code == 401
    assert client.post("/internal/v1/notifications", json=note, headers=bearer(svc)).status_code == 201
    assert client.post("/internal/v1/notifications", json=note, headers=bearer(svc)).status_code == 409
    # un token de servicio no es un usuario
    assert client.get("/api/v1/wallets/me", headers=bearer(svc)).status_code == 403
    assert client.post("/api/v1/auth/password/forgot", json={"email": "nadie@uade.edu.ar"}).status_code == 202

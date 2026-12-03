def test_swagger_ui_and_contract_are_public(client):
    ui = client.get("/docs")
    assert (
        ui.status_code == 200
        and ui.mimetype == "text/html"
        and "SwaggerUIBundle" in ui.get_data(as_text=True)
    )
    spec = client.get("/docs/openapi.json")
    assert spec.status_code == 200
    body = spec.get_json()
    assert body["openapi"].startswith("3.") and body["servers"] == [{"url": "/api/v1"}]
    assert "/courses" in body["paths"] and "/actas/{acta_id}" in body["paths"]  # relativas al servidor
    assert body["components"]["securitySchemes"]["bearerAuth"]["scheme"] == "bearer"
    assert body["paths"]["/health"]["get"]["security"] == []  # health no pide token
    assert body["paths"]["/health/live"]["get"]["security"] == []
    assert client.get("/apidocs/openapi.json").status_code == 200  # se mantiene la ruta anterior


def test_docs_behind_the_gateway_use_the_teacher_prefix(app, database_url):
    from tests.conftest import make_app

    gw = make_app(database_url, DOCS_API_BASE="/api/v1/teacher/")
    body = gw.test_client().get("/docs/openapi.json").get_json()
    assert body["servers"] == [{"url": "/api/v1/teacher"}]  # "Try it out" llama a /api/v1/teacher/courses

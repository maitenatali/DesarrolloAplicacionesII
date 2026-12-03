---
feature: integracion-trello-ronda2
plan: ./plan.md
---

# Tasks: Integración · ronda 2 de pedidos de Trello (02/12)

<!-- [P] = can run in parallel with siblings. Each task has a verify step. -->
<!-- Convención: en cada tarea el test se escribe PRIMERO (falla) y después el código. Comandos desde la raíz del repo. -->

## Bloque A · Base: errores y cliente HTTP (plan paso 1)

- [x] **T1** Errores nuevos: kwarg `upstream_code` en `UpstreamError` y clase `AcademicAccessDenied` (502, `ACADEMIC_ACCESS_DENIED`, `upstream_status=403`, `detail` en español). Test primero en `backend/tests/unit/test_upstream_errors.py` (archivo nuevo) — serves AC-4, AC-7, AC-10 → `backend/app/errors.py`, `backend/tests/unit/test_upstream_errors.py`
  - files: `backend/app/errors.py`, `backend/tests/unit/test_upstream_errors.py`
  - verify: `cd backend && pytest tests/unit/test_upstream_errors.py -q && make lint`

- [x] **T2** `HttpClient` base: solo GET en `allowed_methods` (D7), `X-Correlation-Id` siempre (con `uuid4` si no hay request, D12) y helper `_problem_code(resp)` para que `rejected` complete `upstream_code`. Tests primero: ajustar `test_post_is_never_auto_retried` (`"PUT" not in allowed_methods`), test nuevo de correlation id fuera de un request y de `upstream_code` en `rejected` — serves AC-1, AC-7 → `backend/app/integrations/http.py`, `backend/tests/contract/test_live_adapters.py`
  - files: `backend/app/integrations/http.py`, `backend/tests/contract/test_live_adapters.py`
  - after: T1
  - verify: `cd backend && pytest tests/contract/test_live_adapters.py tests/unit/test_http_logging.py -q`

- [x] **T3** `HttpClient.request` con 401 según su `code` (D5, D6). Tests primero: `test_invalid_gateway_signature_keeps_token` (el endpoint de token se llama 1 vez, 502 `UPSTREAM_GATEWAY_SIGNATURE_INVALID`), `test_put_401_invalidates_but_not_retried` (un solo PUT) y ajustar `test_401_invalidates_service_token_and_retries_once` con cuerpo `{"code":"UNAUTHORIZED"}`. Cuidado: el cuerpo del 401 puede no ser JSON → `_problem_code` a prueba de errores — serves AC-4, AC-5 → `backend/app/integrations/http.py`, `backend/tests/contract/test_live_adapters.py`
  - files: `backend/app/integrations/http.py`, `backend/tests/contract/test_live_adapters.py`
  - after: T2
  - verify: `cd backend && pytest tests/contract/test_live_adapters.py tests/integration/test_security_errors_outbox.py -q` (el segundo confirma que eventos/notificaciones siguen tratando el 401 como reintentable en el outbox)

## Bloque B · Configuración y adaptador de Gestión Académica (plan pasos 2 y 3)

- [x] **T4** Config + factory: default `ACADEMIC_AUTH_VERIFIER=service_token`; `user_token` lanza `ConfigError` con el mensaje del plan; sacar la rama `user_token` de `factory._auth` (`ForwardUserToken` se queda, D11); `TODO(G2)` sobre `static_bearer` en producción (D9); actualizar docstring de `ForwardUserToken`. Test primero en `test_config_principal.py` (default y `user_token` → `ConfigError` que menciona `service_token`). Borrar `test_user_token_mode_forwards_docente_jwt_and_skips_403_courses`: su cobertura la reemplazan T6 y T7. Revisar `test_service_token_calls_send_x_service_name_but_user_token_calls_do_not` (debe seguir verde, usa `ForwardUserToken` directo). **No** tocar todavía `academic_supports_teacher_filter` (va en T6) — serves AC-1, AC-7b → `backend/app/config.py`, `backend/app/integrations/factory.py`, `backend/app/integrations/outbound_auth.py`, `backend/tests/unit/test_config_principal.py`, `backend/tests/contract/test_live_adapters.py`
  - files: `backend/app/config.py`, `backend/app/integrations/factory.py`, `backend/app/integrations/outbound_auth.py`, `backend/tests/unit/test_config_principal.py`, `backend/tests/contract/test_live_adapters.py`
  - after: T3
  - verify: `cd backend && pytest tests/unit/test_config_principal.py tests/contract -q && make lint`

- [x] **T5** `AcademicLive`: un 403 de GA en cualquier GET lanza `AcademicAccessDenied` (D8); `update_enrollment_result` pasa `upstream_code=_problem_code(resp)` y un 403 lanza `AcademicAccessDenied`. Tests primero: `test_ga_403_is_academic_access_denied` y `test_put_400_business_rule_single_call` (un solo PUT, `upstream_code == "BUSINESS_RULE_VIOLATION"`). Actualizar comentarios de `copy_context` en `academic_live.py` y `acta_sync_service.py:66` (ya no hay token del docente) — serves AC-7, AC-10, AC-3 → `backend/app/integrations/academic_live.py`, `backend/app/services/acta_sync_service.py`, `backend/tests/contract/test_live_adapters.py`
  - files: `backend/app/integrations/academic_live.py`, `backend/app/services/acta_sync_service.py` (solo comentario), `backend/tests/contract/test_live_adapters.py`
  - after: T1, T3, T4
  - verify: `cd backend && pytest tests/contract/test_live_adapters.py -k "403 or business_rule or fanout or courses" -q`

- [x] **T6** `list_courses_for_teacher` con la ruta nueva (D1, D4, D10, D14): `GET /planificacion/docentes/{quote(key)}/cursos` (con `periodoId` solo si no es None), parser tolerante (lista o `{items}`, `id` o `cursoId`; si no se puede parsear → `UpstreamError` 502, nunca 500), detalle de cada curso con `_visible_course` en paralelo (`copy_context`), filtro local `docenteId == sub` con warning `ga_teacher_course_mismatch`. Borrar `academic_supports_teacher_filter` / `ACADEMIC_SUPPORTS_TEACHER_FILTER` y la rama `?docenteId=` (config, factory, `AcademicLive.__init__`). Tests primero: `test_teacher_courses_single_call_with_service_token` (1 llamada a `/docentes/{D}/cursos?periodoId=8`, ninguna a `GET /planificacion/cursos`, headers `Bearer svc` + `X-Service-Name` + `X-Correlation-Id`); eliminar `test_list_courses_for_teacher_native_filter` — serves AC-1, AC-2, AC-6 → `backend/app/integrations/academic_live.py`, `backend/app/integrations/factory.py`, `backend/app/config.py`, `backend/tests/contract/test_live_adapters.py` (el plan B mínimo, 404 → fan-out, entró acá porque el test de fan-out existente lo necesita)
  - files: `backend/app/integrations/academic_live.py`, `backend/app/integrations/factory.py`, `backend/app/config.py`, `backend/tests/contract/test_live_adapters.py`
  - after: T5
  - verify: `cd backend && pytest tests/contract/test_live_adapters.py -q && make lint`; `grep -rn "supports_teacher_filter\|SUPPORTS_TEACHER_FILTER" backend/app backend/tests` no devuelve nada

- [x] **T7** Plan B y cursos que fallan (D2): un 404 en `/docentes/{D}/cursos` registra el warning `ga_teacher_courses_route_missing` y hace el fan-out de antes; `_visible_course` también saltea `CourseNotFound` (404). Tests primero: `test_teacher_courses_route_404_falls_back` (con `caplog`) y `test_teacher_courses_skips_403_and_404_details` (G9 devuelve `[A, B]`, `B` da 403 o 404 → solo `A`) — serves AC-2b, AC-3 → `backend/app/integrations/academic_live.py`, `backend/tests/contract/test_live_adapters.py`
  - files: `backend/app/integrations/academic_live.py`, `backend/tests/contract/test_live_adapters.py`
  - after: T6
  - verify: `cd backend && pytest tests/contract/test_live_adapters.py -k "route_404 or skips_403" -q`

- [x] **T8** Cache docente→cursos (D3): `TTLCache(maxsize=256, ttl=ACADEMIC_COURSE_CACHE_TTL)` con clave `(docenteId, periodId)`; el fan-out del plan B también se guarda. Test primero: `test_teacher_courses_cached_per_docente_period` (dos llamadas seguidas = una sola ida a G9; otro período = otra ida) — serves AC-2 (cupo del gateway, W-53) → `backend/app/integrations/academic_live.py` (cachea ids; el detalle sigue en el cache por curso que el PUT invalida), `backend/tests/contract/test_live_adapters.py`
  - files: `backend/app/integrations/academic_live.py`, `backend/tests/contract/test_live_adapters.py`
  - after: T7
  - verify: `cd backend && pytest tests/contract/test_live_adapters.py -k cached -q`

- [x] **T9** Tests de aceptación sin cambios de código (los services heredan lo anterior). `test_students.py` con `get_course` monkeypatcheado: con service principal → 200 en `attendance` y `grades` (AC-9); si GA lanza `AcademicAccessDenied` → 502 `application/problem+json` con `code=ACADEMIC_ACCESS_DENIED` y `detail` en español (AC-10). `test_courses.py`: un curso ajeno sigue dando 403 `COURSE_NOT_ASSIGNED` (AC-6; ya existe, verificar y completar si falta). Si un test falla, el arreglo va en `student_service.py` / `course_access.py` — serves AC-6, AC-9, AC-10 → `backend/tests/integration/test_students.py` (AC-6 ya cubierto por `test_foreign_course_is_403_and_unknown_is_404`, sin cambios)
  - files: `backend/tests/integration/test_students.py`, `backend/tests/integration/test_courses.py`
  - after: T5
  - verify: `cd backend && pytest tests/integration/test_students.py tests/integration/test_courses.py -q`

## Bloque C · mock-core (plan paso 4)

- [x] **T10** [P] mock-core imita a G9: ruta `GET /ga/planificacion/docentes/<docente_id>/cursos` (`periodoId` opcional, lista de `course_summary_json`, `[]` si no dicta nada). En `neighbors_auth` del blueprint `/ga`: sin token o inválido → 401 `code=UNAUTHORIZED`; token de servicio con `service != "teacher"` → 403 `code=FORBIDDEN`. Mantener el 403 de un token de usuario (lo exige `test_neighbors_require_a_service_token`) y `NEIGHBORS_AUTH=none` (`test_neighbors_can_run_open_for_a_real_core`). Tests primero en `mock-core/tests/test_neighbors.py`: con y sin `periodoId`, docente sin cursos → `[]`, sin token → 401 `UNAUTHORIZED`, servicio de otro módulo → 403 `FORBIDDEN`. Actualizar el docstring del módulo y `mock-core/README.md` — serves AC-1, AC-2, AC-5, AC-10 → `mock-core/app/routes_neighbors.py`, `mock-core/tests/test_neighbors.py`, `mock-core/README.md`
  - files: `mock-core/app/routes_neighbors.py`, `mock-core/tests/test_neighbors.py`, `mock-core/README.md`
  - verify: `cd mock-core && pytest -q`

## Bloque D · Directorio de alumnos y Comedor (plan pasos 5 y 6, independientes)

- [x] **T11** [P] Padrón con ids que Backoffice rechaza: `StudentDirectoryLive._one` trata 400 y 404 como "no encontrado" (`None` + warning `directory_user_not_found` con `upstreamStatus`); 401/403/5xx/timeout siguen dando `StudentDirectoryUnavailable`; `quote(sid, safe="")` en el path. Tests primero: ajustar `test_directory_live` (400 y 404 ausentes; 401, 403, 500, timeout → `StudentDirectoryUnavailable`) y en `test_actas.py` un padrón `[u1, alumno-1001, u3]` donde Backoffice responde 400 a `alumno-1001`: el acta tiene 3 filas y una figura como "no encontrado" (reusar el caso 404 que ya existe) — serves AC-11, AC-12 → `backend/app/integrations/student_directory_live.py`, `backend/tests/contract/test_live_adapters.py` (`alumno-1001` → 400), `backend/tests/integration/test_actas.py` (el padrón del curso 42 es fijo: el 400 se simula sobre un UUID del padrón; el id no-UUID se prueba en el contract test)
  - files: `backend/app/integrations/student_directory_live.py`, `backend/tests/contract/test_live_adapters.py`, `backend/tests/integration/test_actas.py`
  - verify: `cd backend && pytest tests/contract/test_live_adapters.py -k directory -q && pytest tests/integration/test_actas.py -q`

- [x] **T12** [P] Reservas de Comedor con la forma nueva: `campus_dining_live._reservation` lee `slot.startAt`, `cost.amount`, `cost.currency` y sigue aceptando `slotAt` / `amount` en el primer nivel (`RESERVED → CONFIRMED` ya existe en `STATUS`); `calendar_service.calendar` suma `currency` en `reference` de `DINING_RESERVATION` (aditivo); actualizar docstring y `TODO(Comedor)`. Tests primero en `test_dining_live.py`: forma nueva → `start=2026-12-03T12:30Z`, `amount "1500.00"`, `currency "ARS"`, `status CONFIRMED`; forma vieja sin cambios — serves AC-13, AC-14 → `backend/app/integrations/campus_dining_live.py`, `backend/app/services/calendar_service.py`, `backend/tests/integration/test_dining_live.py`, `backend/tests/integration/test_e2e_2_teacher_flow.py` (aserción de `currency` en el calendario)
  - files: `backend/app/integrations/campus_dining_live.py`, `backend/app/services/calendar_service.py`, `backend/tests/integration/test_dining_live.py`
  - verify: `cd backend && pytest tests/integration/test_dining_live.py -q && make lint`

## Bloque E · Retiro del evento de resultado de cursada (plan paso 7a)

- [x] **T13** [P] Retirar `teacher.course-result-published.v1`. Test primero: `backend/tests/unit/test_event_types.py` (nuevo): `not hasattr(EVENT_TYPES, "course_result_published")`, ningún valor contiene `course-result` y la cadena no aparece en `constants.py`. Después: borrar la entrada en `constants.py` y su mención en el comentario TODO; borrar el bloque `if acta.tipo == ActaType.FINAL` en `acta_service.generate_acta`; borrar el `_sent(...)` en `seed_demo.py`; en `test_e2e_3_integrations.py` sacar las aserciones de course-result y afirmar que no hay ningún `eventType` con `course-result` en `integ.core_events.published` ni en `outbox_event`, tras un acta FINAL y una CURSADA. Ojo: `constants.py` ya tiene cambios sin commitear — leer su estado actual antes de editar. Hacerla antes de T16 (los dos tocan `acta_service.py`, funciones distintas) — serves AC-15, AC-16 → `backend/app/constants.py`, `backend/app/services/acta_service.py`, `backend/app/seed_demo.py`, `backend/tests/unit/test_event_types.py`, `backend/tests/integration/test_e2e_3_integrations.py`
  - files: `backend/app/constants.py`, `backend/app/services/acta_service.py`, `backend/app/seed_demo.py`, `backend/tests/unit/test_event_types.py`, `backend/tests/integration/test_e2e_3_integrations.py`
  - verify: `cd backend && pytest tests/unit/test_event_types.py tests/integration/test_e2e_3_integrations.py tests/integration/test_seed_demo.py tests/integration/test_actas.py -q`; `grep -rn "course_result_published\|course-result" backend/app` no devuelve nada

## Bloque F · Rechazos de G9 en el sync del acta (plan paso 7b, decisión D13)

- [x] **T14** Migración `0005` escrita a mano y columna en el modelo: `acta_detalle.sync_rechazo varchar(60) NULL` (`down_revision="0004"`; downgrade = `DROP COLUMN`), `ActaDetalle.sync_rechazo: Mapped[str | None]`. El test de esquema es el test primero (falla al agregar el campo al modelo sin migración) — serves AC-7 → `backend/migrations/versions/0005_acta_detalle_sync_rechazo.py`, `backend/app/models/acta.py` (upgrade/downgrade probados por `test_migration_roundtrip`)
  - files: `backend/migrations/versions/0005_acta_detalle_sync_rechazo.py`, `backend/app/models/acta.py`
  - verify: `cd backend && pytest tests/test_schema_matches_models.py -q`; probar `alembic upgrade head && alembic downgrade 0004 && alembic upgrade head` (levantar la DB con `make up` o testcontainers)

- [x] **T15** `acta_sync_service`: `SyncOutcome.rejected: dict[str, str]` (default vacío); `run_sync` manda al `rejected` los `UpstreamError` con `upstream_status == 400` y `upstream_code == "BUSINESS_RULE_VIOLATION"` (siguen contando como error) y agrega `upstreamCode` al log `acta_sync_failed`; `targets_for` saltea las filas con `sync_rechazo` no nulo. Tests primero en `test_acta_sync_targets.py`: los estados de `targets_for` (FINAL y CURSADA) están dentro de `{REGULAR, LIBRE, APROBADO, DESAPROBADO}`; se saltean las filas rechazadas — serves AC-7 → `backend/app/services/acta_sync_service.py`, `backend/tests/unit/test_acta_sync_targets.py`
  - files: `backend/app/services/acta_sync_service.py`, `backend/tests/unit/test_acta_sync_targets.py`
  - after: T5, T14
  - verify: `cd backend && pytest tests/unit/test_acta_sync_targets.py -q && make lint`

- [x] **T16** `acta_service._store_outcome`: guardar `detalle.sync_rechazo = code` por cada alumno de `outcome.rejected`, y `acta.sync_error = outcome.error + total de filas con sync_rechazo` (los rechazos de intentos anteriores también cuentan), en la misma transacción corta de hoy y después de la red. Test primero en `test_actas.py`: G9 responde 400 `BUSINESS_RULE_VIOLATION` a un alumno → la fila queda con `sync_rechazo`, `sync.error` lo cuenta, y `POST /actas/{id}/sync` no vuelve a mandar su PUT pero lo sigue contando como error — serves AC-7, AC-16 → `backend/app/services/acta_service.py`, `backend/tests/integration/test_actas.py`
  - files: `backend/app/services/acta_service.py`, `backend/tests/integration/test_actas.py`
  - after: T13, T15
  - verify: `cd backend && pytest tests/integration/test_actas.py tests/integration/test_e2e_3_integrations.py -q`

## Bloque G · Documentación (plan paso 8)

- [ ] **T17** [P] Config de G9 en los docs (AC-8). `docs/RAILWAY.md` (~líneas 120-122, 159, 314) y `CLAUDE.md` raíz (línea 17): `service_token`, sin `user_token`, sin URL directa de G9. `backend/.env.example`: `ACADEMIC_BASE_URL=https://core-api-production-e458.up.railway.app/api/v1/academic`, `ACADEMIC_AUTH_VERIFIER=service_token`, borrar `ACADEMIC_SUPPORTS_TEACHER_FILTER`. ⚠ El plan marca `.env.example` como "sin verificar": en esta sesión la lectura de ese archivo fue denegada por permisos. Hay que revisarlo a mano (o dar permiso de lectura) antes de editarlo — serves AC-8 → hecho: `docs/RAILWAY.md`, `CLAUDE.md`. **Pendiente: `backend/.env.example`** (lectura bloqueada por regla deny; editar a mano)
  - files: `docs/RAILWAY.md`, `CLAUDE.md`, `backend/.env.example`
  - after: T4
  - verify: `grep -n "user_token\|SUPPORTS_TEACHER_FILTER" docs/RAILWAY.md CLAUDE.md backend/.env.example` no devuelve nada referido a GA; `grep -n "up.railway.app" docs/RAILWAY.md backend/.env.example`: la única URL que aparece junto a `ACADEMIC_*` es la de CORE (`core-api-production-e458…/api/v1/academic`), ninguna URL directa de G9

- [x] **T18** [P] Docs del backend: `backend/docs/BACKEND_DESIGN.md` (entrada nueva en §0.1; §13.3 con `ACADEMIC_ACCESS_DENIED` 502 y `UPSTREAM_GATEWAY_SIGNATURE_INVALID` 502; D26 → superseded; sacar el evento de la tabla de la línea ~74), `backend/docs/eventos.md` (borrar la fila de course-result), y `make openapi` (commitear `docs/openapi.json` solo si cambia). Los docs de entrega (`docs/entrega-2/entrega-final.md`, líneas ~315 y ~565, todavía mencionan el evento) son un documento ya entregado: consultar al equipo antes de tocarlos — serves AC-10, AC-15 → `backend/docs/BACKEND_DESIGN.md` (§0.1.1 nueva, §13.3, D26, fila de eventos), `backend/docs/eventos.md`, `backend/docs/openapi.json` (regenerado: sumó `/health/live` y `/docs` del commit anterior). `docs/entrega-2/` sin tocar (consultar al equipo)
  - files: `backend/docs/BACKEND_DESIGN.md`, `backend/docs/eventos.md`, `docs/openapi.json` (si cambia)
  - after: T13, T16
  - verify: `grep -n "course-result" backend/docs/eventos.md` sin resultados; `cd backend && make openapi && git diff --stat docs/openapi.json`

## Bloque H · Cierre (plan paso 9)

- [ ] **T19** Verificación completa. (1) `cd backend && make test` (toda la suite, incluidos `test_e2e_*.py` y `test_schema_matches_models.py`); (2) `cd backend && make lint`; (3) `cd mock-core && pytest -q`; (4) recorrer la tabla de trazabilidad de abajo y confirmar que cada AC tiene su test en verde; (5) manual con `make up`: abrir "Mis cursos" y el calendario y ver en los logs `upstream_call` 1 + N llamadas a GA (y el segundo intento dentro de 60 s sin llamadas por el cache). El frontend no cambia: no hace falta `npm test`. Pendiente aparte (no bloquea): Q4 con G9 por Trello y, en Railway, buscar el warning `ga_teacher_courses_route_missing` — serves AC-1 … AC-16 → pasos 1–4 en verde (backend 247 passed, cobertura 95.45 %; lint limpio; mock-core 19 passed; todos los AC con test). **Pendiente: paso 5 manual con `make up`**. Deuda conocida: en Comedor, un `amount: ""` plano tapa a `price`
  - after: T1–T18
  - verify: los comandos (1) a (3) terminan en 0 y los logs del paso (5) muestran 1 + N llamadas

- [ ] **T20** Update docs (`/sync-docs`): el plan cambió estructura (código nuevo en `errors.py`, ruta nueva de GA, cache, columna `sync_rechazo`, evento retirado). Actualizar `docs/ARCHITECTURE.md` (§4 `constants.py` "5 `teacher.*` (2 catalogados)"; §9 deuda #5 resuelta, #10 sin course-result, #19 cache docente→cursos) y `docs/SYSTEM-DESIGN.md` (§3.2 sacar el INSERT de course-result; §5.3 GA por gateway con service token, ruta `/docentes/{id}/cursos` y plan B; §5.4 borrar la fila del evento; §6 códigos nuevos). Correrlo después del merge del código
  - after: T19
  - verify: `grep -n "course-result" docs/ARCHITECTURE.md docs/SYSTEM-DESIGN.md` sin resultados; `/sync-docs` termina sin avisar de docs desactualizados

## Trazabilidad (AC → tareas)

| AC | Tareas |
|---|---|
| AC-1 | T2, T4, T6, T10 |
| AC-2 | T6, T8, T10 |
| AC-2b | T7 |
| AC-3 | T5, T7 |
| AC-4 | T1, T3 |
| AC-5 | T3, T10 |
| AC-6 | T6, T9 |
| AC-7 | T1, T2, T5, T14, T15, T16 |
| AC-7b | T4 |
| AC-8 | T17 |
| AC-9 | T9 |
| AC-10 | T1, T5, T9, T10 |
| AC-11, AC-12 | T11 |
| AC-13, AC-14 | T12 |
| AC-15, AC-16 | T13, T16 |

## Notas para quien implemente
- **Orden y paralelismo.** Camino principal: T1 → T2 → T3 → T4 → T5 → T6 → T7 → T8 → T9. Las tareas `[P]` (T10, T11, T12, T13, T17) no dependen de ese camino; el plan sugiere PRs separados para los pasos 5, 6 y 7 (T11, T12, T13–T16). T14 → T15 → T16 van en cadena. T13 y T16 tocan `acta_service.py` (funciones distintas) y T11 y T16 agregan tests en `test_actas.py`: si van en PRs distintos, hay un conflicto de merge chico y esperable.
- **El árbol de trabajo ya tiene cambios sin commitear** en `http.py`, `outbound_auth.py`, `constants.py`, `core_events_live.py`, `event_service.py`, `routes/docs.py`, `routes/health.py` y varios tests (rama `fix/integracion-trello`). Antes de editar T2, T3, T4 y T13, leer el estado actual del archivo y no revertir lo ajeno; los números de línea del plan pueden estar corridos.
- **`.env.example`** no se pudo leer en esta sesión (permiso denegado): T17 lo deja marcado.
- **Respuesta de G9 a la ruta nueva**: su forma todavía no está confirmada. Antes del merge de T6, validarla contra `/v3/api-docs` de G9; el parser tolerante es la red de seguridad.
- **Fuera de estas tareas** (Non-goals del spec): RabbitMQ/`teacher.calendar.v1`, `gateway_hmac`, `actionUrl` del aviso de nota, Tienda por el gateway, y responder o mover tarjetas en Trello (se hace después del merge).

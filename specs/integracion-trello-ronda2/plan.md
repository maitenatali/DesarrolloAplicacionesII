---
feature: integracion-trello-ronda2
status: approved   # draft | approved
approved: 2026-12-02   # D1–D8, D10–D13 aprobadas; D9 (static_bearer en producción) pendiente de confirmar con el equipo
spec: ./spec.md
---

# Plan: Integración · ronda 2 de pedidos de Trello (02/12)

## Approach
Casi todo el cambio queda dentro de `integrations/`. La interfaz `AcademicClient` de `base.py` no cambia: los services siguen llamando a `list_courses_for_teacher`, `get_course` y `update_enrollment_result`. Lo que cambia es cómo `AcademicLive` habla con G9:
- siempre con el token de servicio (`service_token`);
- "mis cursos" con un solo `GET /planificacion/docentes/{D}/cursos`, con plan B al fan-out de antes si esa ruta da 404;
- un 403 de G9 se traduce al código propio `ACADEMIC_ACCESS_DENIED`.

`HttpClient` pasa a distinguir los 401 por su `code`. Con `INVALID_GATEWAY_SIGNATURE` no renueva el token y responde un 502 con código propio. Con `UNAUTHORIZED` renueva el token y reintenta una vez, solo en GET. Además deja de reintentar PUT ante un 5xx, y eso resuelve la deuda #5 de ARCHITECTURE §9.

Cambios fuera de GA:
- **Backoffice:** el adaptador trata un 400 igual que un 404 (alumno "no encontrado").
- **Comedor:** el adaptador entiende la forma nueva (`slot.startAt`, `cost.amount`, `cost.currency`).
- **Eventos:** se borra `course_result_published` de `EVENT_TYPES`, de `acta_service` y de `seed_demo`.

Hay una sola migración (`0005`): la columna `acta_detalle.sync_rechazo`, para que el resync manual saltee a los alumnos que G9 rechazó por regla de negocio (D13). El ecosistema simulado se ajusta en `mock-core/app/routes_neighbors.py` (ruta nueva, códigos 401/403 de G9). Los docs se corrigen para que digan `service_token` y `ACADEMIC_BASE_URL=<CORE>/api/v1/academic`.

## Decisions
| # | Decision | Alternatives considered | Trade-off |
|---|----------|-------------------------|-----------|
| D1 | Se conserva la interfaz `AcademicClient.list_courses_for_teacher(keys, period_id)`. La ruta nueva se implementa adentro de `AcademicLive`. | Agregar un método nuevo al ABC y tocar `course_service`, `exam_service` y `calendar_service` | Cero cambios en services y en `AcademicMock`. La desventaja es que el uso de la ruta nueva queda escondido dentro del adaptador. |
| D2 | El plan B (AC-2b) se dispara con **cualquier 404** de `GET /planificacion/docentes/{D}/cursos`: deja un log `ga_teacher_courses_route_missing` (warning) y hace el fan-out de antes. Un docente sin cursos se espera como **200 `[]`** y no activa el plan B. | Mirar el cuerpo del 404 (404 de Spring "ruta no mapeada" vs. problem+json con `code`); recordar "ruta ausente" por proceso durante N minutos | Simple y siempre correcto. Si G9 llegara a responder 404 para "docente sin cursos", haríamos fan-out innecesario: sigue siendo correcto, pero gasta cupo. **Aprobada.** Igual se le confirma a G9 por Trello (Q4). |
| D3 | Se cachea docente→cursos en un `TTLCache` aparte, con clave `(docenteId, periodId)` y TTL = `ACADEMIC_COURSE_CACHE_TTL` (60 s, por proceso). El detalle de cada curso sigue usando el cache que ya existe. | Sin cache: cada pantalla gasta 1 + N pedidos | "Mis cursos", el calendario, `/me` y `list_my_exams` comparten el resultado y se baja mucho el consumo de cupo (100/min por IP). Una asignación nueva tarda hasta 60 s en verse, y cada uno de los 3 workers de gunicorn tiene su propio cache. **Aprobada.** |
| D4 | Se sigue filtrando localmente por `docenteId == sub` sobre el detalle de cada curso, aunque venga de la ruta nueva. Si hay diferencia, va un warning `ga_teacher_course_mismatch`. | Confiar ciegamente en la lista de G9 | Es coherente con `authorize_course` (AC-6): nunca listamos un curso que después responde 403 al abrirlo. |
| D5 | INVALID_GATEWAY_SIGNATURE → **502** con `code=UPSTREAM_GATEWAY_SIGNATURE_INVALID` y `upstream_status=401`. Se decide en `HttpClient` (vale para cualquier vecino que esté detrás del gateway). | 503 (sugiere que es transitorio); un código específico de GA (`ACADEMIC_GATEWAY_REJECTED`) | Es un problema de configuración entre CORE y G9, no del usuario ni pasajero: 502 es lo correcto. El prefijo `UPSTREAM_*` sigue el catálogo actual. **Aprobada** (502, `UPSTREAM_GATEWAY_SIGNATURE_INVALID`). |
| D6 | Cualquier otro 401 (con `code=UNAUTHORIZED` o sin `code`) → `auth.on_unauthorized()`. Se reintenta **una vez solo si el método es GET**; en PUT/POST se devuelve la respuesta tal cual y el adaptador la convierte en `UPSTREAM_REJECTED`. | Reintentar solo cuando el `code` sea exactamente `UNAUTHORIZED` | Mantiene la conducta de hoy en las lecturas y corrige la deuda #5 (había reintento en POST/PUT). |
| D7 | Se saca `PUT` de `Retry.allowed_methods` (quedan solo GET para 502/503/504). | Mantener el reintento de PUT ante 5xx | Lo exige la regla del spec ("POST/PUT sin reintento automático"). Un 5xx pasajero en el sync del acta queda como `sync_error` y se reintenta a mano con `POST /actas/{id}/sync`. |
| D8 | 403 de G9 en **cualquier GET** de `AcademicLive` → nueva `AcademicAccessDenied(UpstreamError)`: 502, `code=ACADEMIC_ACCESS_DENIED`, `upstream_status=403`, detail "Gestión Académica rechazó el acceso…". | Traducir el 403 solo en `student_service` | Un único lugar. `_visible_course` sigue salteando por `upstream_status == 403` (AC-3). |
| D9 | `ACADEMIC_AUTH_VERIFIER`: el **default pasa a `service_token`**. `user_token` produce un `ConfigError` con un mensaje propio. `static_bearer` y `none` se siguen aceptando (tests y entornos aislados). | Aceptar solo `service_token` | Es el cambio más chico que cumple AC-1 y AC-7b. **Pendiente de confirmar con el equipo:** bloquear también `static_bearer` cuando `APP_ENV=production` parece razonable, pero no entra en esta ronda. Por ahora se acepta y queda un `TODO(G2)` en `config.py`. |
| D10 | Se borran `academic_supports_teacher_filter` / `ACADEMIC_SUPPORTS_TEACHER_FILTER` y la rama `?docenteId=`. | Dejarlos sin uso | La ruta nueva los reemplaza. Si la variable queda cargada en el entorno se ignora y no rompe nada. |
| D11 | `ForwardUserToken` **se queda**, porque lo usan Comedor y Tienda (`factory.py`). Solo se saca de la rama de GA en `_auth`. | Borrar la clase | Tienda y Comedor siguen pidiendo el token del usuario. |
| D12 | `HttpClient` siempre manda `X-Correlation-Id`. Si no hay request ni `g.correlation_id`, genera un `uuid4`. | Mandarlo solo cuando hay request | Cumple AC-1 también desde hilos o CLI y no cuesta nada para el resto de los vecinos. |
| D13 | El 400 `BUSINESS_RULE_VIOLATION` de G9 en un PUT queda como fallido y **marcado como rechazado**. El `code` de G9 viaja en `UpstreamError.upstream_code`. `run_sync` devuelve los rechazados (`SyncOutcome.rejected: dict[alumnoId, code]`) y `_store_outcome` los guarda en `acta_detalle.sync_rechazo` (columna nueva). `targets_for` saltea las filas con `sync_rechazo` no nulo, así que el `POST /actas/{id}/sync` manual no vuelve a mandar el mismo body. `acta.sync_error` = errores del intento + total de rechazados, para que la pantalla los siga mostrando como fallidos. | Resync igual que hoy (sin columna nueva) | **Aprobada.** Cuesta una migración chica (`0005`). Un alumno rechazado no se vuelve a mandar nunca desde ese acta: si G9 cambia la regla, hay que anular el acta y generar otra. |
| D14 | `periodoId` en `/docentes/{id}/cursos` se manda **solo cuando está disponible** (`period_id` no es None). En `me()` y `list_my_exams` va sin período. | Exigirlo siempre y elegir un período por defecto | **Aprobada** (para G9 es un "nice to have", no un requisito). |

## Changes
| Area / module | File / symbol | Change | Serves |
|---|---|---|---|
| errors | `backend/app/errors.py:AcademicAccessDenied` (nueva, subclase de `UpstreamError`, 502, `ACADEMIC_ACCESS_DENIED`, detail en español) | add | AC-10 |
| errors | `backend/app/errors.py:UpstreamError.__init__` → kwarg opcional `upstream_code: str \| None` | modify | AC-4, AC-7 |
| http | `backend/app/integrations/http.py:HttpClient.__init__` → `allowed_methods=("GET",)` | modify | AC-5, AC-7 |
| http | `backend/app/integrations/http.py:HttpClient.request`: en un 401, leer el `code` del cuerpo (problem+json, a prueba de errores). Con `INVALID_GATEWAY_SIGNATURE` → `UpstreamError(status=502, code="UPSTREAM_GATEWAY_SIGNATURE_INVALID", upstream_status=401, upstream_code=…)` sin `on_unauthorized`. En cualquier otro 401 → `on_unauthorized()` y `continue` solo si `method == "GET"` y es el primer intento. `X-Correlation-Id` siempre (D12). | modify | AC-1, AC-4, AC-5 |
| http | `backend/app/integrations/http.py:HttpClient.rejected` + helper nuevo `_problem_code(resp)` → completar `upstream_code` | modify | AC-7 |
| outbound auth | `backend/app/integrations/outbound_auth.py`: solo actualizar el docstring de `ForwardUserToken` (ya no se usa para GA) | modify | AC-7b |
| config | `backend/app/config.py:Settings.academic_auth` default `"service_token"`. En `from_env`, `choice("ACADEMIC_AUTH_VERIFIER", "service_token", ("service_token","static_bearer","none"))`, más un mensaje explícito si vale `user_token`: `"ACADEMIC_AUTH_VERIFIER=user_token ya no se admite: Gestión Académica (G9) exige el token de servicio de CORE por el gateway (I-14). Usar service_token."` | modify | AC-7b, AC-1 |
| config | `backend/app/config.py`: borrar `academic_supports_teacher_filter` (campo y lectura) | remove | AC-2 |
| factory | `backend/app/integrations/factory.py:_auth` → sacar la rama `user_token`. En `build_integrations`, quitar `supports_teacher_filter=` | modify | AC-1, AC-7b |
| GA adapter | `backend/app/integrations/academic_live.py:AcademicLive._get_json` → 403 lanza `AcademicAccessDenied` | modify | AC-10, AC-3 |
| GA adapter | `academic_live.py:AcademicLive.list_courses_for_teacher` → para cada key: `GET /planificacion/docentes/{quote(key)}/cursos` (`params={"periodoId": P}` solo si P no es None; `template="/planificacion/docentes/{docenteId}/cursos"`). Parser tolerante: lista o `{items}`, id = `id` o `cursoId`. Con 404 → warning + `_fanout(keys, period_id)` (el código de hoy). Detalles con `_visible_course` en paralelo (`copy_context`), filtro local D4, cache D3 | modify | AC-2, AC-2b, AC-3, AC-6 |
| GA adapter | `academic_live.py:AcademicLive._visible_course` → además de `upstream_status == 403`, saltear `CourseNotFound` (404) | modify | AC-3 |
| GA adapter | `academic_live.py:AcademicLive.__init__` → quitar `supports_teacher_filter` y agregar `self._teacher_cache = TTLCache(maxsize=256, ttl=cache_ttl)` | modify | AC-2 |
| GA adapter | `academic_live.py:update_enrollment_result` → `UpstreamError(..., upstream_code=_problem_code(resp))`. Un 403 lanza `AcademicAccessDenied`. Actualizar los comentarios de `copy_context` (ya no hay token del docente) | modify | AC-7 |
| directory | `backend/app/integrations/student_directory_live.py:StudentDirectoryLive._one` → `status in (400, 404)` → `None` + `log.warning("directory_user_not_found", upstreamStatus)`. 401/403/otros 4xx → `StudentDirectoryUnavailable` (igual que hoy). `quote(sid, safe="")` en el path | modify | AC-11, AC-12 |
| dining | `backend/app/integrations/campus_dining_live.py:_reservation` → `slot = (d.get("slot") or {}).get("startAt")` con fallback a `slotAt`/…; `cost = d.get("cost") or {}`; `amount = cost.amount` o `amount`/`price`; `currency = cost.currency` o `currency`. El mapeo `RESERVED → CONFIRMED` ya existe (`STATUS`). Actualizar el docstring y el TODO(Comedor) | modify | AC-13, AC-14 |
| calendar | `backend/app/services/calendar_service.py:calendar` → agregar `"currency": r.currency` a `reference` de `DINING_RESERVATION` (aditivo, el schema `dict` ya lo permite) | modify | AC-13 |
| events | `backend/app/constants.py:EVENT_TYPES.course_result_published` y la mención en el comentario TODO | remove | AC-15 |
| acta | `backend/app/services/acta_service.py:generate_acta` → borrar el bloque `if acta.tipo == ActaType.FINAL: … course_result_published` | remove | AC-15, AC-16 |
| seed | `backend/app/seed_demo.py` → borrar el `_sent(EVENT_TYPES.course_result_published, …)` | remove | AC-16 |
| acta sync | `backend/app/services/acta_sync_service.py:run_sync` → agregar `upstreamCode` al log `acta_sync_failed`. Si la excepción es `UpstreamError` con `upstream_status == 400` y `upstream_code == "BUSINESS_RULE_VIOLATION"` → va a `SyncOutcome.rejected[alumnoId] = code` (sigue contando como error). Comentario de `copy_context` (correlación, no token). No se tocan los estados enviados (ya son `REGULAR\|LIBRE\|APROBADO\|DESAPROBADO`) | modify | AC-7 |
| acta sync | `acta_sync_service.py:SyncOutcome` → campo nuevo `rejected: dict[str, str]` (default vacío). `targets_for` → saltear las filas con `sync_rechazo` no nulo | modify | AC-7 |
| acta | `backend/app/services/acta_service.py:_store_outcome` → por cada alumno de `outcome.rejected`, setear `detalle.sync_rechazo = code`. `acta.sync_error = outcome.error + total de filas con sync_rechazo` (los rechazados de intentos anteriores también cuentan). Misma transacción corta que hoy, después de la red | modify | AC-7 |
| models | `backend/app/models/acta.py:ActaDetalle.sync_rechazo: Mapped[str \| None] = mapped_column(String(60))` | add | AC-7 |
| migration | `backend/migrations/versions/0005_acta_detalle_sync_rechazo.py` (a mano, `down_revision="0004"`): `ADD COLUMN sync_rechazo varchar(60) NULL`; downgrade `DROP COLUMN` | add | AC-7 |
| config | `backend/app/config.py`: `TODO(G2)` sobre bloquear `static_bearer` para GA en producción (D9, pendiente del equipo) | modify | — |
| student routes | `backend/app/services/student_service.py:_require_enrollment`: sin cambios de código (hereda `AcademicAccessDenied` y el token de servicio) | — | AC-9, AC-10 |
| course access | `backend/app/security/course_access.py:authorize_course`: sin cambios. Sigue dando 403 `COURSE_NOT_ASSIGNED` cuando `docenteId != sub` | — | AC-6 |
| mock-core | `mock-core/app/routes_neighbors.py`: ruta nueva `@ga.get("/planificacion/docentes/<string:docente_id>/cursos")` (`periodoId` opcional, `[course_summary_json]`, `[]` si no dicta) | add | AC-2 |
| mock-core | `mock-core/app/routes_neighbors.py:neighbors_auth` → solo en el blueprint `/ga`: falta o es inválido el token → 401 `code=UNAUTHORIZED`; token de servicio con `service != "teacher"` → 403 `code=FORBIDDEN`. Docstring del módulo: G9 se llama con el token de servicio por el gateway (no con el JWT del docente) | modify | AC-1, AC-5, AC-10 |
| docs | `backend/.env.example` (**sin verificar**: el archivo no se pudo leer durante el plan, revisar a mano): `ACADEMIC_BASE_URL=https://core-api-production-e458.up.railway.app/api/v1/academic`, `ACADEMIC_AUTH_VERIFIER=service_token`, borrar `ACADEMIC_SUPPORTS_TEACHER_FILTER` | modify | AC-8 |
| docs | `docs/RAILWAY.md` líneas ~120-122, 159, 314: `service_token`, sin `user_token`, sin URL directa de G9 | modify | AC-8 |
| docs | `CLAUDE.md` (raíz) línea 17: "con el token de servicio de CORE (`ACADEMIC_AUTH_VERIFIER=service_token`)" | modify | AC-8 |
| docs | `backend/docs/BACKEND_DESIGN.md` §0.1 (entrada nueva), §13.3 (catálogo: `ACADEMIC_ACCESS_DENIED` 502, `UPSTREAM_GATEWAY_SIGNATURE_INVALID` 502), D26 → superseded. `backend/docs/eventos.md` (borrar la fila de course-result). `make openapi` si cambia `docs/openapi.json` | modify | AC-10, AC-15 |

## Data & contracts
- **DB:** una migración, `0005`: `acta_detalle.sync_rechazo varchar(60) NULL` (código de G9 con el que rechazó al alumno; NULL = no rechazado). Es aditiva y no requiere backfill. Hay que actualizar `ActaDetalle` y mantener verde `test_schema_matches_models.py`. La API de actas no cambia (`ActaSync` sigue con `ok`/`error`). Las filas `SENT` de `teacher.course-result-published.v1` que mete `seed_demo` desaparecen en el próximo `make up` (el seed se vuelve a correr). En Railway nunca se encolaron (el evento no estaba en `CORE_EVENT_CATALOG` y `event_service.enqueue` lo descartaba), así que no hace falta limpiar datos.
- **Salida hacia G9:** `GET {ACADEMIC_BASE_URL}/planificacion/docentes/{docenteId}/cursos[?periodoId=P]` con `Authorization: Bearer <svc>`, `X-Service-Name: teacher` y `X-Correlation-Id`. La forma de la respuesta todavía no está confirmada: hay que validarla contra `/v3/api-docs` de G9. El parser es tolerante (lista o `{items}`, `id` o `cursoId`).
- **Códigos nuevos (problem+json):** `ACADEMIC_ACCESS_DENIED` (502) y `UPSTREAM_GATEWAY_SIGNATURE_INVALID` (502).
- **Config:** `ACADEMIC_AUTH_VERIFIER` pasa a tener default `service_token` y rechaza `user_token`. `ACADEMIC_SUPPORTS_TEACHER_FILTER` se elimina.
- **API propia:** sin rutas nuevas. `CalendarItemDto.reference` suma `currency` en `DINING_RESERVATION` (aditivo).
- **Eventos:** se retira `teacher.course-result-published.v1`. A G7/G9 no les cambia nada porque CORE nunca lo recibió.

## Sequence (if flow changes)
```mermaid
sequenceDiagram
  participant S as course_service / calendar_service
  participant A as AcademicLive
  participant H as HttpClient (ServiceTokenAuth)
  participant G as CORE gateway → G9
  S->>A: list_courses_for_teacher({sub}, P)
  alt hit en _teacher_cache (sub,P)
    A-->>S: details
  else
    A->>H: GET /planificacion/docentes/{sub}/cursos?periodoId=P
    H->>G: Bearer svc + X-Service-Name + X-Correlation-Id
    alt 401 INVALID_GATEWAY_SIGNATURE
      H-->>S: UpstreamError 502 UPSTREAM_GATEWAY_SIGNATURE_INVALID (token intacto)
    else 401 otro (GET)
      H->>H: provider.invalidate() → token nuevo → 1 reintento
    else 404 (ruta no desplegada)
      A->>A: warning ga_teacher_courses_route_missing → fan-out de antes
    else 200 [A, B]
      par por curso (cache 60 s)
        A->>G: GET /planificacion/cursos/A → 200
        A->>G: GET /planificacion/cursos/B → 403/404 → se saltea
      end
      A->>A: filtro docenteId == sub, guardar en cache
      A-->>S: [A]
    end
  end
```

## Testing strategy
- **Unit**
  - `backend/tests/unit/test_config_principal.py`:
    - `ACADEMIC_AUTH_VERIFIER=user_token` → `ConfigError` cuyo mensaje menciona `service_token` (AC-7b);
    - el default es `service_token` (AC-1).
  - Test nuevo `backend/tests/unit/test_event_types.py` (AC-15):
    - `not hasattr(EVENT_TYPES, "course_result_published")`;
    - ningún valor de `EVENT_TYPES` contiene `course-result`;
    - `"course-result"` no aparece en `constants.py`.
  - `backend/tests/unit/test_acta_sync_targets.py`:
    - los estados de `targets_for` (FINAL y CURSADA) están dentro de `{REGULAR, LIBRE, APROBADO, DESAPROBADO}` (AC-7);
    - `targets_for` saltea las filas con `sync_rechazo` no nulo (D13).
- **Contract** (`backend/tests/contract/test_live_adapters.py`, requests-mock)
  - Reemplazos:
    - `test_user_token_mode_…` → `test_teacher_courses_single_call_with_service_token`: una sola llamada a `/docentes/{D}/cursos?periodoId=8`, ninguna a `GET /planificacion/cursos`, headers `Bearer svc` + `X-Service-Name` + `X-Correlation-Id` (AC-1, AC-2);
    - `test_list_courses_for_teacher_native_filter` → `test_teacher_courses_route_404_falls_back` (plan B + warning con `caplog`; AC-2b).
  - Tests nuevos:
    - `test_teacher_courses_skips_403_and_404_details` (AC-3);
    - `test_teacher_courses_cached_per_docente_period` (D3);
    - `test_invalid_gateway_signature_keeps_token`: el endpoint de token se llama una vez, error 502 con `UPSTREAM_GATEWAY_SIGNATURE_INVALID` (AC-4);
    - `test_put_401_invalidates_but_not_retried`: un solo PUT (AC-5);
    - `test_ga_403_is_academic_access_denied` (AC-10);
    - `test_put_400_business_rule_single_call`: un solo PUT, `upstream_code == "BUSINESS_RULE_VIOLATION"` (AC-7).
  - Ajustes:
    - `test_post_is_never_auto_retried` → también `"PUT" not in allowed_methods`;
    - `test_401_invalidates_service_token_and_retries_once` → ahora con cuerpo `{"code":"UNAUTHORIZED"}` (AC-5);
    - `test_directory_live` → 400 y 404 se toman como ausentes; 401, 403, 500 y timeout dan `StudentDirectoryUnavailable` (AC-11, AC-12).
- **Integration** (PG real)
  - `backend/tests/integration/test_dining_live.py`: la forma nueva (`slot.startAt`, `cost`) da `start=2026-12-03T12:30Z`, `amount "1500.00"`, `currency "ARS"`, `status CONFIRMED` (AC-13). La forma vieja sigue andando (AC-14).
  - `backend/tests/integration/test_students.py`, con `get_course` monkeypatcheado:
    - con service principal → 200 en attendance y grades (AC-9);
    - si GA lanza `AcademicAccessDenied` → 502 `ACADEMIC_ACCESS_DENIED`, `application/problem+json`, `detail` en español (AC-10).
  - `backend/tests/integration/test_courses.py`: un curso ajeno sigue dando 403 (AC-6; ya existe, verificar).
  - `test_actas.py`:
    - con un padrón donde falta un alumno en el directorio, el acta tiene 3 filas y una figura como "no encontrado" (AC-11; reusar el caso 404 que ya existe);
    - G9 responde 400 `BUSINESS_RULE_VIOLATION` a un alumno → la fila queda con `sync_rechazo`, `sync.error` lo cuenta, y `POST /actas/{id}/sync` no vuelve a mandar su PUT pero sigue contándolo como error (AC-7, D13).
  - `test_schema_matches_models.py` en verde con la migración `0005`.
- **E2E**
  - `backend/tests/integration/test_e2e_3_integrations.py`: borrar las aserciones de course-result y afirmar que no hay ningún `eventType` con `course-result` ni en `integ.core_events.published` ni en `outbox_event` después de un acta FINAL y una CURSADA (AC-15, AC-16).
  - Correr toda la suite `test_e2e_*.py` y `make lint`.
- **mock-core** (`mock-core/tests/test_neighbors.py`)
  - la ruta nueva: con `periodoId` y sin él, y docente sin cursos → `[]`;
  - sin token → 401 `UNAUTHORIZED`;
  - token de servicio de otro módulo → 403 `FORBIDDEN`.
- **Manual**
  - `make up`: abrir "Mis cursos" y el calendario y confirmar en los logs (`upstream_call`) 1 + N llamadas a GA.
  - Railway con `ACADEMIC_BASE_URL=<CORE>/api/v1/academic`: revisar en los logs si aparece el warning `ga_teacher_courses_route_missing` (Q4).
  - Grep en `docs/RAILWAY.md`, `.env.example` y `CLAUDE.md`: no debe quedar `user_token` en la parte de GA ni URLs directas de G9 (AC-8).

**Orden sugerido**
1. `errors.py` + `http.py` (base de todo lo demás: D5–D7, D12).
2. `config.py` + `factory.py` (D9, D10).
3. `academic_live.py` (ruta nueva, plan B, 403, cache).
4. mock-core.
5. Directorio (AC-11/12).
6. Comedor + calendario (AC-13/14).
7. Retiro del evento (AC-15/16) + migración `0005` y rechazos en el sync del acta (D13).
8. Docs.
9. E2E + lint.

Los pasos 5, 6 y 7 no dependen de los anteriores y se pueden hacer en PRs separados.

## Traceability (AC → plan)
| AC | Plan items |
|---|---|
| AC-1 | D9, D12 · `http.py` request · `config.py` · `factory.py:_auth` · mock-core `neighbors_auth` |
| AC-2 | D1, D3, D10 · `academic_live.list_courses_for_teacher` · mock-core ruta nueva |
| AC-2b | D2 · `academic_live.list_courses_for_teacher` (404 → `_fanout`) |
| AC-3 | `academic_live._visible_course`, `_get_json` |
| AC-4 | D5 · `http.py` request · `UpstreamError.upstream_code` |
| AC-5 | D6, D7 · `http.py` |
| AC-6 | D4 · `course_access.authorize_course` (sin cambios, test) |
| AC-7 | D7, D13 · `update_enrollment_result` · `acta_sync_service` · `acta_service._store_outcome` · migración `0005` |
| AC-7b | D9 · `config.py` · `factory.py` |
| AC-8 | `.env.example` (sin verificar), `docs/RAILWAY.md`, `CLAUDE.md` |
| AC-9 | `student_service._require_enrollment` (sin cambios, test) |
| AC-10 | D8 · `errors.AcademicAccessDenied` · `_get_json` |
| AC-11, AC-12 | `student_directory_live._one` |
| AC-13, AC-14 | `campus_dining_live._reservation` · `calendar_service` |
| AC-15, AC-16 | `constants.py` · `acta_service` · `seed_demo` · E2E |

## Risks & rollback
- **La ruta nueva no está desplegada en G9 (Q4):** el plan B mantiene la pantalla en 200, pero con el consumo de cupo de antes (W-53 no se resuelve hasta que G9 la publique). Lo detecta el warning `ga_teacher_courses_route_missing`.
- **La forma de la respuesta de la ruta nueva es desconocida:** parser tolerante más una revisión contra `/v3/api-docs` antes del merge. Si no se puede parsear → `UPSTREAM_REJECTED` 502, no un 500.
- **Cambio de política de `HttpClient` (no reintentar PUT ni POST en 401 o 5xx):** afecta también a Backoffice, Tienda, Comedor, eventos y notificaciones. Eventos y notificaciones ya tratan el 401 como `PublishError(retryable=True)`, así que el outbox reintenta con backoff y no se pierde nada. Un PUT a GA con un 502 pasajero queda como `sync_error` y hay que hacer resync a mano.
- **400 de Backoffice como "no encontrado":** también taparía un 400 causado por un bug nuestro. Se mitiga con el warning `directory_user_not_found` que lleva `upstreamStatus`.
- **Cache de 60 s por proceso:** una asignación nueva de curso puede tardar hasta 60 s en aparecer.
- **El default de `ACADEMIC_AUTH_VERIFIER` pasa a `service_token`:** un entorno que dependía del default `static_bearer` cambia de auth. Revisar Railway y `ejecucion.md` (ya usan `service_token`).
- **Alumno rechazado por G9 que nunca se reenvía (D13):** si G9 corrige su regla, ese alumno no se manda más desde esa acta; hay que anularla y generar otra. El rechazo queda visible en `sync.error` y en el log `acta_sync_failed`.
- **Rollback:** la migración `0005` es aditiva. Se revierte el código y, si hace falta, `alembic downgrade 0004` (solo borra la columna `sync_rechazo`). Ojo: si se revierte, `user_token` vuelve a ser válido, pero ya no se debe configurar porque G9 lo rechaza. Revertir el retiro del evento no tiene efecto en producción (CORE nunca lo recibió).

**Decisiones (02/12)**
- D2, D3, D5 y D7: aprobadas.
- D9: pendiente de confirmar con el equipo. Mientras tanto se acepta `static_bearer` y queda un `TODO(G2)`.
- D13: aprobada. Implica la migración `0005`.
- D14 (`periodoId`): opcional, se manda cuando está disponible. Para G9 es un "nice to have".
- Sigue abierta Q4 para G9 (¿la ruta ya está desplegada?). No bloquea gracias al plan B.

## Docs impact
- [x] ARCHITECTURE.md:
  - §4 `constants.py` pasa a "5 `teacher.*` (2 catalogados)";
  - §9 deuda #5 resuelta;
  - #10 sin course-result;
  - #19 menciona el cache docente→cursos.
- [x] SYSTEM-DESIGN.md:
  - §3.2: sacar el INSERT de course-result;
  - §5.3: GA por gateway con service token, ruta `/docentes/{id}/cursos` y plan B;
  - §5.4: borrar la fila del evento;
  - §6: errores (códigos nuevos).
- [x] Fuera del template: `backend/docs/BACKEND_DESIGN.md` (§0.1, §13.3, D26), `backend/docs/eventos.md`, `docs/RAILWAY.md`, `backend/.env.example`, `CLAUDE.md`, `mock-core/README.md` (ruta nueva y códigos 401/403). Después del merge, correr `/sync-docs`.

## Notes
- Las rutas del alumno (AC-9/10) viven en `backend/app/routes/students.py` → `backend/app/services/student_service.py:_require_enrollment`, no en `result_service` como dice el spec.
- Hoy `HttpClient.request` reintenta cualquier 401 sin mirar el método (incluidos PUT y POST), y urllib3 reintenta PUT ante 5xx. Los dos casos incumplen AC-5/AC-7 y se corrigen en el paso 1.

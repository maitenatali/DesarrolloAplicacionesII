---
feature: integracion-trello-ronda2
status: approved   # draft | approved | done
owner: G2 · Portal Docente
created: 2026-12-02
---

# Integración · ronda 2 de pedidos de Trello (02/12)

## Problem
En las pruebas de integración entre repos del 01 y 02/12, G8 y G9 encontraron fallas del lado de G2.
- "Mis cursos" y el calendario gastan unos 22 pedidos del cupo del gateway por pantalla (W-53). Con pocos docentes a la vez, CORE responde 429.
- G9 exige que entremos siempre por el gateway con nuestro token de servicio, no con el del docente (I-14).
- El detalle de cursada del Portal de Alumnos sale vacío porque G9 nos responde 403 (I-37).
- Un id inválido en el padrón tumba el acta entera (I-36).
- El calendario docente no muestra las reservas de Comedor (I-23).
- Seguimos declarando un evento de resultado de cursada que G9 publica como único productor (I-03).

## Goals
- Hablar con Gestión Académica (G9) solo por el gateway de CORE, con el token de servicio `service=teacher`.
- "Mis cursos" y el calendario usan un solo pedido a G9 para saber qué cursos dicta el docente.
- Un error en un curso o en un alumno no tumba toda la pantalla.
- El calendario docente muestra las reservas reales de Comedor.
- G2 no declara ni publica ningún evento de resultado de cursada.
- Documentar la configuración que pide G9 (`ACADEMIC_BASE_URL` con `/api/v1/academic`).

## Non-goals
- Consumir eventos de CORE por RabbitMQ para el calendario (cola `teacher.calendar.v1`): sigue pendiente de CORE.
- Firma HMAC del gateway hacia nuestro servicio (`gateway_hmac`): CORE todavía no pasó el formato.
- Cambiar el `actionUrl` del aviso de nota (lo arma CORE a pedido de G1).
- Llamar a la Tienda por el gateway (falta que CORE cargue `STORE_SERVICE_URL`).
- Responder o mover tarjetas en Trello (se hace aparte, cuando esto esté mergeado).

## User stories
- Como docente, quiero que "Mis cursos" cargue aunque haya varios docentes usando el portal a la vez, para no recibir errores por cupo.
- Como alumno (desde el Portal de Alumnos, G1), quiero ver la asistencia y las notas de mi cursada.
- Como docente, quiero generar el acta aunque un alumno del padrón tenga un id que Backoffice no reconoce.
- Como docente, quiero ver mis reservas de Comedor en el calendario.
- Como Analítica (G7), quiero un solo evento de resultado de cursada (el de G9), para no contar cada resultado dos veces.

## Acceptance criteria

**Gestión Académica por el gateway (I-14, W-53)**
- **AC-1** Dado cualquier pedido del teacher-service a G9, cuando sale, entonces va a `ACADEMIC_BASE_URL` (= `<CORE>/api/v1/academic`) con `Authorization: Bearer <token de servicio de CORE>` y `X-Correlation-Id`, nunca con el token del docente.
- **AC-2** Dado un docente con `sub=D` y un período `P`, cuando abre "Mis cursos", entonces el teacher-service hace un solo `GET /planificacion/docentes/D/cursos?periodoId=P` a G9 para obtener sus cursos, y no recorre todos los cursos del período.
- **AC-2b** Dado que esa ruta responde 404 (G9 todavía no la desplegó), cuando el docente abre "Mis cursos", entonces el teacher-service vuelve al método anterior (recorrer los cursos del período y saltear los 403/404) y registra un warning en el log. La pantalla responde 200.
- **AC-3** Dado que G9 devuelve los cursos `[A, B]` para el docente, cuando se pide el detalle de cada uno y `B` responde 403 o 404, entonces la pantalla muestra `A`, no incluye `B` y responde 200.
- **AC-4** Dado que G9 responde 401 con `code=INVALID_GATEWAY_SIGNATURE`, cuando el teacher-service lo recibe, entonces no invalida ni renueva el token de servicio y responde un error `problem+json` con un `code` propio estable (no un 401 al usuario).
- **AC-5** Dado que G9 responde 401 con `code=UNAUTHORIZED`, cuando el teacher-service lo recibe, entonces invalida el token de servicio, pide uno nuevo y reintenta una sola vez (solo GET; un PUT no se reintenta automáticamente).
- **AC-6** Dado un docente que pide un curso que no dicta, cuando el teacher-service consulta a G9, entonces responde 403 (`COURSE_NOT_ASSIGNED`), igual que hoy: la verificación de pertenencia (`docenteId == sub`) se sigue haciendo en el teacher-service.
- **AC-7** Dado un acta generada, cuando se sincroniza con G9, entonces cada resultado se envía con `PUT …/inscripciones/{alumnoId}` usando el token de servicio, solo con estados `REGULAR | LIBRE | APROBADO | DESAPROBADO`, y un 400 `BUSINESS_RULE_VIOLATION` queda registrado como fallido sin reintentar el mismo body.
- **AC-7b** El modo `user_token` hacia G9 deja de existir: configurar `ACADEMIC_AUTH_VERIFIER=user_token` hace fallar el arranque con un error de configuración claro.
- **AC-8** `backend/.env.example` y `docs/RAILWAY.md` documentan `ACADEMIC_BASE_URL=https://core-api-production-e458.up.railway.app/api/v1/academic` y el modo de token de servicio. No queda ninguna instrucción que llame a G9 directo por su URL de Railway.

**Detalle de cursada para Alumnos (I-37)**
- **AC-9** Dado un alumno inscripto en el curso `C`, cuando G1 pide `/students/{id}/courses/C/attendance` o `/grades`, entonces el teacher-service consulta el curso a G9 con el token `service=teacher` y responde 200 con los datos.
- **AC-10** Dado que G9 responde 403 a esa consulta, cuando el teacher-service lo recibe, entonces responde 502 `problem+json` con `code=ACADEMIC_ACCESS_DENIED` (distinto del `UPSTREAM_REJECTED` genérico) y `detail` en español que dice que Gestión Académica rechazó el acceso.

**Padrón con ids que Backoffice rechaza (I-36)**
- **AC-11** Dado un padrón con los alumnos `[u1, alumno-1001, u3]`, cuando Backoffice responde 400 o 404 a `alumno-1001`, entonces el padrón y el acta se generan con los tres alumnos: `u1` y `u3` con nombre, y `alumno-1001` como "no encontrado" (igual que hoy con un 404).
- **AC-12** Dado que Backoffice responde 5xx, da timeout o responde 401/403 (problema de credenciales, no del id), cuando se arma el padrón, entonces el comportamiento es el de hoy: `STUDENT_DIRECTORY_UNAVAILABLE`.

**Reservas de Comedor (I-23)**
- **AC-13** Dado que Comedor devuelve una reserva `{ "slot": { "startAt": "2026-12-03T12:30:00Z" }, "cost": { "amount": "1500.00", "currency": "ARS" }, "status": "RESERVED" }`, cuando el docente abre el calendario con `DINING_MODE=live`, entonces ve la reserva el 03/12 a las 12:30 UTC, por `"1500.00"` `ARS`, con estado `CONFIRMED`.
- **AC-14** Dadas reservas con la forma anterior (`slotAt` y `amount` en el primer nivel), cuando se leen, entonces se siguen interpretando igual que hoy.

**Resultado de cursada (I-03)**
- **AC-15** `teacher.course-result-published.v1` ya no existe en `EVENT_TYPES` ni en ningún `TODO`, y ningún flujo de G2 encola un evento de resultado de cursada.
- **AC-16** Dada un acta de cursada generada, cuando se procesa, entonces el resultado de cada alumno llega a G9 solo por el `PUT` de AC-7, y el outbox no tiene ningún evento `*course-result*`.

## Constraints
- Contratos: CORE `/docs`, swagger de G9 (`/v3/api-docs`) y las reglas del pedido G9→G2 de la tarjeta I-14 (02/12). El mock-core tiene que imitar esas formas; los tests de contrato validan contra ellas.
- Cupo del gateway de CORE: 100 pedidos por minuto por IP.
- Reglas del repo: llamadas salientes con timeout, POST/PUT sin reintento automático, nada de red dentro de transacciones de escritura, errores con `AppError` y `code` estable.
- Los E2E (`tests/integration/test_e2e_*.py`) y `test_schema_matches_models.py` tienen que seguir pasando.

## Affected areas (from ARCHITECTURE.md)
- `integrations/`: adaptador de GA (`academic_live.py`), directorio de alumnos (`student_directory_live.py`), Comedor (`campus_dining_live.py`), `factory.py`, `outbound_auth.py`, `http.py`.
- `security/course_access.py` (pertenencia al curso con los datos de la ruta nueva).
- `services/`: `course_service` ("Mis cursos", padrón), `calendar_service`, `result_service` (rutas del alumno), `acta_sync_service`.
- `constants.py` (`EVENT_TYPES`), `config.py` (modo de autenticación hacia G9).
- `mock-core/` (`/ga`: ruta `docentes/{docenteId}/cursos`, códigos 401/403 de G9).
- Docs: `backend/.env.example`, `docs/RAILWAY.md`, `CLAUDE.md` (hoy dice `ACADEMIC_AUTH_VERIFIER=user_token`).

## Open questions
- [x] Q1 · Ruta nueva con 404 → plan B: recorrer los cursos (AC-2b). Además se le pregunta a G9 por Trello si ya está desplegada.
- [x] Q2 · 403 de G9 en rutas del alumno → 502 `ACADEMIC_ACCESS_DENIED` (AC-10).
- [x] Q3 · Modo `user_token` hacia G9 → se saca (AC-7b).
- [ ] Q4 · (para G9, por Trello) ¿`GET /planificacion/docentes/{docenteId}/cursos` ya está desplegada en Railway?

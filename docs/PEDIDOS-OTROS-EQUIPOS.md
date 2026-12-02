# Pedidos a los otros equipos (Portal Docente · G2)

Surge del testing de integración de G8 (tablero TRELLO, 02/12/2026). Lo que dependía de G2 ya está hecho en este repo.
Este documento lista **solo lo que tiene que cambiar o confirmar cada otro equipo en su API**.

## Resumen

```mermaid
flowchart LR
    G2["G2 · Portal Docente<br/>(teacher-service)"]
    G10["G10 · CORE"]
    G9["G9 · Gestión Académica"]
    G1["G1 · Portal del Alumno"]
    G7["G7 · Analítica"]
    G6["G6 · Eventos"]
    G4["G4 · Comedor"]
    G8b["G8 · Backoffice"]
    G5["G5 · Tienda"]

    G2 -- "teacher.exam-result.published.v1<br/>teacher.attendance.recorded.v1<br/>(1 por alumno)" --> G10
    G10 -- "EXAM_RESULT_PUBLISHED<br/>(Socket.IO)" --> G1
    G10 -- "academic.teacher-events.v1" --> G9
    G1 -- "GET /api/v1/teacher/students/{id}/results<br/>(gateway, token del alumno)" --> G10
    G10 -- "TEACHER_SERVICE_URL" --> G2
    G2 -- "/api/v1/academic/* (gateway, JWT del docente)" --> G10
    G10 -- "X-Core-Signature" --> G9
    G2 -- "/internal/v1/users/{id} (token de servicio)" --> G8b
    G2 -- "/reservations/me (JWT del docente)" --> G4
    G2 -- "/api/v1/orders/me (JWT del docente)" --> G5
    G6 -. "actionUrl absoluta" .-> G2
    G7 -. "academic.course-result.published.v1 (a acordar)" .-> G9
```

| Equipo | Qué tienen que hacer | Ítems |
|---|---|---|
| **G10 · CORE** | Registrar `teacher-service` en el gateway · emitir el aviso en tiempo real también desde el REST · decidir los 4 tipos sin catálogo | W-10, I-12, I-02, I-03, I-01 |
| **G9 · Gestión Académica** | Dejar entrar al docente por el gateway en sus cursos · aplicar los eventos de docencia · decidir la cursada desaprobada | I-14, I-02, I-19, I-22, consulta G9 |
| **G1 · Portal del Alumno** | Navegar `EXAM_RESULT_PUBLISHED` · leer `/results` con el token del alumno | I-01, I-15, I-22 |
| **G7 · Analítica** | Acordar con G9 el productor de `academic.course-result.published.v1` | I-03 |
| **G6 · Eventos** | Seguir mandando la URL absoluta (ya la abrimos en otra pestaña) | I-08 |
| **G4 · Comedor** | Confirmar el contrato de `GET /reservations/me` y la URL | I-23 |
| **G8 · Backoffice** | Pasar la URL del Backoffice que valida tokens del CORE real | I-17 |
| **G5 · Tienda** | Confirmar `MOCK_AUTH` apagado + `iss` de CORE · respuestas a #31–#34 | W-12, #31–#34 |

---

## G10 · CORE

### 1. Registrar el Portal Docente en el gateway (W-10) — **bloqueante para M1**
- Cargar `TEACHER_SERVICE_URL=<dominio público de teacher-service>` (se lo pasamos al desplegar) y acordar
  `TEACHER_GATEWAY_SIGNING_SECRET`.
- Hoy `GET <CORE>/api/v1/teacher/...` responde `503 GATEWAY_UPSTREAM_UNCONFIGURED`.
- Ojo: **no** usar el dominio de `web`. Su nginx manda todo `/api/v1/*` que no sea `/teacher` de vuelta a CORE.

### 2. Notificaciones por REST en tiempo real (I-12)
`POST /internal/v1/notifications` hace un `create` directo. No pasa por el outbox, así que no emite
`notification.created` por Socket.IO ni `core.notification.created.v1`.
- **Pedido:** publicar el aviso en `uadenet.notifications.v1` también desde el REST, igual que con los avisos que salen de un evento.

### 3. Catálogo de eventos `teacher.*` (I-02, I-03)
G2 ya publica solo los dos tipos del catálogo, **un evento por alumno**:

| Tipo | `data` (obligatorios) | Extra que mandamos |
|---|---|---|
| `teacher.exam-result.published.v1` | `studentId, subjectId, grade, result, publishedAt` | `courseId, examId, examType` |
| `teacher.attendance.recorded.v1` | `studentId, classDate, present` | `status` (`PRESENTE`/`AUSENTE`/`JUSTIFICADO`), `courseId, subjectId` |

- **Pedido:** decir si van a catalogar `teacher.exam-created.v1`, `teacher.acta-generated.v1` y `teacher.acta-annulled.v1`.
  Mientras no estén, no se publican. Se habilitan con `CORE_EVENT_CATALOG` sin tocar código.
- `teacher.course-result-published.v1` no tiene tres segmentos: ver G7/G9 más abajo.

### 4. Aviso de nota publicada (I-01)
- Elegimos **un solo camino: el evento**. CORE arma `EXAM_RESULT_PUBLISHED` y lo empuja por Socket.IO.
  Así no hace falta `notifications:write` para `teacher` y no sale el aviso duplicado.
- **Pedido:** que el `actionUrl` que arma el broker coincida con una ruta real del Portal del Alumno (coordinar con G1).
  Para eso mandamos `examId` en `data`.

### 5. Confirmaciones
- `iss` de los JWT = `https://core-api-production-e458.up.railway.app`. Lo dejamos como default en G2 (W-11).
- El token de servicio trae `service` y `sub=service:<módulo>`, sin `kind`. G2 ya lo reconoce así (I-15).

---

## G9 · Gestión Académica

### 1. Acceso del docente por el gateway (I-14) — **bloqueante para "Mis cursos" y actas**
G2 ahora llama a M9 **por el gateway de CORE con el JWT del docente**
(`ACADEMIC_BASE_URL=<CORE>/api/v1/academic`). Así llega con `X-Core-Signature`. Pedidos:
- `GET /planificacion/periodos`, `/planificacion/turnos-examen`, `/planificacion/cursos` y
  `/academica/asignaturas/{id}/correlatividades` tienen que aceptar el rol `TEACHER`.
- `GET /planificacion/cursos/{id}` y `PUT /planificacion/cursos/{id}/inscripciones/{alumnoId}` tienen que aceptar al
  `TEACHER` asignado al curso (`docentes[].docenteId = sub`). El 403 en cursos ajenos está bien: G2 los saltea.
- Ideal: `GET /planificacion/cursos?docenteId=<sub>`, para no recorrer todos los cursos.
- Alternativa si no les sirve: una regla para el servicio `teacher` (`sub=service:teacher`) **y** que el
  gateway firme también los llamados de servicio. Hoy el 401 de la firma llega antes que el chequeo de rol.

### 2. Formas que ya adaptamos (I-18, I-20)
Las tomamos de su `/v3/api-docs`. Avisen si cambian:
- Correlatividades: `{asignaturaId, condiciones[{tipo, materiasCorrelativas[{asignaturaId}]}]}`.
- Horario plano en `curso`: `diaSemana, horaInicio, horaFin, aulaId`.

### 3. Cursada desaprobada (I-19)
Con nuestro default, una cursada DESAPROBADA se manda como `estado=LIBRE` y `notaFinal=null`, porque M9 exige nota para
`DESAPROBADO`. **Pedido:** confirmar que es correcto, o aceptar `DESAPROBADO` sin nota cuando el acta es de CURSADA.

### 4. Eventos de docencia (I-02)
- Activar `TEACHER_EVENTS_ENABLED=true`.
- **Aplicarlos**, no solo guardarlos en `eventos_recibidos`. El contrato de `data` está en la tabla de CORE §3.
  Hoy no tienen tabla de asistencia.

### 5. Nota final: una sola fuente (I-22)
- Propuesta de G2: **el acta del Portal Docente es la fuente oficial**. G2 la empuja con
  `PUT .../inscripciones/{alumnoId}` (`notaFinal`, `fechaResultado`). M9 la guarda y M1 la lee de M9 o de
  `GET /students/{id}/results` de G2. Las dos van a coincidir.
- Dejarlo escrito en el PDF común.

### 6. Respuesta a su consulta (docentes en los cursos)
- **Integración con CORE:** el login y el gateway ya están en el código. Falta que CORE cargue `TEACHER_SERVICE_URL` (ver G10 §1).
- **Asignación de docentes:** el flujo `POST /api/v1/academic/planificacion/cursos/{id}/docentes`, hecho por la
  administración (`ACADEMIC_ADMIN`), nos sirve. G2 no asigna docentes.
- **userId de docentes de prueba:** son los `sub` de CORE de los docentes demo (`maria.gomez@uade.edu.ar`,
  `carlos.diaz@uade.edu.ar`). Se los pasamos por el canal del grupo, o los sacan con `GET /api/v1/auth/me` después del login.
- **`data` de los eventos:** está en la tabla de CORE §3 (un evento por alumno).

---

## G1 · Portal del Alumno

- **Aviso de nota (I-01):** navegar `EXAM_RESULT_PUBLISHED`, el tipo que arma CORE, en `destino.ts`. El `actionUrl`
  lo define CORE; nosotros mandamos `subjectId` y `examId`.
- **Resultados (I-15):** `GET <CORE>/api/v1/teacher/students/{id}/results` ahora acepta el **token del propio alumno**
  (`sub == id`) y los tokens de servicio reales. Va a responder cuando CORE registre `TEACHER_SERVICE_URL`.
- **Nota final (I-22):** acordar con G9 de dónde la leen (ver G9 §5).

## G7 · Analítica

- **Resultado de cursada (I-03):** acordar con G9 **un** productor y un nombre de tres segmentos, por ejemplo
  `academic.course-result.published.v1` con `source=academic`. G2 deja de publicar `teacher.course-result-published.v1`
  (no está en el catálogo). Si quieren que lo produzca G2, el nombre sería `teacher.course-result.published.v1`, con
  `courseId` como texto. En ese caso, avisen para que CORE lo catalogue.

## G6 · Eventos

- **Enlace de los avisos (I-08):** nada que cambiar. G2 abre en otra pestaña los `actionUrl` absolutos (`https://...`).
  Si alguna vez mandan una ruta relativa, no se muestra el botón.

## G4 · Comedor

- **Calendario docente (I-23):** G2 lee `GET <Comedor>/reservations/me` con el JWT del docente. Pedidos:
  - Confirmar la URL base y su prefijo.
  - Confirmar los campos: `id|reservationId`, `siteId`, `siteName` (o `site{id,name}`), `slotAt`, `amount`,
    `currency`, `status` (`RESERVED|ATTENDED|CANCELLED`).
  - Que acepten el rol `TEACHER`.
  - A futuro: si `dining.reservation.created/cancelled.v1` llega por el bus de CORE, podemos consumirlo en lugar del REST.

## G8 · Backoffice

- **Ficha de personas (I-17):** G2 ya usa `GET /internal/v1/users/{userId}` con token de servicio. CORE ya le da
  `backoffice:people:read`. **Pedido:** la URL del Backoffice que valida tokens del **CORE real**. La de producción
  (`backend-production-e464`) valida los del CORE simulado.

## G5 · Tienda

- **W-12:** confirmar `MOCK_AUTH` apagado y `CORE_JWT_ISSUER` / `AUDIENCE` cargados con los de CORE. Seguimos con
  `GET /api/v1/orders/me` directo, reenviando el JWT del docente.
- **#31 (contrato):** sí, `GET /api/v1/orders/me` nos sirve. Usamos `status=COMPLETED`, `limit` y `cursor`.
- **#32 (detalle):** no hace falta por ahora. El listado ya trae los ítems.
- **#33 (campos):** alcanzan. Nos falta `category` por ítem (hoy viene vacío). Sería bueno sumarlo.
- **#34 (filtros):** con paginación, estado y fecha alcanza.

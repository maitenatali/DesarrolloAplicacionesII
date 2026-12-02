# Despliegue en Railway — Portal Docente UADEnet

Cómo dejar subido el proyecto en [Railway](https://railway.com): **un proyecto con 5 servicios**. Cada uno sale de una
carpeta del mismo repositorio (monorepo) y se configura con su "Root Directory".

```
                        Internet (HTTPS)
                              │
                       ┌──────▼───────┐   único servicio con dominio público
                       │     web      │   nginx + React  (frontend/)
                       └───┬──────┬───┘
      /api/v1/teacher/*    │      │  /api/v1/auth|wallets|notifications, /.well-known, /socket.io (WebSocket)
        (red privada)      │      │  (red privada)
              ┌────────────▼┐    ┌▼───────────────┐
              │ teacher-    │───▶│   mock-core    │   CORE + Gestión Académica + Backoffice simulados
              │ service     │HTTP│  (mock-core/)  │   (JWKS, eventos, notificaciones, GA, directorio)
              │ (backend/)  │    └────────┬───────┘
              └──┬───────▲──┘             │
                 │       │ outbox         │
                 │  ┌────┴─────────┐      │
                 │  │ outbox-worker│      │   mismo código que teacher-service, otro comando de arranque
                 │  └────┬─────────┘      │
              ┌──▼───────▼────────────────▼──┐
              │          Postgres            │   schema `public` (teacher-service) · schema `mock_core` (mock-core)
              └──────────────────────────────┘
```

| # | Servicio Railway | Carpeta (Root Directory) | Qué es | Dominio público |
|---|---|---|---|---|
| 1 | `Postgres` | — (plugin de Railway) | Base de datos | No |
| 2 | `mock-core` | `mock-core` | Simulador externo de CORE + GA + Backoffice (+ Socket.IO) | No |
| 3 | `teacher-service` | `backend` | API del Portal Docente (Flask) | No (opcional, para mostrar Swagger) |
| 4 | `outbox-worker` | `backend` | Reintenta eventos y notificaciones fallidos | No |
| 5 | `web` | `frontend` | Frontend React servido por nginx, que además hace de gateway | **Sí** |

> **Por qué solo `web` es público:** el navegador habla únicamente con `web`; nginx reenvía por la red privada de Railway a
> `teacher-service` y `mock-core`. Así la cookie httpOnly del refresh token y el WebSocket funcionan sin CORS y los servicios
> internos no quedan expuestos.

Los nombres de servicio de esta guía (`mock-core`, `teacher-service`, `Postgres`) se usan en las *variables de referencia*
(`${{mock-core.PORT}}`). Si les ponés otro nombre, cambialo también ahí.

---

## 0. Antes de empezar

1. El repositorio tiene que estar en GitHub (Railway despliega desde ahí).
2. Elegí **un secreto largo** para la comunicación `teacher-service` → `mock-core` (ej. `openssl rand -hex 24`).
   Se usa en dos lugares con el mismo valor: `SERVICE_CLIENTS` (mock-core) y `CORE_SERVICE_CLIENT_SECRET` (teacher-service y worker).
   Anotalo: lo vas a pegar tres veces. **No lo subas al repositorio.**
3. Los archivos `railway.json` de cada carpeta ya dicen cómo construir (Dockerfile) y qué healthcheck usar. No hace falta
   escribir Dockerfiles ni comandos de build.

---

## 1. Crear el proyecto y la base de datos

1. Railway → **New Project** → **Deploy PostgreSQL**. Queda un servicio llamado `Postgres`.
2. No hay nada más que configurar: los otros servicios lo referencian con `${{Postgres.DATABASE_URL}}`
   (usa la red privada `postgres.railway.internal`).

Un único Postgres alcanza: `teacher-service` usa el schema `public` (con migraciones Alembic) y `mock-core` crea y usa su
propio schema `mock_core` (variable `DB_SCHEMA`), así que no se pisan.

---

## 2. Servicio `mock-core`

**New → GitHub Repo → (tu repo)**. Después, en el servicio:

| Pestaña | Campo | Valor |
|---|---|---|
| Settings → Source | **Root Directory** | `mock-core` |
| Settings → Build | Builder | Dockerfile (lo toma de `mock-core/railway.json`) |
| Settings → Networking | Dominio público | **No generar**. Solo red privada |
| Settings → Deploy | Healthcheck | `/health` (ya viene en `railway.json`) |

**Variables** (pestaña *Variables* → *Raw Editor* y pegar; reemplazá `<SECRETO>`):

```env
DATABASE_URL=${{Postgres.DATABASE_URL}}
DB_SCHEMA=mock_core
PORT=8090
APP_ENV=production
SERVICE_CLIENTS=teacher-service:<SECRETO>
MOCK_DATASET=demo
SEED_ON_START=true
```

| Variable | Para qué |
|---|---|
| `DATABASE_URL` | Referencia al Postgres. mock-core acepta el formato `postgresql://` de Railway |
| `DB_SCHEMA` | Schema propio dentro del Postgres compartido (se crea solo) |
| `PORT` | Puerto fijo, para que la URL privada sea predecible (`8090`) |
| `APP_ENV=production` | Marca la cookie del refresh token como `Secure` (el sitio se sirve por HTTPS) |
| `SERVICE_CLIENTS` | Pares `clientId:secret` autorizados a pedir token de servicio. El teacher-service es `teacher-service` |
| `MOCK_DATASET=demo` | Datos realistas (25 alumnos en el curso 42, etc.). **Tiene que ser igual que en `teacher-service`** |
| `SEED_ON_START` | Crea usuarios y billeteras demo al arrancar (idempotente) |

> No pongas `CORS_ORIGINS`: el navegador nunca le pega directo a mock-core.

**Importante — un solo proceso:** el `Dockerfile` ya arranca `gunicorn -k gthread -w 1 --threads 100`. Es a propósito:
Socket.IO empuja las notificaciones desde la memoria del proceso. **No escales mock-core a más de 1 réplica** (haría
falta Redis como `message_queue`).

Esperá a que el deploy quede en verde (log: `seed: N identidades nuevas`).

---

## 3. Servicio `teacher-service`

**New → GitHub Repo → (el mismo repo)**.

| Pestaña | Campo | Valor |
|---|---|---|
| Settings → Source | **Root Directory** | `backend` |
| Settings → Build | Config file | `backend/railway.json` (es el default de esa carpeta) |
| Settings → Networking | Dominio público | No (opcional: generalo si querés mostrar Swagger en `/apidocs`) |
| Settings → Deploy | Healthcheck | `/api/v1/health` (ya viene en `railway.json`) |

**Variables:**

```env
DATABASE_URL=${{Postgres.DATABASE_URL}}
PORT=8080
APP_ENV=production
RUN_MIGRATIONS=true
RUN_SEED=true
MOCK_DATASET=demo
WEB_CONCURRENCY=2

# CORE (mock-core por la red privada): los tokens se validan localmente contra su JWKS
AUTH_VERIFIER=jwt
CORE_BASE_URL=http://${{mock-core.RAILWAY_PRIVATE_DOMAIN}}:${{mock-core.PORT}}
CORE_JWKS_URL=${{CORE_BASE_URL}}/.well-known/jwks.json
CORE_SERVICE_CLIENT_ID=teacher-service
CORE_SERVICE_CLIENT_SECRET=<SECRETO>

# Vecinos por HTTP (adaptadores "live", con token de servicio de CORE)
INTEGRATIONS_MODE=live
ACADEMIC_BASE_URL=${{CORE_BASE_URL}}/ga
ACADEMIC_AUTH_VERIFIER=service_token
STUDENT_DIRECTORY_BASE_URL=${{CORE_BASE_URL}}/backoffice
STUDENT_DIRECTORY_AUTH_VERIFIER=service_token
CORE_EVENTS_AUTH_VERIFIER=service_token

# Eventos y notificaciones: se despachan apenas se confirma el cambio; el worker reintenta lo que falle
EVENTS_INLINE_DISPATCH=true

# Swagger en https://<dominio de web>/docs: detrás de nginx la API se ve en /api/v1/teacher
DOCS_API_BASE=/api/v1/teacher
```

| Variable | Para qué |
|---|---|
| `RUN_MIGRATIONS` | Corre `flask db upgrade` en cada arranque (idempotente) |
| `RUN_SEED` | Corre `flask seed` (datos demo del docente; idempotente: si ya hay datos no hace nada). Podés ponerlo en `false` después del primer deploy |
| `MOCK_DATASET=demo` | Mismo valor que mock-core: los UUID de personas tienen que coincidir (`sub` del JWT = `docenteId` de GA) |
| `AUTH_VERIFIER=jwt` | Valida RS256 con el JWKS de CORE. (`dev` está prohibido con `APP_ENV=production`) |
| `CORE_BASE_URL` | Base de CORE para pedir el token de servicio, publicar eventos y crear notificaciones |
| `INTEGRATIONS_MODE=live` | GA, Backoffice, eventos y notificaciones por HTTP. (Eventos/Comedor/Tienda del calendario y de "Mis compras" siguen simulados dentro del servicio) |
| `*_AUTH_VERIFIER=service_token` | Llama a GA/Backoffice con el token de servicio de CORE (mock-core lo exige) |
| `WEB_CONCURRENCY` | Procesos de gunicorn (default 3) |
| `DOCS_API_BASE` | Prefijo con el que `/docs` muestra la API (`/api/v1/teacher`, porque el front la publica por el gateway) |

Al desplegar, el log debe mostrar las migraciones `0001 … 0004` y luego gunicorn escuchando en `0.0.0.0:8080`.

---

## 4. Servicio `outbox-worker`

Es el **mismo código** que `teacher-service` con otro comando de arranque. Hace falta para que los eventos y las notificaciones
que fallaron (por ejemplo, mock-core reiniciándose) se reintenten.

**New → GitHub Repo → (el mismo repo)**.

| Pestaña | Campo | Valor |
|---|---|---|
| Settings → Source | **Root Directory** | `backend` |
| Settings → Config-as-code | **Railway Config File** | `/backend/railway.worker.json` (define `startCommand = flask outbox-worker`, sin healthcheck HTTP) |
| Settings → Networking | Dominio público | No |

**Variables:** las mismas de `teacher-service`, **excepto** `PORT`, `RUN_MIGRATIONS`, `RUN_SEED` y `WEB_CONCURRENCY` (no sirve HTTP ni migra).
Lo más simple es referenciarlas, para no duplicar secretos:

```env
DATABASE_URL=${{Postgres.DATABASE_URL}}
APP_ENV=production
MOCK_DATASET=demo
AUTH_VERIFIER=jwt
CORE_BASE_URL=${{teacher-service.CORE_BASE_URL}}
CORE_JWKS_URL=${{teacher-service.CORE_JWKS_URL}}
CORE_SERVICE_CLIENT_ID=teacher-service
CORE_SERVICE_CLIENT_SECRET=${{teacher-service.CORE_SERVICE_CLIENT_SECRET}}
INTEGRATIONS_MODE=live
ACADEMIC_BASE_URL=${{teacher-service.ACADEMIC_BASE_URL}}
ACADEMIC_AUTH_VERIFIER=service_token
STUDENT_DIRECTORY_BASE_URL=${{teacher-service.STUDENT_DIRECTORY_BASE_URL}}
STUDENT_DIRECTORY_AUTH_VERIFIER=service_token
CORE_EVENTS_AUTH_VERIFIER=service_token
```

> Corré **una sola instancia** del worker. Desplegalo después de que `teacher-service` haya migrado la base.

---

## 5. Servicio `web` (frontend + gateway)

**New → GitHub Repo → (el mismo repo)**.

| Pestaña | Campo | Valor |
|---|---|---|
| Settings → Source | **Root Directory** | `frontend` |
| Settings → Build | Builder | Dockerfile (de `frontend/railway.json`) |
| Settings → Networking | **Generate Domain** | **Sí**. Es la URL que se comparte |
| Settings → Deploy | Healthcheck | `/healthz` (ya viene en `railway.json`) |

**Variables:**

```env
PORT=8080
TEACHER_SERVICE_URL=http://${{teacher-service.RAILWAY_PRIVATE_DOMAIN}}:${{teacher-service.PORT}}
CORE_URL=http://${{mock-core.RAILWAY_PRIVATE_DOMAIN}}:${{mock-core.PORT}}
NGINX_RESOLVER=[fd12::10]
```

| Variable | Para qué |
|---|---|
| `PORT` | Puerto donde escucha nginx. Al generar el dominio público, apuntalo a `8080` |
| `TEACHER_SERVICE_URL` | A dónde va `/api/v1/teacher/*` (nginx lo reescribe a `/api/v1/*`) |
| `CORE_URL` | A dónde van `/api/v1/auth`, `/wallets`, `/notifications`, `/.well-known` y el WebSocket `/socket.io` |
| `NGINX_RESOLVER` | DNS de la red privada de Railway (IPv6, **con corchetes**). nginx resuelve en cada request, así que arranca aunque otro servicio todavía no esté arriba |

> Si tu entorno de Railway no tuviera red privada, usá las URLs públicas (`https://<dominio>.up.railway.app`) en
> `TEACHER_SERVICE_URL` y `CORE_URL` (generando dominio en esos servicios) y dejá `NGINX_RESOLVER=1.1.1.1`.

No hay variables de build: el front llama a rutas relativas (`/api/v1/...`) y al WebSocket del mismo origen.

---

## 6. Orden de despliegue y verificación

Orden recomendado: **Postgres → mock-core → teacher-service → outbox-worker → web**. Con las variables de referencia
Railway puede lanzarlos juntos, pero si algo falla por el orden, un *Redeploy* lo resuelve.

Reemplazá el valor de `$WEB` por el dominio generado de `web`:

```powershell
$WEB = "tu-servicio-web.up.railway.app"
curl https://$WEB/healthz                                # ok  (nginx)
curl https://$WEB/api/v1/health                          # status ok (llega a mock-core: /api/v1/health)
curl https://$WEB/.well-known/jwks.json                  # JWKS de CORE (RS256)
```

Swagger de nuestra API: **`https://$WEB/docs`** (contrato en `/docs/openapi.json`). Botón *Authorize* → token de CORE.

Prueba funcional en el navegador, en `https://$WEB`:

1. Login con `maria.gomez@uade.edu.ar` / `Uade2026!` → Inicio con cursos (cursos = Gestión Académica por HTTP; nombre = Backoffice por HTTP).
2. **Tiempo real:** abrí una segunda ventana (incógnito) con `juan.perez@uade.edu.ar` → Notificaciones. Con la docente, publicá una nota
   (Mis cursos → Calificaciones). La campana y la lista del alumno se actualizan **sin recargar**
   (DevTools → Network → WS → `/socket.io/` con estado 101).
3. Cuenta institucional → Cargar saldo → el saldo del chip del encabezado sube.
4. Mis compras → detalle de una compra → **Medio de pago = Saldo institucional** (nunca tarjeta).
5. Generar un acta: en mock-core queda registrado el evento `teacher.acta-generated.v1`
   (`GET /internal/v1/events` con un token de servicio) y GA refleja el resultado de cada alumno.

---

## 7. Problemas comunes en Railway

| Síntoma | Causa y solución |
|---|---|
| `web` responde `502 Bad Gateway` en `/api/...` | nginx no llega al servicio. Revisá `TEACHER_SERVICE_URL`/`CORE_URL`, que el puerto coincida con el `PORT` del servicio destino y `NGINX_RESOLVER=[fd12::10]` (con corchetes) |
| `teacher-service` falla con `CORE_JWKS_URL is required` o `ACADEMIC_BASE_URL is required` | Falta una variable de la sección 3. El log lista **todos** los problemas juntos |
| `teacher-service`: `ModuleNotFoundError: psycopg2` o `Can't load plugin: sqlalchemy.dialects:postgres` | No debería pasar: el servicio convierte `postgres://`/`postgresql://` a `postgresql+psycopg://`. Verificá que `DATABASE_URL` sea la referencia a Postgres |
| Login OK pero `/courses` da 502 | `teacher-service` no llega a GA: revisá `ACADEMIC_BASE_URL` y que `CORE_SERVICE_CLIENT_SECRET` sea idéntico a lo configurado en `SERVICE_CLIENTS` de mock-core |
| Login OK pero la sesión se pierde al recargar | La cookie de refresh es `Secure`: entrá por `https://` (el dominio de Railway ya lo es) y verificá `APP_ENV=production` en mock-core |
| La campana no se actualiza sola | WebSocket bloqueado: DevTools → Network → WS. `502`: revisá `CORE_URL`. `400` en `/socket.io/`: Socket.IO rechazó el `Origin` (el nginx del front ya conserva el Host público); como salvavidas poné `CORS_ORIGINS=*` en `mock-core`. Si conecta pero no llega nada, el `outbox-worker` o `EVENTS_INLINE_DISPATCH` no están despachando |
| Datos distintos entre servicios (cursos sin alumnos, nombres vacíos) | `MOCK_DATASET` distinto entre `mock-core` y `teacher-service` |
| Después de un redeploy de mock-core vuelven los datos de GA a los originales | Es esperado: el estado de GA simulado vive en memoria. Usuarios, saldos y notificaciones sí persisten (están en Postgres) |
| Quiero empezar de cero | En Postgres: `DROP SCHEMA mock_core CASCADE; DROP SCHEMA public CASCADE; CREATE SCHEMA public;` y redeploy de `mock-core` y `teacher-service` |

---

## 8. Conectar con los módulos REALES (CORE, Backoffice, Tienda)

Swaggers de referencia: [CORE](https://core-api-production-e458.up.railway.app/docs) ·
[Tienda](https://modulo5daa2-production.up.railway.app/docs) ·
[Backoffice](https://frontend-production-d79fc.up.railway.app/docs/swagger-ui/index.html).
No hay que tocar código: se cambian variables. **Gestión Académica todavía no tiene swagger** (ver abajo).

### `teacher-service` y `outbox-worker`

```env
# CORE real
CORE_BASE_URL=https://core-api-production-e458.up.railway.app
CORE_JWKS_URL=${{CORE_BASE_URL}}/.well-known/jwks.json
CORE_SERVICE_CLIENT_ID=teacher-service            # el que les dé el equipo de CORE
CORE_SERVICE_CLIENT_SECRET=<el de CORE>
JWT_ISSUER=                                        # vacío hasta ver un token real (iss/aud de CORE sin confirmar)
JWT_AUDIENCE=
CORE_EVENTS_MODE=live
NOTIFICATIONS_MODE=live

# Backoffice real: ficha de personas (nombre, legajo). Backend directo, con token de servicio de CORE
STUDENT_DIRECTORY_MODE=live
STUDENT_DIRECTORY_BASE_URL=https://backend-production-e464.up.railway.app
STUDENT_DIRECTORY_AUTH_VERIFIER=service_token
# (por el gateway de CORE sería BASE=https://core-api-production-e458.up.railway.app/api/v1/backoffice y STUDENT_DIRECTORY_PATH_PREFIX= vacío)

# Tienda real: "Mis compras" = GET /api/v1/orders/me con el token del propio docente (no de servicio)
STORE_MODE=live
STORE_BASE_URL=https://modulo5daa2-production.up.railway.app

# Gestión Académica: sigue siendo mock-core (sin contrato real todavía). Sus tokens ya no son los de CORE:
ACADEMIC_AUTH_VERIFIER=none
RUN_SEED=false          # solo teacher-service: los datos demo usan UUID que no existen en el Backoffice real
```

### `mock-core` (solo hace de Gestión Académica)
```env
NEIGHBORS_AUTH=none     # GA simulado abierto: no puede validar tokens de servicio firmados por el CORE real
```

### `web`
```env
CORE_URL=https://core-api-production-e458.up.railway.app
SOCKET_HOST_MODE=upstream      # el WebSocket llega a CORE con SU Host (el edge de Railway enruta por Host)
```
Si nginx no resolviera el nombre público de CORE con `NGINX_RESOLVER=[fd12::10]`, generá un dominio público para
`teacher-service` y usalo en `TEACHER_SERVICE_URL` (`https://…`), con `NGINX_RESOLVER=1.1.1.1`.
Si CORE rechazara el WebSocket por `Origin`, hay que pedirles que permitan el dominio de `web`.

### Qué esperar con los módulos reales
| Módulo | Estado |
|---|---|
| CORE: login, refresh, wallet, notificaciones, JWKS | Contrato verificado contra el swagger. Falta probar con credenciales reales |
| CORE: eventos `teacher.*.v1` | CORE valida un **catálogo** de eventos: pedir que den de alta los 6 tipos de `backend/app/constants.py`. Si no, se rechazan con 400 y quedan `FAILED` |
| CORE: Socket.IO | El namespace `/notifications` existe; el handshake con token real está sin probar |
| Backoffice | `GET /users/{id}` devuelve los campos que usamos. Requiere token de servicio con permiso de lectura |
| Tienda | `GET /orders/me` exige el JWT de CORE (sin token: `401 AUTH_TOKEN_REQUIRED`). Solo se muestran órdenes `COMPLETED` |
| **Gestión Académica** | **Sin contrato.** Su planilla no tiene comisiones, inscriptos, docente por comisión ni cómo devolver resultados de actas. Con usuarios reales, "Mis cursos" queda vacío hasta tener GA real |
| Eventos / Comedor | Llegan por eventos de CORE (sin REST): siguen simulados |

#!/bin/sh
# Arranque del teacher-service (API). Pensado para Docker y Railway.
#   RUN_MIGRATIONS=true  corre `flask db upgrade` (default)
#   RUN_SEED=true        corre `flask seed` (datos demo, idempotente; default false)
#   PORT                 Railway lo inyecta; local 8080
#   WEB_CONCURRENCY      procesos de gunicorn (default 3)
set -e
if [ "${RUN_MIGRATIONS:-true}" = "true" ]; then
  flask db upgrade
fi
if [ "${RUN_SEED:-false}" = "true" ]; then
  flask seed
fi
# workers sync: la generación de actas hace llamadas salientes, de ahí el timeout de 60 s
exec gunicorn -b "0.0.0.0:${PORT:-8080}" -w "${WEB_CONCURRENCY:-3}" --timeout 60 wsgi:app

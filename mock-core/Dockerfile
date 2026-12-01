FROM python:3.12-slim
ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1
RUN apt-get update && apt-get install -y --no-install-recommends curl && rm -rf /var/lib/apt/lists/* \
    && useradd --create-home --uid 10001 app
WORKDIR /app
COPY requirements.txt ./
RUN pip install --no-cache-dir -r requirements.txt
COPY --chown=app:app app ./app
COPY --chown=app:app wsgi.py ./
USER app
ENV PORT=8090
EXPOSE 8090
HEALTHCHECK --interval=30s --timeout=3s --retries=3 CMD curl -fsS http://localhost:${PORT}/health || exit 1
# UN solo proceso con hilos: Socket.IO (modo threading + WebSocket) necesita que todas las conexiones vivan en el mismo
# proceso para que el push en memoria llegue al navegador. Con más procesos habría que agregar Redis como message_queue.
CMD ["sh", "-c", "exec gunicorn -k gthread -w 1 --threads 100 --timeout 120 -b 0.0.0.0:${PORT} wsgi:app"]

FROM python:3.12-slim
WORKDIR /app
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PORT=5000
# Threads statt eventlet: Flask-SocketIO im "threading"-Modus (WebSocket über simple-websocket),
# so läuft auch die digitale Tafel (tafel/) so, wie sie getestet wurde.
ENV ASYNC_MODE=threading
# curl braucht Coolify für seinen Healthcheck
RUN apt-get update && apt-get install -y --no-install-recommends curl \
    && rm -rf /var/lib/apt/lists/*
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY . .
# Frühwarnung: fehlt ein Modul, scheitert der Build statt erst der Container.
RUN AB_DB_PATH=/tmp/build.db LEHRER_PASSWORD=build python -c "import app" && rm -f /tmp/build.db*
RUN mkdir -p /app/data && useradd -m -u 1000 appuser && chown -R appuser:appuser /app
USER appuser
EXPOSE 5000
HEALTHCHECK --interval=30s --timeout=10s --start-period=15s --retries=3 \
    CMD curl -fsS "http://localhost:${PORT:-5000}/health" || exit 1
# Wichtig: genau ein Worker (Räume, Online-Status und der Tafelzustand liegen im Arbeitsspeicher).
# timeout 180: eine gestreamte Ipi-Antwort samt Sprachausgabe kann eine Weile dauern.
CMD ["gunicorn", "-w", "1", "--worker-class", "gthread", "--threads", "100", "--timeout", "180", "-b", "0.0.0.0:5000", "app:app"]

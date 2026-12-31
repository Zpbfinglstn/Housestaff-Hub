# Housestaff Hub: the API and the built frontend in one image.
# Plain Dockerfile syntax only, so it also builds without BuildKit.

FROM node:26-slim AS frontend
WORKDIR /build
COPY frontend/package.json frontend/package-lock.json ./
RUN npm ci --no-audit --no-fund --loglevel=error
COPY frontend/ ./
RUN npm run build


FROM python:3.12-slim
ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    DATA_DIR=/data \
    STATIC_DIR=/app/static \
    FASTEMBED_CACHE_PATH=/opt/fastembed

WORKDIR /app/api
COPY api/requirements.lock ./
RUN pip install --no-cache-dir --disable-pip-version-check --root-user-action=ignore \
    -r requirements.lock

# Fetch the search model named in config.py. Only the two files that decide
# which model is used are copied first, so other code changes keep this layer.
# If the download fails the build still succeeds; search then matches keywords.
COPY api/config.py ./
COPY api/services/__init__.py api/services/embedding_service.py ./services/
RUN mkdir -p /opt/fastembed \
    && export HF_HUB_VERBOSITY=error \
    && { python -c "from services.embedding_service import EmbeddingService; EmbeddingService().encode_text('warmup')" \
         || echo "NOTE: search model not downloaded; keyword search will be used."; } \
    && chmod -R a+rX /opt/fastembed
# From here on nothing is downloaded.
ENV HF_HUB_OFFLINE=1

COPY api/ ./
COPY --from=frontend /build/dist /app/static

# Everything above belongs to root; the app can write to /data only. Files
# copied from a network share may be private to their owner, so open them up.
RUN chmod -R a+rX /app \
    && groupadd --gid 10001 app \
    && useradd --uid 10001 --gid app --no-create-home --shell /usr/sbin/nologin app \
    && install -d -o app -g app -m 0700 /data
# Starts as root only to hand /data (which may be any folder on the server) to
# "app", then becomes that user before anything else runs.
ENTRYPOINT ["python", "/app/api/container_user.py"]

EXPOSE 8000
HEALTHCHECK --interval=30s --timeout=5s --start-period=30s --retries=3 \
    CMD ["python", "-c", "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/health', timeout=4)"]

# A reverse proxy (Traefik, cloudflared, Nginx...) reaches the app from a private
# address. Believe the visitor address it forwards, so that each visitor has their
# own sign-in limit without anything to configure. A visitor connecting directly
# from a public address is never believed.
ENV FORWARDED_ALLOW_IPS=127.0.0.1,::1,10.0.0.0/8,172.16.0.0/12,192.168.0.0/16,fc00::/7

# One worker: login throttling is counted in process memory. No line per request:
# the log then holds only what matters, and stays small without any Docker setting.
CMD ["uvicorn", "main:app", "--host", "0.0.0.0", "--port", "8000", "--workers", "1", "--proxy-headers", "--no-access-log"]

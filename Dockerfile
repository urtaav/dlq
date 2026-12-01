# syntax=docker/dockerfile:1

# Deno: runtime de JavaScript que yt-dlp necesita para YouTube.
FROM denoland/deno:bin-2.9.8 AS deno

FROM python:3.13-slim-trixie AS runtime

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1 \
    VIRTUAL_ENV=/opt/venv \
    PATH=/opt/venv/bin:$PATH \
    DOWNLOAD_DIR=/downloads \
    DATA_DIR=/data

RUN apt-get update \
    && apt-get install -y --no-install-recommends ffmpeg ca-certificates tini \
    && rm -rf /var/lib/apt/lists/*

COPY --from=deno /deno /usr/local/bin/deno

# Usuario sin privilegios; el venv es suyo para poder actualizar yt-dlp al arrancar.
RUN groupadd --gid 1000 dlq \
    && useradd --uid 1000 --gid dlq --create-home --shell /usr/sbin/nologin dlq \
    && python -m venv "$VIRTUAL_ENV" \
    && mkdir -p /downloads /data \
    && chown -R dlq:dlq "$VIRTUAL_ENV" /downloads /data

WORKDIR /srv
COPY --chown=dlq:dlq requirements.txt .
RUN --mount=type=cache,target=/root/.cache/pip \
    pip install -r requirements.txt \
    && chown -R dlq:dlq "$VIRTUAL_ENV"

COPY --chown=dlq:dlq app ./app
COPY --chown=dlq:dlq web ./web
COPY --chown=dlq:dlq --chmod=755 docker/entrypoint.sh /usr/local/bin/entrypoint.sh

USER dlq
EXPOSE 8000

HEALTHCHECK --interval=30s --timeout=5s --start-period=40s --retries=3 \
    CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/api/health', timeout=4)"

ENTRYPOINT ["/usr/bin/tini", "--", "/usr/local/bin/entrypoint.sh"]
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000", "--proxy-headers"]

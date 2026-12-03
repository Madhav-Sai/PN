FROM ghcr.io/astral-sh/uv:0.13.9@sha256:d3b601f0c7b118bc1753febf7c41cc80981df678445e0254284eecf84db79a7d AS uv
FROM python:3.12.14-alpine@sha256:4c47124a8391cb7a9f571164147d154777cf012a4ece5f86097130d7a4478111
WORKDIR /app
# Production by default: the image refuses development credentials and default
# secrets (apps/api/config.py) unless a deployment explicitly sets PN_ENV.
ENV PATH="/app/.venv/bin:$PATH" PYTHONDONTWRITEBYTECODE=1 PN_ENV=production
RUN --mount=from=uv,source=/uv,target=/usr/local/bin/uv \
    --mount=type=bind,source=.,target=/source \
    --mount=type=secret,id=proxy_ca \
    if [ -s /run/secrets/proxy_ca ]; then export SSL_CERT_FILE=/run/secrets/proxy_ca; fi; \
    cp /source/pyproject.toml /source/uv.lock ./ && \
    uv sync --locked --no-dev --no-install-project --no-cache && \
    cp -R /source/apps /source/packages /source/methodologies /source/migrations /source/alembic.ini ./ && \
    chmod -R a+rX apps packages methodologies migrations alembic.ini
# Evidence storage mount point, private to the API user (a named volume inherits this).
RUN mkdir -p /artifacts && chown 10001:10001 /artifacts && chmod 0700 /artifacts
USER 10001:10001
CMD ["uvicorn", "apps.api.main:app", "--host", "0.0.0.0", "--port", "8000", "--no-access-log"]

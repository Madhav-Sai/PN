FROM python:3.13.18-alpine@sha256:9ef1a599f863231c3d91e941389bfdc4a2d6070557243d54df1a4e57015b960e
WORKDIR /app
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
# Standard library only: nothing to install, nothing to fetch at runtime.
COPY apps/__init__.py apps/__init__.py
COPY apps/parser apps/parser
RUN chmod -R a+rX,go-w /app \
    && addgroup -g 10003 spool \
    && adduser -D -H -u 10002 -G spool parser \
    && mkdir -p /spool/in /spool/work /spool/out \
    && chown -R 10002:10003 /spool && chmod -R 2770 /spool
USER 10002:10003
HEALTHCHECK --interval=5s --timeout=3s --retries=5 \
    CMD ["python", "-c", "import os; assert os.access('/spool/in', os.W_OK)"]
CMD ["python", "-E", "-s", "-m", "apps.parser.worker", "--spool", "/spool"]

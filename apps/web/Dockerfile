FROM node:24.22.3-alpine@sha256:116b800c3754b440ee0aa3ed2f20f5bf3d99a554bfd9adeea09ea8017f6e85f5
WORKDIR /app
ENV NEXT_TELEMETRY_DISABLED=1
RUN --mount=type=bind,source=.,target=/source \
    --mount=type=tmpfs,target=/build \
    --mount=type=secret,id=proxy_ca \
    if [ -s /run/secrets/proxy_ca ]; then export NODE_EXTRA_CA_CERTS=/run/secrets/proxy_ca; fi; \
    cp -R /source/. /build && \
    cd /build && npm ci --cache /build/npm-cache && npm run build && \
    cp -R .next/standalone/. /app/ && \
    cp -R .next/static /app/.next/static && \
    chown -R node:node /app
ENV NODE_ENV=production HOSTNAME=0.0.0.0 PORT=3000
USER node
CMD ["node", "server.js"]

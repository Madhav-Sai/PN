#!/bin/sh
# Build the web app and run the end-to-end shell and review-screen checks in Chromium.
# Requires Playwright with Chromium (preinstalled in the development container;
# CI installs the pinned version below).
set -eu
cd "$(dirname "$0")/../apps/web"
export NEXT_TELEMETRY_DISABLED=1
npm run build >/dev/null
node e2e/review-ui.mjs
node e2e/shell-ui.mjs
node e2e/engagement-ui.mjs
node e2e/run-ui.mjs
node e2e/approvals-ui.mjs
node e2e/evidence-ui.mjs
node e2e/finding-ui.mjs
node e2e/coverage-ui.mjs
node e2e/models-ui.mjs
node e2e/reports-ui.mjs
node e2e/degraded-ui.mjs
node e2e/assets-ui.mjs
node e2e/checks-ui.mjs
node e2e/finding-new-ui.mjs
node e2e/tier2-ui.mjs

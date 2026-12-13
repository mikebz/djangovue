#!/bin/bash
# Tests scripts/check_dockerfile.sh against valid and invalid Dockerfile
# fixtures so FROM digest-pinning and non-root USER rejections do not regress.
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
CHECKER="${SCRIPT_DIR}/check_dockerfile.sh"
DIGEST="sha256:0123456789abcdef0123456789abcdef0123456789abcdef0123456789abcdef"

TMP_DIR="$(mktemp -d)"
trap 'rm -rf "$TMP_DIR"' EXIT

failures=0
passed=0

assert_pass() {
    local name="$1"
    local content="$2"
    local file="${TMP_DIR}/${name}.Dockerfile"
    printf '%s\n' "$content" > "$file"
    if "$CHECKER" "$file" >/dev/null 2>&1; then
        passed=$((passed + 1))
    else
        echo "FAIL ($name): expected pass, got failure" >&2
        failures=$((failures + 1))
    fi
}

assert_fail() {
    local name="$1"
    local expected_substr="$2"
    local content="$3"
    local file="${TMP_DIR}/${name}.Dockerfile"
    printf '%s\n' "$content" > "$file"
    local out
    if out=$("$CHECKER" "$file" 2>&1); then
        echo "FAIL ($name): expected failure containing '$expected_substr', got pass" >&2
        failures=$((failures + 1))
    elif [[ "$out" != *"$expected_substr"* ]]; then
        echo "FAIL ($name): output '$out' did not contain '$expected_substr'" >&2
        failures=$((failures + 1))
    else
        passed=$((passed + 1))
    fi
}

assert_pass "valid-multistage-inherited-user" "
FROM alpine@${DIGEST} AS runtime
USER nonroot:nonroot
FROM runtime AS app
ENTRYPOINT [\"/app\"]
"

assert_pass "valid-builder-root-final-nonroot" "
FROM node:26@${DIGEST} AS frontend-builder
USER root
FROM python:3.15-slim@${DIGEST}
USER appuser
CMD [\"gunicorn\"]
"

assert_fail "unpinned-from" "must be pinned by @sha256: digest" "
FROM alpine:3.20 AS runtime
USER nonroot
"

assert_fail "short-digest" "must be pinned by @sha256: digest" "
FROM alpine@sha256:deadbeef AS runtime
USER nonroot
"

assert_fail "unset-user" "must run as a non-root USER" "
FROM alpine@${DIGEST} AS runtime
ENTRYPOINT [\"/app\"]
"

assert_fail "root-user" "must run as a non-root USER" "
FROM alpine@${DIGEST} AS runtime
USER root
"

assert_fail "uid-zero-user" "must run as a non-root USER" "
FROM alpine@${DIGEST} AS runtime
USER 0:0
"

assert_fail "variable-braced-user" "must run as a non-root USER" "
ARG APP_USER=root
FROM alpine@${DIGEST} AS runtime
USER \${APP_USER}
"

assert_fail "variable-plain-user" "must run as a non-root USER" "
ARG APP_USER=root
FROM alpine@${DIGEST} AS runtime
USER \$APP_USER
"

assert_fail "derived-stage-overrides-root" "must run as a non-root USER" "
FROM alpine@${DIGEST} AS runtime
USER nonroot:nonroot
FROM runtime AS app
USER root
"

if (( failures > 0 )); then
    echo "check_dockerfile_test: ${failures} failed, ${passed} passed" >&2
    exit 1
fi

echo "check_dockerfile_test: ${passed} passed, 0 failed"

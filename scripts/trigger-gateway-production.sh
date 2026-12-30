#!/bin/sh

set -eu

log() {
  printf '%s [gateway-cd][trigger] %s\n' "$(date -u '+%Y-%m-%dT%H:%M:%SZ')" "$*" >&2
}

fail() {
  log "ERROR: $*"
  exit 1
}

log "starting deployment trigger"

: "${CI_COMMIT_TAG:?A semantic version tag is required for deployment}"
: "${CI_COMMIT_SHA:?The pipeline commit is required for deployment}"
: "${DOCKER_REGISTRY_SERVER:?Configure DOCKER_REGISTRY_SERVER in GitLab CI variables}"
: "${APP_DEPLOY_HOST:?Configure APP_DEPLOY_HOST in the deployment job}"
: "${APP_DEPLOY_USER:?Configure APP_DEPLOY_USER in the deployment job}"
: "${SSH_PRIVATE_KEY:?Configure the protected SSH_PRIVATE_KEY variable}"

case "$APP_DEPLOY_USER" in
  ''|*[!A-Za-z0-9._-]*) echo "Invalid deployment user" >&2; exit 2 ;;
esac
case "$APP_DEPLOY_HOST" in
  ''|*[!A-Za-z0-9._:-]*) echo "Invalid deployment host" >&2; exit 2 ;;
esac
if ! printf '%s\n' "$CI_COMMIT_TAG" | grep -Eq '^v[0-9]+\.[0-9]+\.[0-9]+$'; then
  fail "invalid release tag: $CI_COMMIT_TAG"
fi
case "$CI_COMMIT_SHA" in
  ''|*[!0-9a-f]*) echo "Invalid CI_COMMIT_SHA" >&2; exit 2 ;;
esac
if [ "${#CI_COMMIT_SHA}" -ne 40 ]; then
  fail "invalid commit SHA length: ${#CI_COMMIT_SHA}"
fi

registry=$DOCKER_REGISTRY_SERVER
case "$registry" in
  ''|*[!A-Za-z0-9._:-]*) echo "Invalid Docker registry server" >&2; exit 2 ;;
esac
backend_image=$registry/default/ai-chat-gateway/backend:$CI_COMMIT_TAG
frontend_image=$registry/default/ai-chat-gateway/frontend:$CI_COMMIT_TAG
expected_backend=$registry/default/ai-chat-gateway/backend:$CI_COMMIT_TAG
expected_frontend=$registry/default/ai-chat-gateway/frontend:$CI_COMMIT_TAG
if [ "$backend_image" != "$expected_backend" ]; then
  fail "backend image mismatch: $backend_image"
fi
if [ "$frontend_image" != "$expected_frontend" ]; then
  fail "frontend image mismatch: $frontend_image"
fi

branch=${CI_DEFAULT_BRANCH:-master}
case "$branch" in
  ''|*[!A-Za-z0-9._/-]*) echo "Invalid default branch" >&2; exit 2 ;;
esac

if [ ! -r scripts/deploy-gateway-production.sh ]; then
  fail "scripts/deploy-gateway-production.sh is not readable"
fi

log "release tag=$CI_COMMIT_TAG commit=$CI_COMMIT_SHA branch=$branch"
log "deployment target=${APP_DEPLOY_USER}@${APP_DEPLOY_HOST}"
log "backend image=$backend_image"
log "frontend image=$frontend_image"
log "loading SSH key"
eval "$(ssh-agent -s)"
printf '%s\n' "$SSH_PRIVATE_KEY" | tr -d '\r' | ssh-add -

ssh_dir=${HOME:-/root}/.ssh
mkdir -p "$ssh_dir"
chmod 700 "$ssh_dir"
printf 'Host *\n\tStrictHostKeyChecking no\n\n' > "$ssh_dir/config"
chmod 600 "$ssh_dir/config"

log "starting remote deployment"
if ssh -o BatchMode=yes -o StrictHostKeyChecking=no -o UserKnownHostsFile=/dev/null \
  -- "${APP_DEPLOY_USER}@${APP_DEPLOY_HOST}" \
  "sh -s -- '$branch' '$CI_COMMIT_SHA' '$CI_COMMIT_TAG' '$registry' '$backend_image' '$frontend_image'" \
  < scripts/deploy-gateway-production.sh; then
  log "remote deployment completed successfully"
else
  status=$?
  fail "remote deployment failed with exit code $status"
fi

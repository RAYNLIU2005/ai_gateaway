#!/bin/sh

set -eu

: "${CI_COMMIT_TAG:?A semantic version tag is required for deployment}"
: "${CI_COMMIT_SHA:?The pipeline commit is required for deployment}"
: "${GATEWAY_BACKEND_IMAGE:?The backend build did not publish an image reference}"
: "${GATEWAY_FRONTEND_IMAGE:?The frontend build did not publish an image reference}"
: "${GATEWAY_BACKEND_VERSION:?The backend build did not publish its version}"
: "${GATEWAY_FRONTEND_VERSION:?The frontend build did not publish its version}"
: "${DOCKER_REGISTRY_SERVER:?Configure DOCKER_REGISTRY_SERVER in GitLab CI variables}"
: "${APP_DEPLOY_HOST:?Configure APP_DEPLOY_HOST in the deployment job}"
: "${APP_DEPLOY_USER:?Configure APP_DEPLOY_USER in the deployment job}"
: "${SSH_PRIVATE_KEY:?Configure the protected SSH_PRIVATE_KEY variable}"
: "${SSH_KNOWN_HOSTS:?Configure SSH_KNOWN_HOSTS as a protected file variable}"

case "$APP_DEPLOY_USER" in
  ''|*[!A-Za-z0-9._-]*) echo "Invalid deployment user" >&2; exit 2 ;;
esac
case "$APP_DEPLOY_HOST" in
  ''|*[!A-Za-z0-9._:-]*) echo "Invalid deployment host" >&2; exit 2 ;;
esac
printf '%s\n' "$CI_COMMIT_TAG" | grep -Eq '^v[0-9]+\.[0-9]+\.[0-9]+$'
case "$CI_COMMIT_SHA" in
  ''|*[!0-9a-f]*) echo "Invalid CI_COMMIT_SHA" >&2; exit 2 ;;
esac
test "${#CI_COMMIT_SHA}" -eq 40
test "$GATEWAY_BACKEND_VERSION" = "$CI_COMMIT_TAG"
test "$GATEWAY_FRONTEND_VERSION" = "$CI_COMMIT_TAG"

registry=$DOCKER_REGISTRY_SERVER
case "$registry" in
  ''|*[!A-Za-z0-9._:-]*) echo "Invalid Docker registry server" >&2; exit 2 ;;
esac
expected_backend=$registry/default/ai-chat-gateway/backend:$CI_COMMIT_TAG
expected_frontend=$registry/default/ai-chat-gateway/frontend:$CI_COMMIT_TAG
test "$GATEWAY_BACKEND_IMAGE" = "$expected_backend"
test "$GATEWAY_FRONTEND_IMAGE" = "$expected_frontend"

branch=${CI_DEFAULT_BRANCH:-master}
case "$branch" in
  ''|*[!A-Za-z0-9._/-]*) echo "Invalid default branch" >&2; exit 2 ;;
esac

test -r scripts/deploy-gateway-production.sh
test -s "$SSH_KNOWN_HOSTS"
eval "$(ssh-agent -s)"
printf '%s\n' "$SSH_PRIVATE_KEY" | tr -d '\r' | ssh-add -

ssh -o BatchMode=yes -o StrictHostKeyChecking=yes -o GlobalKnownHostsFile=/dev/null \
  -o "UserKnownHostsFile=$SSH_KNOWN_HOSTS" -- "${APP_DEPLOY_USER}@${APP_DEPLOY_HOST}" \
  "sh -s -- '$branch' '$CI_COMMIT_SHA' '$CI_COMMIT_TAG' '$registry' '$GATEWAY_BACKEND_IMAGE' '$GATEWAY_FRONTEND_IMAGE'" \
  < scripts/deploy-gateway-production.sh

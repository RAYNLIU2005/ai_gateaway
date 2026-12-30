#!/bin/sh

set -eu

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
printf '%s\n' "$CI_COMMIT_TAG" | grep -Eq '^v[0-9]+\.[0-9]+\.[0-9]+$'
case "$CI_COMMIT_SHA" in
  ''|*[!0-9a-f]*) echo "Invalid CI_COMMIT_SHA" >&2; exit 2 ;;
esac
test "${#CI_COMMIT_SHA}" -eq 40

registry=$DOCKER_REGISTRY_SERVER
case "$registry" in
  ''|*[!A-Za-z0-9._:-]*) echo "Invalid Docker registry server" >&2; exit 2 ;;
esac
backend_image=$registry/default/ai-chat-gateway/backend:$CI_COMMIT_TAG
frontend_image=$registry/default/ai-chat-gateway/frontend:$CI_COMMIT_TAG
expected_backend=$registry/default/ai-chat-gateway/backend:$CI_COMMIT_TAG
expected_frontend=$registry/default/ai-chat-gateway/frontend:$CI_COMMIT_TAG
test "$backend_image" = "$expected_backend"
test "$frontend_image" = "$expected_frontend"

branch=${CI_DEFAULT_BRANCH:-master}
case "$branch" in
  ''|*[!A-Za-z0-9._/-]*) echo "Invalid default branch" >&2; exit 2 ;;
esac

test -r scripts/deploy-gateway-production.sh
eval "$(ssh-agent -s)"
printf '%s\n' "$SSH_PRIVATE_KEY" | tr -d '\r' | ssh-add -

ssh -o BatchMode=yes -o StrictHostKeyChecking=no -o UserKnownHostsFile=/dev/null \
  -- "${APP_DEPLOY_USER}@${APP_DEPLOY_HOST}" \
  "sh -s -- '$branch' '$CI_COMMIT_SHA' '$CI_COMMIT_TAG' '$registry' '$backend_image' '$frontend_image'" \
  < scripts/deploy-gateway-production.sh

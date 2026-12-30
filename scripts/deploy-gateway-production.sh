#!/bin/sh

set -eu

log() {
  printf '%s [gateway-cd][deploy] %s\n' "$(date -u '+%Y-%m-%dT%H:%M:%SZ')" "$*" >&2
}

fail() {
  log "ERROR: $*"
  exit 1
}

require_equal() {
  label=$1
  expected=$2
  actual=$3
  if [ "$actual" != "$expected" ]; then
    fail "$label mismatch: expected=$expected actual=$actual"
  fi
  log "$label verified: $actual"
}

if [ "$#" -ne 6 ]; then
  echo "Usage: $0 <branch> <revision> <release-tag> <registry> <backend-image> <frontend-image>" >&2
  exit 2
fi

branch=$1
revision=$2
release_tag=$3
registry=$4
backend_image=$5
frontend_image=$6

case "$branch" in
  ''|*[!A-Za-z0-9._/-]*) echo "Invalid deployment branch" >&2; exit 2 ;;
esac
case "$revision" in
  ''|*[!0-9a-f]*) echo "Invalid release revision" >&2; exit 2 ;;
esac
if [ "${#revision}" -ne 40 ]; then
  fail "invalid release revision length: ${#revision}"
fi
if ! printf '%s\n' "$release_tag" | grep -Eq '^v[0-9]+\.[0-9]+\.[0-9]+$'; then
  fail "invalid release tag: $release_tag"
fi
case "$registry" in
  ''|*[!A-Za-z0-9._:-]*) echo "Invalid Docker registry server" >&2; exit 2 ;;
esac

log "starting deployment release_tag=$release_tag revision=$revision branch=$branch"
log "registry=$registry"
log "backend image=$backend_image"
log "frontend image=$frontend_image"

expected_backend=$registry/default/ai-chat-gateway/backend:$release_tag
expected_frontend=$registry/default/ai-chat-gateway/frontend:$release_tag
require_equal "backend image" "$expected_backend" "$backend_image"
require_equal "frontend image" "$expected_frontend" "$frontend_image"

deployment_dir=/opt/docker-compose/ai-chat-gateway
log "using deployment directory $deployment_dir"
cd "$deployment_dir"
current_branch=$(git branch --show-current)
require_equal "deployment branch" "$branch" "$current_branch"
worktree_status=$(git status --porcelain)
if [ -n "$worktree_status" ]; then
  log "ERROR: deployment worktree is not clean"
  printf '%s\n' "$worktree_status" >&2
  exit 1
fi
log "deployment worktree is clean"

log "fetching release tag $release_tag"
git fetch --no-tags origin "refs/tags/$release_tag"
fetched_tag_revision=$(git rev-parse 'FETCH_HEAD^{commit}')
require_equal "release tag revision" "$revision" "$fetched_tag_revision"

log "fetching branch $branch"
git fetch --no-tags origin "refs/heads/$branch"
fetched_branch_revision=$(git rev-parse 'FETCH_HEAD^{commit}')
log "fetched branch revision=$fetched_branch_revision"
if ! git merge-base --is-ancestor "$revision" FETCH_HEAD; then
  fail "release revision $revision is not contained in branch $branch at $fetched_branch_revision"
fi
log "release revision is contained in branch $branch"
current_revision=$(git rev-parse HEAD)
if ! git merge-base --is-ancestor HEAD "$revision"; then
  fail "server revision $current_revision cannot fast-forward to release revision $revision"
fi
log "server revision can fast-forward to release revision"

log "fast-forwarding deployment worktree"
git merge --ff-only "$revision"
deployed_revision=$(git rev-parse HEAD)
require_equal "deployed revision" "$revision" "$deployed_revision"
if [ ! -f .env ]; then
  fail "deployment .env file is missing"
fi
log "deployment .env file is present"

env_file=.env
env_tmp=$(mktemp "${env_file}.tmp.XXXXXX")
trap 'rm -f "$env_tmp"' EXIT
log "writing release metadata to $env_file"
awk '
  !/^(GATEWAY_IMAGE_VERSION|GATEWAY_RELEASE_COMMIT|GATEWAY_BACKEND_IMAGE|GATEWAY_FRONTEND_IMAGE)=/
' "$env_file" > "$env_tmp"
cat >> "$env_tmp" <<EOF
GATEWAY_IMAGE_VERSION=$release_tag
GATEWAY_RELEASE_COMMIT=$revision
GATEWAY_BACKEND_IMAGE=$backend_image
GATEWAY_FRONTEND_IMAGE=$frontend_image
EOF
chmod 600 "$env_tmp"
mv "$env_tmp" "$env_file"
trap - EXIT

grep -Fx "GATEWAY_IMAGE_VERSION=$release_tag" "$env_file"
grep -Fx "GATEWAY_RELEASE_COMMIT=$revision" "$env_file"
grep -Fx "GATEWAY_BACKEND_IMAGE=$backend_image" "$env_file"
grep -Fx "GATEWAY_FRONTEND_IMAGE=$frontend_image" "$env_file"
log "release metadata in $env_file verified"

export GATEWAY_HTTP_PORT=8010
gateway_compose() {
  docker compose -f compose.yaml -f compose.production.yaml "$@"
}

log "validating Docker Compose configuration"
gateway_compose config --quiet
log "pulling release images"
gateway_compose pull
for image in "$backend_image" "$frontend_image"; do
  log "inspecting image $image"
  docker image inspect "$image" >/dev/null
done
log "release images are available locally"

# The updated .env selects the new version. Recreate the stack so the
# migration, backend, and frontend all use the same release images.
log "stopping existing Docker Compose stack"
gateway_compose down
log "starting Docker Compose stack"
gateway_compose up -d --no-build --pull never --wait --wait-timeout 150
gateway_compose ps -a
log "checking production readiness endpoint"
if ! status=$(curl --silent --show-error --retry 3 --retry-delay 2 --max-time 15 \
  -o /dev/null --write-out "%{http_code}" https://ai-chat-gateway.gl-inet.net/readyz)
then
  fail "readiness request failed"
fi
log "readiness endpoint returned HTTP $status"
if [ "$status" != 200 ]; then
  fail "readiness check failed with HTTP $status"
fi
log "deployment completed successfully"

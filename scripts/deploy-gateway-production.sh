#!/bin/sh

set -eu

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
test "${#revision}" -eq 40
printf '%s\n' "$release_tag" | grep -Eq '^v[0-9]+\.[0-9]+\.[0-9]+$'
case "$registry" in
  ''|*[!A-Za-z0-9._:-]*) echo "Invalid Docker registry server" >&2; exit 2 ;;
esac

expected_backend=$registry/default/ai-chat-gateway/backend:$release_tag
expected_frontend=$registry/default/ai-chat-gateway/frontend:$release_tag
test "$backend_image" = "$expected_backend"
test "$frontend_image" = "$expected_frontend"

cd /opt/docker-compose/ai-chat-gateway
test "$(git branch --show-current)" = "$branch"
test -z "$(git status --porcelain)"
git fetch --no-tags origin "refs/tags/$release_tag"
test "$(git rev-parse 'FETCH_HEAD^{commit}')" = "$revision"
git fetch --no-tags origin "refs/heads/$branch"
git merge-base --is-ancestor "$revision" FETCH_HEAD
git merge-base --is-ancestor HEAD "$revision"
git merge --ff-only "$revision"
test "$(git rev-parse HEAD)" = "$revision"
test -f .env

env_file=.env
env_tmp=$(mktemp "${env_file}.tmp.XXXXXX")
trap 'rm -f "$env_tmp"' EXIT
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

export GATEWAY_HTTP_PORT=8010
gateway_compose() {
  docker compose -f compose.yaml -f compose.production.yaml "$@"
}

gateway_compose config --quiet
gateway_compose pull
for image in "$backend_image" "$frontend_image"; do
  image_version=$(docker image inspect "$image" --format '{{ index .Config.Labels "org.opencontainers.image.version" }}')
  image_revision=$(docker image inspect "$image" --format '{{ index .Config.Labels "org.opencontainers.image.revision" }}')
  test "$image_version" = "$release_tag"
  test "$image_revision" = "$revision"
done

# The updated .env selects the new version. Recreate the stack so the
# migration, backend, and frontend all use the same release images.
gateway_compose down
gateway_compose up -d --no-build --pull never --wait --wait-timeout 150
gateway_compose ps -a
status=$(curl --fail --silent --show-error --retry 3 --retry-delay 2 --max-time 15 \
  -o /dev/null --write-out "%{http_code}" https://ai-chat-gateway.gl-inet.net/readyz)
test "$status" = 200

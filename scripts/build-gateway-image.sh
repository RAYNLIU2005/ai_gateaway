#!/bin/sh

set -eu

if [ "$#" -ne 1 ]; then
  echo "Usage: $0 <backend|frontend>" >&2
  exit 2
fi

component=$1
: "${CI_COMMIT_TAG:?A semantic version tag is required for image builds}"
: "${CI_COMMIT_SHA:?The pipeline commit is required for image labels}"
: "${DOCKER_REGISTRY_SERVER:?Configure DOCKER_REGISTRY_SERVER in GitLab CI variables}"
: "${DOCKER_REGISTRY_USER:?Configure DOCKER_REGISTRY_USER in GitLab CI variables}"
: "${DOCKER_REGISTRY_PASSWORD:?Configure DOCKER_REGISTRY_PASSWORD in GitLab CI variables}"

printf '%s\n' "$CI_COMMIT_TAG" | grep -Eq '^v[0-9]+\.[0-9]+\.[0-9]+$'
case "$CI_COMMIT_SHA" in
  ''|*[!0-9a-f]*) echo "Invalid CI_COMMIT_SHA" >&2; exit 2 ;;
esac
test "${#CI_COMMIT_SHA}" -eq 40

case "$component" in
  backend|frontend) ;;
  *) echo "Unsupported image component: $component" >&2; exit 2 ;;
esac
case "$DOCKER_REGISTRY_SERVER" in
  ''|*[!A-Za-z0-9._:-]*) echo "Invalid Docker registry server" >&2; exit 2 ;;
esac

version=$CI_COMMIT_TAG
image=$DOCKER_REGISTRY_SERVER/default/ai-chat-gateway/$component
image_ref=$image:$version
context=$component
test -f "$context/Dockerfile"

echo "Docker image: $image_ref"
echo "Build context: $context"
docker info
printf '%s' "$DOCKER_REGISTRY_PASSWORD" | docker login "$DOCKER_REGISTRY_SERVER" \
  --username "$DOCKER_REGISTRY_USER" --password-stdin

docker buildx build \
  --platform linux/amd64 \
  --file "$context/Dockerfile" \
  --label "org.opencontainers.image.version=$version" \
  --label "org.opencontainers.image.revision=$CI_COMMIT_SHA" \
  --tag "$image_ref" \
  --tag "$image:latest" \
  --push \
  "$context"

# Pull the pushed tag back and verify that the registry contains the labels
# produced by this pipeline.
docker pull "$image_ref"
actual_version=$(docker image inspect "$image_ref" --format '{{ index .Config.Labels "org.opencontainers.image.version" }}')
actual_revision=$(docker image inspect "$image_ref" --format '{{ index .Config.Labels "org.opencontainers.image.revision" }}')
test "$actual_version" = "$version"
test "$actual_revision" = "$CI_COMMIT_SHA"
echo "Verified image: $image_ref (version=$actual_version revision=$actual_revision)"

case "$component" in
  backend)
    printf 'GATEWAY_BACKEND_IMAGE=%s\nGATEWAY_BACKEND_VERSION=%s\n' \
      "$image_ref" "$version" > gateway-backend.env
    ;;
  frontend)
    printf 'GATEWAY_FRONTEND_IMAGE=%s\nGATEWAY_FRONTEND_VERSION=%s\n' \
      "$image_ref" "$version" > gateway-frontend.env
    ;;
esac

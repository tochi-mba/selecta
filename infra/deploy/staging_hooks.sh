#!/usr/bin/env bash
# Staging's deploy until the credential broker exists (.github/workflows/deploy.yml, job
# `staging_hooks`; ADR-0409, "Staging deploys through deploy hooks").
#
# Each Render service has a deploy hook: a URL that can only start a deploy of that one service.
# The three hooks and a Modal token are secrets of the protected `staging` environment, so only a
# job on main that names that environment can read them. Production never uses this path.
#
#   staging_hooks.sh check   are the five secrets set? (all: ready=true; none: say so, skip; some: fail)
#   staging_hooks.sh render  deploy the API, gateway and maintenance service to ${IMAGE}:${TAG}
#   staging_hooks.sh wait    wait for the API and the gateway to answer ready on ${TAG}
#
# The API's pre-deploy command runs the migrations, so the gateway reports ready on the new
# schema only once they are applied. The workers follow in the next workflow step, after the
# API and the gateway (selecta.work.engine_build: the gateway turns away a worker whose engine
# build differs, and the worker's pool then starts one on the new image).
set -euo pipefail

need=(RENDER_DEPLOY_HOOK_API RENDER_DEPLOY_HOOK_GATEWAY RENDER_DEPLOY_HOOK_MAINTAIN
      MODAL_TOKEN_ID MODAL_TOKEN_SECRET)

check() {
  local missing=()
  for name in "${need[@]}"; do
    [[ -n "${!name:-}" ]] || missing+=("${name}")
  done
  if [[ ${#missing[@]} -eq ${#need[@]} ]]; then
    echo "::warning title=Staging was not deployed::Add ${need[*]} as secrets of the staging environment to deploy staging on every merge to main."
    echo "ready=false" >> "${GITHUB_OUTPUT}"
  elif [[ ${#missing[@]} -gt 0 ]]; then
    echo "::error title=Staging deploy secrets incomplete::Missing from the staging environment: ${missing[*]}." >&2
    exit 1
  else
    echo "ready=true" >> "${GITHUB_OUTPUT}"
  fi
}

render() {
  : "${IMAGE:?}" "${TAG:?}"
  local image
  image="$(jq -rn --arg v "${IMAGE}:${TAG}" '$v|@uri')"
  for name in RENDER_DEPLOY_HOOK_API RENDER_DEPLOY_HOOK_GATEWAY RENDER_DEPLOY_HOOK_MAINTAIN; do
    local hook="${!name}"
    case "${hook}" in
      https://api.render.com/deploy/*\?key=*) ;;
      *) echo "::error::${name} is not a Render deploy hook URL." >&2; exit 1 ;;
    esac
    # imgURL deploys this commit's image; the service keeps its own tag (`main`) for later deploys
    curl -fsS --retry 3 --max-time 30 -X POST "${hook}&imgURL=${image}" >/dev/null
    echo "Asked Render to deploy ${name#RENDER_DEPLOY_HOOK_} on ${TAG}"
  done
}

ready_on() {
  local base="$1"
  curl -fsS --max-time 10 "${base%/}/api/ready" 2>/dev/null \
    | jq -e --arg tag "${TAG}" '.status == "ready" and .build == $tag' >/dev/null
}

wait_ready() {
  : "${API:?}" "${GATEWAY:?}" "${TAG:?}"
  local deadline=$(( SECONDS + 20 * 60 ))
  local api=false gateway=false
  while (( SECONDS < deadline )); do
    [[ "${api}" == true ]] || { ready_on "${API}" && api=true && echo "API ready on ${TAG}"; } || true
    [[ "${gateway}" == true ]] || { ready_on "${GATEWAY}" && gateway=true && echo "Gateway ready on ${TAG}"; } || true
    [[ "${api}" == true && "${gateway}" == true ]] && return 0
    sleep 15
  done
  echo "::error::After 20 minutes the API ready=${api} and the gateway ready=${gateway} on ${TAG}." >&2
  exit 1
}

case "${1:-}" in
  check) check ;;
  render) render ;;
  wait) wait_ready ;;
  *) echo "usage: staging_hooks.sh check|render|wait" >&2; exit 64 ;;
esac

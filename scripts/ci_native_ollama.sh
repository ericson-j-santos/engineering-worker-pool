#!/usr/bin/env bash
set -euo pipefail

# Job-local native Ollama. Never use the runner's installed service or cache.
: "${RUNNER_TEMP:?}" "${GITHUB_RUN_ID:?}" "${GITHUB_RUN_ATTEMPT:?}"
[[ "$GITHUB_RUN_ID" =~ ^[0-9]+$ && "$GITHUB_RUN_ATTEMPT" =~ ^[0-9]+$ ]]
[[ "$RUNNER_TEMP" = /* && "$RUNNER_TEMP" != *$'\n'* && "$RUNNER_TEMP" != *$'\r'* ]]
root="$RUNNER_TEMP/worker-pool-ollama-$GITHUB_RUN_ID-$GITHUB_RUN_ATTEMPT"
export OLLAMA_HOST=127.0.0.1:11434 OLLAMA_NO_CLOUD=1 OLLAMA_MODELS="$root/models"
export HOME="$root/home"
bin="$root/dist/bin/ollama"
version=0.34.3
checksum=e83a089fd0cd2f79ee2933cca2085846a2065f497adbc6467c402177c68423f9

identity() {
  [[ "$(readlink "/proc/$1/exe" 2>/dev/null)" == "$bin" ]] || return 1
  awk '{print $22}' "/proc/$1/stat"
}

case "${1:-}" in
  start)
    [[ "$(uname -sm)" == "Linux x86_64" ]]
    [[ -n "${GITHUB_ENV:-}" ]]
    # A bind probe rejects any pre-existing listener before starting the service.
    python -c 'import socket; s=socket.socket(); s.bind(("127.0.0.1",11434)); s.close()'
    mkdir -m 700 -- "$root"
    printf 'CI_NATIVE_OLLAMA_ROOT=%s\n' "$root" >>"$GITHUB_ENV"
    mkdir -m 700 -- "$root/models" "$root/home" "$root/dist"
    # Bounded retry for transient network failures; the pinned checksum is
    # verified on every attempt and the step still fails closed after 3.
    downloaded=0
    for attempt in 1 2 3; do
      if curl -q --fail --silent --show-error --location --proto '=https' --proto-redir '=https' \
           --connect-timeout 15 --max-time 240 \
           -o "$root/ollama.tar.zst" \
           "https://github.com/ollama/ollama/releases/download/v$version/ollama-linux-amd64.tar.zst" &&
         printf '%s  %s\n' "$checksum" "$root/ollama.tar.zst" | sha256sum --check --status; then
        downloaded=1
        break
      fi
      rm -f -- "$root/ollama.tar.zst"
      sleep $((attempt * 5))
    done
    [[ "$downloaded" == 1 ]]
    tar --zstd --extract --file "$root/ollama.tar.zst" --directory "$root/dist" --no-same-owner
    rm -- "$root/ollama.tar.zst"
    [[ -x "$bin" && ! -L "$bin" ]]
    nohup "$bin" serve </dev/null >"$root/serve.log" 2>&1 &
    pid=$!
    printf '%s\n' "$pid" >"$root/pid"
    for _ in {1..30}; do
      if start="$(identity "$pid")" &&
         version_json="$(curl -q --noproxy '*' --fail --silent --max-time 2 "http://$OLLAMA_HOST/api/version")" &&
         python -c 'import json,sys; raise SystemExit(json.load(sys.stdin).get("version") != sys.argv[1])' "$version" <<<"$version_json"; then
        printf '%s\n' "$start" >"$root/start"
        printf 'OLLAMA_HOST=%s\nOLLAMA_NO_CLOUD=1\n' "$OLLAMA_HOST" >>"$GITHUB_ENV"
        # Same bounded retry for the model pull; fail closed after 3 attempts.
        pulled=0
        for attempt in 1 2 3; do
          if "$bin" pull qwen2.5-coder:1.5b; then
            pulled=1
            break
          fi
          sleep $((attempt * 5))
        done
        [[ "$pulled" == 1 ]]
        exit 0
      fi
      kill -0 "$pid" 2>/dev/null || break
      sleep 1
    done
    echo 'NATIVE_OLLAMA_READINESS_FAILED' >&2
    exit 1
    ;;
  select-structured)
    [[ -f "$root/start" && -f "$root/pid" ]]
    pid="$(cat "$root/pid")"; [[ "$pid" =~ ^[1-9][0-9]*$ ]]
    [[ "$(identity "$pid")" == "$(cat "$root/start")" ]]
    "$bin" stop qwen2.5-coder:1.5b
    "$bin" rm qwen2.5-coder:1.5b
    "$bin" pull qwen2.5-coder:7b
    ;;
  cleanup)
    [[ "${CI_NATIVE_OLLAMA_ROOT:-}" == "$root" ]] || exit 0
    if [[ ! -e "$root" && ! -L "$root" ]]; then exit 0; fi
    [[ -d "$root" && ! -L "$root" ]]
    if [[ -f "$root/pid" ]]; then
      pid="$(cat "$root/pid")"; [[ "$pid" =~ ^[1-9][0-9]*$ ]]
      if [[ -d "/proc/$pid" ]] && current="$(identity "$pid")"; then
        if [[ -f "$root/start" ]]; then [[ "$current" == "$(cat "$root/start")" ]]; fi
        kill -TERM "$pid"
        for _ in {1..20}; do
          identity "$pid" >/dev/null || break
          sleep 1
        done
        if identity "$pid" >/dev/null; then exit 1; fi
      fi
    fi
    rm -rf -- "$root"
    [[ ! -e "$root" ]]
    ;;
  *) exit 2 ;;
esac

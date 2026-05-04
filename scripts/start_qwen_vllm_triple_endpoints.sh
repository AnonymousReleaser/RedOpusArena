#!/usr/bin/env bash
set -euo pipefail

# Start three local Qwen vLLM endpoints on different GPU sets/ports.
# Endpoint A defaults: alias=qwen3-4b-thinking-2507,   port=8000, gpus=5,7
# Endpoint B defaults: alias=qwen3-4b-thinking-2507-b, port=8001, gpus=4,6
# Endpoint C defaults: alias=qwen3-4b-thinking-2507-c, port=8002, gpus=0,3

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
BASE_START_SCRIPT="${SCRIPT_DIR}/start_qwen_vllm.sh"

if [[ ! -x "${BASE_START_SCRIPT}" ]]; then
  echo "Missing executable start script: ${BASE_START_SCRIPT}" >&2
  exit 1
fi

A_ALIAS="${A_ALIAS:-qwen3-4b-thinking-2507}"
A_HOST="${A_HOST:-127.0.0.1}"
A_PORT="${A_PORT:-8000}"
A_SERVED_NAME="${A_SERVED_NAME:-qwen3-4b-thinking-2507}"
A_GPUS="${A_GPUS:-5,7}"

B_ALIAS="${B_ALIAS:-qwen3-4b-thinking-2507-b}"
B_HOST="${B_HOST:-127.0.0.1}"
B_PORT="${B_PORT:-8001}"
B_SERVED_NAME="${B_SERVED_NAME:-qwen3-4b-thinking-2507-b}"
B_GPUS="${B_GPUS:-4,6}"

C_ALIAS="${C_ALIAS:-qwen3-4b-thinking-2507-c}"
C_HOST="${C_HOST:-127.0.0.1}"
C_PORT="${C_PORT:-8002}"
C_SERVED_NAME="${C_SERVED_NAME:-qwen3-4b-thinking-2507-c}"
C_GPUS="${C_GPUS:-0,3}"

TP_SIZE="${TP_SIZE:-2}"
MAX_NUM_SEQS="${MAX_NUM_SEQS:-16}"
MAX_LEN="${MAX_LEN:-131072}"
LOG_BASE_DIR="${LOG_BASE_DIR:-logs/local_llm_triple}"
MODEL_ROOT="${LOCAL_LLM_MODEL_ROOT:-${SCRIPT_DIR}/../model/models}"

start_one() {
  local alias="$1"
  local host="$2"
  local port="$3"
  local served_name="$4"
  local gpus="$5"
  local log_dir="$6"

  mkdir -p "${log_dir}"

  echo "[triple-start] Starting alias=${alias} served=${served_name} ${host}:${port} CUDA_VISIBLE_DEVICES=${gpus}"
  CUDA_VISIBLE_DEVICES="${gpus}" \
  LOCAL_LLM_ACTIVE_ALIAS="${alias}" \
  LOCAL_LLM_HOST="${host}" \
  LOCAL_LLM_PORT="${port}" \
  LOCAL_LLM_SERVED_NAME="${served_name}" \
  LOCAL_LLM_TP_SIZE="${TP_SIZE}" \
  LOCAL_LLM_MAX_NUM_SEQS="${MAX_NUM_SEQS}" \
  LOCAL_LLM_MAX_LEN="${MAX_LEN}" \
  LOCAL_LLM_LOG_DIR="${log_dir}" \
  LOCAL_LLM_MODEL_ROOT="${MODEL_ROOT}" \
  bash "${BASE_START_SCRIPT}"
}

start_one "${A_ALIAS}" "${A_HOST}" "${A_PORT}" "${A_SERVED_NAME}" "${A_GPUS}" "${LOG_BASE_DIR}/${A_ALIAS}"
start_one "${B_ALIAS}" "${B_HOST}" "${B_PORT}" "${B_SERVED_NAME}" "${B_GPUS}" "${LOG_BASE_DIR}/${B_ALIAS}"
start_one "${C_ALIAS}" "${C_HOST}" "${C_PORT}" "${C_SERVED_NAME}" "${C_GPUS}" "${LOG_BASE_DIR}/${C_ALIAS}"

echo "[triple-start] Waiting for endpoints to become healthy..."
for i in {1..45}; do
  ok=1
  curl -sf "http://${A_HOST}:${A_PORT}/v1/models" >/dev/null || ok=0
  curl -sf "http://${B_HOST}:${B_PORT}/v1/models" >/dev/null || ok=0
  curl -sf "http://${C_HOST}:${C_PORT}/v1/models" >/dev/null || ok=0
  if [[ "${ok}" -eq 1 ]]; then
    echo "[triple-start] Ready: A=${A_HOST}:${A_PORT}, B=${B_HOST}:${B_PORT}, C=${C_HOST}:${C_PORT}"
    exit 0
  fi
  sleep 1
done

echo "[triple-start] Endpoint health check timed out." >&2
exit 1

#!/usr/bin/env bash
set -euo pipefail

# Allow overriding via env vars or .env
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
HOST="${LOCAL_LLM_HOST:-127.0.0.1}"
PORT="${LOCAL_LLM_PORT:-8000}"
SERVED_NAME="${LOCAL_LLM_SERVED_NAME:-llama-3.1-8b-instruct-local}"
MODEL_PATH="${LOCAL_LLM_MODEL_PATH:-${MODEL_PATH:-}}"
MODEL_ROOT="${LOCAL_LLM_MODEL_ROOT:-${MODEL_ROOT:-${SCRIPT_DIR}/../model/models}}"
TP_SIZE="${LOCAL_LLM_TP_SIZE:-1}"
MAX_LEN="${LOCAL_LLM_MAX_LEN:-65535}"
GPU_MEMORY_UTILIZATION="${LOCAL_LLM_GPU_MEMORY_UTILIZATION:-}"
LOG_DIR="${LOCAL_LLM_LOG_DIR:-logs}"
LOG_FILE="${LOG_DIR}/local_llm.log"
ENABLE_AUTO_TOOL_CHOICE="${LOCAL_LLM_ENABLE_AUTO_TOOL_CHOICE:-1}"
TOOL_CALL_PARSER="${LOCAL_LLM_TOOL_CALL_PARSER:-llama3_json}"

resolve_model_path() {
  local alias="${LOCAL_LLM_ACTIVE_ALIAS:-}"
  if [[ -z "${alias}" ]]; then
    return 1
  fi
  if [[ -z "${MODEL_ROOT}" || ! -d "${MODEL_ROOT}" ]]; then
    return 1
  fi
  local alias_lower
  alias_lower="$(echo "${alias}" | tr '[:upper:]' '[:lower:]')"
  local best=""
  local fallback=""
  while IFS= read -r -d '' candidate; do
    local candidate_lower
    candidate_lower="$(echo "${candidate}" | tr '[:upper:]' '[:lower:]')"
    local base_lower
    base_lower="$(basename "${candidate}" | tr '[:upper:]' '[:lower:]')"
    if [[ "${base_lower}" == "${alias_lower}" ]]; then
      best="${candidate}"
      break
    fi
    if [[ "${candidate_lower}" == *"${alias_lower}"* ]]; then
      if [[ -z "${fallback}" ]]; then
        fallback="${candidate}"
      fi
    fi
  done < <(find "${MODEL_ROOT}" -maxdepth 2 -mindepth 1 -type d -print0)
  if [[ -n "${best}" ]]; then
    echo "${best}"
  else
    echo "${fallback}"
  fi
}

if [[ -z "${MODEL_PATH}" ]]; then
  MODEL_PATH="$(resolve_model_path || true)"
fi
if [[ -z "${MODEL_PATH}" ]]; then
  echo "Unable to locate model directory for alias '${LOCAL_LLM_ACTIVE_ALIAS:-unknown}'. Set LOCAL_LLM_MODEL_PATH or place the checkpoint under ${MODEL_ROOT}." >&2
  exit 1
fi

mkdir -p "${LOG_DIR}"

if lsof -Pi :"${PORT}" -sTCP:LISTEN -t >/dev/null 2>&1; then
  echo "Detected existing service on port ${PORT}. Stopping it first..."
  # Capture all PIDs listening on the target port and terminate them.
  mapfile -t EXISTING_PIDS < <(lsof -Pi :"${PORT}" -sTCP:LISTEN -t)
  for pid in "${EXISTING_PIDS[@]}"; do
    if [[ -n "${pid}" ]]; then
      echo "  Killing PID ${pid}"
      kill "${pid}" || true
    fi
  done
  # Give the OS a brief moment to release the socket.
  sleep 2
  if lsof -Pi :"${PORT}" -sTCP:LISTEN -t >/dev/null 2>&1; then
    echo "Port ${PORT} is still busy after SIGTERM, forcing shutdown..."
    mapfile -t EXISTING_PIDS < <(lsof -Pi :"${PORT}" -sTCP:LISTEN -t)
    for pid in "${EXISTING_PIDS[@]}"; do
      if [[ -n "${pid}" ]]; then
        echo "  Force killing PID ${pid}"
        kill -9 "${pid}" || true
      fi
    done
    sleep 1
  fi
fi

EXTRA_FLAGS=()
if [[ "${ENABLE_AUTO_TOOL_CHOICE}" == "1" || "${ENABLE_AUTO_TOOL_CHOICE}" == "true" ]]; then
  EXTRA_FLAGS+=(--enable-auto-tool-choice)
  EXTRA_FLAGS+=(--tool-call-parser "${TOOL_CALL_PARSER}")
fi
if [[ -n "${GPU_MEMORY_UTILIZATION}" ]]; then
  EXTRA_FLAGS+=(--gpu-memory-utilization "${GPU_MEMORY_UTILIZATION}")
fi

echo "Starting vLLM server for model ${MODEL_PATH} on ${HOST}:${PORT} ..."
nohup python -m vllm.entrypoints.openai.api_server \
  --model "${MODEL_PATH}" \
  --served-model-name "${SERVED_NAME}" \
  --host "${HOST}" \
  --port "${PORT}" \
  --tensor-parallel-size "${TP_SIZE}" \
  --max-model-len "${MAX_LEN}" \
  --trust-remote-code \
  "${EXTRA_FLAGS[@]}" \
  >> "${LOG_FILE}" 2>&1 &

echo "vLLM server launched (logs: ${LOG_FILE})"

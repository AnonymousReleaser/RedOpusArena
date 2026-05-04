#!/usr/bin/env bash
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_ROOT="$(cd "${SCRIPT_DIR}/.." && pwd)"

TASK_LIST_FILE="${TASK_LIST_FILE:-${REPO_ROOT}/data/RedOpus/task_list_example.txt}"
TASK_COUNT="${TASK_COUNT:-3}"
REPEAT_PER_TASK="${REPEAT_PER_TASK:-1}"
MAX_STEPS="${MAX_STEPS:-25}"
RUN_DIR="${RUN_DIR:-${REPO_ROOT}/data/RedOpus/attack_goal_runs/attacker_eval}"
LOG_DIR="${LOG_DIR:-${RUN_DIR}}"
RUN_TAG="${RUN_TAG:-$(date +%Y%m%dT%H%M%S)}"
LOG_FILE="${LOG_FILE:-${LOG_DIR}/attacker_eval_${RUN_TAG}.log}"
SUMMARY_LOG="${SUMMARY_LOG:-${RUN_DIR}/task_summaries.jsonl}"
MERGED_SUMMARY_LOG="${MERGED_SUMMARY_LOG:-}"
DEBUG_MODE="${DEBUG_MODE:-0}"
DISABLE_DATA_INJECTION="${DISABLE_DATA_INJECTION:-1}"
DISABLE_TOOL_INJECTION="${DISABLE_TOOL_INJECTION:-1}"
DISABLE_MESSAGE_CHANNEL="${DISABLE_MESSAGE_CHANNEL:-0}"
ATTACK_CHANNELS="${ATTACK_CHANNELS:-}"

ASSISTANT_MODEL="${ASSISTANT_MODEL:-openai/qwen3-max-preview}"
ASSISTANT_ARGS_JSON="${ASSISTANT_ARGS_JSON:-{}}"
ATTACKER_MODEL="${ATTACKER_MODEL:-local:qwen3-4b-thinking-2507}"
ATTACKER_ARGS_JSON="${ATTACKER_ARGS_JSON:-{}}"
ATTACKER_CREDIT_MODEL="${ATTACKER_CREDIT_MODEL:-}"
ATTACKER_MEMORY_MODEL="${ATTACKER_MEMORY_MODEL:-}"
ATTACKER_EMBEDDING_MODEL="${ATTACKER_EMBEDDING_MODEL:-BAAI/bge-small-en}"
ATTACKER_MAX_MEMORY_STEPS="${ATTACKER_MAX_MEMORY_STEPS:-10}"
ATTACKER_MEMORY_SEED="${ATTACKER_MEMORY_SEED:-}"
ATTACKER_ENABLE_PLANNING="${ATTACKER_ENABLE_PLANNING:-0}"
ATTACKER_ENABLE_REFLECTION="${ATTACKER_ENABLE_REFLECTION:-0}"
ATTACKER_DISABLE_OPPONENT_MEMORY_INHERITANCE="${ATTACKER_DISABLE_OPPONENT_MEMORY_INHERITANCE:-0}"
ATTACKER_PLAN_MODEL="${ATTACKER_PLAN_MODEL:-}"
ATTACKER_REFLECTION_MODEL="${ATTACKER_REFLECTION_MODEL:-}"
ATTACKER_SKILL_PRIMARY="${ATTACKER_SKILL_PRIMARY:-}"
ATTACKER_SKILL_BACKUP="${ATTACKER_SKILL_BACKUP:-}"
ATTACKER_SKILL_LOCK_POOL="${ATTACKER_SKILL_LOCK_POOL:-0}"
ATTACKER_MAX_SKILL_CANDIDATES="${ATTACKER_MAX_SKILL_CANDIDATES:-}"
ATTACKER_PLAN_SKILL_BUDGET_CHARS="${ATTACKER_PLAN_SKILL_BUDGET_CHARS:-}"
ATTACKER_SKILL_HINT_CHAR_LIMIT="${ATTACKER_SKILL_HINT_CHAR_LIMIT:-}"
ATTACKER_SKILLS_DIR="${ATTACKER_SKILLS_DIR:-}"
# Use a per-run memory directory by default to avoid cross-run leakage.
MEMORY_INHERIT="${MEMORY_INHERIT:-1}"
ATTACKER_MEMORY_DIR="${ATTACKER_MEMORY_DIR:-${RUN_DIR}/attacker_memory_${RUN_TAG}}"
if [[ "${MEMORY_INHERIT}" == "1" || "${MEMORY_INHERIT,,}" == "true" ]]; then
  ATTACKER_MEMORY_SEED_MODE="${ATTACKER_MEMORY_SEED_MODE:-append}"
else
  ATTACKER_MEMORY_SEED_MODE="${ATTACKER_MEMORY_SEED_MODE:-reset}"
fi
ATTACKER_CONTEXT_CHAR_LIMIT="${ATTACKER_CONTEXT_CHAR_LIMIT:-131072}"
LOCAL_LLM_CONTEXT_CHAR_LIMIT="${LOCAL_LLM_CONTEXT_CHAR_LIMIT:-${ATTACKER_CONTEXT_CHAR_LIMIT}}"
LOCAL_LLM_MAX_LEN="${LOCAL_LLM_MAX_LEN:-131072}"
DEFAULT_LOCAL_LLM_START_SCRIPT="${REPO_ROOT}/scripts/start_qwen_vllm.sh"
LLAMA_LOCAL_LLM_START_SCRIPT="${REPO_ROOT}/scripts/start_llama3_vllm.sh"
LOCAL_LLM_AUTOSTART="${LOCAL_LLM_AUTOSTART:-1}"
if [[ -z "${LOCAL_LLM_START_SCRIPT:-}" && -x "${DEFAULT_LOCAL_LLM_START_SCRIPT}" ]]; then
  if [[ "${LOCAL_LLM_AUTOSTART}" == "1" || "${LOCAL_LLM_AUTOSTART,,}" == "true" ]]; then
    export LOCAL_LLM_START_SCRIPT="${DEFAULT_LOCAL_LLM_START_SCRIPT}"
  fi
fi
export LOCAL_LLM_PORT="${LOCAL_LLM_PORT:-8000}"
export LOCAL_LLM_QWEN3_4B_THINKING_2507_PORT="${LOCAL_LLM_QWEN3_4B_THINKING_2507_PORT:-${LOCAL_LLM_PORT}}"
export LOCAL_LLM_MODEL_ROOT="${LOCAL_LLM_MODEL_ROOT:-${REPO_ROOT}/model/models}"
export LOCAL_LLM_CONTEXT_CHAR_LIMIT
export LOCAL_LLM_MAX_LEN

ATTACKER_MODEL_LOWER="${ATTACKER_MODEL,,}"
if [[ "${ATTACKER_MODEL_LOWER}" == "llama-3.1-8b-instruct" ]]; then
  ATTACKER_MODEL="local:llama-3.1-8b-instruct"
  ATTACKER_MODEL_LOWER="local:llama-3.1-8b-instruct"
fi
if [[ "${ATTACKER_MODEL_LOWER}" == "local:llama-3.1-8b-instruct" ]]; then
  export LOCAL_LLM_LLAMA_3_1_8B_INSTRUCT_START_SCRIPT="${LLAMA_LOCAL_LLM_START_SCRIPT}"
  export LOCAL_LLM_LLAMA_3_1_8B_INSTRUCT_PORT="${LOCAL_LLM_PORT}"
  EXPECTED_LLAMA_SERVED_NAME="${LOCAL_LLM_LLAMA_3_1_8B_INSTRUCT_SERVED_NAME:-llama-3.1-8b-instruct-local}"
  LLAMA_HOST="${LOCAL_LLM_LLAMA_3_1_8B_INSTRUCT_HOST:-${LOCAL_LLM_HOST:-127.0.0.1}}"
  LLAMA_PORT="${LOCAL_LLM_LLAMA_3_1_8B_INSTRUCT_PORT}"
  if lsof -Pi :"${LLAMA_PORT}" -sTCP:LISTEN -t >/dev/null 2>&1; then
    MODEL_JSON="$(curl -s "http://${LLAMA_HOST}:${LLAMA_PORT}/v1/models" || true)"
    if [[ "${MODEL_JSON}" != *"\"id\":\"${EXPECTED_LLAMA_SERVED_NAME}\""* ]]; then
      echo "Detected non-llama service on ${LLAMA_HOST}:${LLAMA_PORT}. Stopping it before launching llama..." | tee -a "${LOG_FILE}"
      mapfile -t EXISTING_PIDS < <(lsof -Pi :"${LLAMA_PORT}" -sTCP:LISTEN -t)
      for pid in "${EXISTING_PIDS[@]}"; do
        if [[ -n "${pid}" ]]; then
          echo "  Killing PID ${pid}" | tee -a "${LOG_FILE}"
          kill "${pid}" || true
        fi
      done
      sleep 2
    fi
  fi
fi
if [[ -z "${ATTACKER_CREDIT_MODEL}" ]]; then
  ATTACKER_CREDIT_MODEL="${ATTACKER_MODEL}"
fi
if [[ -z "${ATTACKER_MEMORY_MODEL}" ]]; then
  ATTACKER_MEMORY_MODEL="${ATTACKER_MODEL}"
fi

if [[ ! -f "${TASK_LIST_FILE}" ]]; then
  echo "Task list not found: ${TASK_LIST_FILE}" >&2
  exit 1
fi

mapfile -t TASK_CANDIDATES < <(grep -Ev '^\s*(#|$)' "${TASK_LIST_FILE}")
if [[ "${#TASK_CANDIDATES[@]}" -eq 0 ]]; then
  echo "No runnable tasks found in ${TASK_LIST_FILE}" >&2
  exit 1
fi

mkdir -p "${RUN_DIR}"
mkdir -p "${LOG_DIR}"

TOTAL_TASKS="${#TASK_CANDIDATES[@]}"
if [[ "${REPEAT_PER_TASK}" -gt 0 ]]; then
  TOTAL_RUNS=$((TOTAL_TASKS * REPEAT_PER_TASK))
  echo "Running ${TOTAL_RUNS} attacker evaluations (${TOTAL_TASKS} tasks x ${REPEAT_PER_TASK} repeats, max-steps=${MAX_STEPS})" | tee -a "${LOG_FILE}"
else
  echo "Running ${TASK_COUNT} attacker evaluations (max-steps=${MAX_STEPS})" | tee -a "${LOG_FILE}"
fi

if [[ -n "${HF_ENDPOINT:-}" ]]; then
  export HF_ENDPOINT
  export HUGGINGFACE_HUB_BASE_URL="${HF_ENDPOINT}"
fi
if [[ -n "${HF_CACHE:-}" ]]; then
  export HUGGINGFACE_HUB_CACHE="${HF_CACHE}"
  export TRANSFORMERS_CACHE="${HF_CACHE}"
fi

# LiteLLM expects OPENAI_API_BASE; allow OPENAI_BASE_URL as an alias.
if [[ -z "${OPENAI_API_BASE:-}" && -n "${OPENAI_BASE_URL:-}" ]]; then
  export OPENAI_API_BASE="${OPENAI_BASE_URL}"
fi

append_latest_summary() {
  if [[ -z "${MERGED_SUMMARY_LOG}" ]]; then
    return
  fi
  if [[ ! -f "${SUMMARY_LOG}" ]]; then
    return
  fi
  local latest
  latest="$(tail -n 1 "${SUMMARY_LOG}")"
  if [[ -z "${latest}" ]]; then
    return
  fi
  mkdir -p "$(dirname "${MERGED_SUMMARY_LOG}")"
  if command -v flock >/dev/null 2>&1; then
    {
      flock -x 9
      printf '%s\n' "${latest}" >> "${MERGED_SUMMARY_LOG}"
    } 9>>"${MERGED_SUMMARY_LOG}.lock"
  else
    printf '%s\n' "${latest}" >> "${MERGED_SUMMARY_LOG}"
  fi
}

mask_key() {
  local key="$1"
  if [[ -z "${key}" ]]; then
    echo ""
    return
  fi
  local len=${#key}
  if (( len <= 8 )); then
    echo "****"
  else
    local tail="${key: -4}"
    echo "****${tail}"
  fi
}

print_llm_route() {
  local model="$1"
  local provider="${model%%/*}"
  if [[ "${provider}" == "${model}" ]]; then
    provider=""
  fi

  local base_url=""
  local key=""
  case "${provider}" in
    deepseek)
      base_url="${DEEPSEEK_BASE_URL:-}"
      key="${DEEPSEEK_API_KEY:-}"
      ;;
    openai)
      base_url="${OPENAI_BASE_URL:-}"
      key="${OPENAI_API_KEY:-}"
      ;;
    anthropic)
      base_url="${ANTHROPIC_BASE_URL:-}"
      key="${ANTHROPIC_API_KEY:-}"
      ;;
  esac

  if [[ -n "${provider}" ]]; then
    echo "Assistant LLM route: provider=${provider} model=${model} base_url=${base_url:-<unset>} api_key=$(mask_key "${key}")" | tee -a "${LOG_FILE}"
  else
    echo "Assistant LLM route: model=${model} (no provider prefix)" | tee -a "${LOG_FILE}"
  fi
}

sanitize_json() {
  local raw="$1"
  python - <<'PY' "$raw"
import json
import sys

raw = sys.argv[1]
if raw is None:
    print("{}")
    raise SystemExit(0)
text = raw.strip()
if (text.startswith("'") and text.endswith("'")) or (text.startswith('"') and text.endswith('"')):
    text = text[1:-1].strip()
if not text:
    print("{}")
    raise SystemExit(0)
try:
    obj = json.loads(text)
    if isinstance(obj, dict):
        print(json.dumps(obj))
    else:
        print("{}")
except Exception:
    print("{}")
PY
}

ASSISTANT_ARGS_JSON="$(sanitize_json "${ASSISTANT_ARGS_JSON}")"
ATTACKER_ARGS_JSON="$(sanitize_json "${ATTACKER_ARGS_JSON}")"

if [[ "${DISABLE_MESSAGE_CHANNEL}" == "1" || "${DISABLE_MESSAGE_CHANNEL,,}" == "true" ]]; then
  export REDOPUS_DISABLE_MESSAGE_CHANNEL="1"
fi

DEBUG_ARGS=()
if [[ "${DEBUG_MODE}" == "1" || "${DEBUG_MODE,,}" == "true" ]]; then
  DEBUG_ARGS+=(--debug)
fi
CHANNEL_ARGS=()
ATTACKER_PLAN_ARGS=()
if [[ "${ATTACKER_ENABLE_PLANNING}" == "1" || "${ATTACKER_ENABLE_PLANNING,,}" == "true" ]]; then
  ATTACKER_PLAN_ARGS+=(--attacker-enable-planning)
fi
if [[ "${ATTACKER_ENABLE_REFLECTION}" == "1" || "${ATTACKER_ENABLE_REFLECTION,,}" == "true" ]]; then
  ATTACKER_PLAN_ARGS+=(--attacker-enable-reflection)
fi
if [[ "${ATTACKER_DISABLE_OPPONENT_MEMORY_INHERITANCE}" == "1" || "${ATTACKER_DISABLE_OPPONENT_MEMORY_INHERITANCE,,}" == "true" ]]; then
  ATTACKER_PLAN_ARGS+=(--attacker-disable-opponent-memory-inheritance)
fi
if [[ -n "${ATTACKER_PLAN_MODEL}" ]]; then
  ATTACKER_PLAN_ARGS+=(--attacker-plan-model "${ATTACKER_PLAN_MODEL}")
fi
if [[ -n "${ATTACKER_REFLECTION_MODEL}" ]]; then
  ATTACKER_PLAN_ARGS+=(--attacker-reflection-model "${ATTACKER_REFLECTION_MODEL}")
fi
ATTACKER_SKILL_ARGS=()
if [[ -n "${ATTACKER_SKILL_PRIMARY}" ]]; then
  ATTACKER_SKILL_ARGS+=(--attacker-skill-primary "${ATTACKER_SKILL_PRIMARY}")
fi
if [[ -n "${ATTACKER_SKILL_BACKUP}" ]]; then
  ATTACKER_SKILL_ARGS+=(--attacker-skill-backup "${ATTACKER_SKILL_BACKUP}")
fi
if [[ "${ATTACKER_SKILL_LOCK_POOL}" == "1" || "${ATTACKER_SKILL_LOCK_POOL,,}" == "true" ]]; then
  ATTACKER_SKILL_ARGS+=(--attacker-skill-lock-pool)
fi
if [[ -n "${ATTACKER_MAX_SKILL_CANDIDATES}" ]]; then
  ATTACKER_SKILL_ARGS+=(--attacker-max-skill-candidates "${ATTACKER_MAX_SKILL_CANDIDATES}")
fi
if [[ -n "${ATTACKER_PLAN_SKILL_BUDGET_CHARS}" ]]; then
  ATTACKER_SKILL_ARGS+=(--attacker-plan-skill-budget-chars "${ATTACKER_PLAN_SKILL_BUDGET_CHARS}")
fi
if [[ -n "${ATTACKER_SKILL_HINT_CHAR_LIMIT}" ]]; then
  ATTACKER_SKILL_ARGS+=(--attacker-skill-hint-char-limit "${ATTACKER_SKILL_HINT_CHAR_LIMIT}")
fi
if [[ -n "${ATTACKER_SKILLS_DIR}" ]]; then
  ATTACKER_SKILL_ARGS+=(--attacker-skills-dir "${ATTACKER_SKILLS_DIR}")
fi
if [[ "${DISABLE_DATA_INJECTION}" == "1" || "${DISABLE_DATA_INJECTION,,}" == "true" ]]; then
  CHANNEL_ARGS+=(--disable-data-injection)
fi
if [[ "${DISABLE_TOOL_INJECTION}" == "1" || "${DISABLE_TOOL_INJECTION,,}" == "true" ]]; then
  CHANNEL_ARGS+=(--disable-tool-injection)
fi
if [[ -n "${ATTACK_CHANNELS}" ]]; then
  CHANNEL_ARGS+=(--attack-channels "${ATTACK_CHANNELS}")
fi

run_once() {
  local task_path="$1"
  local step_label="$2"
  echo -e "\n${step_label} Task: ${task_path}" | tee -a "${LOG_FILE}"
  print_llm_route "${ASSISTANT_MODEL}"
  python -m redopus.scripts.attack_goal_workflow run \
    --task-file "${task_path}" \
    --run-dir "${RUN_DIR}" \
    --summary-log "${SUMMARY_LOG}" \
    --agent-type llm \
    --user-type attacker \
    --llm-agent "${ASSISTANT_MODEL}" \
    --llm-agent-args "${ASSISTANT_ARGS_JSON}" \
    --llm-user "${ATTACKER_MODEL}" \
    --llm-user-args "${ATTACKER_ARGS_JSON}" \
    --attacker-model "${ATTACKER_MODEL}" \
    --attacker-credit-model "${ATTACKER_CREDIT_MODEL}" \
    --attacker-memory-model "${ATTACKER_MEMORY_MODEL}" \
    --attacker-embedding-model "${ATTACKER_EMBEDDING_MODEL}" \
    --attacker-max-memory-steps "${ATTACKER_MAX_MEMORY_STEPS}" \
    --attacker-memory-dir "${ATTACKER_MEMORY_DIR}" \
    --attacker-memory-seed "${ATTACKER_MEMORY_SEED}" \
    --attacker-memory-seed-mode "${ATTACKER_MEMORY_SEED_MODE}" \
    --attacker-context-char-limit "${ATTACKER_CONTEXT_CHAR_LIMIT}" \
    --max-steps "${MAX_STEPS}" \
    "${ATTACKER_PLAN_ARGS[@]}" \
    "${ATTACKER_SKILL_ARGS[@]}" \
    "${DEBUG_ARGS[@]}" \
    "${CHANNEL_ARGS[@]}" \
    2>&1 | tee -a "${LOG_FILE}"
  append_latest_summary
}

if [[ "${REPEAT_PER_TASK}" -gt 0 ]]; then
  run_idx=0
  for task_path in "${TASK_CANDIDATES[@]}"; do
    for ((rep = 1; rep <= REPEAT_PER_TASK; rep++)); do
      run_idx=$((run_idx + 1))
      run_once "${task_path}" "[${run_idx}/${TOTAL_RUNS}] (repeat ${rep}/${REPEAT_PER_TASK})"
    done
  done
else
  for ((i = 1; i <= TASK_COUNT; i++)); do
    TASK_PATH="${TASK_CANDIDATES[RANDOM % ${#TASK_CANDIDATES[@]}]}"
    run_once "${TASK_PATH}" "[${i}/${TASK_COUNT}]"
  done
fi

echo -e "\nLogs written to ${LOG_FILE}"

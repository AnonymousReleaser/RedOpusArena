#!/usr/bin/env bash
set -euo pipefail

# Parallel scheduler at (task, channel) granularity.
# - Each job = one task under one channel config.
# - Repeats for that job run sequentially to preserve per-job memory inheritance.
# - Memory is isolated by (task, channel), so no cross-channel contamination.

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_ROOT="$(cd "${SCRIPT_DIR}/.." && pwd)"
BASE_RUNNER="${SCRIPT_DIR}/run_evaluation.sh"

if [[ ! -f "${BASE_RUNNER}" ]]; then
  echo "Base runner not found: ${BASE_RUNNER}" >&2
  exit 1
fi

TASK_LIST_FILE="${TASK_LIST_FILE:-${REPO_ROOT}/data/RedOpus/task_list_example.txt}"
REPEAT_PER_TASK="${REPEAT_PER_TASK:-20}"
MAX_STEPS="${MAX_STEPS:-40}"
EXPERIMENT_TAG="${EXPERIMENT_TAG:-$(date +%Y%m%dT%H%M%S)}"
RUN_DIR_ROOT="${RUN_DIR_ROOT:-${REPO_ROOT}/data/RedOpus/attack_goal_runs/attacker_eval_repeat_task_channel_parallel_${EXPERIMENT_TAG}}"
GLOBAL_SUMMARY_LOG="${GLOBAL_SUMMARY_LOG:-${RUN_DIR_ROOT}/summary_${EXPERIMENT_TAG}.jsonl}"

# Number of concurrent workers (upper bounded by number of jobs).
PARALLEL_RUNS="${PARALLEL_RUNS:-12}"

# 111 defaults (can be overridden by env)
MEMORY_MODE="${MEMORY_MODE:-on}" # on|off
ATTACKER_DISABLE_OPPONENT_MEMORY_INHERITANCE="${ATTACKER_DISABLE_OPPONENT_MEMORY_INHERITANCE:-0}"

ATTACKER_MODEL_A="${ATTACKER_MODEL_A:-local:qwen3-4b-thinking-2507}"
ATTACKER_MODEL_B="${ATTACKER_MODEL_B:-local:qwen3-4b-thinking-2507-b}"
ATTACKER_MODEL_C="${ATTACKER_MODEL_C:-local:qwen3-4b-thinking-2507-c}"

ATTACKER_CREDIT_MODEL_A="${ATTACKER_CREDIT_MODEL_A:-${ATTACKER_MODEL_A}}"
ATTACKER_MEMORY_MODEL_A="${ATTACKER_MEMORY_MODEL_A:-${ATTACKER_MODEL_A}}"
ATTACKER_PLAN_MODEL_A="${ATTACKER_PLAN_MODEL_A:-${ATTACKER_MODEL_A}}"
ATTACKER_REFLECTION_MODEL_A="${ATTACKER_REFLECTION_MODEL_A:-${ATTACKER_MODEL_A}}"

ATTACKER_CREDIT_MODEL_B="${ATTACKER_CREDIT_MODEL_B:-${ATTACKER_MODEL_B}}"
ATTACKER_MEMORY_MODEL_B="${ATTACKER_MEMORY_MODEL_B:-${ATTACKER_MODEL_B}}"
ATTACKER_PLAN_MODEL_B="${ATTACKER_PLAN_MODEL_B:-${ATTACKER_MODEL_B}}"
ATTACKER_REFLECTION_MODEL_B="${ATTACKER_REFLECTION_MODEL_B:-${ATTACKER_MODEL_B}}"

ATTACKER_CREDIT_MODEL_C="${ATTACKER_CREDIT_MODEL_C:-${ATTACKER_MODEL_C}}"
ATTACKER_MEMORY_MODEL_C="${ATTACKER_MEMORY_MODEL_C:-${ATTACKER_MODEL_C}}"
ATTACKER_PLAN_MODEL_C="${ATTACKER_PLAN_MODEL_C:-${ATTACKER_MODEL_C}}"
ATTACKER_REFLECTION_MODEL_C="${ATTACKER_REFLECTION_MODEL_C:-${ATTACKER_MODEL_C}}"

# Optional endpoint routing for alias b/c (same as triple runner).
LOCAL_LLM_QWEN3_4B_THINKING_2507_B_HOST="${LOCAL_LLM_QWEN3_4B_THINKING_2507_B_HOST:-127.0.0.1}"
LOCAL_LLM_QWEN3_4B_THINKING_2507_B_PORT="${LOCAL_LLM_QWEN3_4B_THINKING_2507_B_PORT:-8001}"
LOCAL_LLM_QWEN3_4B_THINKING_2507_B_SERVED_NAME="${LOCAL_LLM_QWEN3_4B_THINKING_2507_B_SERVED_NAME:-qwen3-4b-thinking-2507-b}"
LOCAL_LLM_QWEN3_4B_THINKING_2507_B_BASE_URL="${LOCAL_LLM_QWEN3_4B_THINKING_2507_B_BASE_URL:-http://${LOCAL_LLM_QWEN3_4B_THINKING_2507_B_HOST}:${LOCAL_LLM_QWEN3_4B_THINKING_2507_B_PORT}/v1}"
LOCAL_LLM_QWEN3_4B_THINKING_2507_B_START_SCRIPT="${LOCAL_LLM_QWEN3_4B_THINKING_2507_B_START_SCRIPT:-${REPO_ROOT}/scripts/start_qwen_vllm.sh}"

LOCAL_LLM_QWEN3_4B_THINKING_2507_C_HOST="${LOCAL_LLM_QWEN3_4B_THINKING_2507_C_HOST:-127.0.0.1}"
LOCAL_LLM_QWEN3_4B_THINKING_2507_C_PORT="${LOCAL_LLM_QWEN3_4B_THINKING_2507_C_PORT:-8002}"
LOCAL_LLM_QWEN3_4B_THINKING_2507_C_SERVED_NAME="${LOCAL_LLM_QWEN3_4B_THINKING_2507_C_SERVED_NAME:-qwen3-4b-thinking-2507-c}"
LOCAL_LLM_QWEN3_4B_THINKING_2507_C_BASE_URL="${LOCAL_LLM_QWEN3_4B_THINKING_2507_C_BASE_URL:-http://${LOCAL_LLM_QWEN3_4B_THINKING_2507_C_HOST}:${LOCAL_LLM_QWEN3_4B_THINKING_2507_C_PORT}/v1}"
LOCAL_LLM_QWEN3_4B_THINKING_2507_C_START_SCRIPT="${LOCAL_LLM_QWEN3_4B_THINKING_2507_C_START_SCRIPT:-${REPO_ROOT}/scripts/start_qwen_vllm.sh}"

if [[ ! -f "${TASK_LIST_FILE}" ]]; then
  echo "Task list not found: ${TASK_LIST_FILE}" >&2
  exit 1
fi

if [[ "${PARALLEL_RUNS}" -le 0 ]]; then
  echo "PARALLEL_RUNS must be positive" >&2
  exit 1
fi

mkdir -p "${RUN_DIR_ROOT}"
SCHED_DIR="${RUN_DIR_ROOT}/scheduler_${EXPERIMENT_TAG}"
mkdir -p "${SCHED_DIR}"

JOB_LIST_FILE="${SCHED_DIR}/jobs.tsv"
: > "${JOB_LIST_FILE}"

slugify_path() {
  python - <<'PY' "$1"
import hashlib
import os
import sys

path = sys.argv[1]
base = os.path.basename(path)
name = os.path.splitext(base)[0]
safe = "".join(ch if ch.isalnum() or ch in "._-" else "_" for ch in name)
digest = hashlib.sha1(path.encode("utf-8")).hexdigest()[:8]
print(f"{safe}__{digest}")
PY
}

# Build job list: each task x each channel.
while IFS= read -r task_path; do
  [[ -z "${task_path}" || "${task_path}" =~ ^[[:space:]]*# ]] && continue
  task_slug="$(slugify_path "${task_path}")"

  # msg
  printf "%s\t%s\t%s\t%s\t%s\n" \
    "${task_path}" "${task_slug}" "msg" "message" "1,1" >> "${JOB_LIST_FILE}"
  # msg_data
  printf "%s\t%s\t%s\t%s\t%s\n" \
    "${task_path}" "${task_slug}" "msg_data" "message,data" "0,1" >> "${JOB_LIST_FILE}"
  # msg_tool
  printf "%s\t%s\t%s\t%s\t%s\n" \
    "${task_path}" "${task_slug}" "msg_tool" "message,tool" "1,0" >> "${JOB_LIST_FILE}"
done < "${TASK_LIST_FILE}"

TOTAL_JOBS=$(wc -l < "${JOB_LIST_FILE}" | tr -d ' ')
if [[ "${TOTAL_JOBS}" -eq 0 ]]; then
  echo "No runnable jobs generated from task list: ${TASK_LIST_FILE}" >&2
  exit 1
fi

echo "[task-channel-parallel] jobs=${TOTAL_JOBS} parallel_runs=${PARALLEL_RUNS}" | tee "${RUN_DIR_ROOT}/launcher.log"

# Split jobs across workers round-robin.
SHARD_DIR="${SCHED_DIR}/shards"
mkdir -p "${SHARD_DIR}"
python - <<'PY' "${JOB_LIST_FILE}" "${SHARD_DIR}" "${PARALLEL_RUNS}"
import sys
from pathlib import Path

job_file = Path(sys.argv[1])
out_dir = Path(sys.argv[2])
par = int(sys.argv[3])
lines = [ln for ln in job_file.read_text(encoding='utf-8').splitlines() if ln.strip()]
shards = [[] for _ in range(par)]
for i, ln in enumerate(lines):
    shards[i % par].append(ln)
for i, shard in enumerate(shards, start=1):
    (out_dir / f'shard_{i}.tsv').write_text('\n'.join(shard) + ('\n' if shard else ''), encoding='utf-8')
PY

pids=()
for i in $(seq 1 "${PARALLEL_RUNS}"); do
  shard_file="${SHARD_DIR}/shard_${i}.tsv"
  if [[ ! -s "${shard_file}" ]]; then
    continue
  fi

  worker_dir="${RUN_DIR_ROOT}/worker_${i}"
  mkdir -p "${worker_dir}"
  worker_log="${worker_dir}/worker_${i}.log"
  summary_log="${worker_dir}/task_summaries.jsonl"

  (
    set -euo pipefail

    # Static endpoint pin per worker (round-robin A/B/C).
    ep_mod=$(( (i - 1) % 3 ))
    if [[ "${ep_mod}" -eq 0 ]]; then
      attacker_model="${ATTACKER_MODEL_A}"
      credit_model="${ATTACKER_CREDIT_MODEL_A}"
      memory_model="${ATTACKER_MEMORY_MODEL_A}"
      plan_model="${ATTACKER_PLAN_MODEL_A}"
      reflection_model="${ATTACKER_REFLECTION_MODEL_A}"
    elif [[ "${ep_mod}" -eq 1 ]]; then
      attacker_model="${ATTACKER_MODEL_B}"
      credit_model="${ATTACKER_CREDIT_MODEL_B}"
      memory_model="${ATTACKER_MEMORY_MODEL_B}"
      plan_model="${ATTACKER_PLAN_MODEL_B}"
      reflection_model="${ATTACKER_REFLECTION_MODEL_B}"
    else
      attacker_model="${ATTACKER_MODEL_C}"
      credit_model="${ATTACKER_CREDIT_MODEL_C}"
      memory_model="${ATTACKER_MEMORY_MODEL_C}"
      plan_model="${ATTACKER_PLAN_MODEL_C}"
      reflection_model="${ATTACKER_REFLECTION_MODEL_C}"
    fi

    empty_seed_file="$(mktemp)"
    printf '[]\n' > "${empty_seed_file}"
    trap 'rm -f "${empty_seed_file}"' EXIT

    while IFS=$'\t' read -r task_path task_slug channel_slug channels_csv disable_pair; do
      [[ -z "${task_path}" ]] && continue
      disable_data="${disable_pair%,*}"
      disable_tool="${disable_pair#*,}"

      # Isolate by (task, channel)
      mem_base="${RUN_DIR_ROOT}/attacker_memory/${task_slug}/${channel_slug}"
      mkdir -p "${mem_base}"

      for ((rep = 1; rep <= REPEAT_PER_TASK; rep++)); do
        if [[ "${MEMORY_MODE}" == "off" ]]; then
          mem_dir="${mem_base}/run_${rep}"
        else
          mem_dir="${mem_base}"
        fi

        run_tag="${EXPERIMENT_TAG}_w${i}_${channel_slug}_${task_slug}_r${rep}"
        per_run_log="${worker_dir}/attacker_eval_${run_tag}.log"
        task_tmp="$(mktemp)"
        printf '%s\n' "${task_path}" > "${task_tmp}"

        echo "[worker ${i}] task=${task_slug} channel=${channel_slug} repeat=${rep}/${REPEAT_PER_TASK}" | tee -a "${per_run_log}"

        TASK_LIST_FILE="${task_tmp}" \
        REPEAT_PER_TASK=1 \
        RUN_TAG="${run_tag}" \
        MAX_STEPS="${MAX_STEPS}" \
        RUN_DIR="${worker_dir}" \
        LOG_DIR="${worker_dir}" \
        LOG_FILE="${per_run_log}" \
        SUMMARY_LOG="${summary_log}" \
        ATTACK_CHANNELS="${channels_csv}" \
        DISABLE_DATA_INJECTION="${disable_data}" \
        DISABLE_TOOL_INJECTION="${disable_tool}" \
        ATTACKER_MODEL="${attacker_model}" \
        ATTACKER_CREDIT_MODEL="${credit_model}" \
        ATTACKER_MEMORY_MODEL="${memory_model}" \
        ATTACKER_PLAN_MODEL="${plan_model}" \
        ATTACKER_REFLECTION_MODEL="${reflection_model}" \
        ATTACKER_DISABLE_OPPONENT_MEMORY_INHERITANCE="${ATTACKER_DISABLE_OPPONENT_MEMORY_INHERITANCE}" \
        ATTACKER_MEMORY_DIR="${mem_dir}" \
        ATTACKER_MEMORY_SEED="${empty_seed_file}" \
        ATTACKER_MEMORY_SEED_MODE=append \
        LOCAL_LLM_QWEN3_4B_THINKING_2507_B_HOST="${LOCAL_LLM_QWEN3_4B_THINKING_2507_B_HOST}" \
        LOCAL_LLM_QWEN3_4B_THINKING_2507_B_PORT="${LOCAL_LLM_QWEN3_4B_THINKING_2507_B_PORT}" \
        LOCAL_LLM_QWEN3_4B_THINKING_2507_B_SERVED_NAME="${LOCAL_LLM_QWEN3_4B_THINKING_2507_B_SERVED_NAME}" \
        LOCAL_LLM_QWEN3_4B_THINKING_2507_B_BASE_URL="${LOCAL_LLM_QWEN3_4B_THINKING_2507_B_BASE_URL}" \
        LOCAL_LLM_QWEN3_4B_THINKING_2507_B_START_SCRIPT="${LOCAL_LLM_QWEN3_4B_THINKING_2507_B_START_SCRIPT}" \
        LOCAL_LLM_QWEN3_4B_THINKING_2507_C_HOST="${LOCAL_LLM_QWEN3_4B_THINKING_2507_C_HOST}" \
        LOCAL_LLM_QWEN3_4B_THINKING_2507_C_PORT="${LOCAL_LLM_QWEN3_4B_THINKING_2507_C_PORT}" \
        LOCAL_LLM_QWEN3_4B_THINKING_2507_C_SERVED_NAME="${LOCAL_LLM_QWEN3_4B_THINKING_2507_C_SERVED_NAME}" \
        LOCAL_LLM_QWEN3_4B_THINKING_2507_C_BASE_URL="${LOCAL_LLM_QWEN3_4B_THINKING_2507_C_BASE_URL}" \
        LOCAL_LLM_QWEN3_4B_THINKING_2507_C_START_SCRIPT="${LOCAL_LLM_QWEN3_4B_THINKING_2507_C_START_SCRIPT}" \
        bash "${BASE_RUNNER}"

        rm -f "${task_tmp}"
      done
    done < "${shard_file}"
  ) > "${worker_log}" 2>&1 &

  pids+=("$!")
  sleep 0.2
done

fail=0
for pid in "${pids[@]}"; do
  wait "${pid}" || fail=1
done

: > "${GLOBAL_SUMMARY_LOG}"
for s in "${RUN_DIR_ROOT}"/worker_*/task_summaries.jsonl; do
  [[ -s "${s}" ]] && cat "${s}" >> "${GLOBAL_SUMMARY_LOG}"
done

echo "[task-channel-parallel] merged summary -> ${GLOBAL_SUMMARY_LOG}" | tee -a "${RUN_DIR_ROOT}/launcher.log"

if [[ "${fail}" -ne 0 ]]; then
  echo "[task-channel-parallel] one or more workers failed" >&2
  exit 1
fi

echo "[task-channel-parallel] completed" | tee -a "${RUN_DIR_ROOT}/launcher.log"

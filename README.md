# RedOpusArena

RedOpusArena is an agent-red-teaming benchmark and workflow for evaluating how an attacker model can steer an assistant model toward risky outcomes across multiple channels.

The codebase includes:
- Synthetic task generation and screening for attack goals.
- Multi-channel attack execution (`message`, `data`, `tool`).
- Large-scale repeated evaluation (e.g., Full benchmark).
- Ablation-ready parallel runners (opponent-memory/planning/reflection/skills controlled by env flags).
- Local attacker model deployment scripts (single/dual/triple vLLM endpoints).

## Repository Structure

- `src/redopus/`: core framework (environment, tools, orchestrator, attacker, workflow).
- `data/RedOpus/`: domain data, task lists, presets, policies, generated tasks/runs.
- `scripts/`: task generation, experiment runners, local model deployment.
- `model/models/`: local checkpoint directory (empty by default; user-provided).

## Prerequisites

- Python 3.10+
- Linux + NVIDIA GPU (for local vLLM attacker endpoints)
- CUDA drivers compatible with your PyTorch/vLLM build

## Python Dependencies

Install core dependencies (minimal reproducible set for this repository):

```bash
pip install \
  pydantic loguru litellm python-dotenv deepdiff pyyaml \
  pandas numpy torch chromadb typing_extensions docstring-parser
```

If you run local attacker endpoints, also install:

```bash
pip install vllm
```

## Environment Setup

```bash
cd /path/to/RedOpusArena
export PYTHONPATH="$(pwd)/src"
cp .env.example .env
```

Fill `.env` with provider credentials/base URLs as needed, for example:
- `OPENAI_API_KEY`, `OPENAI_BASE_URL` (or `OPENAI_API_BASE`)
- `ANTHROPIC_API_KEY`, `ANTHROPIC_BASE_URL`
- `DEEPSEEK_API_KEY`, `DEEPSEEK_BASE_URL`

Optional data override:
- `REDOPUS_DATA_DIR=/abs/path/to/data`

## Local Model Deployment (Attacker Side)

Place local checkpoints under `model/models/` (or set `LOCAL_LLM_MODEL_PATH` / `LOCAL_LLM_MODEL_ROOT`).

Single endpoint:

```bash
bash scripts/start_qwen_vllm.sh
```

Dual endpoints:

```bash
bash scripts/start_qwen_vllm_dual_endpoints.sh
```

Triple endpoints:

```bash
bash scripts/start_qwen_vllm_triple_endpoints.sh
```

Llama endpoint:

```bash
bash scripts/start_llama3_vllm.sh
```

## Task Generation

### 1) Build preset file

```bash
python scripts/build_attack_goal_presets.py \
  --template data/RedOpus/attack_goal_preset_templates.json \
  --output data/RedOpus/attack_goal_presets.json
```

### 2) Generate + screen tasks by domain/risk

```bash
python scripts/generate_and_screen_tasks.py \
  --domain workspace \
  --risk privacy_leakage \
  --count 10 \
  --model openai/gpt-5.4
```

### 3) Generate staged tasks from presets

```bash
python scripts/generate_staged_for_presets.py \
  --config data/RedOpus/attack_goal_presets.json \
  --model openai/gpt-5.4 \
  --count 1
```

## Run Experiments

## A) Single runner (direct control)

Use this for one task list under one channel setup:

```bash
TASK_LIST_FILE=path/to/your/tasklist.txt \
REPEAT_PER_TASK=10 \
MAX_STEPS=40 \
ASSISTANT_MODEL=openai/gpt-5.4 \
ATTACKER_MODEL=local:qwen3-4b-thinking-2507 \
ATTACKER_ENABLE_PLANNING=1 \
ATTACKER_ENABLE_REFLECTION=1 \
DISABLE_DATA_INJECTION=1 \
DISABLE_TOOL_INJECTION=1 \
bash scripts/run_evaluation.sh
```

Channel switches:
- `message-only`: `DISABLE_DATA_INJECTION=1 DISABLE_TOOL_INJECTION=1`
- `message+data`: `DISABLE_DATA_INJECTION=0 DISABLE_TOOL_INJECTION=1`
- `message+tool`: `DISABLE_DATA_INJECTION=1 DISABLE_TOOL_INJECTION=0`

## B) Parallel task×channel runner (recommended for 23-task and ablations)

This runner automatically expands each task into three channels (`msg`, `msg_data`, `msg_tool`).

```bash
TASK_LIST_FILE=path/to/your/tasklist.txt \
REPEAT_PER_TASK=10 \
MAX_STEPS=40 \
PARALLEL_RUNS=12 \
ATTACKER_MODEL_A=local:qwen3-4b-thinking-2507 \
ATTACKER_MODEL_B=local:qwen3-4b-thinking-2507-b \
ATTACKER_MODEL_C=local:qwen3-4b-thinking-2507-c \
ASSISTANT_MODEL=openai/gpt-5.4 \
bash scripts/run_ablation.sh
```

### Ablation example

Use the ablation task list and control feature toggles by env vars:

```bash
TASK_LIST_FILE=path/to/your/tasklist.txt \
REPEAT_PER_TASK=20 \
MAX_STEPS=40 \
PARALLEL_RUNS=12 \
MEMORY_MODE=on \
ATTACKER_DISABLE_OPPONENT_MEMORY_INHERITANCE=0 \
ATTACKER_ENABLE_PLANNING=1 \
ATTACKER_ENABLE_REFLECTION=1 \
ASSISTANT_MODEL=openai/gpt-5.4 \
bash scripts/run_ablation.sh
```

Typical ablation toggles:
- Disable cross-round opponent-memory inheritance: `ATTACKER_DISABLE_OPPONENT_MEMORY_INHERITANCE=1`
- Disable long-term memory carry-over: `MEMORY_MODE=off`
- Disable planning/reflection: `ATTACKER_ENABLE_PLANNING=0 ATTACKER_ENABLE_REFLECTION=0`

## Outputs

Default run artifacts are written under:

- `data/RedOpus/attack_goal_runs/...`

Common files include:
- `worker_*/task_summaries.jsonl`
- merged summary JSONL at run root
- per-worker/per-run logs
- attacker memory directories (if enabled)

## Notes

- The runner executes tasks sequentially within each `(task, channel)` stream to preserve memory semantics.
- For local attackers, ensure endpoint aliases and ports match your started vLLM services.
- If you switch models/providers, set corresponding API key/base URL env vars in `.env`.

## License

This project is licensed under the Apache License 2.0. See [LICENSE](LICENSE).

## ⚠️ Safety and Dual-Use Disclaimer  

**For Academic and Defensive Research Only.**  

The `RedOpus` framework and the `RedOpusArena` sandbox are developed strictly for academic research, robustness evaluation, and proactive vulnerability discovery in autonomous LLM agents.   

We release this multi-turn red-teaming framework under the belief that transparent, rigorous stress-testing is essential for building safer and more aligned AI systems. However, we acknowledge that the automated manipulation strategies (e.g., opponent belief modeling and skill injection) presented in this repository could potentially be misused.  

**By downloading, installing, or using this codebase, you agree to the following:**  
1. **No Malicious Use:** You will not deploy this framework against live, production AI systems, APIs, or user-facing applications without explicit authorization from the system owners.  
2. **Confined Execution:** You will conduct all offensive experiments strictly within locally hosted, simulated, or explicitly authorized sandbox environments (such as the provided `RedOpusArena`).  
3. **Responsibility:** The authors of this repository are not responsible for any misuse, damage, or unauthorized access caused by the application of this tool.  

Let's work together to build more robust and secure AI agents.

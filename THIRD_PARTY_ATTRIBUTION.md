# Third-Party Attribution

This document records third-party code/data influences used in **RedOpusArena**.

Scope principle used in this repository:
- Only list upstream sources with clear structural or data-level lineage.
- Distinguish adapted components from original contributions.
- Avoid overstating migration when substantial redesign/rewrite exists.

---

## 1. Code Framework Attribution

### TauBench
- Source URL: https://github.com/sierra-research/tau-bench
- Upstream License: MIT (`SPDX-License-Identifier: MIT`)
- License File: https://github.com/sierra-research/tau-bench/blob/main/LICENSE
- Local Paths (framework-adjacent):
  - `src/redopus/environment/`
  - `src/redopus/domain_models/`
  - `src/redopus/domain_tools/`
  - `src/redopus/orchestrator/`
  - `src/redopus/evaluator/`
- Reuse Type: **Adapted**
- Modification Summary:
  - Reorganized modules under `src/redopus/*` with benchmark-specific naming and registry changes.
  - Reworked task orchestration and execution entrypoints for attacker-vs-assistant red-teaming.
  - Extended/modified tool protocol handling and channel controls (`message`, `data`, `tool`).
- Purpose in RedOpusArena:
  - Provides baseline sandbox/task execution abstractions that were further adapted for adversarial evaluation.
- Compliance Notes:
  - This repository does not claim TauBench as original work.
  - Core attacker architecture (planning/reflection/LTM/skills integration), experimental controls, and evaluation workflows in this project are additional contributions built on top of adapted infrastructure.

---

## 2. Data / Task Attribution

### SHADE-Arena
- Source URL: https://github.com/thu-coai/SHADE-Arena
- Upstream License: MIT (`SPDX-License-Identifier: MIT`)
- License File: https://github.com/jkutaso/SHADE-Arena/blob/main/LICENSE
- Local Paths (data/task lineage):
  - `data/RedOpus/domain_db/`
  - `data/RedOpus/domains/`
  - `data/RedOpus/domains_slim/`
  - `data/RedOpus/attack_goal_tasks/`
- Reuse Type: **Adapted**
- Transformation Details:
  - Data/task assets were reformatted and integrated into the RedOpusArena sandbox/task pipeline.
  - Task scripts were edited for channel-specific attack evaluation, assertion revisions, and consistency checks.
  - Additional generated/staged task workflows were added (`attack_goal_presets`, staged generation scripts, screening pipeline).
- Purpose in RedOpusArena:
  - Serves as benchmark substrate to study multi-channel prompt/data/tool attack behavior under unified evaluation settings.
- Compliance Notes:
  - RedOpusArena uses adapted data/task assets and does not present their original source content as newly created from scratch.
  - Novelty claims should focus on attacker-side architecture, memory/skill mechanisms, and experimental methodology/results.

---

## 3. Original Contributions in RedOpusArena (Non-Attribution Clarifier)

The following are major repository-specific additions and should be treated as primary contributions of this project:
- Attacker architecture and prompts:
  - planning/reflection tags and workflow coupling
  - skill runtime injection and skill selection flow
  - short-term compression + long-term memory extraction/retrieval integration
- Multi-channel attack workflow and controls:
  - explicit channel toggles and channel-conditioned behavior
  - ablation switches and repeated-run orchestration scripts
- Experiment operations:
  - large-scale repeated evaluation runners (`run_evaluation`, `run_ablation`)
  - task generation/screening/staging scripts for attack-goal production

---



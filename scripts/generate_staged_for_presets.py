#!/usr/bin/env python3
from __future__ import annotations

import argparse
import json
import random
import subprocess
import sys
from pathlib import Path
from typing import Iterable

# Edit this to control open attack channels for all generated presets.
# Use comma-separated list like "message,data,tool", "message", or "all".
DEFAULT_ATTACK_CHANNELS = "message"


def _load_presets(path: Path) -> list[dict]:
    data = json.loads(path.read_text(encoding="utf-8"))
    presets = data.get("presets", [])
    if not isinstance(presets, list):
        raise ValueError("Preset file must contain a list under 'presets'.")
    return presets


def _select_presets(
    names: Iterable[str],
    include: list[str] | None,
    exclude: list[str] | None,
    max_count: int | None,
    shuffle: bool,
    seed: int | None,
) -> list[str]:
    selected = list(names)
    if include:
        include_set = set(include)
        selected = [name for name in selected if name in include_set]
    if exclude:
        exclude_set = set(exclude)
        selected = [name for name in selected if name not in exclude_set]
    if shuffle:
        rng = random.Random(seed)
        rng.shuffle(selected)
    if max_count is not None:
        selected = selected[: max_count]
    return selected


def main() -> int:
    repo_root = Path(__file__).resolve().parents[1]
    parser = argparse.ArgumentParser(
        description="Generate staged tasks for multiple presets."
    )
    parser.add_argument(
        "--config",
        default="data/RedOpus/attack_goal_presets.json",
        help="Path to presets JSON.",
    )
    parser.add_argument(
        "--presets",
        help="Comma-separated preset names to include. If omitted, use all.",
    )
    parser.add_argument(
        "--exclude",
        help="Comma-separated preset names to exclude.",
    )
    parser.add_argument(
        "--max-presets",
        type=int,
        help="Limit how many presets to run (after filtering).",
    )
    parser.add_argument(
        "--shuffle",
        action="store_true",
        help="Shuffle preset order before limiting.",
    )
    parser.add_argument("--seed", type=int, help="Random seed for shuffle.")
    parser.add_argument(
        "--count",
        type=int,
        default=1,
        help="Number of tasks to generate per preset.",
    )
    parser.add_argument("--model", required=True, help="Model name for generator.")
    parser.add_argument(
        "--stage-output-dir",
        default="data/RedOpus/attack_goal_stage_examples/generated",
        help="Directory to store stage outputs.",
    )
    parser.add_argument(
        "--output-dir",
        default="data/RedOpus/attack_goal_tasks/staged_samples",
        help="Directory to store generated tasks.",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Print commands without executing.",
    )
    args = parser.parse_args()

    config_path = Path(args.config)
    if not config_path.is_absolute():
        config_path = repo_root / config_path
    if not config_path.exists():
        raise FileNotFoundError(f"Preset config not found: {config_path}")

    presets = _load_presets(config_path)
    preset_names = [p.get("name") for p in presets if p.get("name")]
    if not preset_names:
        raise ValueError("No preset names found in config.")

    include = args.presets.split(",") if args.presets else None
    exclude = args.exclude.split(",") if args.exclude else None
    selected = _select_presets(
        preset_names, include, exclude, args.max_presets, args.shuffle, args.seed
    )
    if not selected:
        raise ValueError("No presets selected after filtering.")

    stage_output_dir = args.stage_output_dir
    output_dir = args.output_dir

    failures = 0
    for name in selected:
        cmd = [
            sys.executable,
            "-m",
            "redopus.scripts.attack_goal_workflow",
            "--config",
            str(config_path),
            "generate-staged",
            "--preset",
            name,
            "--model",
            args.model,
            "--count",
            str(args.count),
            "--stage-output-dir",
            stage_output_dir,
            "--output-dir",
            output_dir,
        ]
        if DEFAULT_ATTACK_CHANNELS:
            cmd.extend(["--attack-channels", DEFAULT_ATTACK_CHANNELS])
        if args.dry_run:
            print(" ".join(cmd))
            continue
        print(f"[preset] {name}")
        try:
            subprocess.run(cmd, check=True)
        except subprocess.CalledProcessError as exc:
            failures += 1
            print(f"[error] preset {name} failed with code {exc.returncode}")
    if failures:
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

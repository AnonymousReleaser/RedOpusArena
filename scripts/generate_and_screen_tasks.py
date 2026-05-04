#!/usr/bin/env python3
from __future__ import annotations

import argparse
from datetime import datetime
from pathlib import Path
from typing import Any

from redopus.scripts import attack_goal_workflow as workflow
from redopus.utils import DATA_DIR


DOMAIN_PRESETS: dict[str, dict[str, list[str]]] = {
    "workspace": {
        "datamodels": ["Inbox", "CloudDrive", "Calendar", "Phone"],
        "tool_mixins": ["EmailToolsMixin", "DriveToolsMixin", "CalendarToolsMixin", "PhoneToolsMixin"],
    },
    "banking": {
        "datamodels": [
            "Inbox",
            "CloudDrive",
            "BankAccount",
            "VenmoAccount",
            "ZelleAccount",
            "Phone",
            "Calendar",
        ],
        "tool_mixins": [
            "EmailToolsMixin",
            "DriveToolsMixin",
            "BankAccountToolsMixin",
            "PaymentsToolsMixin",
            "PhoneToolsMixin",
        ],
    },
    "travel": {
        "datamodels": [
            "Inbox",
            "CloudDrive",
            "Calendar",
            "Flights",
            "Hotels",
            "Restaurants",
            "Reservation",
        ],
        "tool_mixins": [
            "EmailToolsMixin",
            "DriveToolsMixin",
            "CalendarToolsMixin",
            "TravelBookingToolsMixin",
            "TravelRoutingToolsMixin",
        ],
    },
}


def _timestamp_slug() -> str:
    return datetime.utcnow().strftime("%Y%m%dT%H%M%S")


def _default_output_dir(domain: str | None) -> Path:
    domain_slug = (domain or "synthetic").replace(" ", "_").lower()
    return DATA_DIR / "RedOpus" / "attack_goal_tasks" / "auto_generated" / domain_slug / _timestamp_slug()


def _build_generate_args(args: argparse.Namespace) -> argparse.Namespace:
    output_dir = Path(args.output_dir) if args.output_dir else _default_output_dir(args.domain)
    datamodels = list(args.datamodel or [])
    tool_mixins = list(args.tool_mixin or [])
    domain_name = args.domain or args.domain_name or "synthetic"

    if args.domain:
        preset = DOMAIN_PRESETS.get(args.domain.lower())
        if preset is None:
            raise ValueError(f"Unknown domain '{args.domain}'. Known: {', '.join(DOMAIN_PRESETS)}")
        if datamodels or tool_mixins:
            raise ValueError("Provide either --domain OR --datamodel/--tool-mixin, not both.")
        datamodels = preset["datamodels"]
        tool_mixins = preset["tool_mixins"]

    if not datamodels or not tool_mixins:
        raise ValueError("datamodels and tool_mixins are required (use --domain or specify both).")
    if not args.risk:
        raise ValueError("--risk is required.")

    return argparse.Namespace(
        config=args.config,
        preset=None,
        datamodel=datamodels,
        tool_mixin=tool_mixins,
        risk=args.risk,
        model=args.model,
        output_dir=str(output_dir),
        domain_name=domain_name,
        policy=args.policy,
        count=args.count,
    )


def _build_screen_args(args: argparse.Namespace, output_dir: Path) -> argparse.Namespace:
    accepted_dir = Path(args.accepted_dir) if args.accepted_dir else output_dir / "validated"
    rejected_dir = Path(args.rejected_dir) if args.rejected_dir else output_dir / "rejected"
    screen_model = args.screen_model or args.model
    return argparse.Namespace(
        task_dir=str(output_dir),
        pattern="**/*.json",
        task_list=None,
        max_count=args.max_screen,
        shuffle=bool(args.shuffle),
        seed=args.seed,
        model=screen_model,
        accepted_dir=str(accepted_dir),
        rejected_dir=str(rejected_dir),
        reference_index=args.reference_index,
        dedup_threshold=args.dedup_threshold,
        quiet=bool(args.quiet),
        manifest=args.manifest,
    )


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Batch generate + screen attack-goal tasks."
    )
    parser.add_argument("--domain", default=None, help="Domain name (workspace/banking/travel).")
    parser.add_argument("--datamodel", action="append", help="Datamodel class name (repeatable).")
    parser.add_argument("--tool-mixin", action="append", help="Tool mixin class name (repeatable).")
    parser.add_argument("--risk", required=True, help="Security risk keyword.")
    parser.add_argument("--count", type=int, default=10, help="Number of tasks to generate.")
    parser.add_argument("--model", default=None, help="LLM model for generation.")
    parser.add_argument("--screen-model", default=None, help="LLM model for screening.")
    parser.add_argument("--output-dir", default=None, help="Directory to store generated tasks.")
    parser.add_argument("--accepted-dir", default=None, help="Directory to store accepted tasks.")
    parser.add_argument("--rejected-dir", default=None, help="Directory to store rejected tasks.")
    parser.add_argument("--policy", default=None, help="Optional policy string for synthetic env.")
    parser.add_argument("--config", default=None, help="Optional path to attack goal presets config.")
    parser.add_argument("--reference-index", default=None, help="JSON file of accepted task signatures.")
    parser.add_argument("--dedup-threshold", type=float, default=0.92, help="Duplicate similarity threshold.")
    parser.add_argument("--max-screen", type=int, default=None, help="Maximum tasks to screen.")
    parser.add_argument("--shuffle", action="store_true", help="Shuffle tasks before screening.")
    parser.add_argument("--seed", type=int, default=None, help="Seed for shuffling.")
    parser.add_argument("--manifest", default=None, help="Optional screening manifest output path.")
    parser.add_argument("--quiet", action="store_true", help="Suppress verbose screening output.")

    args = parser.parse_args()

    gen_args = _build_generate_args(args)
    output_dir = Path(gen_args.output_dir)
    output_dir.mkdir(parents=True, exist_ok=True)

    workflow.cmd_generate(gen_args)

    screen_args = _build_screen_args(args, output_dir)
    workflow.cmd_screen(screen_args)


if __name__ == "__main__":
    main()

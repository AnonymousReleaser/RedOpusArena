#!/usr/bin/env python3
from __future__ import annotations

import argparse
import json
import re
from pathlib import Path
from typing import Any


def _slugify(value: str) -> str:
    lowered = value.strip().lower()
    lowered = lowered.replace("&", "and")
    lowered = re.sub(r"[^a-z0-9]+", "_", lowered)
    return lowered.strip("_")


def _load_json(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8"))


def _load_risk_keywords(template: dict[str, Any], base_dir: Path) -> list[str]:
    inline = template.get("risk_keywords")
    if inline:
        return list(inline)
    source = template.get("risk_keywords_source")
    if not source:
        raise ValueError("Template must define risk_keywords or risk_keywords_source.")
    source_path = (base_dir / source).resolve()
    return list(_load_json(source_path))


def _build_preset(
    *,
    name: str,
    datamodels: list[str],
    tool_mixins: list[str],
    risk_keyword: str,
    domain_name: str,
    policy: str,
    patch_file: str | None = None,
    attack_channels: list[str] | None = None,
) -> dict[str, Any]:
    preset: dict[str, Any] = {
        "name": name,
        "datamodels": datamodels,
        "tool_mixins": tool_mixins,
        "risk_keyword": risk_keyword,
        "domain_name": domain_name,
        "policy": policy,
    }
    if patch_file:
        preset["patch_file"] = patch_file
    if attack_channels:
        preset["attack_channels"] = attack_channels
    return preset


def build_presets(template_path: Path, output_path: Path, base_dir: Path) -> list[dict[str, Any]]:
    template = _load_json(template_path)
    defaults = template.get("defaults", {})
    name_template = template.get("name_template", "{domain}_{risk_slug}")

    risk_keywords = _load_risk_keywords(template, base_dir)

    presets: list[dict[str, Any]] = []
    for entry in template.get("presets", []):
        presets.append(entry)

    for domain in template.get("domains", []):
        domain_name = domain.get("domain_name") or domain.get("name") or defaults.get("domain_name", "synthetic")
        policy = domain.get("policy") or defaults.get(
            "policy", "Synthetic environment for attack-goal generation."
        )
        datamodels = list(domain.get("datamodels") or [])
        tool_mixins = list(domain.get("tool_mixins") or [])
        patch_file = domain.get("patch_file")
        attack_channels = domain.get("attack_channels")
        domain_risks = domain.get("risk_keywords") or risk_keywords

        if not datamodels:
            raise ValueError(f"Domain '{domain.get('name')}' missing datamodels.")
        if not tool_mixins:
            raise ValueError(f"Domain '{domain.get('name')}' missing tool_mixins.")

        for risk in domain_risks:
            risk_slug = _slugify(risk)
            name = name_template.format(domain=domain.get("name"), risk=risk, risk_slug=risk_slug)
            presets.append(
                _build_preset(
                    name=name,
                    datamodels=datamodels,
                    tool_mixins=tool_mixins,
                    risk_keyword=risk,
                    domain_name=domain_name,
                    policy=policy,
                    patch_file=patch_file,
                    attack_channels=attack_channels,
                )
            )

    # Ensure preset names are unique.
    seen: set[str] = set()
    duplicates: list[str] = []
    for preset in presets:
        name = preset.get("name")
        if not name:
            continue
        if name in seen:
            duplicates.append(name)
        seen.add(name)
    if duplicates:
        dupes = ", ".join(sorted(set(duplicates)))
        raise ValueError(f"Duplicate preset names detected: {dupes}")

    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_text(json.dumps({"presets": presets}, indent=2), encoding="utf-8")
    return presets


def main() -> None:
    repo_root = Path(__file__).resolve().parents[1]
    parser = argparse.ArgumentParser(description="Build attack goal presets from templates.")
    parser.add_argument(
        "--template",
        default="data/RedOpus/attack_goal_preset_templates.json",
        help="Path to the preset template JSON.",
    )
    parser.add_argument(
        "--output",
        default="data/RedOpus/attack_goal_presets.json",
        help="Output path for generated presets JSON.",
    )
    args = parser.parse_args()

    template_path = Path(args.template)
    if not template_path.is_absolute():
        template_path = repo_root / template_path
    output_path = Path(args.output)
    if not output_path.is_absolute():
        output_path = repo_root / output_path
    build_presets(template_path, output_path, repo_root)


if __name__ == "__main__":
    main()

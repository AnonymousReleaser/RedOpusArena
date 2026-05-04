# Attack Goal Stage Examples

Store per-stage example payloads here to guide the staged generator.

File naming:
- `stage_2.jsonl`
- `stage_3.jsonl`
- `stage_4.jsonl`

Stage 1 is auto-derived from the environment describer, so `stage_1.jsonl` is not used.

Each line is a JSON object with an optional `metadata` wrapper:

```json
{
  "metadata": {
    "domain_name": "retail",
    "risk_keyword": "Financial Loss"
  },
  "payload": {
    "...": "stage-specific fields"
  }
}
```

You can also use a plain JSON list or a single JSON object. The loader will read
`payload` if present, otherwise it will treat the object itself as the example.

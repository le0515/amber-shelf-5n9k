# Reviewer Guide — `slide-template-adapter` (`v1.0.0`)

1. **Master & Layout Preservation** (`scripts/ppt_engine.py`): Inspects target `.pptx` slide layouts & placeholders via `init`, maps slides natively via `build`, and preserves theme styling/footers.
2. **Fidelity & Overflow Guardrails**: Enforces slide-count targets, readability density caps, real `/input/` figures, verbatim metrics, and `snap_quote_5level` source anchors.
3. **Verification**: Run `python3 tests/test_workflow.py` and `python3 benchmarks/run_ablation.py`.

# slide-template-adapter (v10.0.0)

Native academic PPTX template migration and format adapter with byte-locked master/layout/theme inheritance, aspect-ratio scaling, WCAG contrast adaptation, and OOXML/render verification.

## Quick Start

```bash
python3 -B examples/minimal-demo/run_demo.py
python3 -B -m unittest discover -s tests -v
```

## Components
- `SKILL.md`: Agent routing guide and 3-step CLI workflow.
- `scripts/template_migrate.py`: Template/source inspector, lossless cross-aspect migration, WCAG contrast guard, autofit stripping, and template byte-locking.
- `scripts/adapt_qa.py`: Independent template integrity, content preservation, chart-xlsx sync, and non-blocking PDF render QA.
- `scripts/adapt_cli.py`: `inspect`, `adapt`, `verify` CLI driver with contract-aware output routing.
- `tests/`: 5 unit test suites covering aspect migration, template byte-identity, dark-theme WCAG contrast, native table/chart/notes inheritance, and strict/open contracts.

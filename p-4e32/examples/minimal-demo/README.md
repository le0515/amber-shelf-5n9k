# Minimal Demo (Illustrative Synthetic Example)

Run the synthetic 3-slide revision demo (example only, not a competition case):

```bash
python3 -B examples/minimal-demo/run_demo.py
```

Verifies synchronized revision of Slide 2 text, table, chart XML + embedded `.xlsx`, and speaker notes while keeping Slides 1 and 3 byte-identical (XML SHA-256 zero-drift).

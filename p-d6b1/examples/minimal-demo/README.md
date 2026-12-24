# Minimal Demo (Illustrative Synthetic Example)

Run the end-to-end synthetic example (marked as example only, not a formal competition case):

```bash
python3 -B examples/minimal-demo/run_demo.py
```

Verifies:
1. True zero (`0`) preserved in Arm A while sentinel `-999` and `eligible=0` rows are excluded.
2. Independent recomputation via `scripts/verify_recompute.py` matches reported values with zero drift.
3. Dynamic `result.json` finalization computes `all_present` from disk.

# Minimal Demo — Scientific Data Cleaning

Synthetic published aggregate table (`published_aggregate.csv`) paired with `data-dictionary.md` and `sample-case.json` covering all 5 cleaning categories:
- Encoding/text faults: mojibake `Âµg/mL` and full-width `６．９`
- Unit normalization: `mg/L`, `µg/mL` (1:1), and `ug/L` (`x0.001`) -> `mg/L`
- Missing-value & true-zero separation: true `0` (`S-003`), `-999` sentinel (`S-004`), `<LOD` (`S-005`), `ND` (`S-006`) — zero imputation
- Near-duplicate primary key: `S-001` vs `s 001` consolidated retaining most complete row
- Physical outlier flagging: `pH = 16.8` (`S-006`) flagged in `ph_qc_flag` without silent deletion

Note: All files here are synthetic examples for demonstration and unit testing only, not formal evaluation cases.

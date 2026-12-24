# SVG Series Unification Rules & Spec Schema

## 1. Five Color Roles (`palette`)
- `outline`: Frame/border strokes (`id="outline"`, `*frame*`, `*border*`) and fallback neutral strokes.
- `primary`: Main object fill (`id="primary"` and primary chromatic shapes).
- `secondary`: Secondary/comparison object fill (`id="secondary"`).
- `accent`: Arrows, connectors (`id="accent"`, `*arrow*`, `*connector*`), and `<marker>` arrowheads.
- `text`: Uniform `<text>` / `<tspan>` ink fill (never dyed into saturated accent colors).

## 2. Protection Invariants
- `<defs><symbol>` internals are protected from global restyling so multi-layer icon assets stay intact.
- Scientific values and units (`n=...`, `mL`, `mg`, `°C`, `mW`, etc.) are audited verbatim from input to output.
- Movable labels (`tag*`, `label*`) are checked in accumulated nested `<g transform>` coordinates and shifted only when overlapping icons, shapes, peer labels, or frame boundaries.

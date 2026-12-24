# Edit Plan & Deck Creation Schema

## 1. Surgical Revision (`mode: "edit_existing"`)
- `starting_deck_rel`: Relative path to source `.pptx` inside `/input` (auto-detected if omitted).
- `output_pptx_name`: Target `.pptx` filename in `/app/output` (defaults to `output_contract` `.pptx` filename).
- `strip_autofit`: Boolean (default `true`); removes `<a:normAutofit>` and `<a:spAutoFit>` on edited slides.
- `patches`: Ordered list of slide-scoped operations:
  - `replace_text`: `{"op":"replace_text","slide":2,"old":"...","new":"...","shape_id":null,"shape_name":null,"max_count":0,"include_tables":false}`
  - `set_table_cell`: `{"op":"set_table_cell","slide":2,"table_index":0,"row":1,"col":2,"text":"..."}` (or `"old"`/`"new"`)
  - `update_chart`: `{"op":"update_chart","slide":3,"chart_index":0,"title":null,"categories":["A","B"],"series":[{"series_index":0,"name":"S1","values":[1.0,2.0]}]}`
  - `replace_notes`: `{"op":"replace_notes","slide":2,"old":"...","new":"..."}`
  - `set_notes`: `{"op":"set_notes","slide":2,"text":"..."}`
- Optional structural ops: `delete_slides` (1-indexed list), `reorder_slides` (1-indexed permutation).

## 2. Clean Generation (`mode: "create_new"`)
- `template_rel`: Optional `.pptx` template under `/input`.
- `slides`: List of slide specs with `layout_index`, `title`, `bullets`, optional `table` (`headers`, `rows`), optional `chart` (`type`, `categories`, `series`), and `speaker_notes`.

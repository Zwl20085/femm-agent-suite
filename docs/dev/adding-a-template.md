# Adding a parametric template

For an agent that is about to add or change a template. Offline tests need no FEMM. Live checks need FEMM 5.

## When a template is the right tool

- Use a template for a model family: one builder, a parameter schema, geometry checks that refuse bad input before FEMM runs, and an analytic `estimate` to compare with.
- A registered template appears in `femm_template_list`, `femm_template_describe` and `femm_template_build`, in the Studio and in `docs/templates/`.
- Draw by hand (skill `femm-geometry`) when the model is a one-off or has no parameters worth exposing.
- `benchmarks.BUILDERS` is an older registry that serves `femm_build_benchmark`. A new template does not go there: `tests/test_templates.py` asserts it holds exactly `ccore`, `coilgun`, `spm`, `round_wire`.

## Checklist

1. **Schema.** Add `_register(Template(name, family, title, description, units, params, builder, check, aliases, returns))` in the registry section of `src/femm_agent/templates.py`. `units` is `"millimeters"` or `"inches"`.
   - `Param(name, type, unit, default, description, group, min, max, exclusive_min, choices, nullable)`. `type` is one of `TYPES` (`float`, `int`, `str`, `choice`, `bool`). `group` is one of `GROUPS`.
   - `unit` is `mm`, `in`, `deg`, `A`, `Hz`, `MS/m`, `1` (counts and dimensionless) or `-` (names, choices, flags). Lengths use the template's problem unit.
   - `_register` asserts unique names, a valid type and group, a non-empty unit and description, and a `max` on every `int`. Use `MAX_COUNT` (1000) for counts and `MAX_TURNS` for turns.
   - Reuse `_len`, `_mesh`, `PRECISION`, `SMARTMESH`, `STEEL`, `MAGNET`, `DEPTH`, `_slots`, `_poles`, `_WINDING`. For pole counts add `aliases=POLES_ALIAS` so `pole_pairs` is accepted.
   - The builder's keyword defaults must equal the `Param` defaults (`test_spec_defaults_match_the_builder_signature`). `poles` is the exception: the builder takes `poles=None` and the test compares its result.
   - `validate` fills defaults as written, without `_coerce`. `test_schema_is_complete_and_defaults_validate` asserts that `validate(name, {})` returns the defaults and that they pass `check`.
   - `str` parameters pass `_checked_name` automatically: printable characters, no quotes or backslashes, at most `MAX_NAME_LEN` (100). `tests/test_security.py` runs over every `str` parameter in the registry.
2. **Pure geometry checks.** In the builder module write `<name>_checks(...) -> list[(message, hint)]` with no FEMM calls. In `templates.py` write `_check_<name>(p)` and pass it as `check=`.
   - `validate` runs it after per-parameter coercion and joins all messages into one `TemplateInputError`. The hint is the first non-empty one.
   - Put cheap checks first and `winding.design` last. Reuse `_material_ok`, `_linear_or_library`, `_winding_checks`, `templates_pm.stator_checks` and `MIN_FEATURE` (0.2 mm).
   - The builder repeats the check and raises `templates_pm.GeometryError` (`tool_input = True`, has `hint`).
3. **Open boundary.** If the builder calls `mi_makeABC`, write `<name>_abc_extent(...)` (farthest drawn point or air label from the boundary centre) and add `templates_devices.abc_problem(p["abc_radius"], extent)` to the check. An explicit radius must exceed `ABC_MARGIN` (1.1) times the extent. `None` means 3 times the model size. Without this the outside air label falls outside the circle and meshing stops with "a region has no material assigned". `round_wire` uses its own 1.01 rule.
4. **Builder.** `build_<name>(link, path, *, ...) -> dict` in `templates_pm.py`, `templates_devices.py`, `templates_induction.py` or a new module imported by `templates.py`.
   - Sequence used by the device builders: `newdocument`, `mi_probdef`, `mi_getmaterial` for `Air` and `Copper`, steel through `benchmarks._material` (accepts `linear:<mu_r>`), circuits, geometry, labels through `benchmarks._label`, `mi_makeABC`, `benchmarks._save`, then the estimate.
   - `_Sketch` (devices) draws shared edges once. `benchmarks._draw_slotted_stator` draws parallel-slot stators.
   - Group numbers in use: rotor 1, stator iron 2, coils 3, rotate-and-remesh air ring 10, induction bars 4; `ccore`, `inductor_ei` and `solenoid`: moving or upper part 1.
   - `templates.build` calls `validate`, then the builder, then adds `template`, `family`, `parameters` and `mesh_estimate` to the metadata.
   - `mesh_estimate` replays the builder into `mesh_estimate._Recorder`, which understands `mi_addnode`, `mi_addsegment`, `mi_addarc`, `mi_drawline`, `mi_drawrectangle`, `mi_addblocklabel` / `mi_selectlabel` / `mi_setblockprop`, `mi_makeABC`, `mi_smartmesh` and `mi_probdef`. A builder that draws with anything else (`mi_copyrotate`, `mi_mirror`, `mi_moverotate`, DXF import) is estimated without those parts: teach the recorder the command, and add the new template's default and one extreme case, measured with `mo_numelements`, to `MEASURED` in `tests/test_mesh_estimate.py`.
5. **Metadata.** Return the keys in the table below. Offers depend on keys, never on the template name.
6. **Estimate.** Put analytic references in `meta["estimate"]` with `notes` and `tolerance` = `{key: fraction}`.
   - The Studio grades a row PASS / CHECK / FAIL only when `tolerance[key]` exists. Without it the row is `INFO` (FEM, estimate, ratio).
   - The Studio compares only keys in `offers.ESTIMATE_LINKS` (`psi_pm_peak_Wb`, `emf_peak_V_at_1000rpm`, `force_N`, `inductance_H`, `psi_phase_peak_Wb_at_s0`) and `gap_B_T` through `probe_gap_point`. Any other estimate key is never shown there. A new linked key needs an `ESTIMATE_LINKS` entry in `studio/offers.py`, which is a Studio change.
7. **Registration.** `_register` is the whole registration. Update by hand the places that list templates (see Pitfalls).
8. **Docs page.** Add `PAGES[name]` to `scripts/gen_template_docs.py` (`cases`, `experiments`, `validation`, `prompt`, `snippet_exp`; optional `gif`, `curve`, `extra`, `notes`, `snippet_import`). Run `python scripts/gen_template_docs.py` to write `docs/templates/<name>.md` and `README.md`; `--check` only compares.
   - `tests/test_template_docs.py` checks: a page, an index entry and a `PAGES` entry per template; committed pages equal the generated text; relative links and images resolve; the gallery stays within its size budget.
   - The page embeds `docs/images/gallery/<case>_geometry.png` and `<case>_field.png`. Add a row to `CASES` in `scripts/make_gallery.py` and run it with FEMM 5; it writes the images and `headlines.json`. Budgets: GIF 1.2 MB, PNG 250 kB, all 9 MB.
   - Each `validation` row is `(quantity, measured, criterion, source)`. Copy numbers from the named source only.
9. **Example.** `examples/templates/run_<name>.py`, modelled on `run_inductor_ei.py`: argparse, output under `examples/templates/out/<name>/`, `ipc.launch(port=ipc.pick_free_port(<unused 497xx>), cwd=...)`, `templates.build`, solve, `diagnostics.run`, one experiment, `link.close()` in `finally`. Add a row to `examples/README.md`. `tests/test_agent_docs.py` requires the template name in `examples/README.md` and in `.claude/skills/femm-machine-design/SKILL.md`.
10. **Offline tests.** In `tests/test_templates2.py` style:
    - `Rec` from `tests/test_templates.py` records `(name, args)` of every call and answers `""`. Build through it and assert metadata keys, label counts, `magdir`, turns and `rec.calls[-1] == ("mi_saveas", (path,))`. `_labels(rec)` gives `(x, y, setblockprop args)`.
    - Add rows to a `(name, params, fragment, hint_fragment)` table for each check; the tests assert the message fragment and the hint fragment (`tests/test_templates.py` also asserts `tool_input is True`).
    - Offers: extend `test_offers_for_the_new_templates_come_from_metadata_keys` in `tests/test_studio.py`.
    - Studio page and Output Data: a parameter `group` not yet used by any template needs a `GROUP_TAB` entry in `studio/static/js/groups.js` (`tests/test_studio_frontend.py` fails until it has one). `tests/test_studio_output_map.py` requires every template in `tests/fixtures/femm5_calc_summaries.json`: record it on FEMM 5 with `python tests/tools/record_femm5_summaries.py <dir> --only <name>`, and give any new summary key a rule in `studio/backends/femm5/calc_map.py`.
    - Registry-wide tests (schema, defaults, signature, string allow-list, Studio catalogue and live preview) pick the new template up without edits.
11. **Live test and facts.** Add a `@pytest.mark.live` test next to `tests/live/test_live_templates*.py` (module fixture `link` from `ipc.launch(femm_install, port=...)`). Record what it measured in `docs/femm5-facts.md` under a heading that names the version and the build (`06Oct2026`) and cites the test file. Mark anything not measured as unverified.

## Metadata keys and what they drive

| Key | Effect (`studio/offers.py` unless stated) |
|---|---|
| `rotate_groups` and `poles` | Rotating-machine branch: cogging (needs `slots`), back-EMF (needs `circuits`), animation. Groups passed to the experiments. |
| `circuits` (3 names) | Adds torque vs angle and `inductance_dq`. With `magnet` also `dq_map` and `efficiency_map`. |
| `rotor_method`, `air_gap_boundary` | Method is `rotor_method` if `rotate` or `age`, else `age` when `air_gap_boundary` is set, else `rotate`. `gap_boundary` is passed for `age`. |
| `air_gap_rotor_side` = `'outer'` | Experiments run with `gap_side='outer'`. |
| `torque_groups`, `center`, `drive`, `theta0_deg` | `torque_groups` (rotate method), `center`, and the dq drive dict (`circuits`, `poles`, `theta0_deg`). |
| `magnet`, `steel`, `parameters`, `turns_per_slot`, `estimate.psi_pm_peak_Wb` | `pm_drive_defaults`: default `i_max`, `v_dc` and iron loss for the dq / efficiency offers. |
| `slip_test` | Replaces the rotating branch: offers `torque_vs_slip`; the dict is the keyword set of `experiments_induction.torque_vs_slip`. |
| `rotor_angles_one_pitch` | With `slip_test`: adds the `average_positions` option. |
| `motion` = {`groups`, `direction`, `step`?, `steps`?} | Offers `force_vs_position`. Default step: `step`, else 0.25 of the group's smaller bounding-box side. |
| `groups` = {name: number} | Names the moving groups in the option labels only. |
| `inductance_test` | With `currents`: offers `inductance_vs_current`. `circuits` plus (`motion` or `inductance_test`): offers the `inductance` matrix. Test current from `inductance_test.current`, else `current`, else 1. |
| `units` | `mm` or `in` labels in the options. |
| `probe_gap_point` = [x, y] | `app.py` reads \|B\| there after the solve; compared with `estimate.gap_B_T`. |
| `health_not_applicable` = {rule: reason} | Passed to `diagnostics.run` by the Studio and in `reproduce.py`; `round_wire` sets it. |
| `estimate`, `tolerance` | See step 6. |
| `mesh_estimate`, `warnings` | Added by `templates.build` (`templates.mesh_check`); the Studio shows the warning under the form. |
| `path` | Removed from the metadata sent to the page. |

Branches are exclusive: `rotate_groups` and `poles`, else `slip_test`, else `motion` / `inductance_test`.

## Pitfalls

- A builder called directly skips `validate`. `templates.build` and the MCP tool always validate first.
- `GeometryError` is not a `TemplateInputError`. In Studio preview only `TemplateInputError` becomes a 400. A `GeometryError` from the builder is retried once, drops the preview engine and returns a 500 `preview build failed`. Make `check` catch everything the builder rejects.
- `Template.returns` is a free string. No test compares it with the keys the builder returns.
- Editing a `Param` description, `Template.description` or `returns` changes the generated pages. Re-run the generator or `test_committed_pages_match_the_registry` fails. Never edit `docs/templates/*.md` by hand.
- `test_relative_links_and_images_resolve` fails if the gallery images for the new page are missing. Only `.gif` and `.mp4` may be missing, and only in an unpacked sdist.
- Hand-kept lists with no count or name test: `README.md` ("ten parametric templates"), `.claude/skills/femm/SKILL.md` router row, `.claude/skills/femm/references/tool-map.md`, the `femm_template_list` docstring, the architecture block in `CLAUDE.md` and `AGENTS.md`.
- A `motion` without integer `groups`, or `groups` alone, gives no `force_vs_position` offer and no error.
- Tolerance keys that are not in `ESTIMATE_LINKS` (for example `gap_B1_peak_T`, `leakage_inductance_H`) are not graded by the Studio.

Run: `.venv\Scripts\python -m pytest tests/test_templates.py tests/test_templates2.py tests/test_template_docs.py tests/test_studio.py tests/test_security.py tests/test_agent_docs.py`.

# FEMM 4.2 -> FEMM 5 magnetic material names

The map used by `femm_material_search` and `femm_material_load(fallback_to_suggestion=True)`
(`femm_agent.materials`); entries whose target is missing from the installed `matlib.dat` are
dropped at load time. "Sintered NdFeB <n> MGOe" and "SmCo <n>" names are matched by pattern to the
nearest grade.

<!-- BEGIN GENERATED: fem42-renames (scripts/sync_agent_docs.py; edit the source, not this table) -->
| FEMM 4.2 name | FEMM 5 name | Note |
|---|---|---|
| `M-19 Steel` | `M-19 14 mil` | 61 B-H points, Sigma 1.923 MS/m, d_lam 0.3556 mm; `M-19` is the Metals Handbook DC curve (33 points, Sigma 2.03) |
| `M-15 Steel` | `M-15 14 mil` |  |
| `M-22 Steel` | `M-22 14 mil` | `M-22` (handbook curve) also exists |
| `M-27 Steel` | `M-27 14 mil` | `M-27` (handbook curve) also exists |
| `M-36 Steel` | `M-36 14 mil` |  |
| `M-43 Steel` | `M-43 18 mil` | `M-43 and M-36` also exists |
| `M-45 Steel` | `M-45 18 mil` |  |
| `M-47 Steel` | `M-47 18 mil` |  |
| `M-50 Steel` | `M-50` |  |
| `M-14 Steel` | `M-14` |  |
| `Pure Iron`, `Iron` | `ARMCO Pure Iron` | `Pure iron, annealed` is the Metals Handbook curve |
| `1006 Steel` | `1006 Steel (hot rolled)` |  |
| `1008 Steel` | `1008 Steel (hot rolled)` |  |
| `1010 Steel` | `1010 Steel (hot rolled)` | every 10xx / 1117 grade also has a `(1400°F)` annealed curve |
| `1018 Steel` | `1018 Steel (hot rolled)` |  |
| `1020 Steel` | `1020 Steel (hot rolled)` |  |
| `1030 Steel` | `1030 Steel (hot rolled)` |  |
| `1117 Steel` | `1117 Steel (hot rolled)` |  |
| `1004 Steel` | `1004 Steel (hot rolled)` |  |
| `416 Stainless Steel` | `416 stainless steel, annealed` |  |
| `Alnico 5` | `Cast Alnico 5 (LNG40)` | LNG37 and LNG44 variants exist |
| `Alnico 8` | `Cast Alnico 8 (LNGT38)` |  |
| `Ceramic 8` | `Ceramic 8A` | `Ceramic 8B` also exists |
| `Hiperco-50`, `Hiperco 50` | `CoFe 49Co-2V, magnetic anneal` |  |
| `Silicon Core Iron` | `3% Si strip, oriented` |  |
| `Air` | unchanged |  |
| `Copper` | unchanged |  |
| `Aluminum, 1100` | unchanged |  |
| `Aluminum, 6061-T6` | unchanged |  |
| `304 Stainless Steel` | unchanged |  |
| `316 Stainless Steel` | unchanged |  |
| `NdFeB 32 MGOe` | no entry; nearest `N33` (or `N30`) | No N32 grade in matlib. Embedded H_c 883310 A/m lies between N30 (836420) and N33 (878619); nearest library entry is N33 (or N30). Confirm before substituting. |
| `18 AWG` | unchanged | the other AWG and SWG wire gauges are unchanged too |

Source: `data/materials/name_index.json` (`fem42_legacy_map`, `fem42_favourites`, `fem42_legacy_notes`); `femm_agent.materials.legacy_map()` reads the same file.
<!-- END GENERATED: fem42-renames -->

Caveat (from the index): the 4.2 names come from the 4.2 library as remembered and were checked only
against example `.fem` files shipped with FEMM 5; the 4.2 library is not part of the install.

## Old models that embed their materials

A `.fem` written by FEMM 4.2 carries its materials inside the file, so opening it works even when
the name is no longer in the library (examples such as CoggingTorque.fem embed `M-19 Steel` and
`NdFeB 32 MGOe`). The names only fail when a script calls `mi_getmaterial` on them.
`femm_file_summary(path)` lists the embedded materials with their key values.

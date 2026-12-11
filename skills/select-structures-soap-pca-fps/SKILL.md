---
name: select-structures-soap-pca-fps
description: Select a structurally diverse subset of atomistic frames with smooth overlap of atomic positions (SOAP), principal component analysis (PCA), and farthest-point sampling (FPS). Use with ASE-readable candidate pools, including variable compositions and atom counts, when selections must be traceable to their source frames.
---

# Select diverse structures with SOAP, PCA and FPS

The selector combines coverage of local atomic environments with diversity across whole frames. Each selected structure has a source record and selection rank. Use the resulting subset to inspect structural coverage or to plan labeling calculations. Energies, force errors, thermodynamic weights and training eligibility require independent evidence.

## Run the selector

1. Prepare one or more ASE-readable files, such as extended XYZ, trajectory, POSCAR, or CIF files. All frames in a run must be fully periodic or all nonperiodic. Split mixed pools before selection.
2. Use the [runtime requirements](assets/requirements.txt) in the intended Python environment. From the skill directory, check imports and versions with the [dependency checker](scripts/check_dependencies.py).

   ```bash
   python scripts/check_dependencies.py
   ```

3. Run the [selector](scripts/run_selector.py) with a new output directory and the desired number of frames. This example uses the [default configuration](assets/default_config.yaml) and a budget of 20 frames.

   ```bash
   python scripts/run_selector.py --input structures.extxyz --output selection --budget 20
   ```

   Repeat `--input` for multiple files. Supply a YAML override with `--config`, or add `--metadata-jsonl` to attach one JSON object per input frame in combined input order. Configure coverage strata only for metadata fields present in the pool.
4. Verify that `workflow.complete` exists. Inspect `summary.json` for descriptor settings, PCA fallback reasons and counts. Read `selected_manifest.jsonl` for selected frames and `selection_decisions.jsonl` for decisions across the full input pool.

## How selection works

- The selector discovers elements across the entire pool and sorts them by atomic number. A configured species list freezes the feature order and must cover every observed species.
- DScribe computes local SOAP descriptors in bounded batches. Their mean raw power spectrum gives the outer-averaged descriptor for each frame. With uncompressed SOAP, the default metric weights features with a distinct symmetric counterpart by the square root of two before L2 normalization.
- Each center-element channel and the whole-frame channel receive separate PCA fits. The default requests up to 128 components. One-row or degenerate channels fall back to the original SOAP features. Projected vectors retain their variance scales.
- FPS updates nearest-anchor distances in blocks. A local-environment pick selects its parent frame. Each frame can appear only once. Whole-frame FPS uses the remaining budget.
- Automatic parallelism uses scheduler resources or the local CPU count, with a default cap of 32 workers. The worker count falls for short batches. Native math libraries use one thread per worker during process parallelism.

## Check the output

Supply a fresh output directory for every run. The selector rejects empty inputs, inconsistent periodicity, duplicate frame IDs, and coverage floors that exceed the available budget. Input qualification flags accompany the selected frames.

Review the memory estimates before increasing the descriptor basis or species count. Compression changes the descriptor space. The `legacy_unweighted` metric exists for reproducing runs that explicitly used the stored partial-spectrum cosine distance. Record the chosen metric whenever comparing selections.

The [configuration reference](references/configuration.md) explains input metadata, budgets, runtime limits, and the output contract. The [mathematical notes](references/mathematics.md) derive the SOAP metric and describe PCA and FPS.

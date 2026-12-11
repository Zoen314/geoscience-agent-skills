# Configuration And Data Contract

## Input

`run_selector.py` accepts one or more ASE-readable files. Frames are concatenated
in command-line order. A metadata JSONL file, when provided, must have exactly
one object per combined frame.

`input.species` may be `auto` or an explicit list. Automatic discovery uses the
union over the complete pool and atomic-number order. An explicit list freezes
SOAP feature ordering and must contain every observed species.

`input.periodic` accepts `auto`, `true`, or `false`. Auto mode requires all
frames to agree. Comparing periodic and nonperiodic SOAP in one FPS space is not
supported.

## SOAP

The default uses uncompressed DScribe SOAP. Raw feature size grows roughly
quadratically with the number of species. `limits.max_raw_feature_count` and
`limits.max_estimated_cache_gib` stop an accidental memory-heavy run before
descriptor calculation.

`soap.symmetric_term_weighting: canonical_sqrt2` is the default metric. It
restores the contribution of both orientations of every off-diagonal
species/radial pair before L2 normalization. `soap.kernel_exponent` is fixed at
`1`, making Euclidean distance on normalized descriptors equivalent to the
exponent-one SOAP kernel distance. The implementation derives the weight vector
from the discovered species count and configured `n_max`/`l_max`; atom count
and composition may vary by frame.

`legacy_unweighted` exists only for explicit historical replay. Missing metric
configuration resolves to the canonical mode in this Skill, so copy the old
mode into a replay config when reproducing a pre-fix run.

DScribe also offers `mu2`, `mu1nu1`, and `crossover` compression. These change
the representation and are not silent performance switches. Validate distance
preservation before changing the default `compression.mode: off`. Canonical
square-root-two weighting is intentionally rejected for compressed modes whose
feature symmetry differs from the uncompressed representation.

[DScribe SOAP reference](https://singroup.github.io/dscribe/latest/tutorials/descriptors/soap.html).

## Runtime

`runtime.n_jobs: auto` discovers the available CPU count from
`SLURM_CPUS_PER_TASK`, `SLURM_CPUS_ON_NODE`, `PBS_NP`, or `NSLOTS`, then falls
back to the local logical CPU count. `runtime.max_n_jobs` defaults to 32 and
caps both automatic and explicit requests. `runtime.soap_batch_size` defaults
to 64 frames; the actual DScribe worker count for the final short batch is
reduced to the number of frames.

The backend evaluates only local (`average: off`) SOAP. For each frame it takes
the arithmetic mean of the raw local power spectra, which is the mathematical
definition of DScribe's outer average, and then applies the same canonical
feature weights and L2 normalization. This removes the duplicate whole-frame
descriptor call while preserving the descriptor space.

## PCA

Each center element and the whole-frame channel receive separate models. The
effective dimension is:

```text
min(requested_dimensions, raw_features, fitting_rows - 1)
```

One-row channels use exact SOAP. PCA is centered, randomized, deterministic for
the configured seed, and unwhitened. Projected rows are not normalized again.

[scikit-learn PCA reference](https://scikit-learn.org/stable/modules/generated/sklearn.decomposition.PCA.html).

## Coverage And Budget

`selection.coverage_floor.group_by` is a list of arbitrary metadata keys. One or
more representatives are reserved for every nonempty key tuple. When
`numeric_fields` is nonempty, representatives are nearest the range-normalized
group centroid; otherwise stable frame-ID order is used.

The remaining budget is split between local and whole-frame selection.
`protected_fraction` reserves part of the local budget across present elements
using `element_weights`. Empty or absent element channels receive no budget.
Unfilled local budget is completed by whole-frame FPS.

## Outputs

- `selected.extxyz`: selected frames in FPS rank order.
- `selected_manifest.jsonl`: one traceable record per selected frame.
- `selection_decisions.jsonl`: one record per input frame.
- `summary.json`: settings, species, channel reductions, timings, and counts.
- `pca_models/*.npz`: numeric PCA state for channels that used PCA.
- `config.snapshot.yaml`: resolved configuration.
- `workflow.complete`: written last in the staging directory before the atomic directory rename.

Existing output directories are rejected. Publication first writes a sibling
staging directory and renames it only after all required files exist.

## Extension Points

Keep the output records stable when replacing internals:

- Descriptor backend: frame list -> local channel matrices + whole-frame matrix.
- Reducer backend: matrix + stable row IDs -> transformed matrix + model record.
- Selector backend: transformed channels + frame mapping -> ordered unique picks.

An approximate selector must identify itself in `summary.json`; it must not be
reported as exact FPS.

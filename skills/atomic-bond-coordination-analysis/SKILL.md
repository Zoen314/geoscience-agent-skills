---
name: atomic-bond-coordination-analysis
description: Measure oxygen coordination around phosphorus and identify shared oxygen atoms in periodic structures and trajectories. The P–O–H example supports LAMMPS and VASP inputs and reports atom identities, distances, angles, and frame counts at two contact cutoffs.
---

# Atomic bond and coordination analysis

Use the [P–O–H analyzer](scripts/analyze_poh_bonds.py) to find P–O–P bridges and measure how many oxygen neighbors each phosphorus atom has. Hydrogen may be present in the example system. The contact and coordination calculations use phosphorus and oxygen positions. Each analyzed frame must contain at least two phosphorus atoms and one oxygen atom.

## Define the measurement

Distances are in ångströms. For each oxygen, the script ranks phosphorus neighbors by periodic distance. It records one bridge per oxygen and sampled frame when the two closest phosphorus atoms are both within the loose cutoff. A third phosphorus within the cutoff still counts toward its own coordination number.

| Quantity | Definition |
| --- | --- |
| Strict bridge | Both P–O distances are at most the strict cutoff (default 2.00 Å). |
| Loose-only bridge | Both distances are at most the loose cutoff (default 2.30 Å) and at least one exceeds the strict cutoff. |
| Loose bridge count | All bridges within the loose cutoff, including strict bridges. |
| P coordination number (CN) | Number of oxygen atoms within the specified cutoff of a phosphorus atom. |
| Bridge identity | The oxygen ID and the two phosphorus IDs in ascending order. |

The event table includes the P–O–P angle in degrees. Classification uses distances alone. Choose cutoffs appropriate to the system and report them together with the sampling stride. A repeated identity counts sampled frames and may span several separate episodes. Chemical speciation and lifetimes require additional evidence.

## Prepare the inputs

- **LAMMPS data.** Supply a `.data` or `.lmp` file with an orthorhombic box. Supported atom styles are `atomic`, `molecular`, `bond`, `charge`, and `full`. Include the style after the `Atoms` section heading when using a non-atomic style.
- **LAMMPS trajectory.** Supply a `.lammpstrj` file with `id type x y z` columns, Cartesian coordinates in ångströms, and a fully periodic orthorhombic box. Keep atom IDs consistent across frames. Supply the P/O/H type map explicitly, or give a matching data file with a `Masses` section. Without either, the reader searches for `conf.lmp`, `conf_start.lmp`, `final.data`, or `final_continue.data` in the trajectory directory and up to four parent directories. Verify the mapping against the simulation input, particularly when other elements have similar masses.
- **VASP.** Supply a POSCAR, CONTCAR, fixed-cell XDATCAR, or OUTCAR. POSCAR-family files need an element-symbol line and a single positive scale factor. The OUTCAR reader uses `TITEL` and `ions per type` or the symbols and counts in a sibling POSCAR or CONTCAR. Atom order supplies one-based IDs. The distance routine wraps fractional displacement components independently. For skewed cells, verify the shortest periodic image before interpreting contacts.
- **Batch inputs.** Pass several files or a directory. In a `tasks/<task>/traj/` layout, each trajectory segment is a separate dataset. By default, discovery selects tasks with `final.data`, `final_continue.data`, `restart/final.restart`, or `restart/final_continue.restart`. Use `--include-partial` to include unfinished tasks. In other directory layouts, discovery recursively selects supported filenames.

## Run the analyzer

Install NumPy in the active Python environment. Run these examples from this skill directory, replacing the input filenames with your own.

```bash
python scripts/analyze_poh_bonds.py POSCAR --out coordination
python scripts/analyze_poh_bonds.py sample.lammpstrj --type-map 1:P,2:O,3:H --out contacts
python scripts/analyze_poh_bonds.py sample.lammpstrj --data conf.lmp --strict 2.00 --loose 2.30 --out contacts
python scripts/analyze_poh_bonds.py XDATCAR --stride 10 --no-write
```

The default stride is one. A stride of ten samples the first frame and every tenth frame thereafter. Use `--no-write` for a console summary. Otherwise, select a fresh output directory or use the timestamped default.

## Read the results

| File | Contents |
| --- | --- |
| `ANALYSIS_REPORT.md` and `summary.tsv` | Frame counts, bridge statistics, and frames in which every phosphorus has CN = 4. |
| `pop_bridge_events.tsv` | One row per bridge per sampled frame, with class, atom IDs, P–O and P–P distances, and P–O–P angle. |
| `pop_bridge_identity_counts.tsv` | Sampled frame counts for each bridge identity and class. |
| `po_coord_distribution.tsv` | Number of phosphorus observations at each CN and cutoff, pooled over frames in the dataset. |
| `po_coord_perP_final.tsv` | Per-phosphorus time averages and extrema, followed by final sampled CNs, neighbor IDs, and distances. |
| `skipped.tsv` | Parsing failures and discovered inputs without analyzable frames. An empty table contains the single line `empty`. |

Report inputs and exclusions, strict and loose event counts, the first and last sampled bridge observations, and the final coordination distribution. LAMMPS trajectories use simulation timesteps. VASP trajectories use one-based frame ordinals, and static structures use frame zero. Phrase conclusions in terms of the sampled frames, particularly when using a stride.

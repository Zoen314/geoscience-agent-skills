# Geoscience Agent Skills

Six agent skills for computational geoscience and atomistic simulation. Each directory contains a `SKILL.md` workflow, agent metadata, and any scripts, references, or templates the workflow uses. Skills can be installed individually.

## Design philosophy

The workflows tie each conclusion to inspectable evidence. A P–O distance cutoff defines a geometric contact. Inferring a persistent bridge requires following atom identities across frames. Likewise, a successful job exit establishes that a calculation finished, while scientific acceptance depends on the outputs and the question being tested.

Inputs, units, periodic boundaries, selection rules, and approximations are part of the result. The skills document these choices and preserve enough provenance to reproduce the calculation, revisit a tolerance, or hand the work to another investigator.

## Catalog

| Skill | Scientific or operational question | Scripts and capabilities |
| --- | --- | --- |
| [Atomic bond and coordination analysis](skills/atomic-bond-coordination-analysis/SKILL.md) | Which oxygens connect two phosphorus atoms, and how does phosphorus coordination vary? | `analyze_poh_bonds.py` analyzes POSCAR and LAMMPS inputs, counts shared-oxygen events, and tracks atom identities across frames. |
| [Slurm job guardian](skills/slurm-job-guardian/SKILL.md) | Is the current job progressing, and what evidence warrants recovery or escalation? | `guardian_state.py` records observations, retry lineage, notifications, and monitor closure. A site-provided connection supplies job observations. |
| [Evidence-bounded research loop](skills/evidence-bounded-research-loop/SKILL.md) | What is the smallest experiment that could distinguish the remaining explanations? | A research-state template, numerical tolerance guidance, and a review and handoff rubric support iterative investigation. |
| [LAMMPS NPT average-box preparation](skills/lammps-npt-avgbox-nvt-prep/SKILL.md) | What cubic NVT box has the mean volume observed over the chosen NPT window? | `report_npt_avgbox.py` summarizes volume fluctuations and computes the cube root of the mean volume from a metal-units thermo log. |
| [Molecular rendering with Tachyon](skills/molecular-render-tachyon/SKILL.md) | How can a molecular environment be illustrated while preserving measured geometry? | `render_molecule.py` uses supplied coordinates and bonds, selects a camera, composites layers, and places labels. |
| [SOAP, PCA and FPS structure selection](skills/select-structures-soap-pca-fps/SKILL.md) | Which candidate frames cover diverse local environments and whole-frame structures? | `run_selector.py` computes SOAP descriptors, projects channels with PCA, and performs farthest-point sampling with traceable selection ranks. |

## Installation

Copy an entire skill directory so its relative references, scripts, and assets stay together. From the repository root, choose a destination and run the following in a POSIX shell. Replace the example skill name with the directory you want.

| Host | Personal skill directory |
| --- | --- |
| Codex | `$CODEX_HOME/skills`, typically `~/.codex/skills` |
| Claude Code | `~/.claude/skills` |
| Antigravity | `~/.gemini/antigravity/skills` |

```sh
skill=atomic-bond-coordination-analysis
destination="${CODEX_HOME:-$HOME/.codex}/skills"
# For Claude Code, use destination="$HOME/.claude/skills"
# For Antigravity, use destination="$HOME/.gemini/antigravity/skills"
mkdir -p "$destination"
cp -R "skills/$skill" "$destination/"
```

Open a new agent session and request the skill by its directory name. You can also follow a skill's instructions directly from the checkout. For example, `python skills/atomic-bond-coordination-analysis/scripts/analyze_poh_bonds.py --help` lists the analysis inputs and output options.

### Runtime dependencies

Use a Python environment with the dependencies for your chosen skill. The bond analyzer needs NumPy. The Slurm state helper and NPT volume reporter use the Python standard library. Rendering needs NumPy, Pillow, Matplotlib, and a Tachyon executable. Structure selection uses the packages in the [selector requirements](skills/select-structures-soap-pca-fps/assets/requirements.txt). The research loop provides written guidance and a state template.

## Testing and privacy

From the repository root, use a Python 3.11 environment installed outside the checkout. The privacy scanner includes ignored and untracked files, so an environment inside the tree would also be inspected.

```sh
python -m pip install pytest pyyaml markdown-it-py pillow matplotlib -r skills/select-structures-soap-pca-fps/assets/requirements.txt
python -m pytest -q tests skills
python scripts/check_privacy.py
```

Pytest discovers the catalog and privacy tests, the per-skill test directories, and the rendering tests under `scripts/`. The suites exercise synthetic structures and state transitions locally. They require neither a live cluster nor a Tachyon executable.

The [privacy scanner](scripts/check_privacy.py) checks paths and file contents for configured identifiers, rejects restricted model, trajectory, document, and binary artifacts, and checks repository text formats for encoding damage. It skips Git metadata, Python bytecode directories, and pytest caches. It prints the file count and exits with a nonzero status on a violation. Its scope is the current working tree.

## License

Released under the [MIT License](LICENSE).

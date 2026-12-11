---
name: molecular-render-tachyon
description: Render ball-and-stick molecular figures from supplied coordinates and display connections with Tachyon. Use an orthographic camera, VESTA-style element colors, midpoint bicolor sticks, and labeled core atoms with a faded environment.
---

# Render a molecular snapshot with Tachyon

Use this skill for a traceable illustration of a specified structure or simulation frame. Keep a mapping between every displayed label and its original atom ID. The input supplies the geometry and display connections.

## Prepare the scene

1. Identify the source frame, cell, selected atoms, and rationale for the displayed connections. Unwrap the fragment across periodic boundaries consistently. Record the source coordinates and image shifts so a reader can reconstruct the selection.
2. Follow the [scene schema and visual checks](references/style-and-qa.md). Assign each atom to the core or the surrounding context. Provide any display sticks explicitly. Preserve interatomic distances and handedness.
3. Start with the [P/O/H style profile](assets/approved_style.json). Supply a profile with documented colors and radii for additional elements. Element labels may use alphabetic subscripts such as A, B, or br. A bridge label needs an independently established atom identity.
4. Choose one camera and scale for comparisons across frames. A single frame can use the helper's deterministic camera search to reduce overlap.

## Render and inspect

Run the [rendering script](scripts/render_molecule.py) from the skill directory with NumPy, Pillow, Matplotlib, and a Tachyon executable. Set `TACHYON_EXE`, put `tachyon` on the command path, or provide the executable with `--renderer`. Each run requires a new output directory.

```bash
python scripts/render_molecule.py scene.json --output preview --preview
python scripts/render_molecule.py scene.json --output final
```

Inspect the preview for clipped or hidden atoms, unreadable labels, harsh highlights, and loss of contrast around hydrogen. The core stays opaque. Layering suppresses the environment wherever it overlaps the core in projection, so an apparent overlap cannot establish relative depth. Final outputs include a faded-color version and a gray-context version. Present the faded-color figure by default.

Inspect the final PNG, PDF and SVG at the intended display size. PDF and SVG contain a raster molecular image with text annotations. Retain the scene, label mapping, style, camera, native Tachyon input, raw layers, logs, hashes and rendering script with the figure. A rendered stick represents its input display rule. Assess bond order, reaction mechanisms and thermodynamic stability with separate evidence.

## Revise annotations

A label, title, or caption edit can reuse the earlier raw composites. Supply the same style profile and preserve the geometry, camera and provenance fields.

```bash
python scripts/render_molecule.py revised_scene.json --output revised --reuse-renders final
```

The helper verifies the scene and style signature and checks the raw image hashes before reusing them. Inspect the revised label placement and leader lines. Run the [synthetic rendering tests](scripts/test_render_molecule.py) when modifying the helper.

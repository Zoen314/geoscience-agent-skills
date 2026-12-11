# Scene format and visual checks

## Minimal scene

This synthetic scene illustrates the JSON fields. Positions are unwrapped Cartesian coordinates in ångströms.

```json
{
  "metadata": {"source": "synthetic example", "step": 0},
  "atoms": [
    {"id": 1, "element": "P", "position": [-1, 0, 0], "role": "core"},
    {"id": 2, "element": "O", "position": [0, 1, 0], "role": "core"},
    {"id": 3, "element": "P", "position": [1, 0, 0], "role": "core"}
  ],
  "bonds": [{"i": 1, "j": 2}, {"i": 2, "j": 3}],
  "anchors": {"left": 1, "right": 3, "bridge": 2},
  "labels": [{"id": 1, "subscript": "A", "offset": [-0.65, -0.48]}],
  "title": "Local molecular snapshot",
  "caption": "",
  "camera_matrix": [[1, 0, 0], [0, 1, 0], [0, 0, 1]]
}
```

- **Atom identity and geometry.** Give each atom a unique source ID, element, position, and a `core` or `context` role. At least one core atom is required. Retain the original cell, image shifts, selection rationale, source identifier, and checksum for research figures. Verify unwrapping before rendering.
- **View.** The optional `camera_matrix` rotates row coordinates via `xyz @ camera_matrix`. Use a proper orthonormal matrix with determinant +1. Optional `limits_A` holds `[xmin, xmax, ymin, ymax]` in the projected plane. Limits must include every sphere and match the output aspect ratio. Use the same limits and camera for comparison panels. Omit the optional bridge-layout anchors for unrelated geometries.
- **Connections.** Supply explicit endpoints in `bonds`. Both endpoints must belong to the same layer. An optional `radius_A` sets the stick radius. To draw a dashed guide, supply increasing, disjoint fractional intervals along the stick, for example `"intervals": [[0, 0.2], [0.4, 0.6], [0.8, 1]]`. Sticks change color at the geometric midpoint. Record the scientific or visual criterion that justified each connection.
- **Labels.** Identify the atom and optionally supply an ASCII alphabetic `subscript` and an `offset` in projected ångströms. For example, a subscript of `sel` can mark a selected hydrogen. Use charge or role assignments only when supported by the source analysis. Position text in open space with thin leader lines and no label background.

## Style profile

The [included profile](../assets/approved_style.json) uses a VESTA-style ball-and-stick scale of 0.4 and a displayed stick radius of 0.10 Å. Radii in this table control the illustration.

| Element | Reference radius (Å) | Display radius (Å) | RGB |
| --- | ---: | ---: | --- |
| P | 1.10 | 0.440 | 0.75557, 0.61256, 0.76425 |
| O | 0.74 | 0.296 | 0.99997, 0.01328, 0 |
| H | 0.46 | 0.184 | 1, 0.8, 0.8 |

The profile defines the light directions, semi-gloss material, antialiasing, ambient occlusion, and camera-search sampling. Native images are 900 × 660 pixels for previews and 3300 × 2420 for final renders. The annotated plate measures 9 × 7.2 inches at 300 dpi. Supply a complete profile through `--profile` when using other element colors or radii. [VESTA structure styles](https://jp-minerals.org/vesta/en/doc/VESTAch5.html) and [bond settings](https://jp-minerals.org/vesta/en/doc/VESTAch12.html).

The orthographic camera uses the reciprocal of the full vertical field height for Tachyon's zoom and converts the sign of the display Z coordinate. Verify orientation and projected positions with a marker scene when changing renderer versions. [Tachyon camera documentation](https://web.mit.edu/sage/export/tmp/tachyon/docs/tachyon/node13.html).

## Camera and layers

The search samples deterministic Fibonacci directions and estimates visible core surface area using sample points on projected atom discs. It accounts for occlusion by core spheres and cylinders, then refines the leading candidates. Its scores quantify visibility in the image. Apply the same rigid rotation to all layers to preserve the molecular geometry.

Layers share an orthographic projection. For the red-on-white core mask, compute `coverage = 1 - mask_green / 255`. Combine the rendered 8-bit RGB layers using

```text
round(coreRGB + alpha * (contextRGB - 255) * (1 - coverage))
```

Clip to [0, 255]. The antialiased core already includes edge coverage. Every pixel with full coverage must exactly equal the corresponding raw core pixel. This convention makes the core legible over the surroundings. Depth ordering is preserved within each layer only.

## Inspect and reproduce a figure

1. Check the frame, source IDs, periodic unwrapping, displayed connections, and label mapping. Verify that interatomic distances and handedness are preserved.
2. Inspect for clipped atoms, zero-length sticks, incorrect midpoint colors, hidden labels, and highlights that obscure pale atoms. Confirm that fully covered core pixels are present and match the raw core layer.
3. Inspect each delivered format. Confirm the PNG dimensions, open the PDF, and verify that the SVG includes both the molecular image and text. Inspect final-quality output at the intended figure size.
4. Retain the input scene, style, camera, label mapping, native scenes, raw layers, rendering commands, logs and hashes. Use the copied `render_molecule.py`, `input_scene.json`, and `style.json` to reproduce a saved bundle in a new directory.
5. A label-only revision may change `labels`, `title`, and `caption`. Verify the raw image hashes and inspect the new text and leader lines.

The [synthetic tests](../scripts/test_render_molecule.py) cover midpoint colors, stick lengths, ray intersections, camera rotations, layer compositing, annotation style, and reuse checks. Changes to Tachyon export or rendering behavior also require a visual preview.

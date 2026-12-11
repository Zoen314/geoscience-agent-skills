"""Check rendering invariants on synthetic coordinates and image layers."""
import copy
import json
import unittest
from pathlib import Path
from unittest.mock import patch
import numpy as np
import render_molecule as r


class RenderingTests(unittest.TestCase):
    def setUp(self):
        self.style = json.loads(r.PROFILE.read_text())
        self.scene = {'atoms': [
            {'id': 10, 'element': 'P', 'position': [-1, 0, 0], 'role': 'core'},
            {'id': 20, 'element': 'O', 'position': [1, 0, 0], 'role': 'core'}],
            'bonds': [{'i': 10, 'j': 20}]}

    def test_midpoint_and_length(self):
        r.validate(self.scene, self.style)
        display = {a['id']: np.array(a['position']) for a in self.scene['atoms']}
        sticks = [s for s in r.shapes(self.scene, self.style, display)['core'] if s[0] == 'cylinder']
        self.assertEqual(len(sticks), 2)
        np.testing.assert_array_equal(sticks[0][2], [0, 0, 0])
        np.testing.assert_array_equal(sticks[1][1], [0, 0, 0])
        self.assertAlmostEqual(sum(np.linalg.norm(s[2]-s[1]) for s in sticks), 2)
        self.assertEqual(sticks[0][4], self.style['elements']['P']['rgb'])
        self.assertEqual(sticks[1][4], self.style['elements']['O']['rgb'])

    def test_opaque_core_and_empty_outside(self):
        core = np.array([[[80, 70, 60], [255, 255, 255]]], dtype=np.uint8)
        context = np.zeros_like(core)
        mask = np.array([[[255, 0, 0], [255, 255, 255]]], dtype=np.uint8)
        image = r.composite(core, context, mask, .2)
        np.testing.assert_array_equal(image[0, 0], core[0, 0])
        np.testing.assert_array_equal(image[0, 1], [204, 204, 204])

    def test_ray_depth_and_cylinder_caps(self):
        origins = np.array([[0., 0., 5.], [3., 0., 5.]])
        t = r.hits(origins, ('sphere', np.zeros(3), None, 1, [1, 0, 0], 1))
        self.assertAlmostEqual(t[0], 4); self.assertTrue(np.isinf(t[1]))
        t = r.hits(origins, ('cylinder', np.array([0., 0., -1.]), np.array([0., 0., 1.]), .1, [1, 0, 0], None))
        self.assertAlmostEqual(t[0], 4); self.assertTrue(np.isinf(t[1]))

    def test_reuse_locks_and_failures(self):
        changed = copy.deepcopy(self.scene); changed['labels'] = [{'id': 10, 'subscript': 'A'}]
        self.assertEqual(r.geometry_key(changed, self.style), r.geometry_key(self.scene, self.style))
        changed['atoms'][0]['position'][0] = -2
        self.assertNotEqual(r.geometry_key(changed, self.style), r.geometry_key(self.scene, self.style))
        for key, value in [('element', 'Xe'), ('position', [float('nan'), 0, 0])]:
            bad = copy.deepcopy(self.scene); bad['atoms'][0][key] = value
            with self.assertRaises(ValueError): r.validate(bad, self.style)
        bad = copy.deepcopy(self.scene); bad['camera_matrix'] = [[-1, 0, 0], [0, 1, 0], [0, 0, 1]]
        with self.assertRaises(ValueError): r.validate(bad, self.style)

    def test_search_rotation_distance_and_determinism(self):
        style = copy.deepcopy(self.style)
        style['camera_search'] = {'directions': 12, 'disc_samples': 12, 'refine_top': 3, 'refine_samples': 24}
        camera = r.camera_search(self.scene, style)
        rotation = np.array(camera['rotation'])
        np.testing.assert_allclose(rotation.T@rotation, np.eye(3), atol=1e-12)
        self.assertAlmostEqual(np.linalg.det(rotation), 1)
        self.assertAlmostEqual(np.linalg.norm(np.array([2, 0, 0])@rotation), 2)
        self.assertEqual(camera, r.camera_search(self.scene, style))

    def test_plain_labels_retain_subscripts_and_leader_lines(self):
        scene = copy.deepcopy(self.scene)
        scene['labels'] = [{'id': 10, 'subscript': 'A', 'offset': [-.5, .5]}]
        original = copy.deepcopy(scene)
        image = np.full((30, 40, 3), 255, dtype=np.uint8)
        image_before = image.copy()
        display = {a['id']: np.array(a['position']) for a in scene['atoms']}
        exports = []
        def inspect_export(fig, filename, **kwargs):
            labels = [t for t in fig.axes[0].texts if isinstance(t, r.matplotlib.text.Annotation)]
            self.assertEqual(len(labels), 1)
            self.assertIsNone(labels[0].get_bbox_patch())
            self.assertIsNotNone(labels[0].arrow_patch)
            self.assertEqual(labels[0].get_text(), r'$\mathrm{P}_{\mathrm{A}}$')
            np.testing.assert_array_equal(fig.axes[0].images[0].get_array(), image_before)
            exports.append(Path(filename).suffix)
        with patch.object(r.matplotlib.figure.Figure, 'savefig', inspect_export):
            r.decorate(image, scene, self.style, [-2, 2, -1.5, 1.5], display, Path('.'), 'plain-label-test')
        self.assertEqual(exports, ['.png', '.pdf', '.svg'])
        self.assertEqual(scene, original)
        np.testing.assert_array_equal(image, image_before)


if __name__ == '__main__':
    unittest.main()

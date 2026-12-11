"""Portable real-coordinate Tachyon rendering; no simulation or bond inference."""
from pathlib import Path
import argparse
import hashlib
import json
import os
import re
import shutil
import subprocess
import time
import numpy as np
from PIL import Image
import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt

SCRIPT_DIR = Path(__file__).resolve().parent
PROFILE = SCRIPT_DIR/'style.json' if (SCRIPT_DIR/'style.json').is_file() else SCRIPT_DIR.parent/'assets/approved_style.json'


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def dump(path, value):
    Path(path).write_text(json.dumps(value, ensure_ascii=False, indent=2), encoding='utf-8')


def validate(scene, style):
    atoms = {a['id']: a for a in scene['atoms']}
    if not atoms or len(atoms) != len(scene['atoms']):
        raise ValueError('Atoms must be nonempty with unique original IDs')
    if not any(a['role'] == 'core' for a in atoms.values()):
        raise ValueError('At least one core atom is required')
    for a in atoms.values():
        if a['role'] not in ('core', 'context'):
            raise ValueError('Role must be core or context')
        if a['element'] not in style['elements']:
            raise ValueError('Missing explicit element style: ' + a['element'])
        p = np.asarray(a['position'], float)
        if p.shape != (3,) or not np.isfinite(p).all():
            raise ValueError('Invalid atom position')
    for e in style['elements'].values():
        rgb = np.asarray(e['rgb'], float)
        if not np.isfinite(e['radius_A']) or e['radius_A'] <= 0 or rgb.shape != (3,) or not np.isfinite(rgb).all() or (rgb < 0).any() or (rgb > 1).any():
            raise ValueError('Invalid radius or RGB style')
    for b in scene.get('bonds', []):
        a, c = atoms[b['i']], atoms[b['j']]
        if a['role'] != c['role']:
            raise ValueError('Cross-role display connection requires explicit treatment')
        if np.linalg.norm(np.array(a['position']) - c['position']) < 1e-10:
            raise ValueError('Zero-length connection')
        radius = b.get('radius_A', style['bond_radius_A'])
        if not np.isfinite(radius) or radius <= 0:
            raise ValueError('Invalid stick radius')
        intervals = b.get('intervals', [[0, 1]])
        previous = 0
        if not intervals:
            raise ValueError('Empty stick intervals')
        for lo, hi in intervals:
            if not (0 <= lo < hi <= 1 and lo >= previous):
                raise ValueError('Invalid or overlapping stick intervals')
            previous = hi
    for label in scene.get('labels', []):
        if label['id'] not in atoms or not re.fullmatch('[A-Za-z]*', label.get('subscript', '')):
            raise ValueError('Invalid label ID or alphabetic subscript')
        offset = np.asarray(label.get('offset', [.5, .5]), float)
        if offset.shape != (2,) or not np.isfinite(offset).all():
            raise ValueError('Invalid label offset')
    if 'camera_matrix' in scene:
        r = np.asarray(scene['camera_matrix'], float)
        if r.shape != (3, 3) or not np.allclose(r.T @ r, np.eye(3), atol=1e-10) or not np.isclose(np.linalg.det(r), 1):
            raise ValueError('Camera must be a proper orthonormal rotation')
    return atoms


def shapes(scene, style, display):
    atoms = {a['id']: a for a in scene['atoms']}
    result = {'core': [], 'context': []}
    for b in scene.get('bonds', []):
        a, c = atoms[b['i']], atoms[b['j']]
        p, q = display[a['id']], display[c['id']]
        for lo, hi in b.get('intervals', [[0, 1]]):
            cuts = sorted(set([lo, hi] + ([.5] if lo < .5 < hi else [])))
            for left, right in zip(cuts, cuts[1:]):
                element = a['element'] if (left + right) / 2 < .5 else c['element']
                result[a['role']].append(('cylinder', p + (q-p)*left, p + (q-p)*right,
                                         b.get('radius_A', style['bond_radius_A']), style['elements'][element]['rgb'], None))
    for a in atoms.values():
        e = style['elements'][a['element']]
        result[a['role']].append(('sphere', display[a['id']], None, e['radius_A'], e['rgb'], a['id']))
    return result


def hits(origins, shape):
    """Camera-scoring intersections only; Tachyon does all beauty rendering."""
    kind, a, b, radius, _, _ = shape
    d = np.array([0., 0., -1.]); m = origins - a
    if kind == 'sphere':
        bb = m @ d; cc = (m*m).sum(1) - radius**2
        disc = bb**2 - cc; root = np.sqrt(np.maximum(disc, 0))
        t = -bb-root
        return np.where((disc >= 0) & (t > 0), t, np.inf)
    axis = b-a; length = np.linalg.norm(axis); u = axis / length
    du = d @ u; mu = m @ u; dp = d - du*u; mp = m - mu[:, None]*u
    aa = dp @ dp; bb = mp @ dp; cc = (mp*mp).sum(1) - radius**2
    best = np.full(len(origins), np.inf)
    if aa > 1e-12:
        disc = bb**2 - aa*cc; root = np.sqrt(np.maximum(disc, 0))
        for t in ((-bb-root)/aa, (-bb+root)/aa):
            y = mu+t*du
            best = np.minimum(best, np.where((disc >= 0) & (t > 0) & (y >= 0) & (y <= length), t, np.inf))
    # Include end discs for scoring short/dashed cylinders.
    if abs(du) > 1e-12:
        for end in (0., length):
            t = (end-mu)/du
            radial = m+t[:, None]*d-end*u
            best = np.minimum(best, np.where((t > 0) & ((radial*radial).sum(1) <= radius**2), t, np.inf))
    return best


def camera_search(scene, style):
    atoms = {a['id']: a for a in scene['atoms']}
    xyz = {i: np.asarray(a['position'], float) for i, a in atoms.items()}
    ids = [i for i, a in atoms.items() if a['role'] == 'core']
    anchor = scene.get('anchors')
    if anchor:
        axis = xyz[anchor['right']] - xyz[anchor['left']]
    else:
        core = np.array([xyz[i] for i in ids])
        axis = np.linalg.svd(core-core.mean(0), full_matrices=True)[2][0]
    def rotation(n):
        ex = axis - n*(axis@n)
        if np.linalg.norm(ex) < 1e-9:
            fallback = np.eye(3)[np.argmin(abs(n))]
            ex = fallback - n*(fallback@n)
        ex /= np.linalg.norm(ex); ey = np.cross(n, ex)
        if anchor and (xyz[anchor['bridge']]-(xyz[anchor['left']]+xyz[anchor['right']])/2)@ey < 0:
            n = -n; ey = -ey
        return np.stack([ex, ey, n], axis=1)
    def score(r, samples):
        display = {i: p@r for i, p in xyz.items()}
        geometry = shapes(scene, style, display)['core']
        k = np.arange(samples); rho = np.sqrt((k+.5)/samples)
        angle = k*np.pi*(3-np.sqrt(5)); disc = np.column_stack([rho*np.cos(angle), rho*np.sin(angle)])
        camera_z = max(p[2] for p in display.values()) + 10
        origins = np.concatenate([np.column_stack([display[i][:2]+disc*style['elements'][atoms[i]['element']]['radius_A'], np.full(samples, camera_z)]) for i in ids])
        depth = np.full(len(origins), np.inf); owner = np.full(len(origins), -1, dtype=object)
        for shape in geometry:
            t = hits(origins, shape); use = t < depth
            depth[use] = t[use]; owner[use] = shape[5] if shape[5] is not None else -1
        vis = [float(np.mean(owner[j*samples:(j+1)*samples] == i)) for j, i in enumerate(ids)]
        overlap = 0.
        for i in ids:
            for j, a in atoms.items():
                if a['role'] == 'context':
                    overlap += max(0, style['elements'][atoms[i]['element']]['radius_A']+style['elements'][a['element']]['radius_A']-np.linalg.norm(display[i][:2]-display[j][:2]))
        value = 8*min(vis)+2*np.mean(vis)-.04*overlap
        if anchor:
            value += .03*(display[anchor['bridge']][1]-(display[anchor['left']][1]+display[anchor['right']][1])/2)
            value += .005*(display[anchor['right']][0]-display[anchor['left']][0])
        return {'score': float(value), 'rotation': r.tolist(), 'minimum_visible_fraction': min(vis),
                'mean_visible_fraction': float(np.mean(vis)), 'visible_fraction_estimate': dict(zip(map(str, ids), vis))}
    settings = style['camera_search']; n = settings['directions']; k = np.arange(n)
    z = 1-2*(k+.5)/n; a = k*np.pi*(3-np.sqrt(5))
    dirs = np.column_stack([np.sqrt(1-z*z)*np.cos(a), np.sqrt(1-z*z)*np.sin(a), z])
    candidates = [score(rotation(v), settings['disc_samples']) for v in dirs]
    ranked = sorted(candidates, key=lambda c: c['score'], reverse=True)[:settings['refine_top']]
    refined = [score(np.array(c['rotation']), settings['refine_samples']) for c in ranked]
    return max(refined, key=lambda c: c['score'])


def vec(p):
    return ' '.join(f'{v:.15g}' for v in np.asarray(p)*[1, 1, -1])


def export_scene(path, geometry, limits, style, quality, gray=False, mask=False):
    xmin, xmax, ymin, ymax = limits; width, height = quality['pixels']
    shader = 'Shader_Mode Medium\nEnd_Shader_Mode\n' if mask else (
        'Shader_Mode Full\n Trans_VMD\n Ambient_Occlusion\n'
        f' Ambient_Color {style["ao_ambient"]} {style["ao_ambient"]} {style["ao_ambient"]}\n'
        f' Rescale_Direct {style["direct_rescale"]}\n Samples {quality["ao"]}\nEnd_Shader_Mode\n')
    camera_z = max(s[1][2] for s in geometry) + 30 if geometry else 30
    text = [f'Begin_Scene\nResolution {width} {height}\n', shader, 'Camera\n Projection Orthographic\n',
            f' Zoom {1/(ymax-ymin):.15g}\n Aspectratio 1\n Antialiasing {quality["aa"]}\n Raydepth 40\n',
            f' Center {vec([(xmin+xmax)/2,(ymin+ymax)/2,camera_z])}\n Viewdir 0 0 1\n Updir 0 1 0\nEnd_Camera\nBackground 1 1 1\n']
    for light in style['lights']:
        d = np.asarray(light['direction'], float); d /= np.linalg.norm(d); s = light['strength']
        text.append(f'Directional_Light Direction {vec(-d)} Color {s} {s} {s}\n')
    material = style['material']
    for kind, a, b, radius, color, _ in geometry:
        rgb = np.array(color)
        if gray: rgb = rgb@np.array([.2126,.7152,.0722])*.90+np.array([.025,.035,.045])
        if mask: rgb = np.array([1., 0., 0.])
        text.append(f'Sphere\n Center {vec(a)}\n Rad {radius:.12g}\n' if kind == 'sphere' else f'FCylinder\n Base {vec(a)}\n Apex {vec(b)}\n Rad {radius:.12g}\n')
        text.append(f'Texture\n Ambient {1 if mask else material["ambient"]} Diffuse {0 if mask else material["diffuse"]} Specular {material["specular"]} Opacity 1\n'
                    f' Phong Plastic {0 if mask else material["phong"]} Phong_size {material["phong_size"]}\n Color '+ ' '.join(f'{v:.12g}' for v in rgb)+'\n TexFunc 0\n')
    path.write_text(''.join(text)+'End_Scene\n', encoding='ascii')


def composite(core, context, mask, alpha):
    coverage = 1-mask[:, :, 1].astype(float)/255
    image = np.clip(np.round(core.astype(float)+alpha*(context.astype(float)-255)*(1-coverage[:, :, None])), 0, 255).astype(np.uint8)
    opaque = coverage == 1
    if not opaque.any() or not np.array_equal(image[opaque], core[opaque]):
        raise ValueError('Opaque core composition QA failed')
    return image


def decorate(image, scene, style, limits, display, out, name):
    font = style['export']['font']
    plt.rcParams.update({'font.family': font, 'svg.fonttype': 'none', 'pdf.fonttype': 42,
                         'mathtext.fontset': 'custom', 'mathtext.rm': font, 'mathtext.it': font+':italic', 'mathtext.bf': font+':bold'})
    fig, ax = plt.subplots(figsize=style['export']['figsize_inches'])
    fig.subplots_adjust(left=.025, right=.975, bottom=.10, top=.91)
    ax.imshow(image, extent=limits, interpolation='lanczos', origin='upper'); ax.set_axis_off()
    atoms = {a['id']: a for a in scene['atoms']}
    for label in scene.get('labels', []):
        i = label['id']; p = display[i]; sub = label.get('subscript', '')
        text = r'$\mathrm{'+atoms[i]['element']+r'}'+(r'_{\mathrm{'+sub+r'}}' if sub else '')+'$'
        ax.annotate(text, p[:2], xytext=p[:2]+label.get('offset', [.5, .5]), fontsize=12, color='#26333C', ha='center', va='center',
                    arrowprops={'arrowstyle': '-', 'lw': .65, 'color': '#A2ACB4', 'shrinkB': 9},
                    bbox=None)
    fig.text(.05, .95, scene.get('title', ''), fontsize=16, color='#26333C', va='center')
    fig.text(.95, .95, scene.get('caption', ''), fontsize=12, color='#687680', ha='right', va='center')
    elements = list(dict.fromkeys(a['element'] for a in scene['atoms']))
    for x, element in zip(np.linspace(.35, .65, len(elements)), elements):
        fig.text(x, .055, '\u25cf', color=style['elements'][element]['rgb'], fontsize=17, va='center')
        fig.text(x+.025, .055, element, fontsize=11, color='#26333C', va='center')
    for ext in ('png', 'pdf', 'svg'):
        fig.savefig(out/f'{name}.{ext}', dpi=style['export']['dpi'], facecolor='white')
    plt.close(fig)


def geometry_key(scene, style):
    locked = {k: v for k, v in scene.items() if k not in ('labels', 'title', 'caption')}
    return hashlib.sha256(json.dumps([locked, style], sort_keys=True).encode()).hexdigest()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('scene', type=Path); parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--profile', type=Path, default=PROFILE); parser.add_argument('--preview', action='store_true')
    parser.add_argument('--renderer', default=os.environ.get('TACHYON_EXE', 'tachyon'),
                        help='Tachyon executable path or command name (default: TACHYON_EXE or tachyon)')
    parser.add_argument('--reuse-renders', type=Path)
    args = parser.parse_args(); scene = json.loads(args.scene.read_text(encoding='utf-8-sig'))
    style = json.loads(args.profile.read_text(encoding='utf-8-sig')); atoms = validate(scene, style)
    key = geometry_key(scene, style); out = args.output.resolve()
    if out.exists(): raise FileExistsError('Use a new output directory: '+str(out))
    reuse = args.reuse_renders.resolve() if args.reuse_renders else None
    if reuse:
        old = json.loads((reuse/'manifest.json').read_text(encoding='utf-8'))
        if old['geometry_style_sha256'] != key:
            raise ValueError('Reuse rejected: geometry, provenance, style or camera changed')
        camera = old['camera']; limits = old['limits_A']; quality = old['quality']
    else:
        candidate = Path(args.renderer)
        executable = str(candidate.resolve()) if candidate.is_file() else shutil.which(args.renderer)
        if executable is None:
            raise FileNotFoundError('Tachyon executable not found. Set TACHYON_EXE or supply --renderer.')
        exe = Path(executable)
        camera = {'rotation': scene['camera_matrix'], 'method': 'supplied fixed view'} if 'camera_matrix' in scene else camera_search(scene, style)
        quality = style['preview_quality' if args.preview else 'quality']
        limits = scene.get('limits_A')
    display = {i: np.asarray(a['position'])@np.array(camera['rotation']) for i, a in atoms.items()}
    radii = np.array([style['elements'][a['element']]['radius_A'] for a in atoms.values()])
    points = np.array(list(display.values())); lo = (points[:, :2]-radii[:, None]).min(0)-.35; hi = (points[:, :2]+radii[:, None]).max(0)+.35
    aspect = quality['pixels'][0]/quality['pixels'][1]
    if limits is None:
        center = (lo+hi)/2; height = max(hi[1]-lo[1], (hi[0]-lo[0])/aspect)
        limits = [center[0]-height*aspect/2, center[0]+height*aspect/2, center[1]-height/2, center[1]+height/2]
    xmin, xmax, ymin, ymax = limits
    if not np.isfinite(limits).all() or xmax <= xmin or ymax <= ymin or not np.isclose((xmax-xmin)/(ymax-ymin), aspect):
        raise ValueError('Invalid limits or native aspect ratio mismatch')
    if (points[:, 0]-radii < xmin).any() or (points[:, 0]+radii > xmax).any() or (points[:, 1]-radii < ymin).any() or (points[:, 1]+radii > ymax).any():
        raise ValueError('Limits crop selected atoms')
    out.mkdir(parents=True)
    records = {}; raw_hashes = {}
    if reuse:
        for name, expected in old['raw_image_hashes'].items():
            if sha(reuse/name) != expected: raise ValueError('Raw image hash mismatch: '+name)
            shutil.copy2(reuse/name, out/name); raw_hashes[name] = expected
        records['reuse_source'] = str(reuse)
    else:
        geometry = shapes(scene, style, display); layers = {}
        for name, role, gray, mask in (('core','core',False,False), ('context_gray','context',True,False), ('context_color','context',False,False), ('core_coverage','core',False,True)):
            path = out/f'{name}.dat'; export_scene(path, geometry[role], limits, style, quality, gray, mask)
            target = out/f'{name}_raw.tga'; ao = 0 if mask else quality['ao']
            command = [str(exe), str(path), '-o', str(target), '-format', 'TARGA', '-numthreads', str(style['threads']), '-aasamples', str(quality['aa']), '-skylight_samples', str(ao), '-fullshade', '-shade_blinn', '-trans_vmd', '-shadow_filter_off']
            start = time.monotonic(); print('Rendering '+name, flush=True)
            with (out/f'{name}.log').open('w', encoding='utf-8') as log:
                subprocess.run(command, stdout=log, stderr=subprocess.STDOUT, check=True)
            with Image.open(target) as image: layers[name] = np.array(image.convert('RGB'))
            if list(layers[name].shape[:2][::-1]) != quality['pixels']: raise ValueError('Unexpected render dimensions')
            Image.fromarray(layers[name]).save(out/f'{name}_raw.png')
            records[name] = {'command': command, 'seconds': time.monotonic()-start}
        for name, alpha in style['styles'].items():
            layer = 'context_gray' if name == 'gray_context' else 'context_color'
            image = composite(layers['core'], layers[layer], layers['core_coverage'], alpha)
            raw = out/f'{name}_raw.png'; Image.fromarray(image).save(raw); raw_hashes[raw.name] = sha(raw)
        records['renderer_sha256'] = sha(exe)
    for name in style['styles']:
        with Image.open(out/f'{name}_raw.png') as image:
            decorate(np.array(image.convert('RGB')), scene, style, limits, display, out, name)
    dump(out/'input_scene.json', scene); dump(out/'style.json', style)
    dump(out/'label_mapping.json', [{**label, 'element': atoms[label['id']]['element']} for label in scene.get('labels', [])])
    shutil.copy2(__file__, out/Path(__file__).name)
    manifest = {'geometry_style_sha256': key, 'input_sha256': sha(args.scene), 'camera': camera, 'limits_A': limits,
                'quality': quality, 'preview_only': quality == style['preview_quality'], 'raw_image_hashes': raw_hashes,
                'records': records, 'composition': 'Opaque core priority; context depth not physical across layers',
                'export_note': 'Raster 3D scene in PNG/PDF/SVG; editable SVG text, no scientific acceptance implied'}
    dump(out/'manifest.json', manifest)
    print(json.dumps({'output': str(out), 'preview_only': manifest['preview_only']}, ensure_ascii=False), flush=True)


if __name__ == '__main__':
    main()

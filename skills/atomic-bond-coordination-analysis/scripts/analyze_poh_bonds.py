#!/usr/bin/env python3
import argparse
import csv
import math
import os
import re
import sys
from collections import Counter, defaultdict
from datetime import datetime

try:
    import numpy as np
except Exception as exc:
    raise SystemExit("This script requires numpy. Load a Python environment with numpy first.") from exc

MASS_SYMBOLS = {"H": 1.008, "O": 15.999, "P": 30.974}
DATA_CANDIDATES = [
    "conf.lmp",
    "conf_start.lmp",
    "final.data",
    "final_continue.data",
]


class Frame:
    def __init__(self, label, step, ids, symbols, coords, lattice):
        self.label = label
        self.step = step
        self.ids = np.asarray(ids)
        self.symbols = np.asarray(symbols)
        self.coords = np.asarray(coords, dtype=float)
        self.lattice = np.asarray(lattice, dtype=float)


def parse_type_map(text):
    if not text:
        return None
    result = {}
    for item in text.split(","):
        if not item.strip():
            continue
        key, val = item.split(":", 1)
        result[int(key.strip())] = val.strip()
    needed = {"P", "O", "H"}
    if not needed.issubset(set(result.values())):
        raise ValueError(f"type map must contain P, O, and H: {text}")
    return result


def infer_symbol_from_mass(mass):
    best = None
    best_delta = 999.0
    for sym, ref in MASS_SYMBOLS.items():
        delta = abs(float(mass) - ref)
        if delta < best_delta:
            best = sym
            best_delta = delta
    return best if best_delta <= 2.0 else None


def parse_lammps_masses(path):
    masses = {}
    in_masses = False
    with open(path, "r", errors="replace") as f:
        for raw in f:
            line = raw.split("#", 1)[0].strip()
            if not line:
                if in_masses:
                    continue
                continue
            if re.match(r"^Masses\b", line):
                in_masses = True
                continue
            if in_masses and re.match(r"^[A-Za-z]", line):
                break
            if in_masses:
                parts = line.split()
                if len(parts) >= 2 and parts[0].lstrip("-").isdigit():
                    sym = infer_symbol_from_mass(float(parts[1]))
                    if sym:
                        masses[int(parts[0])] = sym
    return masses


def find_nearby_data(path):
    start = path if os.path.isdir(path) else os.path.dirname(path)
    dirs = []
    cur = os.path.abspath(start)
    for _ in range(5):
        dirs.append(cur)
        parent = os.path.dirname(cur)
        if parent == cur:
            break
        cur = parent
    for d in dirs:
        for name in DATA_CANDIDATES:
            cand = os.path.join(d, name)
            if os.path.isfile(cand):
                return cand
    return None


def lammps_data_atoms_style(header):
    m = re.search(r"Atoms\s*#\s*(\S+)", header)
    return m.group(1).lower() if m else "atomic"


def parse_lammps_data(path, type_map=None):
    local_map = type_map or parse_lammps_masses(path)
    if not {"P", "O", "H"}.issubset(set(local_map.values())):
        raise ValueError(f"cannot infer P/O/H type map from Masses in {path}; provide --type-map")
    xlo = ylo = zlo = 0.0
    xhi = yhi = zhi = None
    atoms_header = ""
    atoms = []
    in_atoms = False
    style = "atomic"
    with open(path, "r", errors="replace") as f:
        for raw in f:
            line_no_comment = raw.split("#", 1)[0].strip()
            if "xlo xhi" in raw:
                p = raw.split()
                xlo, xhi = float(p[0]), float(p[1])
            elif "ylo yhi" in raw:
                p = raw.split()
                ylo, yhi = float(p[0]), float(p[1])
            elif "zlo zhi" in raw:
                p = raw.split()
                zlo, zhi = float(p[0]), float(p[1])
            if raw.strip().startswith("Atoms"):
                atoms_header = raw.strip()
                style = lammps_data_atoms_style(atoms_header)
                in_atoms = True
                continue
            if in_atoms:
                if not line_no_comment:
                    continue
                if re.match(r"^[A-Za-z]", line_no_comment):
                    break
                parts = line_no_comment.split()
                if len(parts) < 5:
                    continue
                atom_id = int(parts[0])
                if style == "atomic":
                    typ = int(parts[1]); xyz0 = 2
                elif style in ("molecular", "bond"):
                    typ = int(parts[2]); xyz0 = 3
                elif style == "charge":
                    typ = int(parts[1]); xyz0 = 3
                elif style == "full":
                    typ = int(parts[2]); xyz0 = 4
                else:
                    typ = int(parts[1]); xyz0 = 2
                sym = local_map.get(typ)
                if sym in ("P", "O", "H"):
                    atoms.append((atom_id, sym, float(parts[xyz0]), float(parts[xyz0 + 1]), float(parts[xyz0 + 2])))
    if xhi is None or yhi is None or zhi is None:
        raise ValueError(f"missing orthorhombic box in {path}")
    atoms.sort(key=lambda x: x[0])
    ids = [a[0] for a in atoms]
    symbols = [a[1] for a in atoms]
    coords = [[a[2], a[3], a[4]] for a in atoms]
    lattice = [[xhi - xlo, 0, 0], [0, yhi - ylo, 0], [0, 0, zhi - zlo]]
    return [Frame(os.path.basename(path), 0, ids, symbols, coords, lattice)]


def read_lammpstrj(path, type_map, stride=1):
    if not type_map:
        data = find_nearby_data(path)
        if data:
            type_map = parse_lammps_masses(data)
    if not type_map or not {"P", "O", "H"}.issubset(set(type_map.values())):
        raise ValueError(f"cannot infer P/O/H type map for {path}; provide --type-map or --data")
    seen = 0
    with open(path, "r", errors="replace") as f:
        while True:
            line = f.readline()
            if not line:
                break
            if not line.startswith("ITEM: TIMESTEP"):
                continue
            step = int(f.readline().strip())
            if not f.readline().startswith("ITEM: NUMBER OF ATOMS"):
                raise ValueError(f"bad NUMBER OF ATOMS header in {path}")
            natoms = int(f.readline().strip())
            box_header = f.readline().strip()
            if not box_header.startswith("ITEM: BOX BOUNDS"):
                raise ValueError(f"bad BOX BOUNDS header in {path}")
            box = []
            for _ in range(3):
                p = f.readline().split()
                box.append((float(p[0]), float(p[1])))
            atom_header = f.readline().strip().split()[2:]
            col = {name: i for i, name in enumerate(atom_header)}
            keep = seen % stride == 0
            seen += 1
            ids, symbols, coords = [], [], []
            for _ in range(natoms):
                p = f.readline().split()
                if not keep:
                    continue
                typ = int(p[col["type"]])
                sym = type_map.get(typ)
                if sym in ("P", "O", "H"):
                    ids.append(int(p[col["id"]]))
                    symbols.append(sym)
                    coords.append([float(p[col["x"]]), float(p[col["y"]]), float(p[col["z"]])])
            if keep:
                order = np.argsort(ids)
                lattice = [[box[0][1] - box[0][0], 0, 0], [0, box[1][1] - box[1][0], 0], [0, 0, box[2][1] - box[2][0]]]
                yield Frame(os.path.basename(path), step, np.asarray(ids)[order], np.asarray(symbols)[order], np.asarray(coords)[order], lattice)


def parse_vasp_symbols_counts(lines):
    scale = float(lines[1].split()[0])
    lattice = np.array([[float(x) for x in lines[i].split()[:3]] for i in range(2, 5)], dtype=float) * scale
    idx = 5
    maybe_symbols = lines[idx].split()
    if all(re.match(r"^[A-Za-z][A-Za-z0-9_+-]*$", x) for x in maybe_symbols):
        symbols = [re.match(r"([A-Za-z]+)", x).group(1) for x in maybe_symbols]
        idx += 1
        counts = [int(x) for x in lines[idx].split()]
    else:
        raise ValueError("VASP file has no element-symbol line; provide a VASP5 POSCAR/CONTCAR/XDATCAR")
    idx += 1
    return scale, lattice, symbols, counts, idx


def parse_poscar(path):
    with open(path, "r", errors="replace") as f:
        lines = [line.rstrip() for line in f if line.strip()]
    scale, lattice, syms, counts, idx = parse_vasp_symbols_counts(lines)
    if lines[idx].lower().startswith("s"):
        idx += 1
    mode = lines[idx].strip().lower()
    idx += 1
    coords = []
    symbols = []
    ids = []
    atom_id = 1
    for sym, count in zip(syms, counts):
        for _ in range(count):
            p = lines[idx].split()
            vec = np.array([float(p[0]), float(p[1]), float(p[2])], dtype=float)
            if mode.startswith("d"):
                xyz = vec @ lattice
            else:
                xyz = vec * scale
            if sym in ("P", "O", "H"):
                ids.append(atom_id); symbols.append(sym); coords.append(xyz)
            idx += 1; atom_id += 1
    return [Frame(os.path.basename(path), 0, ids, symbols, coords, lattice)]


def parse_xdatcar(path, stride=1):
    with open(path, "r", errors="replace") as f:
        lines = [line.rstrip() for line in f if line.strip()]
    _, lattice, syms, counts, idx = parse_vasp_symbols_counts(lines)
    total = sum(counts)
    frame_no = 0
    while idx < len(lines):
        if not lines[idx].lower().startswith("direct"):
            idx += 1
            continue
        frame_no += 1
        idx += 1
        keep = (frame_no - 1) % stride == 0
        ids, symbols, coords = [], [], []
        atom_id = 1
        for sym, count in zip(syms, counts):
            for _ in range(count):
                p = lines[idx].split()
                if keep and sym in ("P", "O", "H"):
                    frac = np.array([float(p[0]), float(p[1]), float(p[2])], dtype=float)
                    ids.append(atom_id); symbols.append(sym); coords.append(frac @ lattice)
                idx += 1; atom_id += 1
        if keep:
            yield Frame(os.path.basename(path), frame_no, ids, symbols, coords, lattice)
        if total == 0:
            break


def outcar_symbols_counts(path):
    titles = []
    counts = None
    with open(path, "r", errors="replace") as f:
        for line in f:
            if "TITEL" in line and "=" in line:
                right = line.split("=", 1)[1].strip()
                parts = right.split()
                cand = parts[1] if len(parts) > 1 else parts[0]
                sym = re.match(r"([A-Z][a-z]?)", cand)
                if sym and sym.group(1) not in titles:
                    titles.append(sym.group(1))
            if "ions per type" in line:
                counts = [int(x) for x in line.split("=")[1].split()]
                break
    if titles and counts and len(titles) >= len(counts):
        return titles[:len(counts)], counts
    sibling = os.path.join(os.path.dirname(path), "POSCAR")
    if not os.path.isfile(sibling):
        sibling = os.path.join(os.path.dirname(path), "CONTCAR")
    if os.path.isfile(sibling):
        with open(sibling, "r", errors="replace") as f:
            lines = [line.rstrip() for line in f if line.strip()]
        _, _, syms, counts, _ = parse_vasp_symbols_counts(lines)
        return syms, counts
    raise ValueError(f"cannot infer OUTCAR symbols/counts for {path}")


def parse_outcar(path, stride=1):
    syms, counts = outcar_symbols_counts(path)
    lattice = None
    frame_no = 0
    with open(path, "r", errors="replace") as f:
        lines = iter(f)
        for line in lines:
            if "direct lattice vectors" in line:
                vecs = []
                for _ in range(3):
                    p = next(lines).split()
                    vecs.append([float(p[0]), float(p[1]), float(p[2])])
                lattice = np.array(vecs, dtype=float)
            if line.startswith(" POSITION") and "TOTAL-FORCE" in line:
                next(lines)
                frame_no += 1
                keep = (frame_no - 1) % stride == 0
                ids, symbols, coords = [], [], []
                atom_id = 1
                for sym, count in zip(syms, counts):
                    for _ in range(count):
                        p = next(lines).split()
                        if keep and sym in ("P", "O", "H"):
                            ids.append(atom_id); symbols.append(sym); coords.append([float(p[0]), float(p[1]), float(p[2])])
                        atom_id += 1
                if keep:
                    if lattice is None:
                        raise ValueError(f"no lattice before POSITION block in {path}")
                    yield Frame(os.path.basename(path), frame_no, ids, symbols, coords, lattice)


def mic_delta(delta, lattice):
    inv_lat = np.linalg.inv(lattice)
    frac = delta @ inv_lat
    frac -= np.round(frac)
    return frac @ lattice


def angle_deg(v1, v2):
    n1 = float(np.linalg.norm(v1)); n2 = float(np.linalg.norm(v2))
    if n1 == 0.0 or n2 == 0.0:
        return float("nan")
    c = float(np.dot(v1, v2) / (n1 * n2))
    return math.degrees(math.acos(max(-1.0, min(1.0, c))))


def analyze_frames(dataset, frames, strict, loose):
    summary = None
    events = []
    identity = Counter()
    cn_dist = Counter()
    per_p = defaultdict(lambda: {"sum": 0, "min": 999, "max": -1, "counts": Counter()})
    loose_per_p = defaultdict(lambda: {"sum": 0, "min": 999, "max": -1, "counts": Counter()})
    strict_pop_counts = []
    loose_pop_counts = []
    strict_all4 = 0
    loose_all4 = 0
    steps = []
    min_second = []
    final_rows = []
    for frame in frames:
        p_idx = np.where(frame.symbols == "P")[0]
        o_idx = np.where(frame.symbols == "O")[0]
        if len(p_idx) < 2 or len(o_idx) == 0:
            continue
        P = frame.coords[p_idx]
        O = frame.coords[o_idx]
        p_ids = frame.ids[p_idx]
        o_ids = frame.ids[o_idx]
        delta = P[None, :, :] - O[:, None, :]
        delta = mic_delta(delta, frame.lattice)
        dist = np.sqrt((delta * delta).sum(axis=2))
        order = np.argsort(dist, axis=1)[:, :2]
        d2 = np.take_along_axis(dist, order, axis=1)[:, 1]
        min_second.append(float(d2.min()))
        bridge_rows = np.where(d2 <= loose)[0]
        strict_count = 0
        for oirow in bridge_rows:
            ps0 = int(order[oirow, 0]); ps1 = int(order[oirow, 1])
            p1 = int(p_ids[ps0]); p2 = int(p_ids[ps1]); oid = int(o_ids[oirow])
            d1 = float(dist[oirow, ps0]); d2v = float(dist[oirow, ps1])
            v1 = delta[oirow, ps0]; v2 = delta[oirow, ps1]
            ppv = mic_delta(P[ps1] - P[ps0], frame.lattice)
            cls = "strict" if d1 <= strict and d2v <= strict else "loose_only"
            if cls == "strict":
                strict_count += 1
            if p2 < p1:
                p1, p2 = p2, p1
                d1, d2v = d2v, d1
            identity[(dataset, cls, oid, p1, p2)] += 1
            events.append({
                "dataset": dataset, "frame": frame.step, "class": cls,
                "O_id": oid, "P1_id": p1, "P2_id": p2,
                "d_OP1": f"{d1:.6f}", "d_OP2": f"{d2v:.6f}",
                "d_PP": f"{float(np.linalg.norm(ppv)):.6f}",
                "angle_POP": f"{angle_deg(v1, v2):.3f}",
            })
        strict_pop_counts.append(strict_count)
        loose_pop_counts.append(len(bridge_rows))
        strict_cn = (dist <= strict).sum(axis=0).astype(int)
        loose_cn = (dist <= loose).sum(axis=0).astype(int)
        if np.all(strict_cn == 4):
            strict_all4 += 1
        if np.all(loose_cn == 4):
            loose_all4 += 1
        for i, pid in enumerate(p_ids):
            sc = int(strict_cn[i]); lc = int(loose_cn[i])
            cn_dist[("strict", sc)] += 1
            cn_dist[("loose", lc)] += 1
            rec = per_p[int(pid)]
            rec["sum"] += sc; rec["min"] = min(rec["min"], sc); rec["max"] = max(rec["max"], sc); rec["counts"][sc] += 1
            lrec = loose_per_p[int(pid)]
            lrec["sum"] += lc; lrec["min"] = min(lrec["min"], lc); lrec["max"] = max(lrec["max"], lc); lrec["counts"][lc] += 1
        final_rows = []
        for i, pid in enumerate(p_ids):
            close = np.where(dist[:, i] <= strict)[0]
            loose_close = np.where(dist[:, i] <= loose)[0]
            final_rows.append({
                "dataset": dataset, "P_id": int(pid),
                "strict_CN_final": int(strict_cn[i]),
                "loose_CN_final": int(loose_cn[i]),
                "strict_O_final": ",".join(f"O{int(o_ids[j])}:{float(dist[j, i]):.3f}" for j in close),
                "loose_O_final": ",".join(f"O{int(o_ids[j])}:{float(dist[j, i]):.3f}" for j in loose_close),
            })
        steps.append(frame.step)
    n = len(steps)
    if n == 0:
        return None, [], [], [], []
    summary = {
        "dataset": dataset,
        "frames": n,
        "first_frame": steps[0],
        "last_frame": steps[-1],
        "strict_POP_frames": sum(1 for x in strict_pop_counts if x > 0),
        "loose_POP_frames": sum(1 for x in loose_pop_counts if x > 0),
        "max_strict_POP": max(strict_pop_counts),
        "max_loose_POP": max(loose_pop_counts),
        "final_strict_POP": strict_pop_counts[-1],
        "final_loose_POP": loose_pop_counts[-1],
        "strict_all_P_CN4_frames": strict_all4,
        "strict_all_P_CN4_pct": f"{strict_all4 / n * 100:.6f}",
        "loose_all_P_CN4_frames": loose_all4,
        "loose_all_P_CN4_pct": f"{loose_all4 / n * 100:.6f}",
        "global_min_second_nearest_PO": f"{min(min_second):.6f}" if min_second else "NA",
    }
    ident_rows = [
        {"dataset": d, "class": cls, "O_id": oid, "P1_id": p1, "P2_id": p2, "frames": count}
        for (d, cls, oid, p1, p2), count in identity.items()
    ]
    dist_rows = [{"dataset": dataset, "cutoff": k[0], "CN": k[1], "P_frames": v} for k, v in sorted(cn_dist.items())]
    per_p_rows = []
    for pid in sorted(per_p):
        rec = per_p[pid]; lrec = loose_per_p[pid]
        per_p_rows.append({
            "dataset": dataset, "P_id": pid,
            "strict_CN_avg": f"{rec['sum'] / n:.6f}", "strict_CN_min": rec["min"], "strict_CN_max": rec["max"],
            "loose_CN_avg": f"{lrec['sum'] / n:.6f}", "loose_CN_min": lrec["min"], "loose_CN_max": lrec["max"],
        })
    return summary, events, ident_rows, dist_rows, per_p_rows + final_rows


def write_tsv(path, rows):
    if not rows:
        with open(path, "w", newline="") as f:
            f.write("empty\n")
        return
    fields = []
    for row in rows:
        for key in row:
            if key not in fields:
                fields.append(key)
    with open(path, "w", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=fields, delimiter="\t", extrasaction="ignore")
        writer.writeheader()
        writer.writerows(rows)


def is_complete_task(path):
    return (
        os.path.isfile(os.path.join(path, "final.data"))
        or os.path.isfile(os.path.join(path, "final_continue.data"))
        or os.path.isfile(os.path.join(path, "restart", "final.restart"))
        or os.path.isfile(os.path.join(path, "restart", "final_continue.restart"))
    )


def discover_targets(path, include_partial=False):
    if os.path.isfile(path):
        return [(path, os.path.basename(path), None)]
    found = []
    tasks_dir = os.path.join(path, "tasks")
    if os.path.isdir(tasks_dir):
        for name in sorted(os.listdir(tasks_dir)):
            task_dir = os.path.join(tasks_dir, name)
            if not os.path.isdir(task_dir):
                continue
            if not include_partial and not is_complete_task(task_dir):
                continue
            traj_dir = os.path.join(task_dir, "traj")
            if os.path.isdir(traj_dir):
                for fn in sorted(os.listdir(traj_dir)):
                    if fn.endswith(".lammpstrj"):
                        found.append((os.path.join(traj_dir, fn), f"{name}:{fn}", task_dir))
        return found
    for root, _, files in os.walk(path):
        for fn in sorted(files):
            upper = fn.upper()
            if fn.endswith((".lammpstrj", ".lmp", ".data")) or upper in ("POSCAR", "CONTCAR", "XDATCAR", "OUTCAR"):
                found.append((os.path.join(root, fn), os.path.relpath(os.path.join(root, fn), path), root))
    return found


def frames_for_file(path, args):
    lower = os.path.basename(path).lower()
    upper = os.path.basename(path).upper()
    type_map = parse_type_map(args.type_map)
    if args.data:
        type_map = type_map or parse_lammps_masses(args.data)
    if lower.endswith(".lammpstrj"):
        return read_lammpstrj(path, type_map, args.stride)
    if lower.endswith((".lmp", ".data")):
        return parse_lammps_data(path, type_map)
    if upper in ("POSCAR", "CONTCAR") or upper.startswith("POSCAR") or upper.startswith("CONTCAR"):
        return parse_poscar(path)
    if upper == "XDATCAR" or upper.startswith("XDATCAR"):
        return parse_xdatcar(path, args.stride)
    if upper == "OUTCAR" or upper.startswith("OUTCAR"):
        return parse_outcar(path, args.stride)
    raise ValueError(f"unsupported file: {path}")


def main():
    parser = argparse.ArgumentParser(description="Analyze P-O-P bridges and P-O coordination in P-O-H structures/trajectories.")
    parser.add_argument("targets", nargs="+", help="Files or directories to analyze")
    parser.add_argument("--out", help="Output directory")
    parser.add_argument("--no-write", action="store_true", help="Print summary only; do not write output files")
    parser.add_argument("--strict", type=float, default=2.00, help="Strict P-O cutoff in Angstrom")
    parser.add_argument("--loose", type=float, default=2.30, help="Loose P-O cutoff in Angstrom")
    parser.add_argument("--stride", type=int, default=1, help="Analyze every Nth trajectory frame")
    parser.add_argument("--type-map", help="LAMMPS type map, e.g. 1:P,2:O,3:H")
    parser.add_argument("--data", help="LAMMPS data file for Masses/type inference")
    parser.add_argument("--include-partial", action="store_true", help="Include unfinished batch tasks")
    args = parser.parse_args()

    all_summary, all_events, all_ident, all_dist, all_perp, skipped = [], [], [], [], [], []
    for target in args.targets:
        for path, label, _ in discover_targets(target, args.include_partial):
            try:
                frames = frames_for_file(path, args)
                summary, events, ident, dist_rows, per_p_rows = analyze_frames(label, frames, args.strict, args.loose)
                if summary is None:
                    skipped.append({"dataset": label, "path": path, "reason": "no P/O analysis frames"})
                    continue
                all_summary.append(summary)
                all_events.extend(events)
                all_ident.extend(ident)
                all_dist.extend(dist_rows)
                all_perp.extend(per_p_rows)
                print(f"{label}: frames={summary['frames']} strict_POP_frames={summary['strict_POP_frames']} loose_POP_frames={summary['loose_POP_frames']} strict_all_P_CN4={summary['strict_all_P_CN4_frames']}/{summary['frames']}")
            except Exception as exc:
                skipped.append({"dataset": label, "path": path, "reason": str(exc)})
                print(f"SKIP {label}: {exc}", file=sys.stderr)

    if args.no_write:
        if skipped:
            print("SKIPPED")
            for row in skipped:
                print(f"{row['dataset']}: {row['reason']}")
        return

    out = args.out or os.path.abspath("poh_bond_analysis_" + datetime.now().strftime("%Y%m%d_%H%M%S"))
    os.makedirs(out, exist_ok=True)
    write_tsv(os.path.join(out, "summary.tsv"), all_summary)
    write_tsv(os.path.join(out, "pop_bridge_events.tsv"), all_events)
    write_tsv(os.path.join(out, "pop_bridge_identity_counts.tsv"), all_ident)
    write_tsv(os.path.join(out, "po_coord_distribution.tsv"), all_dist)
    write_tsv(os.path.join(out, "po_coord_perP_final.tsv"), all_perp)
    write_tsv(os.path.join(out, "skipped.tsv"), skipped)
    with open(os.path.join(out, "ANALYSIS_REPORT.md"), "w", newline="") as f:
        f.write("# P-O-P bridges and phosphorus coordination\n\n")
        f.write(f"Strict P-O cutoff: {args.strict} A. Loose P-O cutoff: {args.loose} A.\n\n")
        f.write("| dataset | frames | strict P-O-P frames | loose P-O-P frames | strict all-P CN4 frames | final strict P-O-P | final loose P-O-P |\n")
        f.write("|---|---:|---:|---:|---:|---:|---:|\n")
        for row in all_summary:
            f.write(f"| {row['dataset']} | {row['frames']} | {row['strict_POP_frames']} | {row['loose_POP_frames']} | {row['strict_all_P_CN4_frames']} ({row['strict_all_P_CN4_pct']}%) | {row['final_strict_POP']} | {row['final_loose_POP']} |\n")
        if skipped:
            f.write("\n## Skipped\n\n")
            for row in skipped:
                f.write(f"- `{row['dataset']}`: {row['reason']}\n")
    print(f"OUTDIR {out}")


if __name__ == "__main__":
    main()

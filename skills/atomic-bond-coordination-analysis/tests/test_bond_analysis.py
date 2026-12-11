"""Synthetic periodic structures with analytically known P–O contacts."""

import csv
from pathlib import Path
import subprocess
import sys

import pytest


SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "analyze_poh_bonds.py"


def analyze(structure, *options):
    output = structure.parent / "analysis"
    subprocess.run(
        [sys.executable, str(SCRIPT), str(structure), "--out", str(output), *options],
        check=True,
        capture_output=True,
        text=True,
    )
    return output


def read_rows(output, name):
    with (output / name).open(encoding="utf-8", newline="") as stream:
        return list(csv.DictReader(stream, delimiter="\t"))


def test_poscar_periodic_bridge_and_coordination(tmp_path):
    # O3 bridges P1 and P2 across x=0. O4-O6 are terminal on P1, O7 on P2.
    structure = tmp_path / "POSCAR"
    structure.write_text(
        """Periodic P-O-H example
1.0
16 0 0
0 16 0
0 0 16
P O H
2 5 1
Cartesian
1.5 8 8
14.5 8 8
0 8 8
1.5 9.5 8
1.5 6.5 8
1.5 8 9.5
14.5 9.5 8
1.5 8 7
""",
        encoding="utf-8",
    )
    output = analyze(structure)
    event, = read_rows(output, "pop_bridge_events.tsv")
    assert (event["class"], event["O_id"], event["P1_id"], event["P2_id"]) == (
        "strict", "3", "1", "2"
    )
    assert [float(event[key]) for key in ("d_OP1", "d_OP2", "d_PP", "angle_POP")] == (
        pytest.approx([1.5, 1.5, 3.0, 180.0])
    )
    final = {
        row["P_id"]: row for row in read_rows(output, "po_coord_perP_final.tsv")
        if row["strict_CN_final"]
    }
    assert {pid: row["strict_CN_final"] for pid, row in final.items()} == {"1": "4", "2": "2"}
    assert final["1"]["strict_O_final"] == "O3:1.500,O4:1.500,O5:1.500,O6:1.500"
    assert final["2"]["strict_O_final"] == "O3:1.500,O7:1.500"


def test_lammps_events_follow_atom_ids_through_cutoffs(tmp_path):
    # Change atom row order. The smaller P ID belongs to the farther P at step 20.
    frames = []
    for step, oxygen_x in [(0, 0), (10, 0.5), (20, 0.625), (30, 7.5)]:
        atoms = ["21 1 1.5 8 8", f"42 2 {oxygen_x} 8 8", "8 1 14.5 8 8", "7 3 8 8 8"]
        if step in (10, 30):
            atoms.reverse()
        frames.extend([
            "ITEM: TIMESTEP", str(step), "ITEM: NUMBER OF ATOMS", "4",
            "ITEM: BOX BOUNDS pp pp pp", "0 16", "0 16", "0 16",
            "ITEM: ATOMS id type x y z", *atoms,
        ])
    trajectory = tmp_path / "synthetic.lammpstrj"
    trajectory.write_text("\n".join(frames) + "\n", encoding="utf-8")
    output = analyze(trajectory, "--type-map", "1:P,2:O,3:H")
    events = read_rows(output, "pop_bridge_events.tsv")
    assert [(row["frame"], row["class"]) for row in events] == [
        ("0", "strict"), ("10", "strict"), ("20", "loose_only"),
    ]
    assert {(row["O_id"], row["P1_id"], row["P2_id"]) for row in events} == {("42", "8", "21")}
    assert float(events[1]["d_OP1"]) == pytest.approx(2.0)
    assert float(events[2]["d_OP1"]) == pytest.approx(2.125)
    assert float(events[2]["d_OP2"]) == pytest.approx(0.875)
    identities = read_rows(output, "pop_bridge_identity_counts.tsv")
    assert {row["class"]: int(row["frames"]) for row in identities} == {"strict": 2, "loose_only": 1}
    summary, = read_rows(output, "summary.tsv")
    assert tuple(summary[key] for key in (
        "frames", "strict_POP_frames", "loose_POP_frames", "final_loose_POP"
    )) == ("4", "2", "3", "0")
    counts = read_rows(output, "po_coord_distribution.tsv")
    assert {(row["cutoff"], int(row["CN"])): int(row["P_frames"]) for row in counts} == {
        ("strict", 0): 3, ("strict", 1): 5, ("loose", 0): 2, ("loose", 1): 6,
    }


def test_lammps_data_uses_two_closest_phosphorus_atoms_per_bridge(tmp_path):
    structure = tmp_path / "synthetic.data"
    structure.write_text(
        """Synthetic three-neighbor oxygen

5 atoms
3 atom types

0 16 xlo xhi
0 16 ylo yhi
0 16 zlo zhi

Masses

1 30.974
2 15.999
3 1.008

Atoms # atomic

1 2 8 8 8
2 1 9 8 8
3 1 8 9.5 8
4 1 8 8 9.75
5 3 8 8 7
""",
        encoding="utf-8",
    )
    output = analyze(structure)
    event, = read_rows(output, "pop_bridge_events.tsv")
    assert (event["O_id"], event["P1_id"], event["P2_id"]) == ("1", "2", "3")
    assert float(event["angle_POP"]) == pytest.approx(90.0)
    distribution = read_rows(output, "po_coord_distribution.tsv")
    assert {(r["cutoff"], r["CN"], r["P_frames"]) for r in distribution} == {
        ("strict", "1", "3"), ("loose", "1", "3"),
    }

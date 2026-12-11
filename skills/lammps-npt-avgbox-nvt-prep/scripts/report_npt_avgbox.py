#!/usr/bin/env python3
"""Report an equal-volume cubic length from a LAMMPS NPT thermo log."""

from __future__ import annotations

import argparse
import math
import re
import statistics
from pathlib import Path


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description=(
            "Average the latter part of a LAMMPS NPT thermo log and report "
            "the mean volume and equal-volume cubic box length. No structure "
            "files are created or modified."
        )
    )
    parser.add_argument("--log", required=True, help="LAMMPS log from the NPT run")
    parser.add_argument(
        "--start-fraction",
        type=float,
        default=0.25,
        help=(
            "Discard this leading fraction of the NPT step range before "
            "averaging; default 0.25 keeps the latter three quarters."
        ),
    )
    parser.add_argument(
        "--units",
        choices=("metal",),
        default="metal",
        help="LAMMPS unit style. Only metal is currently supported.",
    )
    return parser.parse_args()


def parse_thermo_rows(log_path: Path) -> list[dict[str, float]]:
    rows: list[dict[str, float]] = []
    headers: list[str] | None = None
    numeric = re.compile(r"^[+-]?(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][+-]?\d+)?$")

    for raw in log_path.read_text(encoding="utf-8", errors="replace").splitlines():
        parts = raw.split()
        if not parts:
            continue
        lowered = {part.lower() for part in parts}
        if "step" in lowered and ("vol" in lowered or "volume" in lowered):
            headers = parts
            continue
        if headers is None or len(parts) < len(headers):
            continue
        values = parts[: len(headers)]
        if not all(numeric.match(value) for value in values):
            continue
        rows.append({header: float(value) for header, value in zip(headers, values)})

    if not rows:
        raise RuntimeError(f"no thermo rows with Step and Volume/Vol found in {log_path}")
    return rows


def find_value(row: dict[str, float], *names: str) -> float | None:
    wanted = {name.lower() for name in names}
    for key, value in row.items():
        if key.lower() in wanted:
            return value
    return None


def average_latter_rows(
    rows: list[dict[str, float]], start_fraction: float
) -> tuple[list[dict[str, float]], float, float, float]:
    if not 0.0 <= start_fraction < 1.0:
        raise ValueError("--start-fraction must be in [0, 1)")

    steps = [find_value(row, "Step") for row in rows]
    if any(step is None for step in steps):
        raise RuntimeError("thermo rows do not contain a Step column")
    numeric_steps = [float(step) for step in steps if step is not None]
    first = min(numeric_steps)
    last = max(numeric_steps)
    cutoff = first + start_fraction * (last - first)
    selected = [
        row
        for row in rows
        if (step := find_value(row, "Step")) is not None and step >= cutoff
    ]
    if not selected:
        raise RuntimeError("averaging window selected no thermo rows")
    return selected, cutoff, first, last


def column_values(rows: list[dict[str, float]], *names: str) -> list[float]:
    values: list[float] = []
    for row in rows:
        value = find_value(row, *names)
        if value is not None:
            values.append(value)
    return values


def main() -> None:
    args = parse_args()
    rows = parse_thermo_rows(Path(args.log))
    selected, cutoff, first_step, last_step = average_latter_rows(
        rows, args.start_fraction
    )

    volumes = column_values(selected, "Volume", "Vol")
    if len(volumes) != len(selected):
        raise RuntimeError("one or more selected thermo rows lack a volume value")
    if any(not math.isfinite(volume) or volume <= 0.0 for volume in volumes):
        raise RuntimeError("selected thermo rows contain non-finite or non-positive volume")

    avg_volume = statistics.fmean(volumes)
    volume_stddev = statistics.pstdev(volumes)
    equal_volume_length = avg_volume ** (1.0 / 3.0)
    temperatures = column_values(selected, "Temp")
    pressures = column_values(selected, "Press")

    print(f"rows_total={len(rows)}")
    print(f"rows_averaged={len(selected)}")
    print(f"step_first={first_step:.6f}")
    print(f"step_last={last_step:.6f}")
    print(f"step_cutoff={cutoff:.6f}")
    print(f"avg_volume_angstrom3={avg_volume:.12f}")
    print(f"volume_stddev_angstrom3={volume_stddev:.12f}")
    print(f"volume_relative_stddev_percent={100.0 * volume_stddev / avg_volume:.6f}")
    print(f"volume_min_angstrom3={min(volumes):.12f}")
    print(f"volume_max_angstrom3={max(volumes):.12f}")
    print(f"equal_volume_cubic_length_angstrom={equal_volume_length:.12f}")
    if temperatures:
        print(f"avg_temp_kelvin={statistics.fmean(temperatures):.6f}")
    if pressures:
        print(f"avg_press_bar={statistics.fmean(pressures):.6f}")


if __name__ == "__main__":
    main()

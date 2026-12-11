from __future__ import annotations

import math
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path


SKILL_ROOT = Path(__file__).resolve().parents[1]
SCRIPT = SKILL_ROOT / "scripts" / "report_npt_avgbox.py"


class ReportNptAvgboxCliTests(unittest.TestCase):
    def test_reports_latter_three_quarters_without_writing_structures(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            log = root / "lammps_npt.log"
            log.write_text(
                """LAMMPS test log
Step Temp Press Vol
0 300 1 512
100 400 2 729
200 500 3 1000
300 600 4 1331
400 700 5 1728
Loop time of 1.0 on 1 procs for 400 steps
""",
                encoding="utf-8",
            )

            result = subprocess.run(
                [sys.executable, str(SCRIPT), "--log", str(log)],
                cwd=root,
                capture_output=True,
                text=True,
                check=False,
            )

            self.assertEqual(result.returncode, 0, result.stderr)
            values = dict(
                line.split("=", 1)
                for line in result.stdout.splitlines()
                if "=" in line
            )
            expected_volume = (729.0 + 1000.0 + 1331.0 + 1728.0) / 4.0
            self.assertEqual(values["rows_total"], "5")
            self.assertEqual(values["rows_averaged"], "4")
            self.assertAlmostEqual(float(values["step_cutoff"]), 100.0)
            self.assertAlmostEqual(float(values["avg_volume_angstrom3"]), expected_volume)
            self.assertAlmostEqual(
                float(values["equal_volume_cubic_length_angstrom"]),
                math.pow(expected_volume, 1.0 / 3.0),
            )
            self.assertAlmostEqual(float(values["avg_temp_kelvin"]), 550.0)
            self.assertAlmostEqual(float(values["avg_press_bar"]), 3.5)
            self.assertGreater(float(values["volume_stddev_angstrom3"]), 0.0)
            self.assertEqual(sorted(path.name for path in root.iterdir()), [log.name])

    def test_help_has_no_structure_rewrite_arguments(self) -> None:
        result = subprocess.run(
            [sys.executable, str(SCRIPT), "--help"],
            capture_output=True,
            text=True,
            check=False,
        )

        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertNotIn("--data", result.stdout)
        self.assertNotIn("--out-data", result.stdout)
        self.assertNotIn("--out-poscar", result.stdout)
        self.assertNotIn("--type-symbols", result.stdout)


if __name__ == "__main__":
    unittest.main()

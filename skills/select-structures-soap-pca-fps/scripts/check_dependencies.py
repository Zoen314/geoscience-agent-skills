#!/usr/bin/env python
"""Report whether the selector's runtime dependencies are importable."""

from __future__ import annotations

import importlib.metadata
import json
import sys


PACKAGES = {
    "numpy": "numpy",
    "ase": "ase",
    "dscribe": "dscribe",
    "scikit-learn": "sklearn",
    "PyYAML": "yaml",
}


def main() -> int:
    result = {"python": sys.version.split()[0], "executable": sys.executable, "packages": {}}
    missing = []
    for distribution, module in PACKAGES.items():
        try:
            __import__(module)
            version = importlib.metadata.version(distribution)
            result["packages"][distribution] = {"available": True, "version": version}
        except (ImportError, importlib.metadata.PackageNotFoundError):
            result["packages"][distribution] = {"available": False, "version": None}
            missing.append(distribution)
    result["ready"] = not missing
    result["missing"] = missing
    print(json.dumps(result, indent=2, sort_keys=True))
    return 0 if not missing else 1


if __name__ == "__main__":
    raise SystemExit(main())

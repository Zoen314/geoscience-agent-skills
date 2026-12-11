from __future__ import annotations

import json
import sys
from pathlib import Path

import numpy as np
import pytest
import yaml
from ase import Atoms
from ase.io import read, write


SCRIPTS = Path(__file__).resolve().parents[1] / "scripts"
sys.path.insert(0, str(SCRIPTS))

from run_selector import PipelineError, run_pipeline  # noqa: E402
from soap_backend import (  # noqa: E402
    SoapBackend,
    canonical_power_spectrum_weights,
    discover_species,
    normalize_power_spectrum,
    resolve_periodic,
    resolve_worker_count,
)


def _molecules() -> list[Atoms]:
    return [
        Atoms("OH2", positions=[[0, 0, 0], [0.96, 0, 0], [-0.24, 0.93, 0]]),
        Atoms(
            "CH4",
            positions=[
                [0, 0, 0],
                [0.63, 0.63, 0.63],
                [-0.63, -0.63, 0.63],
                [-0.63, 0.63, -0.63],
                [0.63, -0.63, -0.63],
            ],
        ),
        Atoms("NH3", positions=[[0, 0, 0], [0.94, 0, 0], [-0.47, 0.81, 0], [-0.47, -0.81, 0]]),
        Atoms("NaCl", positions=[[0, 0, 0], [2.36, 0, 0]]),
    ]


def _write_config(path: Path) -> None:
    path.write_text(
        yaml.safe_dump(
            {
                "schema_version": "soap-pca-fps-config-v1",
                "input": {"species": "auto", "periodic": "auto", "wrap_copy": True},
                "soap": {
                    "r_cut_A": 3.0,
                    "n_max": 2,
                    "l_max": 2,
                    "sigma_A": 0.3,
                    "rbf": "gto",
                    "compression": {"mode": "off"},
                    "dtype": "float32",
                    "normalize_L2": True,
                    "symmetric_term_weighting": "canonical_sqrt2",
                    "kernel_exponent": 1,
                },
                "pca": {
                    "enabled": True,
                    "dimensions": 2,
                    "fit_sample_cap": 100,
                    "random_state": 17,
                    "n_oversamples": 4,
                    "iterated_power": 2,
                    "power_iteration_normalizer": "QR",
                    "fallback_mode": "exact",
                },
                "selection": {
                    "budget": 3,
                    "local_fraction": 0.75,
                    "protected_fraction": 0.5,
                    "element_weights": {},
                    "coverage_floor": {
                        "group_by": ["family"],
                        "representatives_per_group": 1,
                        "numeric_fields": ["temperature"],
                    },
                },
                "fps": {"block_rows": 2},
                "runtime": {"n_jobs": 1},
                "limits": {
                    "max_raw_feature_count": 10_000,
                    "max_estimated_cache_gib": 1.0,
                },
                "publication": {"overwrite": False, "start_downstream": False},
            },
            sort_keys=False,
        ),
        encoding="utf-8",
    )


def test_species_and_periodicity_are_data_driven() -> None:
    frames = _molecules()
    assert discover_species(frames, "auto") == ("H", "C", "N", "O", "Na", "Cl")
    assert resolve_periodic(frames, "auto") is False
    frames[0].pbc = True
    with pytest.raises(PipelineError, match="mixed periodicity"):
        resolve_periodic(frames, "auto")


def test_worker_resolution_prefers_scheduler_and_caps_at_32() -> None:
    assert resolve_worker_count(
        "auto", max_n_jobs=32, environ={"SLURM_CPUS_PER_TASK": "64"}, cpu_count=8
    ) == 32
    assert resolve_worker_count("auto", max_n_jobs=32, environ={}, cpu_count=12) == 12
    assert resolve_worker_count(7, max_n_jobs=32, environ={}, cpu_count=64) == 7
    with pytest.raises(PipelineError, match="positive"):
        resolve_worker_count(0)
    with pytest.raises(PipelineError, match="positive"):
        resolve_worker_count("auto", max_n_jobs=0)


def test_batch_soap_uses_one_local_descriptor_and_supports_variable_sizes() -> None:
    frames = _molecules()[:2]
    backend = SoapBackend(
        species=("H", "C", "O"),
        periodic=False,
        settings={
            "r_cut_A": 3.0,
            "n_max": 2,
            "l_max": 2,
            "sigma_A": 0.3,
            "rbf": "gto",
            "compression": {"mode": "off"},
            "dtype": "float32",
            "normalize_L2": True,
            "symmetric_term_weighting": "canonical_sqrt2",
            "kernel_exponent": 1,
        },
    )

    class FakeLocal:
        def __init__(self, feature_count: int) -> None:
            self.feature_count = feature_count
            self.calls: list[tuple[int, int]] = []

        def create(self, batch, *, n_jobs):
            self.calls.append((len(batch), n_jobs))
            return [
                np.arange(1, len(frame) * self.feature_count + 1, dtype=np.float64).reshape(
                    len(frame), self.feature_count
                )
                for frame in batch
            ]

    fake = FakeLocal(backend.feature_count)
    backend.local = fake
    local, whole = backend.calculate(frames, n_jobs=32, batch_size=64)

    assert fake.calls == [(2, 2)]
    assert [matrix.shape[0] for matrix in local] == [3, 5]
    assert whole.shape == (2, backend.feature_count)
    assert np.isfinite(whole).all()


def test_canonical_weights_are_generic_in_species_and_basis_size() -> None:
    weights = canonical_power_spectrum_weights(
        species_count=3,
        n_max=2,
        l_max=1,
    )
    expected_features = (3 * 2) * (3 * 2 + 1) // 2 * 2
    expected_diagonal = 3 * 2 * 2
    assert weights.shape == (expected_features,)
    assert int(np.count_nonzero(weights == 1.0)) == expected_diagonal
    assert int(np.count_nonzero(np.isclose(weights, np.sqrt(2.0)))) == (
        expected_features - expected_diagonal
    )


def test_canonical_metric_differs_from_legacy_without_changing_shape() -> None:
    values = np.asarray([[1.0, 2.0, 3.0], [3.0, 2.0, 1.0]])
    canonical = normalize_power_spectrum(
        values,
        weights=np.asarray([1.0, np.sqrt(2.0), 1.0]),
        context="canonical",
    )
    legacy = normalize_power_spectrum(
        values,
        weights=np.ones(3),
        context="legacy",
    )
    assert canonical.shape == legacy.shape == values.shape
    assert not np.allclose(canonical, legacy)


def test_whole_frame_soap_is_rotation_translation_and_permutation_invariant() -> None:
    frame = _molecules()[1]
    angle = np.deg2rad(37.0)
    rotation = np.asarray(
        [[np.cos(angle), -np.sin(angle), 0], [np.sin(angle), np.cos(angle), 0], [0, 0, 1]],
        dtype=np.float64,
    )
    transformed = frame.copy()
    transformed.positions = transformed.positions @ rotation.T + np.asarray([3.0, -2.0, 1.0])
    transformed = transformed[[2, 0, 4, 1, 3]]

    backend = SoapBackend(
        species=("H", "C"),
        periodic=False,
        settings={
            "r_cut_A": 3.0,
            "n_max": 2,
            "l_max": 2,
            "sigma_A": 0.3,
            "rbf": "gto",
            "compression": {"mode": "off"},
            "dtype": "float32",
            "normalize_L2": True,
            "symmetric_term_weighting": "canonical_sqrt2",
            "kernel_exponent": 1,
        },
    )
    _, whole = backend.calculate([frame, transformed], n_jobs=1)
    assert np.linalg.norm(whole[0] - whole[1]) < 2.0e-5


def test_end_to_end_pipeline_supports_variable_species_and_atom_counts(tmp_path: Path) -> None:
    input_path = tmp_path / "mixed.extxyz"
    config_path = tmp_path / "config.yaml"
    metadata_path = tmp_path / "metadata.jsonl"
    first_output = tmp_path / "selection-a"
    second_output = tmp_path / "selection-b"
    frames = _molecules()
    write(input_path, frames, format="extxyz")
    _write_config(config_path)
    metadata = [
        {
            "family": "small" if index < 2 else "other",
            "temperature": 300.0 + 100.0 * index,
            "eligible_for_training_selection": False,
        }
        for index in range(len(frames))
    ]
    metadata_path.write_text(
        "".join(json.dumps(row) + "\n" for row in metadata), encoding="utf-8"
    )

    first = run_pipeline(
        inputs=[input_path],
        output_dir=first_output,
        config_path=config_path,
        metadata_path=metadata_path,
    )
    second = run_pipeline(
        inputs=[input_path],
        output_dir=second_output,
        config_path=config_path,
        metadata_path=metadata_path,
    )

    assert first["input_frame_count"] == 4
    assert first["selected_frame_count"] == 3
    assert first["runtime"] == {
        "requested_soap_n_jobs": 1,
        "resolved_soap_n_jobs": 1,
        "max_soap_n_jobs": 32,
        "soap_batch_size": 64,
    }
    assert first["species"] == ["H", "C", "N", "O", "Na", "Cl"]
    assert first["soap_metric"] == {
        "symmetric_term_weighting": "canonical_sqrt2",
        "kernel_exponent": 1,
        "distance": "euclidean_on_normalized_weighted_power_spectrum",
    }
    assert first["selected_frame_ids"] == second["selected_frame_ids"]
    assert first["channels"]["local_Cl"]["mode"] == "exact"
    assert first["channels"]["local_Cl"]["fallback_reason"] == "insufficient_samples"
    assert len(read(first_output / "selected.extxyz", index=":")) == 3
    assert (first_output / "selected_manifest.jsonl").is_file()
    assert (first_output / "selection_decisions.jsonl").is_file()
    assert (first_output / "config.snapshot.yaml").is_file()
    assert (first_output / "workflow.complete").is_file()
    selected_rows = [
        json.loads(line)
        for line in (first_output / "selected_manifest.jsonl").read_text(encoding="utf-8").splitlines()
    ]
    assert all(row["eligible_for_training_selection"] is False for row in selected_rows)
    decision_rows = [
        json.loads(line)
        for line in (first_output / "selection_decisions.jsonl").read_text(encoding="utf-8").splitlines()
    ]
    assert len(decision_rows) == 4
    assert all("source_file_sha256" in row for row in decision_rows)
    assert all(row["eligible_for_training_selection"] is False for row in decision_rows)

    with pytest.raises(PipelineError, match="already exists"):
        run_pipeline(
            inputs=[input_path],
            output_dir=first_output,
            config_path=config_path,
            metadata_path=metadata_path,
        )


def test_periodic_pool_supports_different_cells_compositions_and_atom_counts(
    tmp_path: Path,
) -> None:
    input_path = tmp_path / "periodic.extxyz"
    config_path = tmp_path / "periodic.yaml"
    output = tmp_path / "periodic-selection"
    frames = [
        Atoms(
            "NaCl",
            positions=[[0, 0, 0], [2.4, 0, 0]],
            cell=[8.0, 8.0, 8.0],
            pbc=True,
        ),
        Atoms(
            "SiO2",
            positions=[[0, 0, 0], [1.6, 0, 0], [-1.6, 0, 0]],
            cell=[9.0, 9.0, 9.0],
            pbc=True,
        ),
    ]
    write(input_path, frames, format="extxyz")
    _write_config(config_path)
    config = yaml.safe_load(config_path.read_text(encoding="utf-8"))
    config["selection"]["budget"] = 1
    config["selection"]["coverage_floor"]["group_by"] = []
    config["selection"]["coverage_floor"]["numeric_fields"] = []
    config_path.write_text(yaml.safe_dump(config, sort_keys=False), encoding="utf-8")

    summary = run_pipeline(
        inputs=[input_path], output_dir=output, config_path=config_path
    )

    assert summary["periodic"] is True
    assert summary["species"] == ["O", "Na", "Si", "Cl"]
    assert summary["selected_frame_count"] == 1
    assert (output / "workflow.complete").is_file()

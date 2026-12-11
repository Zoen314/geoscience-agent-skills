from __future__ import annotations

import sys
from pathlib import Path

import numpy as np
import pytest


SCRIPTS = Path(__file__).resolve().parents[1] / "scripts"
sys.path.insert(0, str(SCRIPTS))

from selector_core import (  # noqa: E402
    SelectorError,
    adaptive_component_count,
    deterministic_fps,
    fit_transform_channel,
    select_unique_frames,
)


def test_adaptive_component_count_handles_small_and_rare_channels() -> None:
    assert adaptive_component_count(rows=500, features=300, requested=128) == 128
    assert adaptive_component_count(rows=10, features=300, requested=128) == 9
    assert adaptive_component_count(rows=1, features=300, requested=128) == 0


def test_channel_reduction_is_deterministic_and_rare_channel_falls_back() -> None:
    rng = np.random.default_rng(7)
    features = rng.normal(size=(12, 8)).astype(np.float32)
    keys = tuple(f"env-{index:02d}" for index in range(len(features)))

    first, first_record, first_model = fit_transform_channel(
        features,
        stable_keys=keys,
        requested_components=4,
        fit_sample_cap=10,
        random_state=19,
        enabled=True,
    )
    second, second_record, second_model = fit_transform_channel(
        features,
        stable_keys=keys,
        requested_components=4,
        fit_sample_cap=10,
        random_state=19,
        enabled=True,
    )

    assert first.shape == (12, 4)
    assert first_record["mode"] == "pca"
    assert first_record["effective_components"] == 4
    assert np.array_equal(first, second)
    assert np.array_equal(first_model["components"], second_model["components"])
    assert first_record == second_record

    rare, rare_record, rare_model = fit_transform_channel(
        features[:1],
        stable_keys=keys[:1],
        requested_components=128,
        fit_sample_cap=25_000,
        random_state=19,
        enabled=True,
    )
    assert rare.shape == (1, 8)
    assert rare_record["mode"] == "exact"
    assert rare_record["fallback_reason"] == "insufficient_samples"
    assert rare_model is None


def test_degenerate_zero_variance_channel_falls_back_without_nan() -> None:
    features = np.ones((4, 6), dtype=np.float32)
    transformed, record, model = fit_transform_channel(
        features,
        stable_keys=("a", "b", "c", "d"),
        requested_components=3,
        fit_sample_cap=4,
        random_state=5,
        enabled=True,
    )

    assert transformed.shape == features.shape
    assert np.isfinite(transformed).all()
    assert record["mode"] == "exact"
    assert record["fallback_reason"] == "pca_degenerate_variance"
    assert model is None


def test_blockwise_fps_is_deterministic_and_accepts_anchors() -> None:
    features = np.asarray([[0.0], [1.0], [2.0], [10.0]], dtype=np.float32)
    keys = ("b", "a", "d", "c")

    unanchored = deterministic_fps(
        features, budget=3, stable_keys=keys, block_rows=2
    )
    repeated = deterministic_fps(
        features, budget=3, stable_keys=keys, block_rows=3
    )
    anchored = deterministic_fps(
        features,
        budget=2,
        stable_keys=keys,
        anchors=np.asarray([[10.0]], dtype=np.float32),
        block_rows=2,
    )

    assert unanchored.selected_indices == repeated.selected_indices
    assert len(set(unanchored.selected_indices)) == 3
    assert anchored.selected_indices[0] == 0


def test_selection_uses_generic_strata_and_returns_unique_parent_frames() -> None:
    frame_rows = [
        {"frame_id": f"f{index}", "family": "A" if index < 3 else "B", "x": index}
        for index in range(6)
    ]
    global_features = np.asarray(
        [[0.0, 0.0], [0.1, 0.0], [2.0, 0.0], [0.0, 2.0], [0.0, 2.1], [4.0, 4.0]],
        dtype=np.float32,
    )
    local_channels = {
        "H": {
            "features": np.asarray([[0.0], [0.2], [3.0], [3.2], [8.0], [9.0]], dtype=np.float32),
            "frame_indices": np.arange(6, dtype=np.int64),
            "environment_ids": tuple(f"h{index}" for index in range(6)),
        },
        "Si": {
            "features": np.asarray([[0.0], [4.0]], dtype=np.float32),
            "frame_indices": np.asarray([1, 5], dtype=np.int64),
            "environment_ids": ("si1", "si5"),
        },
    }

    result = select_unique_frames(
        frame_rows=frame_rows,
        global_features=global_features,
        local_channels=local_channels,
        budget=5,
        element_order=("H", "Si"),
        element_weights={"H": 1.0, "Si": 1.0},
        local_fraction=0.75,
        protected_fraction=0.5,
        coverage={
            "group_by": ["family"],
            "representatives_per_group": 1,
            "numeric_fields": ["x"],
        },
        block_rows=2,
    )

    indices = [pick.frame_index for pick in result.picks]
    assert len(indices) == 5
    assert len(set(indices)) == 5
    assert sum(pick.stage == "coverage_floor" for pick in result.picks) == 2
    assert result.requested_budget == 5


def test_selection_rejects_coverage_floor_larger_than_budget() -> None:
    with pytest.raises(SelectorError, match="coverage floor"):
        select_unique_frames(
            frame_rows=[
                {"frame_id": "f0", "group": "a"},
                {"frame_id": "f1", "group": "b"},
            ],
            global_features=np.eye(2, dtype=np.float32),
            local_channels={},
            budget=1,
            element_order=(),
            element_weights={},
            local_fraction=0.8,
            protected_fraction=0.5,
            coverage={"group_by": ["group"], "representatives_per_group": 1},
            block_rows=2,
        )

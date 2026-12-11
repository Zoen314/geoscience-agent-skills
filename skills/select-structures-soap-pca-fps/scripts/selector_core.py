"""Generic PCA and deterministic blockwise FPS primitives."""

from __future__ import annotations

import hashlib
import math
from dataclasses import dataclass
from typing import Any, Mapping, Sequence

import numpy as np


class SelectorError(RuntimeError):
    """Raised when a selector input or output contract is invalid."""


@dataclass(frozen=True)
class FpsPick:
    index: int
    stable_key: str
    distance: float


@dataclass(frozen=True)
class FpsResult:
    selected_indices: tuple[int, ...]
    selection_distances: tuple[float, ...]
    residual_min_distances: np.ndarray


@dataclass(frozen=True)
class SelectionPick:
    frame_index: int
    frame_id: str
    stage: str
    channel: str
    distance: float
    normalized_distance: float
    environment_id: str | None = None
    center_element: str | None = None


@dataclass(frozen=True)
class SelectionResult:
    picks: tuple[SelectionPick, ...]
    secondary_channels: Mapping[int, tuple[str, ...]]
    requested_budget: int
    effective_budget: int
    coverage_floor_selected: int
    local_budget_requested: int
    local_frames_selected: int
    whole_frames_selected: int


def _feature_matrix(values: Any, *, context: str = "features") -> np.ndarray:
    matrix = np.asarray(values, dtype=np.float64)
    if matrix.ndim != 2 or matrix.shape[0] == 0 or matrix.shape[1] == 0:
        raise SelectorError(f"{context} must be a non-empty 2-D matrix")
    if not np.isfinite(matrix).all():
        raise SelectorError(f"{context} contains NaN or Inf")
    return matrix


def adaptive_component_count(*, rows: int, features: int, requested: int) -> int:
    """Return a non-degenerate PCA dimension, or zero for exact fallback."""
    n_rows = int(rows)
    n_features = int(features)
    target = int(requested)
    if n_rows <= 0 or n_features <= 0 or target <= 0:
        raise SelectorError("PCA dimensions and row counts must be positive")
    if n_rows < 2:
        return 0
    return min(target, n_features, n_rows - 1)


def _stable_sample_indices(keys: Sequence[str], cap: int) -> np.ndarray:
    if cap <= 0:
        raise SelectorError("PCA fit_sample_cap must be positive")
    if len(keys) <= cap:
        return np.arange(len(keys), dtype=np.int64)
    ranked = sorted(
        range(len(keys)),
        key=lambda index: (
            hashlib.sha256(str(keys[index]).encode("utf-8")).hexdigest(),
            str(keys[index]),
        ),
    )[:cap]
    return np.asarray(sorted(ranked), dtype=np.int64)


def fit_transform_channel(
    features: Any,
    *,
    stable_keys: Sequence[str],
    requested_components: int,
    fit_sample_cap: int,
    random_state: int,
    enabled: bool,
    n_oversamples: int = 10,
    iterated_power: int = 4,
    power_iteration_normalizer: str = "QR",
    fallback_mode: str = "exact",
) -> tuple[np.ndarray, dict[str, Any], dict[str, np.ndarray] | None]:
    """Fit deterministic unwhitened PCA and transform a complete channel."""
    matrix = _feature_matrix(features, context="PCA channel")
    keys = tuple(map(str, stable_keys))
    if len(keys) != matrix.shape[0] or len(set(keys)) != len(keys):
        raise SelectorError("PCA stable keys must be unique and match channel rows")
    if fallback_mode != "exact":
        raise SelectorError("only explicit exact PCA fallback is supported")
    effective = adaptive_component_count(
        rows=matrix.shape[0],
        features=matrix.shape[1],
        requested=int(requested_components),
    )

    def exact(reason: str) -> tuple[np.ndarray, dict[str, Any], None]:
        return (
            np.asarray(matrix, dtype=np.float32),
            {
                "mode": "exact",
                "fallback_reason": reason,
                "input_rows": int(matrix.shape[0]),
                "input_features": int(matrix.shape[1]),
                "effective_components": int(matrix.shape[1]),
                "fit_sample_count": 0,
                "explained_variance_ratio_sum": None,
            },
            None,
        )

    if not enabled:
        return exact("pca_disabled")
    if effective == 0:
        return exact("insufficient_samples")
    fit_indices = _stable_sample_indices(keys, int(fit_sample_cap))
    fit_matrix = matrix[fit_indices]
    effective = min(
        effective,
        adaptive_component_count(
            rows=fit_matrix.shape[0],
            features=fit_matrix.shape[1],
            requested=effective,
        ),
    )
    if effective == 0:
        return exact("insufficient_fit_samples")
    centered_fit = fit_matrix - np.mean(fit_matrix, axis=0, keepdims=True)
    total_variation = float(np.einsum("ij,ij->", centered_fit, centered_fit))
    if not math.isfinite(total_variation) or total_variation <= np.finfo(np.float64).eps:
        return exact("pca_degenerate_variance")
    try:
        from sklearn.decomposition import PCA

        estimator = PCA(
            n_components=effective,
            svd_solver="randomized",
            whiten=False,
            random_state=int(random_state),
            n_oversamples=int(n_oversamples),
            iterated_power=int(iterated_power),
            power_iteration_normalizer=str(power_iteration_normalizer),
        )
        estimator.fit(fit_matrix)
        projected = estimator.transform(matrix)
    except Exception as exc:
        if fallback_mode == "exact":
            return exact(f"pca_fit_failure:{type(exc).__name__}")
        raise SelectorError(f"PCA failed: {exc}") from exc
    if not np.isfinite(projected).all():
        return exact("pca_output_nan_or_inf")
    if not np.isfinite(estimator.explained_variance_ratio_).all():
        return exact("pca_degenerate_variance")
    model = {
        "mean": np.asarray(estimator.mean_, dtype=np.float64),
        "components": np.asarray(estimator.components_, dtype=np.float64),
        "explained_variance": np.asarray(estimator.explained_variance_, dtype=np.float64),
        "explained_variance_ratio": np.asarray(
            estimator.explained_variance_ratio_, dtype=np.float64
        ),
    }
    record = {
        "mode": "pca",
        "fallback_reason": None,
        "input_rows": int(matrix.shape[0]),
        "input_features": int(matrix.shape[1]),
        "effective_components": int(effective),
        "fit_sample_count": int(len(fit_indices)),
        "explained_variance_ratio_sum": float(
            np.sum(estimator.explained_variance_ratio_)
        ),
    }
    return np.asarray(projected, dtype=np.float32), record, model


def _stable_choice(
    values: np.ndarray,
    available: np.ndarray,
    keys: tuple[str, ...],
    *,
    maximize: bool,
) -> int:
    indices = np.flatnonzero(available)
    if not len(indices):
        raise StopIteration
    candidates = values[indices]
    target = np.max(candidates) if maximize else np.min(candidates)
    tied = indices[np.flatnonzero(candidates == target)]
    return min(map(int, tied), key=lambda index: keys[index])


class FarthestPointCursor:
    """Generate a deterministic farthest-first sequence without an NxN matrix."""

    def __init__(
        self,
        features: Any,
        *,
        stable_keys: Sequence[str],
        anchors: Any | None = None,
        block_rows: int = 4096,
    ) -> None:
        self.features = _feature_matrix(features, context="FPS features")
        self.keys = tuple(map(str, stable_keys))
        if len(self.keys) != self.features.shape[0] or len(set(self.keys)) != len(
            self.keys
        ):
            raise SelectorError("FPS stable keys must be unique and match rows")
        self.block_rows = int(block_rows)
        if self.block_rows <= 0:
            raise SelectorError("FPS block_rows must be positive")
        self.available = np.ones(self.features.shape[0], dtype=bool)
        self.row_norms = np.einsum("ij,ij->i", self.features, self.features)
        self.minimum_squared_distances = np.full(
            self.features.shape[0], np.inf, dtype=np.float64
        )
        self._centroid_distances: np.ndarray | None = None
        if anchors is not None:
            anchor_matrix = np.asarray(anchors, dtype=np.float64)
            if anchor_matrix.size:
                if anchor_matrix.ndim == 1:
                    anchor_matrix = anchor_matrix.reshape(1, -1)
                if (
                    anchor_matrix.ndim != 2
                    or anchor_matrix.shape[1] != self.features.shape[1]
                    or not np.isfinite(anchor_matrix).all()
                ):
                    raise SelectorError("FPS anchors do not match feature dimensions")
                self._update_from_anchors(anchor_matrix)

    @property
    def remaining_count(self) -> int:
        return int(np.count_nonzero(self.available))

    def _update_from_anchors(self, anchors: np.ndarray) -> None:
        anchor_norms = np.einsum("ij,ij->i", anchors, anchors)
        for start in range(0, len(self.features), self.block_rows):
            stop = min(start + self.block_rows, len(self.features))
            block = self.features[start:stop]
            best = np.full(stop - start, np.inf, dtype=np.float64)
            for anchor_start in range(0, len(anchors), 64):
                anchor_stop = min(anchor_start + 64, len(anchors))
                anchor_block = anchors[anchor_start:anchor_stop]
                distances = (
                    self.row_norms[start:stop, None]
                    + anchor_norms[anchor_start:anchor_stop][None, :]
                    - 2.0 * (block @ anchor_block.T)
                )
                best = np.minimum(best, np.min(np.maximum(distances, 0.0), axis=1))
            self.minimum_squared_distances[start:stop] = np.minimum(
                self.minimum_squared_distances[start:stop], best
            )

    def _distances_to_centroid(self) -> np.ndarray:
        if self._centroid_distances is None:
            centroid = np.mean(self.features, axis=0)
            values = self.features - centroid
            self._centroid_distances = np.einsum("ij,ij->i", values, values)
        return self._centroid_distances

    def peek(self) -> FpsPick:
        if not self.remaining_count:
            raise StopIteration
        available_distances = self.minimum_squared_distances[self.available]
        if np.isinf(available_distances).all():
            index = _stable_choice(
                self._distances_to_centroid(),
                self.available,
                self.keys,
                maximize=False,
            )
            distance = math.sqrt(max(float(self._distances_to_centroid()[index]), 0.0))
        else:
            index = _stable_choice(
                self.minimum_squared_distances,
                self.available,
                self.keys,
                maximize=True,
            )
            distance = math.sqrt(
                max(float(self.minimum_squared_distances[index]), 0.0)
            )
        return FpsPick(index=index, stable_key=self.keys[index], distance=distance)

    def pop(self) -> FpsPick:
        pick = self.peek()
        self.available[pick.index] = False
        selected = self.features[pick.index]
        selected_norm = self.row_norms[pick.index]
        for start in range(0, len(self.features), self.block_rows):
            stop = min(start + self.block_rows, len(self.features))
            d2 = (
                self.row_norms[start:stop]
                + selected_norm
                - 2.0 * (self.features[start:stop] @ selected)
            )
            self.minimum_squared_distances[start:stop] = np.minimum(
                self.minimum_squared_distances[start:stop], np.maximum(d2, 0.0)
            )
        return pick


def deterministic_fps(
    features: Any,
    *,
    budget: int,
    stable_keys: Sequence[str],
    anchors: Any | None = None,
    block_rows: int = 4096,
) -> FpsResult:
    matrix = _feature_matrix(features, context="FPS features")
    target = int(budget)
    if target <= 0 or target > len(matrix):
        raise SelectorError("FPS budget must be between one and the row count")
    cursor = FarthestPointCursor(
        matrix,
        stable_keys=stable_keys,
        anchors=anchors,
        block_rows=block_rows,
    )
    picks = [cursor.pop() for _ in range(target)]
    return FpsResult(
        selected_indices=tuple(pick.index for pick in picks),
        selection_distances=tuple(pick.distance for pick in picks),
        residual_min_distances=np.sqrt(
            np.maximum(cursor.minimum_squared_distances, 0.0)
        ),
    )


def _round_half_up(value: float) -> int:
    return int(math.floor(float(value) + 0.5))


def _weighted_allocation(
    total: int, keys: Sequence[str], weights: Mapping[str, float]
) -> dict[str, int]:
    ordered = tuple(map(str, keys))
    if total <= 0 or not ordered:
        return {key: 0 for key in ordered}
    resolved = {key: float(weights.get(key, 1.0)) for key in ordered}
    if any(value < 0 or not math.isfinite(value) for value in resolved.values()):
        raise SelectorError("element weights must be finite and non-negative")
    denominator = sum(resolved.values())
    if denominator <= 0:
        raise SelectorError("at least one element weight must be positive")
    quotas = {key: total * resolved[key] / denominator for key in ordered}
    allocation = {key: int(math.floor(quotas[key])) for key in ordered}
    remainder = total - sum(allocation.values())
    ranked = sorted(
        ordered,
        key=lambda key: (-(quotas[key] - allocation[key]), ordered.index(key)),
    )
    for key in ranked[:remainder]:
        allocation[key] += 1
    return allocation


def _coverage_floor_indices(
    frame_rows: Sequence[Mapping[str, Any]], coverage: Mapping[str, Any] | None
) -> list[int]:
    settings = dict(coverage or {})
    group_by = tuple(map(str, settings.get("group_by", ())))
    if not group_by:
        return []
    representatives = int(settings.get("representatives_per_group", 1))
    if representatives <= 0:
        raise SelectorError("coverage representatives_per_group must be positive")
    numeric_fields = tuple(map(str, settings.get("numeric_fields", ())))
    groups: dict[tuple[str, ...], list[int]] = {}
    for index, row in enumerate(frame_rows):
        try:
            group = tuple(str(row[field]) for field in group_by)
        except KeyError as exc:
            raise SelectorError(f"coverage metadata lacks field {exc.args[0]}") from exc
        groups.setdefault(group, []).append(index)
    selected: list[int] = []
    for group in sorted(groups):
        members = groups[group]
        if numeric_fields:
            try:
                values = np.asarray(
                    [[float(frame_rows[index][field]) for field in numeric_fields] for index in members],
                    dtype=np.float64,
                )
            except (KeyError, TypeError, ValueError) as exc:
                raise SelectorError("coverage numeric metadata is missing or invalid") from exc
            if not np.isfinite(values).all():
                raise SelectorError("coverage numeric metadata contains NaN or Inf")
            scale = np.ptp(values, axis=0)
            scale[scale == 0.0] = 1.0
            centroid = np.mean(values, axis=0)
            distances = np.sum(((values - centroid) / scale) ** 2, axis=1)
            ranked = sorted(
                range(len(members)),
                key=lambda offset: (
                    float(distances[offset]),
                    str(frame_rows[members[offset]]["frame_id"]),
                ),
            )
            selected.extend(members[offset] for offset in ranked[:representatives])
        else:
            ranked_members = sorted(
                members, key=lambda index: str(frame_rows[index]["frame_id"])
            )
            selected.extend(ranked_members[:representatives])
    return selected


def select_unique_frames(
    *,
    frame_rows: Sequence[Mapping[str, Any]],
    global_features: Any,
    local_channels: Mapping[str, Mapping[str, Any]],
    budget: int,
    element_order: Sequence[str],
    element_weights: Mapping[str, float],
    local_fraction: float,
    protected_fraction: float,
    coverage: Mapping[str, Any] | None,
    block_rows: int,
) -> SelectionResult:
    frame_count = len(frame_rows)
    requested_budget = int(budget)
    if frame_count <= 0 or requested_budget <= 0:
        raise SelectorError("frame pool and selection budget must be positive")
    if not 0.0 <= float(local_fraction) <= 1.0:
        raise SelectorError("local_fraction must lie in [0, 1]")
    if not 0.0 <= float(protected_fraction) <= 1.0:
        raise SelectorError("protected_fraction must lie in [0, 1]")
    frame_ids = tuple(str(row.get("frame_id", "")) for row in frame_rows)
    if any(not frame_id for frame_id in frame_ids) or len(set(frame_ids)) != frame_count:
        raise SelectorError("frame IDs must be non-empty and unique")
    whole = _feature_matrix(global_features, context="whole-frame features")
    if whole.shape[0] != frame_count:
        raise SelectorError("whole-frame feature count does not match frame count")
    target = min(requested_budget, frame_count)
    coverage_indices = _coverage_floor_indices(frame_rows, coverage)
    if len(coverage_indices) > target:
        raise SelectorError(
            f"coverage floor needs {len(coverage_indices)} frames but budget is {target}"
        )

    picks: list[SelectionPick] = []
    selected_frames: set[int] = set()
    secondary: dict[int, set[str]] = {}

    def append(
        frame_index: int,
        *,
        stage: str,
        channel: str,
        distance: float,
        normalized_distance: float,
        environment_id: str | None = None,
        center_element: str | None = None,
    ) -> None:
        if frame_index in selected_frames:
            raise SelectorError("internal duplicate parent-frame selection")
        selected_frames.add(frame_index)
        picks.append(
            SelectionPick(
                frame_index=frame_index,
                frame_id=frame_ids[frame_index],
                stage=stage,
                channel=channel,
                distance=float(distance),
                normalized_distance=float(normalized_distance),
                environment_id=environment_id,
                center_element=center_element,
            )
        )

    for index in coverage_indices:
        append(
            index,
            stage="coverage_floor",
            channel="metadata_stratum",
            distance=0.0,
            normalized_distance=0.0,
        )

    remaining = target - len(picks)
    local_budget_requested = _round_half_up(remaining * float(local_fraction))
    protected_budget = _round_half_up(
        local_budget_requested * float(protected_fraction)
    )

    channels: dict[str, dict[str, Any]] = {}
    for element in map(str, element_order):
        payload = local_channels.get(element)
        if not payload:
            continue
        features = _feature_matrix(
            payload["features"], context=f"local {element} features"
        )
        frame_indices = np.asarray(payload["frame_indices"], dtype=np.int64)
        environment_ids = tuple(map(str, payload["environment_ids"]))
        if (
            len(frame_indices) != len(features)
            or len(environment_ids) != len(features)
            or len(set(environment_ids)) != len(environment_ids)
        ):
            raise SelectorError(f"local {element} channel index mismatch")
        if np.any(frame_indices < 0) or np.any(frame_indices >= frame_count):
            raise SelectorError(f"local {element} parent frame index is invalid")
        anchor_mask = np.isin(frame_indices, list(selected_frames))
        anchors = features[anchor_mask] if np.any(anchor_mask) else None
        cursor = FarthestPointCursor(
            features,
            stable_keys=environment_ids,
            anchors=anchors,
            block_rows=block_rows,
        )
        try:
            initial_radius = max(cursor.peek().distance, 1.0e-12)
        except StopIteration:
            continue
        channels[element] = {
            "cursor": cursor,
            "frame_indices": frame_indices,
            "environment_ids": environment_ids,
            "initial_radius": initial_radius,
        }

    def peek_unique(element: str) -> FpsPick | None:
        channel = channels[element]
        cursor: FarthestPointCursor = channel["cursor"]
        while cursor.remaining_count:
            pick = cursor.peek()
            parent = int(channel["frame_indices"][pick.index])
            if parent not in selected_frames:
                return pick
            cursor.pop()
            secondary.setdefault(parent, set()).add(f"local_{element}")
        return None

    present = tuple(element for element in map(str, element_order) if element in channels)
    allocation = _weighted_allocation(protected_budget, present, element_weights)
    local_selected = 0
    for element in present:
        for _ in range(allocation[element]):
            if peek_unique(element) is None:
                break
            channel = channels[element]
            consumed = channel["cursor"].pop()
            parent = int(channel["frame_indices"][consumed.index])
            append(
                parent,
                stage="local_protected",
                channel=f"local_{element}",
                distance=consumed.distance,
                normalized_distance=consumed.distance / channel["initial_radius"],
                environment_id=channel["environment_ids"][consumed.index],
                center_element=element,
            )
            local_selected += 1

    for _ in range(max(local_budget_requested - local_selected, 0)):
        candidates: list[tuple[float, int, str]] = []
        for order, element in enumerate(present):
            candidate = peek_unique(element)
            if candidate is not None:
                candidates.append(
                    (
                        candidate.distance / channels[element]["initial_radius"],
                        -order,
                        element,
                    )
                )
        if not candidates:
            break
        _, _, element = max(candidates, key=lambda item: (item[0], item[1]))
        channel = channels[element]
        consumed = channel["cursor"].pop()
        parent = int(channel["frame_indices"][consumed.index])
        append(
            parent,
            stage="local_residual",
            channel=f"local_{element}",
            distance=consumed.distance,
            normalized_distance=consumed.distance / channel["initial_radius"],
            environment_id=channel["environment_ids"][consumed.index],
            center_element=element,
        )
        local_selected += 1

    whole_selected = 0
    if len(picks) < target:
        anchors = whole[sorted(selected_frames)] if selected_frames else None
        cursor = FarthestPointCursor(
            whole,
            stable_keys=frame_ids,
            anchors=anchors,
            block_rows=block_rows,
        )
        initial_radius: float | None = None
        while len(picks) < target and cursor.remaining_count:
            candidate = cursor.pop()
            if candidate.index in selected_frames:
                secondary.setdefault(candidate.index, set()).add("whole_frame")
                continue
            if initial_radius is None:
                initial_radius = max(candidate.distance, 1.0e-12)
            append(
                candidate.index,
                stage="whole_frame",
                channel="whole_frame",
                distance=candidate.distance,
                normalized_distance=candidate.distance / initial_radius,
            )
            whole_selected += 1
    if len(picks) != target:
        raise SelectorError(
            f"selection produced {len(picks)} unique frames; required {target}"
        )
    return SelectionResult(
        picks=tuple(picks),
        secondary_channels={
            index: tuple(sorted(values)) for index, values in sorted(secondary.items())
        },
        requested_budget=requested_budget,
        effective_budget=target,
        coverage_floor_selected=len(coverage_indices),
        local_budget_requested=local_budget_requested,
        local_frames_selected=local_selected,
        whole_frames_selected=whole_selected,
    )

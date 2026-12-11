"""DScribe SOAP backend with chemistry and size discovery."""

from __future__ import annotations

import math
import os
from typing import Any, Sequence

import numpy as np


class PipelineError(RuntimeError):
    """Raised when an input pool cannot be represented consistently."""


CANONICAL_SQRT2 = "canonical_sqrt2"
LEGACY_UNWEIGHTED = "legacy_unweighted"


def resolve_worker_count(
    requested: Any = "auto",
    *,
    max_n_jobs: int = 32,
    environ: dict[str, str] | None = None,
    cpu_count: int | None = None,
) -> int:
    """Resolve a bounded process count from explicit or scheduler resources."""
    cap = int(max_n_jobs)
    if cap <= 0:
        raise PipelineError("runtime.max_n_jobs must be positive")
    if isinstance(requested, bool):
        raise PipelineError("runtime.n_jobs must be 'auto' or a positive integer")
    if requested is None or (
        isinstance(requested, str) and requested.strip().lower() == "auto"
    ):
        environment = os.environ if environ is None else environ
        available = None
        for key in (
            "SLURM_CPUS_PER_TASK",
            "SLURM_CPUS_ON_NODE",
            "PBS_NP",
            "NSLOTS",
        ):
            raw = environment.get(key)
            if raw is None or not str(raw).strip():
                continue
            try:
                candidate = int(str(raw).split("(", 1)[0])
            except ValueError:
                continue
            if candidate > 0:
                available = candidate
                break
        if available is None:
            detected = os.cpu_count() if cpu_count is None else cpu_count
            available = int(detected) if detected is not None else 1
    else:
        try:
            available = int(requested)
        except (TypeError, ValueError) as exc:
            raise PipelineError(
                "runtime.n_jobs must be 'auto' or a positive integer"
            ) from exc
    if available <= 0:
        raise PipelineError("runtime.n_jobs must be positive")
    return min(available, cap)


def discover_species(frames: Sequence[Any], configured: Any) -> tuple[str, ...]:
    """Return configured species or the observed union in atomic-number order."""
    try:
        from ase.data import atomic_numbers
    except ImportError as exc:
        raise PipelineError("ASE is required for species discovery") from exc
    observed: set[str] = set()
    for frame in frames:
        observed.update(map(str, frame.get_chemical_symbols()))
    if not observed:
        raise PipelineError("cannot discover species from an empty atom pool")
    unknown_symbols = sorted(symbol for symbol in observed if symbol not in atomic_numbers)
    if unknown_symbols:
        raise PipelineError(f"unknown chemical symbols: {unknown_symbols}")
    if configured == "auto" or configured is None:
        return tuple(sorted(observed, key=lambda symbol: atomic_numbers[symbol]))
    if isinstance(configured, str) or not isinstance(configured, Sequence):
        raise PipelineError("input.species must be 'auto' or a list of symbols")
    species = tuple(map(str, configured))
    if not species or len(set(species)) != len(species):
        raise PipelineError("configured species must be non-empty and unique")
    invalid = sorted(symbol for symbol in species if symbol not in atomic_numbers)
    if invalid:
        raise PipelineError(f"configured species are invalid: {invalid}")
    missing = sorted(observed - set(species), key=lambda symbol: atomic_numbers[symbol])
    if missing:
        raise PipelineError(f"configured species omit observed elements: {missing}")
    return species


def resolve_periodic(frames: Sequence[Any], policy: Any) -> bool:
    """Resolve one all-periodic or all-nonperiodic descriptor policy."""
    states: list[bool] = []
    for frame in frames:
        pbc = np.asarray(frame.pbc, dtype=bool)
        if pbc.shape != (3,):
            raise PipelineError("invalid ASE periodicity flags")
        if bool(np.any(pbc)) and not bool(np.all(pbc)):
            raise PipelineError("partial periodicity is not supported in one selector run")
        states.append(bool(np.all(pbc)))
    if not states:
        raise PipelineError("cannot resolve periodicity for an empty pool")
    if policy == "auto" or policy is None:
        if len(set(states)) != 1:
            raise PipelineError("mixed periodicity pools must be split before SOAP selection")
        return states[0]
    if isinstance(policy, str):
        lowered = policy.strip().lower()
        if lowered in {"true", "yes", "1"}:
            resolved = True
        elif lowered in {"false", "no", "0"}:
            resolved = False
        else:
            raise PipelineError("input.periodic must be auto, true, or false")
    elif isinstance(policy, bool):
        resolved = policy
    else:
        raise PipelineError("input.periodic must be auto, true, or false")
    if any(state != resolved for state in states):
        raise PipelineError("configured periodicity disagrees with one or more frames")
    return resolved


def canonical_power_spectrum_weights(
    *, species_count: int, n_max: int, l_max: int
) -> np.ndarray:
    """Return metric weights for DScribe's unique uncompressed SOAP terms."""
    n_species = int(species_count)
    radial = int(n_max)
    angular = int(l_max)
    if n_species <= 0 or radial <= 0 or angular < 0:
        raise PipelineError("SOAP metric dimensions are invalid")
    weights: list[float] = []
    root_two = math.sqrt(2.0)
    for first_species in range(n_species):
        for second_species in range(first_species, n_species):
            if first_species == second_species:
                for _angular in range(angular + 1):
                    for first_radial in range(radial):
                        for second_radial in range(first_radial, radial):
                            weights.append(
                                1.0 if first_radial == second_radial else root_two
                            )
            else:
                weights.extend([root_two] * (radial * radial * (angular + 1)))
    expected = (n_species * radial) * (n_species * radial + 1) // 2 * (
        angular + 1
    )
    result = np.asarray(weights, dtype=np.float64)
    if result.shape != (expected,):
        raise PipelineError("SOAP metric weight count is internally inconsistent")
    return result


def normalize_power_spectrum(
    values: Any, *, weights: np.ndarray, context: str
) -> np.ndarray:
    """Apply the configured power-spectrum metric and normalize each row."""
    matrix = np.asarray(values, dtype=np.float64)
    if matrix.ndim == 1:
        matrix = matrix.reshape(1, -1)
    if matrix.ndim != 2 or not matrix.shape[0] or not matrix.shape[1]:
        raise PipelineError(f"{context} descriptor has invalid shape")
    if not np.isfinite(matrix).all():
        raise PipelineError(f"{context} descriptor contains NaN or Inf")
    metric = np.asarray(weights, dtype=np.float64)
    if metric.ndim != 1 or metric.shape[0] != matrix.shape[1]:
        raise PipelineError(f"{context} SOAP metric does not match descriptor shape")
    if not np.isfinite(metric).all() or np.any(metric <= 0.0):
        raise PipelineError(f"{context} SOAP metric is invalid")
    weighted = matrix * metric[None, :]
    norms = np.linalg.norm(weighted, axis=1)
    if np.any(norms <= 0.0) or not np.isfinite(norms).all():
        raise PipelineError(f"{context} descriptor contains zero-norm rows")
    return np.asarray(weighted / norms[:, None], dtype=np.float32)


class SoapBackend:
    """Calculate local and outer-averaged SOAP with one explicit species space."""

    def __init__(
        self,
        *,
        species: Sequence[str],
        periodic: bool,
        settings: dict[str, Any],
        wrap_copy: bool = True,
    ) -> None:
        try:
            from dscribe.descriptors import SOAP
        except ImportError as exc:
            raise PipelineError("DScribe is required to calculate SOAP") from exc
        self.species = tuple(map(str, species))
        self.periodic = bool(periodic)
        self.settings = dict(settings)
        self.wrap_copy = bool(wrap_copy)
        compression = dict(self.settings.get("compression", {"mode": "off"}))
        self.symmetric_term_weighting = str(
            self.settings.get("symmetric_term_weighting", CANONICAL_SQRT2)
        )
        self.kernel_exponent = int(self.settings.get("kernel_exponent", 1))
        if self.symmetric_term_weighting not in {
            CANONICAL_SQRT2,
            LEGACY_UNWEIGHTED,
        }:
            raise PipelineError("unsupported SOAP symmetric-term weighting")
        if self.kernel_exponent != 1:
            raise PipelineError(
                "Euclidean FPS supports the normalized SOAP kernel with exponent 1"
            )
        if (
            self.symmetric_term_weighting == CANONICAL_SQRT2
            and compression.get("mode") != "off"
        ):
            raise PipelineError(
                "canonical symmetric-term weighting requires compression.mode: off"
            )
        common = {
            "species": list(self.species),
            "periodic": self.periodic,
            "r_cut": float(self.settings["r_cut_A"]),
            "n_max": int(self.settings["n_max"]),
            "l_max": int(self.settings["l_max"]),
            "sigma": float(self.settings["sigma_A"]),
            "rbf": str(self.settings.get("rbf", "gto")),
            "compression": compression,
            "sparse": False,
            "dtype": str(self.settings.get("dtype", "float32")),
        }
        if common["r_cut"] <= 1.0 or common["n_max"] <= 0 or common["l_max"] < 0:
            raise PipelineError("SOAP cutoff/basis parameters are invalid")
        if not bool(self.settings.get("normalize_L2", True)):
            raise PipelineError("this selector requires L2-normalized raw SOAP")
        try:
            self.local = SOAP(average="off", **common)
        except Exception as exc:
            raise PipelineError(f"cannot construct DScribe SOAP: {exc}") from exc
        local_features = int(self.local.get_number_of_features())
        if local_features <= 0:
            raise PipelineError("local SOAP feature dimension is invalid")
        self.feature_count = local_features
        if self.symmetric_term_weighting == CANONICAL_SQRT2:
            self.feature_weights = canonical_power_spectrum_weights(
                species_count=len(self.species),
                n_max=common["n_max"],
                l_max=common["l_max"],
            )
        else:
            self.feature_weights = np.ones(self.feature_count, dtype=np.float64)
        if self.feature_weights.shape != (self.feature_count,):
            raise PipelineError("SOAP metric and DScribe feature counts disagree")

    def _prepare(self, frame: Any) -> Any:
        positions = np.asarray(frame.get_positions(), dtype=np.float64)
        if positions.shape != (len(frame), 3) or not np.isfinite(positions).all():
            raise PipelineError("frame positions are invalid or non-finite")
        if self.periodic:
            cell = np.asarray(frame.cell.array, dtype=np.float64)
            volume = float(frame.get_volume())
            if cell.shape != (3, 3) or not np.isfinite(cell).all() or volume <= 0.0:
                raise PipelineError("periodic frame has an invalid cell")
        unknown = sorted(set(frame.get_chemical_symbols()) - set(self.species))
        if unknown:
            raise PipelineError(f"frame contains species outside SOAP space: {unknown}")
        prepared = frame.copy()
        if self.periodic and self.wrap_copy:
            prepared.wrap(eps=1.0e-12)
        return prepared

    def calculate(
        self,
        frames: Sequence[Any],
        *,
        n_jobs: int = 1,
        batch_size: int = 64,
    ) -> tuple[list[np.ndarray], np.ndarray]:
        if not frames:
            raise PipelineError("SOAP input cannot be empty")
        jobs = int(n_jobs)
        size = int(batch_size)
        if jobs <= 0:
            raise PipelineError("runtime.n_jobs must be positive")
        if size <= 0:
            raise PipelineError("runtime.soap_batch_size must be positive")
        local_rows: list[np.ndarray] = []
        whole_rows: list[np.ndarray] = []
        prepared_frames = [self._prepare(frame) for frame in frames]
        for start in range(0, len(prepared_frames), size):
            batch = prepared_frames[start : start + size]
            effective_jobs = min(jobs, len(batch))
            try:
                from joblib import parallel_config

                with parallel_config(backend="loky", inner_max_num_threads=1):
                    raw_batch = self.local.create(batch, n_jobs=effective_jobs)
            except ImportError as exc:
                raise PipelineError(
                    "joblib is required for bounded DScribe batch parallelism"
                ) from exc
            except Exception as exc:
                raise PipelineError(
                    f"DScribe SOAP failed for frame batch starting at {start}: {exc}"
                ) from exc
            if isinstance(raw_batch, np.ndarray) and raw_batch.ndim == 3:
                raw_items = [raw_batch[index] for index in range(len(batch))]
            elif (
                isinstance(raw_batch, np.ndarray)
                and raw_batch.ndim == 2
                and len(batch) == 1
            ):
                raw_items = [raw_batch]
            else:
                raw_items = list(raw_batch)
            if len(raw_items) != len(batch):
                raise PipelineError("DScribe returned the wrong number of frame batches")
            for offset, (frame, local) in enumerate(zip(batch, raw_items)):
                frame_index = start + offset
                raw_local = np.asarray(local)
                if raw_local.shape != (len(frame), self.feature_count):
                    raise PipelineError("local SOAP row count does not match atom count")
                local_normalized = normalize_power_spectrum(
                    raw_local,
                    weights=self.feature_weights,
                    context=f"local frame {frame_index}",
                )
                whole_raw = np.mean(raw_local, axis=0, dtype=np.float64)
                whole_normalized = normalize_power_spectrum(
                    whole_raw,
                    weights=self.feature_weights,
                    context=f"whole frame {frame_index}",
                )
                local_rows.append(local_normalized)
                whole_rows.append(whole_normalized[0])
        return local_rows, np.asarray(whole_rows, dtype=np.float32)


def estimated_cache_gib(
    *, atom_count: int, frame_count: int, feature_count: int, bytes_per_value: int = 4
) -> float:
    values = (int(atom_count) + int(frame_count)) * int(feature_count)
    if values < 0:
        raise PipelineError("cache estimate dimensions cannot be negative")
    return float(values * int(bytes_per_value) / (1024**3))

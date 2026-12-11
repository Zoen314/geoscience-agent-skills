#!/usr/bin/env python
"""Run a generic SOAP -> adaptive PCA -> unique-frame FPS selection."""

from __future__ import annotations

import argparse
import glob
import hashlib
import json
import os
import shutil
import sys
import time
import uuid
from collections import Counter
from pathlib import Path
from typing import Any, Iterable, Mapping, Sequence

import numpy as np

from selector_core import (
    SelectorError,
    fit_transform_channel,
    select_unique_frames,
)
from soap_backend import (
    PipelineError,
    SoapBackend,
    discover_species,
    estimated_cache_gib,
    resolve_periodic,
    resolve_worker_count,
)


SKILL_ROOT = Path(__file__).resolve().parents[1]
DEFAULT_CONFIG = SKILL_ROOT / "assets" / "default_config.yaml"
QUALIFICATION_FIELDS = (
    "diagnostic_only",
    "eligible_for_training_selection",
    "production_dataset_eligible",
)


def _deep_merge(base: Mapping[str, Any], override: Mapping[str, Any]) -> dict[str, Any]:
    merged: dict[str, Any] = dict(base)
    for key, value in override.items():
        if isinstance(value, Mapping) and isinstance(merged.get(key), Mapping):
            merged[key] = _deep_merge(merged[key], value)
        else:
            merged[key] = value
    return merged


def _load_yaml(path: Path) -> dict[str, Any]:
    try:
        import yaml

        value = yaml.safe_load(path.read_text(encoding="utf-8"))
    except Exception as exc:
        raise PipelineError(f"cannot read YAML {path}: {exc}") from exc
    if not isinstance(value, dict):
        raise PipelineError(f"YAML root must be an object: {path}")
    return value


def load_config(path: Path | str | None) -> dict[str, Any]:
    config = _load_yaml(DEFAULT_CONFIG)
    if path is not None:
        config = _deep_merge(config, _load_yaml(Path(path).expanduser().resolve()))
    if config.get("schema_version") != "soap-pca-fps-config-v1":
        raise PipelineError("unsupported selector configuration schema")
    pca = config["pca"]
    if bool(pca.get("whiten", False)):
        raise PipelineError("whitened PCA is not supported")
    if bool(pca.get("post_projection_normalize", False)):
        raise PipelineError("post-PCA normalization is not supported")
    if str(pca.get("fallback_mode", "exact")) != "exact":
        raise PipelineError("PCA fallback_mode must be exact")
    publication = config["publication"]
    if bool(publication.get("overwrite", False)):
        raise PipelineError("overwrite=true is forbidden; use a new output directory")
    if bool(publication.get("start_downstream", False)):
        raise PipelineError("this selector does not start downstream workflows")
    return config


def _sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return "sha256:" + digest.hexdigest()


def _json_safe(value: Any) -> Any:
    if value is None or isinstance(value, (str, bool, int)):
        return value
    if isinstance(value, float):
        if not np.isfinite(value):
            raise PipelineError("metadata contains NaN or Inf")
        return value
    if isinstance(value, np.generic):
        return _json_safe(value.item())
    if isinstance(value, np.ndarray):
        return [_json_safe(item) for item in value.tolist()]
    if isinstance(value, (list, tuple)):
        return [_json_safe(item) for item in value]
    if isinstance(value, Mapping):
        return {str(key): _json_safe(item) for key, item in value.items()}
    return str(value)


def _canonical_hash(value: Any) -> str:
    payload = json.dumps(
        _json_safe(value), sort_keys=True, separators=(",", ":"), ensure_ascii=True
    ).encode("utf-8")
    return "sha256:" + hashlib.sha256(payload).hexdigest()


def _expand_inputs(inputs: Sequence[Path | str]) -> list[Path]:
    expanded: list[Path] = []
    for raw in inputs:
        text = str(raw)
        matches = sorted(glob.glob(text)) if any(char in text for char in "*?[") else [text]
        if not matches:
            raise PipelineError(f"input pattern matched no files: {text}")
        for match in matches:
            path = Path(match).expanduser().resolve()
            if not path.is_file():
                raise PipelineError(f"input is not a file: {path}")
            expanded.append(path)
    if not expanded:
        raise PipelineError("at least one input file is required")
    return expanded


def _load_metadata(path: Path | str | None) -> list[dict[str, Any]] | None:
    if path is None:
        return None
    rows: list[dict[str, Any]] = []
    target = Path(path).expanduser().resolve()
    try:
        with target.open("r", encoding="utf-8") as handle:
            for line_number, line in enumerate(handle, start=1):
                if not line.strip():
                    continue
                value = json.loads(line)
                if not isinstance(value, dict):
                    raise PipelineError(
                        f"metadata row {line_number} is not a JSON object"
                    )
                rows.append(_json_safe(value))
    except (OSError, json.JSONDecodeError) as exc:
        raise PipelineError(f"cannot read metadata JSONL {target}: {exc}") from exc
    return rows


def _read_pool(
    paths: Sequence[Path], *, ase_format: str | None, metadata: list[dict[str, Any]] | None
) -> tuple[list[Any], list[dict[str, Any]], dict[str, str]]:
    try:
        from ase.io import iread
    except ImportError as exc:
        raise PipelineError("ASE is required to read atomistic files") from exc
    frames: list[Any] = []
    provenance: list[tuple[Path, str, int]] = []
    input_hashes: dict[str, str] = {}
    for path in paths:
        file_hash = _sha256_file(path)
        input_hashes[str(path)] = file_hash
        try:
            source_frames = list(iread(path, index=":", format=ase_format))
        except Exception as exc:
            raise PipelineError(f"ASE cannot read {path}: {exc}") from exc
        if not source_frames:
            raise PipelineError(f"input file contains no frames: {path}")
        for source_index, frame in enumerate(source_frames):
            frames.append(frame)
            provenance.append((path, file_hash, source_index))
    if metadata is not None and len(metadata) != len(frames):
        raise PipelineError(
            f"metadata/frame count mismatch: {len(metadata)} != {len(frames)}"
        )
    rows: list[dict[str, Any]] = []
    frame_ids: set[str] = set()
    for index, (frame, (path, file_hash, source_index)) in enumerate(
        zip(frames, provenance)
    ):
        symbols = tuple(map(str, frame.get_chemical_symbols()))
        if not symbols:
            raise PipelineError(f"frame {index} is empty")
        positions = np.asarray(frame.get_positions(), dtype=np.float64)
        cell = np.asarray(frame.cell.array, dtype=np.float64)
        if positions.shape != (len(frame), 3) or not np.isfinite(positions).all():
            raise PipelineError(f"frame {index} positions are invalid")
        if cell.shape != (3, 3) or not np.isfinite(cell).all():
            raise PipelineError(f"frame {index} cell is invalid")
        row = {
            str(key): _json_safe(value) for key, value in dict(frame.info).items()
        }
        if metadata is not None:
            row.update(metadata[index])
        supplied_id = row.get("frame_id")
        frame_id = str(supplied_id) if supplied_id not in {None, ""} else _canonical_hash(
            {
                "source_file_sha256": file_hash,
                "source_frame_index": source_index,
                "symbols": symbols,
                "positions_A": np.round(positions, 12),
                "cell_A": np.round(cell, 12),
                "pbc": np.asarray(frame.pbc, dtype=bool),
            }
        )
        if frame_id in frame_ids:
            raise PipelineError(f"duplicate frame_id: {frame_id}")
        frame_ids.add(frame_id)
        counts = Counter(symbols)
        row.update(
            {
                "frame_id": frame_id,
                "source_path": str(path),
                "source_file_sha256": file_hash,
                "source_frame_index": int(source_index),
                "pool_index": int(index),
                "atom_count": int(len(frame)),
                "composition": dict(sorted(counts.items())),
            }
        )
        rows.append(row)
    return frames, rows, input_hashes


def _write_json(path: Path, value: Any) -> None:
    path.write_text(
        json.dumps(
            _json_safe(value),
            indent=2,
            sort_keys=True,
            ensure_ascii=False,
            allow_nan=False,
        )
        + "\n",
        encoding="utf-8",
    )


def _write_jsonl(path: Path, rows: Iterable[Mapping[str, Any]]) -> None:
    with path.open("w", encoding="utf-8", newline="\n") as handle:
        for row in rows:
            handle.write(
                json.dumps(
                    _json_safe(row),
                    sort_keys=True,
                    ensure_ascii=False,
                    allow_nan=False,
                )
                + "\n"
            )


def _save_model(path: Path, model: Mapping[str, np.ndarray]) -> None:
    np.savez_compressed(path, **{key: np.asarray(value) for key, value in model.items()})


def run_pipeline(
    *,
    inputs: Sequence[Path | str],
    output_dir: Path | str,
    config_path: Path | str | None = None,
    metadata_path: Path | str | None = None,
    budget_override: int | None = None,
) -> dict[str, Any]:
    """Run the complete selector and atomically publish a new output directory."""
    started = time.perf_counter()
    output = Path(output_dir).expanduser().resolve()
    if output.exists():
        raise PipelineError(f"output directory already exists: {output}")
    config = load_config(config_path)
    paths = _expand_inputs(inputs)
    metadata = _load_metadata(metadata_path)
    read_started = time.perf_counter()
    frames, frame_rows, input_hashes = _read_pool(
        paths,
        ase_format=config["input"].get("ase_format"),
        metadata=metadata,
    )
    read_seconds = time.perf_counter() - read_started
    species = discover_species(frames, config["input"].get("species", "auto"))
    periodic = resolve_periodic(frames, config["input"].get("periodic", "auto"))
    backend = SoapBackend(
        species=species,
        periodic=periodic,
        settings=config["soap"],
        wrap_copy=bool(config["input"].get("wrap_copy", True)),
    )
    limits = config["limits"]
    if backend.feature_count > int(limits["max_raw_feature_count"]):
        raise PipelineError(
            f"SOAP feature count {backend.feature_count} exceeds limit "
            f"{limits['max_raw_feature_count']}"
        )
    cache_gib = estimated_cache_gib(
        atom_count=sum(len(frame) for frame in frames),
        frame_count=len(frames),
        feature_count=backend.feature_count,
    )
    if cache_gib > float(limits["max_estimated_cache_gib"]):
        raise PipelineError(
            f"estimated raw descriptor cache {cache_gib:.3f} GiB exceeds limit "
            f"{limits['max_estimated_cache_gib']} GiB"
        )
    runtime = config.get("runtime", {})
    requested_soap_jobs = runtime.get("n_jobs", "auto")
    max_soap_jobs = int(runtime.get("max_n_jobs", 32))
    resolved_soap_jobs = resolve_worker_count(
        requested_soap_jobs, max_n_jobs=max_soap_jobs
    )
    soap_batch_size = int(runtime.get("soap_batch_size", 64))
    soap_started = time.perf_counter()
    local_by_frame, whole_raw = backend.calculate(
        frames,
        n_jobs=resolved_soap_jobs,
        batch_size=soap_batch_size,
    )
    soap_seconds = time.perf_counter() - soap_started

    raw_local: dict[str, dict[str, Any]] = {
        element: {"features": [], "frame_indices": [], "environment_ids": []}
        for element in species
    }
    for frame_index, (frame, local) in enumerate(zip(frames, local_by_frame)):
        for atom_index, element in enumerate(frame.get_chemical_symbols()):
            raw_local[element]["features"].append(local[atom_index])
            raw_local[element]["frame_indices"].append(frame_index)
            raw_local[element]["environment_ids"].append(
                f"{frame_rows[frame_index]['frame_id']}:{element}:{atom_index}"
            )

    pca = config["pca"]
    pca_started = time.perf_counter()
    channels: dict[str, dict[str, Any]] = {}
    models: dict[str, dict[str, np.ndarray]] = {}
    whole_features, whole_record, whole_model = fit_transform_channel(
        whole_raw,
        stable_keys=[row["frame_id"] for row in frame_rows],
        requested_components=int(pca["dimensions"]),
        fit_sample_cap=int(pca["fit_sample_cap"]),
        random_state=int(pca["random_state"]),
        enabled=bool(pca["enabled"]),
        n_oversamples=int(pca.get("n_oversamples", 10)),
        iterated_power=int(pca.get("iterated_power", 4)),
        power_iteration_normalizer=str(pca.get("power_iteration_normalizer", "QR")),
        fallback_mode=str(pca.get("fallback_mode", "exact")),
    )
    channels["whole_frame"] = whole_record
    if whole_model is not None:
        models["whole_frame"] = whole_model
    local_channels: dict[str, dict[str, Any]] = {}
    for element in species:
        payload = raw_local[element]
        raw = np.asarray(payload["features"], dtype=np.float32)
        transformed, record, model = fit_transform_channel(
            raw,
            stable_keys=payload["environment_ids"],
            requested_components=int(pca["dimensions"]),
            fit_sample_cap=int(pca["fit_sample_cap"]),
            random_state=int(pca["random_state"]),
            enabled=bool(pca["enabled"]),
            n_oversamples=int(pca.get("n_oversamples", 10)),
            iterated_power=int(pca.get("iterated_power", 4)),
            power_iteration_normalizer=str(
                pca.get("power_iteration_normalizer", "QR")
            ),
            fallback_mode=str(pca.get("fallback_mode", "exact")),
        )
        channel_name = f"local_{element}"
        channels[channel_name] = record
        if model is not None:
            models[channel_name] = model
        local_channels[element] = {
            "features": transformed,
            "frame_indices": np.asarray(payload["frame_indices"], dtype=np.int64),
            "environment_ids": tuple(payload["environment_ids"]),
        }
    pca_seconds = time.perf_counter() - pca_started

    selection = config["selection"]
    budget = int(budget_override) if budget_override is not None else int(selection["budget"])
    weights = {
        element: float(selection.get("element_weights", {}).get(element, 1.0))
        for element in species
    }
    fps_started = time.perf_counter()
    try:
        result = select_unique_frames(
            frame_rows=frame_rows,
            global_features=whole_features,
            local_channels=local_channels,
            budget=budget,
            element_order=species,
            element_weights=weights,
            local_fraction=float(selection["local_fraction"]),
            protected_fraction=float(selection["protected_fraction"]),
            coverage=selection.get("coverage_floor", {}),
            block_rows=int(config["fps"]["block_rows"]),
        )
    except SelectorError as exc:
        raise PipelineError(str(exc)) from exc
    fps_seconds = time.perf_counter() - fps_started

    output.parent.mkdir(parents=True, exist_ok=True)
    staging = output.with_name(f".{output.name}.staging-{uuid.uuid4().hex}")
    if staging.exists():
        raise PipelineError(f"staging directory already exists: {staging}")
    staging.mkdir()
    try:
        models_dir = staging / "pca_models"
        models_dir.mkdir()
        for channel_name, model in models.items():
            _save_model(models_dir / f"{channel_name}.npz", model)
        try:
            import yaml

            (staging / "config.snapshot.yaml").write_text(
                yaml.safe_dump(config, sort_keys=False), encoding="utf-8"
            )
        except Exception as exc:
            raise PipelineError(f"cannot write configuration snapshot: {exc}") from exc

        pick_by_index = {pick.frame_index: (rank, pick) for rank, pick in enumerate(result.picks, start=1)}
        selected_rows: list[dict[str, Any]] = []
        decision_rows: list[dict[str, Any]] = []
        selected_frames: list[Any] = []
        for index, (frame, row) in enumerate(zip(frames, frame_rows)):
            ranked = pick_by_index.get(index)
            if ranked is None:
                decision = dict(row)
                decision.update(
                    {
                        "frame_id": row["frame_id"],
                        "pool_index": index,
                        "selected": False,
                        "selection_rank": None,
                        "selection_stage": None,
                        "selection_channel": None,
                        "reason": "budget_not_selected",
                        "secondary_channels": list(result.secondary_channels.get(index, ())),
                    }
                )
                decision_rows.append(decision)
                continue
            rank, pick = ranked
            record = dict(row)
            record.update(
                {
                    "selected": True,
                    "selection_rank": rank,
                    "selection_stage": pick.stage,
                    "selection_channel": pick.channel,
                    "selection_distance": pick.distance,
                    "selection_normalized_distance": pick.normalized_distance,
                    "center_element": pick.center_element,
                    "environment_id": pick.environment_id,
                    "secondary_channels": list(result.secondary_channels.get(index, ())),
                }
            )
            for field in QUALIFICATION_FIELDS:
                if field in row:
                    record[field] = row[field]
            selected_rows.append(record)
            decision_rows.append(record)
            selected = frame.copy()
            selected.info.update(
                {
                    "frame_id": row["frame_id"],
                    "selection_rank": rank,
                    "selection_stage": pick.stage,
                    "selection_channel": pick.channel,
                }
            )
            for field in QUALIFICATION_FIELDS:
                if field in row:
                    selected.info[field] = row[field]
            selected_frames.append(selected)
        selected_rows.sort(key=lambda row: int(row["selection_rank"]))
        selected_frames = [frames[pick.frame_index].copy() for pick in result.picks]
        for rank, (selected, pick) in enumerate(zip(selected_frames, result.picks), start=1):
            selected.info.update(
                {
                    "frame_id": pick.frame_id,
                    "selection_rank": rank,
                    "selection_stage": pick.stage,
                    "selection_channel": pick.channel,
                }
            )
            source_row = frame_rows[pick.frame_index]
            for field in QUALIFICATION_FIELDS:
                if field in source_row:
                    selected.info[field] = source_row[field]
        try:
            from ase.io import write

            write(staging / "selected.extxyz", selected_frames, format="extxyz")
        except Exception as exc:
            raise PipelineError(f"cannot write selected.extxyz: {exc}") from exc
        _write_jsonl(staging / "selected_manifest.jsonl", selected_rows)
        _write_jsonl(staging / "selection_decisions.jsonl", decision_rows)

        summary = {
            "schema_version": "soap-pca-fps-summary-v1",
            "state": "completed",
            "input_frame_count": len(frames),
            "selected_frame_count": len(result.picks),
            "requested_budget": result.requested_budget,
            "effective_budget": result.effective_budget,
            "species": list(species),
            "periodic": periodic,
            "raw_soap_feature_count": backend.feature_count,
            "soap_metric": {
                "symmetric_term_weighting": backend.symmetric_term_weighting,
                "kernel_exponent": backend.kernel_exponent,
                "distance": "euclidean_on_normalized_weighted_power_spectrum",
            },
            "estimated_raw_cache_gib": cache_gib,
            "runtime": {
                "requested_soap_n_jobs": requested_soap_jobs,
                "resolved_soap_n_jobs": resolved_soap_jobs,
                "max_soap_n_jobs": max_soap_jobs,
                "soap_batch_size": soap_batch_size,
            },
            "channels": channels,
            "selected_frame_ids": [pick.frame_id for pick in result.picks],
            "stage_counts": {
                "coverage_floor": result.coverage_floor_selected,
                "local": result.local_frames_selected,
                "whole_frame": result.whole_frames_selected,
            },
            "input_files": input_hashes,
            "config_identity": _canonical_hash(config),
            "qualification_policy": "preserve_input_without_promotion",
            "start_downstream": False,
            "timing_seconds": {
                "read": read_seconds,
                "soap": soap_seconds,
                "pca": pca_seconds,
                "fps": fps_seconds,
                "total_before_publication": time.perf_counter() - started,
            },
        }
        _write_json(staging / "summary.json", summary)
        _write_json(
            staging / "workflow.complete",
            {
                "state": "completed",
                "summary_sha256": _sha256_file(staging / "summary.json"),
            },
        )
        os.replace(staging, output)
        return summary
    except Exception:
        shutil.rmtree(staging, ignore_errors=True)
        raise


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Select diverse atomistic frames with SOAP, adaptive PCA, and FPS."
    )
    parser.add_argument("--input", action="append", required=True, help="ASE-readable file or glob; repeat as needed")
    parser.add_argument("--output", required=True, help="New output directory")
    parser.add_argument("--config", help="YAML configuration; defaults to the bundled template")
    parser.add_argument("--metadata-jsonl", help="Optional one-row-per-frame metadata JSONL")
    parser.add_argument("--budget", type=int, help="Optional explicit selection budget override")
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    arguments = _parser().parse_args(argv)
    try:
        summary = run_pipeline(
            inputs=arguments.input,
            output_dir=arguments.output,
            config_path=arguments.config,
            metadata_path=arguments.metadata_jsonl,
            budget_override=arguments.budget,
        )
    except (PipelineError, SelectorError) as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 2
    print(json.dumps(summary, indent=2, sort_keys=True, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

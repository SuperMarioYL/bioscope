"""Read-only statistics and filter adapters for BAM, VCF and h5ad fixtures.

Each adapter reads its input without modifying it and returns a summary dict.
When an output directory is supplied, ``vcf_filter`` also writes the kept
variants there. ``execute`` is the single entry point used by the runner: it
dispatches by tool name and reports failures as ``{"ok": False, ...}`` so a
failed adapter never aborts audit recording.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any, Mapping

import h5py
import pysam


def bam_stats(
    resource_uri: str | Path,
    params: Mapping[str, Any] | None = None,
    output_dir: str | Path | None = None,
) -> dict[str, Any]:
    """Count reads and mean read length in a BAM file."""
    path = Path(resource_uri)
    reads = 0
    total_length = 0
    with pysam.AlignmentFile(str(path), "rb") as handle:
        for read in handle:
            reads += 1
            total_length += read.query_length or 0
    mean_read_length = round(total_length / reads, 2) if reads else 0.0
    return {"reads": reads, "mean_read_length": mean_read_length}


def vcf_filter(
    resource_uri: str | Path,
    params: Mapping[str, Any] | None = None,
    output_dir: str | Path | None = None,
) -> dict[str, Any]:
    """Keep VCF records that pass their FILTER column, optionally capped."""
    path = Path(resource_uri)
    options = dict(params or {})
    record_limit = options.get("record_limit")

    out_handle: pysam.VariantFile | None = None
    out_path: Path | None = None
    if output_dir is not None:
        out_path = Path(output_dir) / "filtered.vcf"
        out_path.parent.mkdir(parents=True, exist_ok=True)

    total = 0
    kept = 0
    with pysam.VariantFile(str(path)) as handle:
        if out_path is not None:
            out_handle = pysam.VariantFile(str(out_path), "w", header=handle.header)
        try:
            for record in handle:
                total += 1
                filters = set(record.filter.keys())
                passes = not filters or filters <= {"PASS", "."}
                if not passes:
                    continue
                if record_limit is not None and kept >= record_limit:
                    continue
                kept += 1
                if out_handle is not None:
                    out_handle.write(record)
        finally:
            if out_handle is not None:
                out_handle.close()

    return {"total_variants": total, "kept_variants": kept}


def _dataset_length(group: h5py.Group, index_name: Any) -> int | None:
    if isinstance(index_name, bytes):
        index_name = index_name.decode("utf-8")
    candidates: list[str] = []
    if isinstance(index_name, str) and index_name:
        candidates.append(index_name)
    candidates.extend(["index", "_index"])
    candidates.extend(key for key in group.keys() if key not in candidates)
    for key in candidates:
        node = group.get(key)
        if isinstance(node, h5py.Dataset) and node.shape:
            return int(node.shape[0])
    return None


def _axis_length(root: h5py.File, group_name: str, *fallbacks: str) -> int | None:
    node = root.get(group_name)
    if isinstance(node, h5py.Group):
        length = _dataset_length(node, node.attrs.get("_index"))
        if length is not None:
            return length
    elif isinstance(node, h5py.Dataset) and node.shape:
        return int(node.shape[0])

    for fallback in fallbacks:
        node = root.get(fallback)
        if isinstance(node, h5py.Group):
            length = _dataset_length(node, node.attrs.get("_index"))
            if length is not None:
                return length
        elif isinstance(node, h5py.Dataset) and node.shape:
            return int(node.shape[0])

    attr_key = "n_obs" if group_name == "obs" else "n_vars"
    value = root.attrs.get(attr_key)
    if value is not None:
        return int(value)
    return None


def _matrix_shape_length(root: h5py.File, axis: int) -> int | None:
    matrix = root.get("X")
    if matrix is None:
        return None
    if isinstance(matrix, h5py.Dataset):
        if len(matrix.shape) >= axis + 1:
            return int(matrix.shape[axis])
        return None
    if isinstance(matrix, h5py.Group):
        if "shape" in matrix:
            shape = tuple(int(item) for item in matrix["shape"][()])
            if len(shape) > axis:
                return shape[axis]
        if axis == 0 and "indptr" in matrix:
            return max(int(len(matrix["indptr"])) - 1, 0)
    return None


def h5ad_qc(
    resource_uri: str | Path,
    params: Mapping[str, Any] | None = None,
    output_dir: str | Path | None = None,
) -> dict[str, Any]:
    """Report cell and feature counts from an h5ad (AnnData HDF5) file."""
    path = Path(resource_uri)
    with h5py.File(path, "r") as root:
        n_obs = _axis_length(root, "obs", "obs_names")
        if n_obs is None:
            n_obs = _matrix_shape_length(root, 0)
        n_vars = _axis_length(root, "var", "var_names")
        if n_vars is None:
            n_vars = _matrix_shape_length(root, 1)
    return {"n_obs": int(n_obs or 0), "n_vars": int(n_vars or 0)}


ADAPTERS: dict[str, Any] = {
    "bam_stats": bam_stats,
    "vcf_filter": vcf_filter,
    "h5ad_qc": h5ad_qc,
}


def execute(
    action: Mapping[str, Any], output_dir: str | Path | None = None
) -> dict[str, Any]:
    """Run one action's adapter and return ``{ok, summary}``."""
    tool = action.get("tool")
    adapter = ADAPTERS.get(tool)
    if adapter is None:
        return {
            "ok": False,
            "summary": {"error": f"no adapter for tool {tool!r}"},
        }
    try:
        summary = adapter(
            action.get("resource_uri", ""),
            params=action.get("params") or {},
            output_dir=output_dir,
        )
    except Exception as exc:  # adapters fail closed; the audit still records the attempt
        return {"ok": False, "summary": {"error": str(exc)}}
    return {"ok": True, "summary": summary}

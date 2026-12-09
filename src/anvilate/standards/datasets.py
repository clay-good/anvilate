"""The bundled datasets as versioned things: which tables, which version, which bytes.

Every table under ``standards/data`` opens with a ``dataset`` header: its name, its version,
its licence and the date its values were retrieved. That header is the dataset's contract
with anyone who reads the file, Anvilate or not (docs/datasets.md), and this module is how
the evidence names it. A bundle that records each table's version and the digest of its
bytes makes a data change a visible provenance change, which is what the standards-data
requirement "Anvilate SHALL consume the dataset by pinned version" asks of a dataset that
lives in this repository rather than beside it.
"""

from __future__ import annotations

import hashlib
from functools import cache

from pydantic import ConfigDict

from .._models import Named, StatableModel, parse_yaml

__all__ = ["DatasetVersion", "bundled_datasets"]


class DatasetVersion(StatableModel):
    """One bundled table as the evidence pins it: name, version, file, digest and licence."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    name: Named
    version: Named
    file: Named
    sha256: Named
    license: Named

    def __str__(self) -> str:
        return (
            f"{self.name} {self.version} ({self.file}, sha256 {self.sha256[:12]}, {self.license})"
        )


def _tables(root, prefix: str) -> list[tuple[str, object]]:
    """Every ``.yaml`` under ``root``, depth first, as (package-relative path, entry)."""
    found = []
    for entry in sorted(root.iterdir(), key=lambda e: e.name):
        where = f"{prefix}/{entry.name}"
        if entry.is_dir():
            found.extend(_tables(entry, where))
        elif entry.name.endswith(".yaml"):
            found.append((where, entry))
    return found


@cache
def bundled_datasets() -> tuple[DatasetVersion, ...]:
    """Every bundled table's pin, in path order. Read once: the files ship with the package.

    Every shipped table, not only the ones directly under ``standards/data``. The walk was
    one directory deep and not recursive, and it did not look outside its own package, so
    eleven tables that ship, are read, and carry a ``dataset`` header were pinned by
    nothing: the six industry profiles, and the ISO 286, ISO 2768 and process-capability
    tables under ``tolerance/data``. A bundle named 24 of the 35 tables its numbers came
    from, and the other eleven could change their bytes without a version bump and without
    a provenance change -- which is the whole of what a pin is for.

    ``file`` is the package-relative path for that reason: two tables in different
    directories can share a name, and ``docs/citations.md`` already keys its row per table
    on the path.
    """
    from importlib.resources import files

    package = files("anvilate")
    entries = _tables(package.joinpath("standards", "data"), "standards/data")
    entries += _tables(package.joinpath("tolerance", "data"), "tolerance/data")
    pins = []
    for where, entry in sorted(entries, key=lambda pair: pair[0]):
        data = entry.read_bytes()
        header = parse_yaml(data.decode("utf-8"))["dataset"]
        pins.append(
            DatasetVersion(
                name=header["name"],
                version=str(header["version"]),
                file=where,
                sha256=hashlib.sha256(data).hexdigest(),
                license=header["license"],
            )
        )
    return tuple(pins)

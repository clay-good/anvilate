"""The one folder the MCP server writes to, chosen by the user when the server starts.

An agent that builds a part needs to leave the engineer something to open: a picture, a STEP
file, a sheet. Passing a CAD file through the model costs tokens and corrupts nothing only
by luck, and a tool that took a destination path would let a client write anywhere the
server can. So there is one output folder, named at launch (``anvilate-mcp --out DIR``, or
``ANVILATE_OUT``), and every file a tool produces is written there under a name derived from
the part. No tool accepts a path, and nothing here can write outside the folder.
"""

from __future__ import annotations

import hashlib
import os
import re
import tempfile
import unicodedata
from pathlib import Path

from .refusal import RefusalError, Remedy

__all__: list[str] = []

_ROOT: Path | None = None
_SAFE = re.compile(r"[^A-Za-z0-9._-]+")


class _OutputRefused(RefusalError, ValueError):
    """A file that cannot be written to the output folder as asked."""


def _refusal(message: str, *, subject: str) -> _OutputRefused:
    return _OutputRefused(
        message,
        remedies=(
            Remedy(
                action="set" if subject == "--out" else "replace",
                subject=subject,
                source="`anvilate-mcp --out DIR`, the one folder results are written to by name",
            ),
        ),
    )


def set_output_folder(path: str | Path | None) -> None:
    """Name the folder results are written to; ``None`` turns writing off."""
    global _ROOT
    _ROOT = None if path is None else Path(path).expanduser().resolve()


def output_folder() -> Path | None:
    """The folder results are written to, from ``set_output_folder`` or ``ANVILATE_OUT``."""
    if _ROOT is not None:
        return _ROOT
    configured = os.environ.get("ANVILATE_OUT")
    return Path(configured).expanduser().resolve() if configured else None


def safe_stem(name: str) -> str:
    """A part name as a file stem: letters, digits, dot, dash and underscore only.

    Two things the plain substitution got wrong, because every file a tool writes is named
    from this and :func:`write_output` replaces a file of the same name.

    **A name in another script became the same stem as every other one.** A part named in
    Japanese, Chinese, Korean, Cyrillic or Greek holds not one character in the safe set, so
    each name reduced to the empty string and then to `part` -- and two such parts wrote
    `part.step`, `part-iso.png` and `part.review.manifest.json` over each other, silently,
    the second build leaving no trace of the first. A name a user writes in their own script
    is not a mistake. So where a name carries a letter or a digit in any script and nothing
    survives the substitution, the stem is `part-` and eight hex of the name's digest:
    distinct per name, and the same on every rebuild of the same part.

    A name with nothing to identify it -- blank, or only separators -- is still `part`,
    because two of those are not two parts.

    **An accent was dropped rather than folded.** A name ending in an acute e became the
    stem without it, which is both less legible and the stem a part spelled without the
    accent already has, so the two collided. The name is NFKD-folded first, which keeps the
    letter and drops the combining mark, and folds a full-width letter to its ASCII one.
    Pure ASCII is unchanged by it. `tests/test_mcp_outputs.py` holds the examples, where a
    non-ASCII character is not also a glyph this package must learn to print.
    """
    folded = "".join(
        character
        for character in unicodedata.normalize("NFKD", name)
        if not unicodedata.combining(character)
    )
    stem = _SAFE.sub("-", folded).strip("-.")[:80]
    if stem:
        return stem
    if any(character.isalnum() for character in name):
        return f"part-{hashlib.sha256(name.encode('utf-8')).hexdigest()[:8]}"
    return "part"


def write_output(name: str, data: bytes) -> dict[str, object]:
    """Write ``data`` as ``name`` in the output folder and say where, how big and what digest.

    The name is a file name, never a path: one that carries a separator, or resolves outside
    the folder, is refused. The write replaces a file of the same name, so a rebuild updates
    its outputs rather than accumulating them, and is atomic, so a reader never sees half.
    """
    root = output_folder()
    if root is None:
        raise _refusal(
            f"this server was started without an output folder, so it has nowhere to write {name}",
            subject="--out",
        )
    if name != Path(name).name or name in {"", ".", ".."} or _SAFE.search(name):
        raise _refusal(
            f"{name!r} is not a plain file name; results are written by name into {root}",
            subject="name",
        )
    root.mkdir(parents=True, exist_ok=True)
    target = (root / name).resolve()
    if target.parent != root:
        raise _refusal(
            f"{name!r} resolves outside the output folder {root}",
            subject="name",
        )
    handle, staging = tempfile.mkstemp(dir=root, prefix=".anvilate-", suffix=".partial")
    try:
        with os.fdopen(handle, "wb") as staged:
            staged.write(data)
        os.replace(staging, target)
    except BaseException:
        Path(staging).unlink(missing_ok=True)
        raise
    return {"path": str(target), "bytes": len(data), "sha256": hashlib.sha256(data).hexdigest()}

"""Metric fastener tables: clearance holes (ISO 273) and thread pitch / tap
drill (ISO 261/724).

Both are retrieved, not recalled. :class:`ClearanceHoleTable` returns the
standardized clearance diameter for a thread size and fit; :class:`MetricThreadTable`
returns the pitch and 75%-thread tap drill for a coarse (``M8``) or fine
(``M8x1``) thread. Each dimension carries its source citation, so a downstream
hole feature and its evidence bundle both trace to the standard.
"""

from __future__ import annotations

import difflib
from enum import StrEnum
from functools import cache
from typing import Annotated

from pydantic import ConfigDict

from .._models import RevalidatedModel, parse_yaml
from ..units import Quantity
from .records import PropertyCitation, QuantityProperty, dimensioned

__all__ = [
    "Fit",
    "ClearanceHoleTable",
    "MetricThread",
    "MetricThreadTable",
    "UnknownThreadSizeError",
    "default_clearance_table",
    "default_thread_table",
]


def _numeric_size(size: str) -> tuple[float, str]:
    """Sort key for metric designations: the nominal diameter after the leading
    ``M``, then the full designation. Parses both a bare size (``M8``) and a
    pitch-qualified fine thread (``M8x1``), so a fine thread sorts by its
    diameter and ties break deterministically on the designation string."""
    return (float(size[1:].split("x")[0]), size)


class Fit(StrEnum):
    """The three standard clearance-hole fits of ISO 273."""

    CLOSE = "close"
    NORMAL = "normal"
    COARSE = "coarse"


class UnknownThreadSizeError(KeyError):
    """A requested thread size has no record in the queried table."""

    def __init__(
        self, size: str, suggestions: list[str], *, instead: tuple[str, float] | None = None
    ) -> None:
        self.size = size
        self.suggestions = suggestions
        #: When the diameter is recorded but the pitch is not its coarse one: the coarse
        #: designation and its pitch. A "did you mean" list offers spellings, which cannot
        #: tell a caller that THIS pitch is the one carried for that diameter.
        self.instead = instead
        if instead is not None:
            coarse, pitch = instead
            # Not "that is not a thread": a fine pitch this table does not carry may still be
            # a real one (M4x0.5 is in ISO 261; the bundled table holds M4 alone). The hint
            # says what IS carried, and that the coarse pitch may be written either way.
            hint = (
                f"; this table carries {coarse} at its ISO 261 coarse pitch {pitch:g} mm, "
                f"which may be written {coarse} or {coarse}x{pitch:g}, and no other "
                f"{coarse} pitch"
            )
        else:
            hint = f"; did you mean {', '.join(suggestions)}?" if suggestions else ""
        super().__init__(f"no record for thread size {size!r}{hint}")


def _spelled_pitch(size: str) -> tuple[str, float] | None:
    """``M4x0.7`` as ``("M4", 0.7)``; None when it is not that shape."""
    head, _found, tail = size.partition("x")
    if not tail or not head.startswith("M"):
        return None
    try:
        return head, float(tail)
    except ValueError:
        return None


def _coarse_spelled_out(size: str, threads: dict[str, MetricThread]) -> MetricThread | None:
    """The coarse record ``size`` names by stating that diameter's coarse pitch, if it does."""
    spelled = _spelled_pitch(size)
    if spelled is None:
        return None
    head, pitch = spelled
    record = threads.get(head)
    if record is None:
        return None
    return record if record.pitch.quantity.to("mm").magnitude == pitch else None


def _coarse_pitch_of(size: str, threads: dict[str, MetricThread]) -> tuple[str, float] | None:
    """For ``M4x0.75``: ``("M4", 0.7)`` -- the diameter is real, the pitch is not its coarse."""
    spelled = _spelled_pitch(size)
    if spelled is None:
        return None
    head, _pitch = spelled
    record = threads.get(head)
    if record is None:
        return None
    return head, record.pitch.quantity.to("mm").magnitude


class ClearanceHoleTable:
    """Metric clearance-hole diameters keyed by thread size and fit."""

    def __init__(self, rows: dict[str, dict[Fit, QuantityProperty]]) -> None:
        self._rows = rows

    def sizes(self) -> list[str]:
        return sorted(self._rows, key=_numeric_size)

    def get(self, size: str, fit: Fit = Fit.NORMAL) -> QuantityProperty:
        """Return the clearance-hole diameter for ``size`` at ``fit``.

        Raises :class:`UnknownThreadSizeError` (with near-misses) for a size not
        in the table rather than estimating one.
        """
        try:
            row = self._rows[size]
        except KeyError:
            raise UnknownThreadSizeError(
                size, difflib.get_close_matches(size, self._rows, n=3)
            ) from None
        return row[Fit(fit)]

    def __len__(self) -> int:
        return len(self._rows)


def _load_table(text: str) -> dict[str, dict[Fit, QuantityProperty]]:
    doc = parse_yaml(text)
    dataset = doc.get("dataset", {})
    rows: dict[str, dict[Fit, QuantityProperty]] = {}
    for size, fits in doc["sizes"].items():
        row: dict[Fit, QuantityProperty] = {}
        for fit in Fit:
            diameter = fits[fit.value]
            row[fit] = QuantityProperty(
                quantity=Quantity(magnitude=float(diameter), unit="mm"),
                citation=PropertyCitation(
                    source=dataset["source"],
                    condition=f"{fit.value} fit clearance hole",
                    license=dataset["license"],
                    retrieved=dataset["retrieved"],
                ),
            )
        rows[size] = row
    return rows


@cache
def default_clearance_table() -> ClearanceHoleTable:
    """The bundled ISO 273 metric clearance-hole table."""
    from importlib.resources import files

    text = (files("anvilate.standards") / "data" / "metric_clearance.yaml").read_text(
        encoding="utf-8"
    )
    return ClearanceHoleTable(_load_table(text))


# --- Coarse-thread pitch and tap drill (ISO 261 / 724) ---


_Length = Annotated[QuantityProperty, dimensioned("[length]", "thread dimension")]


class MetricThread(RevalidatedModel):
    """A metric thread: its designation, pitch, and 75%-thread tap drill. Covers
    coarse threads (keyed ``M8``) and pitch-qualified fine threads (``M8x1``)."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    designation: str
    pitch: _Length
    tap_drill: _Length


class MetricThreadTable:
    """Pitch and tap-drill sizes keyed by thread designation (coarse ``M8`` and
    fine ``M8x1``)."""

    def __init__(self, threads: dict[str, MetricThread]) -> None:
        self._threads = threads

    def sizes(self) -> list[str]:
        return sorted(self._threads, key=_numeric_size)

    def get(self, size: str) -> MetricThread:
        """Return the thread record for ``size``, coarse or fine.

        A coarse thread may be written either way: ISO 261 gives one coarse pitch per
        nominal diameter, and the designation rule is that THAT pitch may be omitted. So
        ``M4`` and ``M4x0.7`` name the same thread, and this resolves both. The table keys
        the short form, and the long one is what a drawing often carries -- the shipped
        `standoff.spec.yaml` wrote `M4x0.7` and nothing could resolve it, which went
        unnoticed because no check reads a standoff's thread.

        An exact key wins first, so a fine thread keyed in its own right is never shadowed
        by this (no fine entry restates a coarse pitch: M12's coarse 1.75 against fine 1.25
        and 1.5, M8's 1.25 against fine 1.0).

        A pitch that is NOT that diameter's coarse pitch is still refused -- ``M4x0.75`` is
        not a thread -- and says what the coarse pitch is, because a near-miss list cannot
        make that point.

        Raises :class:`UnknownThreadSizeError` (with near-misses) rather than estimating a
        pitch or drill for an unrecorded size.
        """
        try:
            return self._threads[size]
        except KeyError:
            pass
        coarse = _coarse_spelled_out(size, self._threads)
        if coarse is not None:
            return coarse
        raise UnknownThreadSizeError(
            size,
            difflib.get_close_matches(size, self._threads, n=3),
            instead=_coarse_pitch_of(size, self._threads),
        )

    def __len__(self) -> int:
        return len(self._threads)


def _load_threads(text: str) -> dict[str, MetricThread]:
    doc = parse_yaml(text)
    dataset = doc.get("dataset", {})

    def _prop(value_mm: float, kind: str, series: str) -> dict:
        return {
            "quantity": {"magnitude": float(value_mm), "unit": "mm"},
            "citation": {
                "source": dataset["source"],
                "condition": f"{series} thread {kind}",
                "license": dataset["license"],
                "retrieved": dataset["retrieved"],
            },
        }

    threads: dict[str, MetricThread] = {}
    for size, row in doc["threads"].items():
        series = "fine" if "x" in size else "coarse"
        threads[size] = MetricThread.model_validate(
            {
                "designation": size,
                "pitch": _prop(row["pitch"], "pitch", series),
                "tap_drill": _prop(row["tap_drill"], "75% tap drill", series),
            }
        )
    return threads


@cache
def default_thread_table() -> MetricThreadTable:
    """The bundled ISO 261/724 metric-thread pitch and tap-drill table (coarse
    threads and common fine-pitch threads)."""
    from importlib.resources import files

    text = (files("anvilate.standards") / "data" / "metric_thread.yaml").read_text(encoding="utf-8")
    return MetricThreadTable(_load_threads(text))

"""Normal modules for cylindrical gears (ISO 54:1996 Table 1).

A sizing calculation returns a module as a number — 3.17 mm for a given tooth-root
stress — and nobody cuts a 3.17 mm gear. The hob is bought in a module the standard
lists, so the number a design carries is the next listed one at or above what the
calculation asked for. This module reads that table and does the rounding up.

Series I is the preferred series; series II fills between its values. The standard says
the module 6,5 of series II should be avoided, so :func:`next_preferred_module` never
returns it on its own — the table still records it, with the standard's own word, so a
search that wants it can ask.
"""

from __future__ import annotations

from functools import cache
from typing import Literal

from pydantic import ConfigDict

from .._models import Named, RevalidatedModel
from ..refusal import RefusalError, Remedy
from ..units import Quantity

__all__ = ["GearModule", "gear_modules", "next_preferred_module"]

_SOURCE = "ISO 54:1996 Table 1, normal modules for cylindrical gears"


class _ModuleRangeError(RefusalError, ValueError):
    """A module outside what ISO 54 lists."""


def _refuse(message: str, *, subject: str) -> _ModuleRangeError:
    return _ModuleRangeError(
        message, remedies=(Remedy(action="replace", subject=subject, source=_SOURCE),)
    )


class GearModule(RevalidatedModel):
    """One normal module the standard lists: its value, its series, and its source.

    ``avoid`` is the standard's own word for the module 6,5 of series II, not a judgement
    made here.
    """

    model_config = ConfigDict(extra="forbid", frozen=True)

    designation: Named
    module: Quantity
    series: Literal["I", "II"]
    avoid: bool = False
    source: Named


@cache
def gear_modules() -> tuple[GearModule, ...]:
    """Every module of ISO 54:1996 Table 1, ascending, read from the bundled table."""
    from importlib.resources import files

    from .._models import parse_yaml

    text = (files("anvilate.standards") / "data" / "gear_modules.yaml").read_text("utf-8")
    document = parse_yaml(text)
    dataset = document["dataset"]
    source = f"{dataset['source']} ({dataset['name']} {dataset['version']})"
    found = [
        GearModule(
            designation=str(designation),
            module=Quantity(magnitude=float(record["module"]), unit="mm"),
            series=record["series"],
            avoid=bool(record.get("avoid", False)),
            source=source,
        )  # fmt: skip
        for designation, record in document["modules"].items()
    ]
    return tuple(sorted(found, key=lambda m: m.module.magnitude))


def next_preferred_module(minimum: Quantity, *, series: Literal["I", "any"] = "I") -> GearModule:
    """The listed module at or above ``minimum``: the one a design can be cut with.

    ``series`` is ``"I"`` by default, because the standard asks for it: *preference should
    be given to the use of the normal modules as given in series I*. ``"any"`` takes both
    series, which is the finer grid, and still skips the module 6,5 the standard says to
    avoid — from 6.1 mm it answers 7, not 6,5.

    A ``minimum`` above the largest module the standard lists is refused rather than
    rounded down to it: ISO 54 stops at 50 mm, and answering 50 for a calculation that
    asked for 60 would hand back a gear whose teeth are too small for its own loading.
    """
    if not isinstance(minimum, Quantity):
        raise _refuse("minimum is a Quantity in a length unit", subject="minimum")
    try:
        wanted = float(minimum.to("mm").magnitude)
    except Exception as refused:  # a unit that is not a length
        raise _refuse(f"minimum must be a length; got {minimum}", subject="minimum") from refused
    listed = [m for m in gear_modules() if not m.avoid and (series == "any" or m.series == "I")]
    for candidate in listed:
        if candidate.module.magnitude >= wanted:
            return candidate
    largest = listed[-1]
    raise _refuse(
        f"{_SOURCE} lists no module at or above {wanted:g} mm; its largest is "
        f"{largest.module.magnitude:g} mm ({largest.designation}). A gear this coarse is "
        "outside what the standard tabulates, so state the module the design uses rather "
        "than taking the table's last row",
        subject="minimum",
    )

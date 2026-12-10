"""Structured remedies for raised refusals.

A message is for a person; a remedy record is for a caller that needs to present or act on
the next step without parsing prose. The three fields are deliberately required: an action
without its subject is vague, and a subject without a source leaves the caller to invent the
replacement value.
"""

from __future__ import annotations

from typing import Self

from pydantic import ConfigDict, PrivateAttr

from ._models import Named, RevalidatedModel

__all__ = ["RefusalError", "Remedy"]


class Remedy(RevalidatedModel):
    """One actionable next step: what to do, to what, using which authority or input."""

    model_config = ConfigDict(frozen=True)

    action: Named
    subject: Named
    source: Named
    _rendered: str | None = PrivateAttr(default=None)

    @classmethod
    def rendered(cls, *, action: str, subject: str, source: str, text: str) -> Self:
        """Build a typed remedy while preserving an established presentation string."""
        if not text.strip():
            raise ValueError("a rendered remedy cannot be blank")
        remedy = cls(action=action, subject=subject, source=source)
        remedy._rendered = text
        return remedy

    def __str__(self) -> str:
        if self._rendered is not None:
            return self._rendered
        return f"{self.action} {self.subject} using {self.source}"


class RefusalError(RuntimeError):
    """A raised refusal whose remedies remain machine-readable beside its message."""

    def __init__(self, message: str, *, remedies: tuple[Remedy, ...]) -> None:
        if not remedies:
            raise ValueError("a raised refusal must carry at least one structured remedy")
        self.remedies = remedies
        super().__init__(message)


class CapabilityUnavailable(RefusalError):
    """A refusal whose remedy is to install an optional extra, not to change the request.

    Mixed in beside the module's own refusal type rather than replacing it, so every handler
    that already catches that type keeps catching this, and a surface that wants to answer
    "the capability is missing" can say so by catching this first.

    The three library surfaces that report a missing extra disagreed without it. On one STEP
    file with the geometry kernel absent, `anvilate interfaces` and `anvilate verify` answered
    exit 4 and named the install command, while `anvilate read` answered exit 3 -- "your
    request is wrong" for a file that was fine. `anvilate export --artifact ifc` without
    IfcOpenShell, and `anvilate read` on a DXF without ezdxf, answered 3 the same way. The
    message was right at every one of them; only the code a script reads was wrong.
    """


"""Hot-rolled I and H profiles by name: ``IPE 200`` to a cited cross-section.

A structural check wants a :class:`~anvilate.analysis.section.CrossSection` — area, second
moments, extreme fibre — and an engineer writes ``IPE 200``. This table bridges the two with
no network call: the five EN 10365 dimensions of each IPE, HEA, HEB and HEM profile ship with the
package (``data/en_profiles.yaml``), and :meth:`RolledProfile.section` computes the properties
from them, root fillets included, with
:meth:`~anvilate.analysis.section.CrossSection.rolled_i_section`.

The dimensions are recorded as facts read from public tabulations of the standard, and every
one carries that citation. The standard itself is not redistributed. AISC W-shape geometry
is likewise computed, but only after the user explicitly fetches the publisher's verified,
non-redistributable workbook into the local cache. A name no table holds is refused with the
entries it nearly named, never approximated.
"""

from __future__ import annotations

import difflib
import re
from collections.abc import Callable
from functools import cache
from pathlib import Path
from typing import TYPE_CHECKING, Annotated
from xml.etree import ElementTree
from zipfile import BadZipFile, ZipFile

from pydantic import ConfigDict

from .._models import Named, RevalidatedModel, _reason, parse_yaml
from ..analysis.section import CrossSection
from ..fetch import DatasetRecipe, FetchProvenance, cached_dataset, fetch_dataset
from ..refusal import RefusalError, Remedy
from ..units import Quantity
from .records import PropertyCitation, QuantityProperty, dimensioned

if TYPE_CHECKING:  # the equal-angle table imports this module, so only the name is needed
    from .en_equal_angles import EnAngle
    from .en_unequal_angles import EnUnequalAngle

_DESIGNATION_SOURCE = "the structural drawing's member schedule designation"
_AISC_SOURCE = "the pinned AISC Shapes Database v16.0 workbook, fetched with consent"


class _ProfileInputError(RefusalError, ValueError):
    """A rolled-profile input that cannot be used without correction."""


def _profile_refusal(message: str, *, subject: str, source: str) -> _ProfileInputError:
    return _ProfileInputError(
        message,
        remedies=(Remedy(action="replace", subject=subject, source=source),),
    )


__all__ = [
    "RolledProfile",
    "AngleProfile",
    "ChannelProfile",
    "ProfileTable",
    "EnHollowTable",
    "canonical_en_hollow_designation",
    "default_en_hollow_table",
    "AiscProfileDataRequired",
    "AiscProfileTable",
    "AISC_SHAPES_V16",
    "UnknownProfileError",
    "canonical_aisc_designation",
    "canonical_angle_designation",
    "canonical_channel_designation",
    "canonical_designation",
    "canonical_en_equal_angle_designation",
    "canonical_en_unequal_angle_designation",
    "canonical_uk_designation",
    "cached_aisc_profile_table",
    "default_profile_table",
    "fetch_aisc_profile_table",
    "resolve_profile",
]


Length = Annotated[QuantityProperty, dimensioned("[length]", "profile dimension")]
Area = Annotated[QuantityProperty, dimensioned("[area]", "profile area")]

# A designation as people write it: the series, a separator or none, the nominal depth —
# and EN 10365's own spelling of the H series, ``HE 200 A`` for ``HEA 200`` (likewise B and
# M). Bounded on every count, because a spec field is a free string.
_SEP = r"[\s_-]{0,8}"
_DESIGNATION = re.compile(
    rf"\s{{0,8}}(?:(IPE|HEA|HEB|HEM){_SEP}(\d{{2,4}})|HE{_SEP}(\d{{2,4}}){_SEP}([ABM]))\s{{0,8}}",
    re.IGNORECASE,
)
# A British universal section as a member schedule writes it: the family, then the serial
# size's three figures — nominal depth, nominal flange width and mass per metre, as in
# ``UB 457x191x82`` or ``UC 254 x 254 x 73``. Bounded on every count, because a spec field
# is a free string.
_UK_DESIGNATION = re.compile(
    rf"\s{{0,8}}(UB|UC){_SEP}(\d{{2,4}})\s{{0,8}}[xX×]\s{{0,8}}(\d{{2,4}})\s{{0,8}}"
    rf"[xX×]\s{{0,8}}(\d{{1,4}})\s{{0,8}}",
    re.IGNORECASE,
)
_AISC_DESIGNATION = re.compile(
    r"\s{0,8}W\s{0,8}(\d{1,2}(?:\.\d+)?)\s{0,8}[xX×]\s{0,8}"
    r"(\d{1,3}(?:\.\d+)?)\s{0,8}",
    re.IGNORECASE,
)

AISC_SHAPES_V16 = DatasetRecipe(
    name="aisc-shapes-database-v16.0.xlsx",
    url="https://cloud.aisc.org/biggie_bin/aisc-shapes-database-v160-2.xlsx",
    sha256="82d0ceb96a0d938ae1a6bd9637cb10a1e269225b5d668dce5b0bdc8d86013496",
    license="LicenseRef-AISC-Terms",
    source="AISC Shapes Database v16.0, August 2023",
    redistributable=False,
)


def canonical_designation(text: str) -> str | None:
    """``IPE 200`` for any spacing, case or separator of it, ``HEB 200`` for ``HE 200 B``
    (likewise HEA and HEM), or ``None`` for something else."""
    match = _DESIGNATION.fullmatch(text)
    if match is None:
        return None
    if match.group(3) is not None:  # EN 10365's own spelling, e.g. "HE 200 B"
        return f"HE{match.group(4).upper()} {int(match.group(3))}"
    return f"{match.group(1).upper()} {int(match.group(2))}"


# EN hollow sections: a circular `CHS D / t` (outside diameter, wall) or a square
# `SHS b / t` (side, wall), mm. The separator may be `/`, `x` or `×`, in any spacing or
# case. Bounded, because a spec field is free text.
_EN_CHS = re.compile(
    r"\s{0,8}CHS\s{0,8}(\d{1,4}(?:\.\d)?)\s{0,8}[/xX×]\s{0,8}(\d{1,3}(?:\.\d)?)\s{0,8}",
    re.IGNORECASE,
)
_EN_SHS = re.compile(
    r"\s{0,8}SHS\s{0,8}(\d{1,4}(?:\.\d)?)\s{0,8}[/xX×]\s{0,8}(\d{1,3}(?:\.\d)?)\s{0,8}",
    re.IGNORECASE,
)
# A rectangular `RHS h x b / t`: the two sides then the wall. The two sides are normalised
# to depth ≥ breadth, so `RHS 30x50 / 5` and `RHS 50x30 / 5` name the one section.
_EN_RHS = re.compile(
    r"\s{0,8}RHS\s{0,8}(\d{1,4}(?:\.\d)?)\s{0,8}[xX×]\s{0,8}(\d{1,4}(?:\.\d)?)"
    r"\s{0,8}[/xX×]\s{0,8}(\d{1,3}(?:\.\d)?)\s{0,8}",
    re.IGNORECASE,
)


def _hollow_number(text: str) -> str:
    value = float(text)
    return str(int(value)) if value.is_integer() else f"{value:g}"


def canonical_en_hollow_designation(text: str) -> str | None:
    """``CHS 273 / 5``, ``SHS 100 / 5`` or ``RHS 200x100 / 8`` for any spacing, case or
    separator of an EN circular, square or rectangular hollow section, or ``None`` otherwise.
    ``CHS273x5`` and ``rhs 100x200/8`` both canonicalise here (the rectangle to depth ≥ breadth).
    """
    circular = _EN_CHS.fullmatch(text)
    if circular is not None:
        return f"CHS {_hollow_number(circular.group(1))} / {_hollow_number(circular.group(2))}"
    square = _EN_SHS.fullmatch(text)
    if square is not None:
        return f"SHS {_hollow_number(square.group(1))} / {_hollow_number(square.group(2))}"
    rectangle = _EN_RHS.fullmatch(text)
    if rectangle is not None:
        depth = max(float(rectangle.group(1)), float(rectangle.group(2)))
        breadth = min(float(rectangle.group(1)), float(rectangle.group(2)))
        wall = float(rectangle.group(3))
        return (
            f"RHS {_hollow_number(str(depth))}x{_hollow_number(str(breadth))} / "
            f"{_hollow_number(str(wall))}"
        )
    return None


def canonical_aisc_designation(text: str) -> str | None:
    """Return AISC's compact spelling (for example ``W12X26``), or ``None``."""
    match = _AISC_DESIGNATION.fullmatch(text)
    if match is None:
        return None

    def _number(token: str) -> str:
        value = float(token)
        return str(int(value)) if value.is_integer() else f"{value:g}"

    return f"W{_number(match.group(1))}X{_number(match.group(2))}"


class RolledProfile(RevalidatedModel):
    """One rolled I or H profile: its source dimensions, each cited."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    designation: Named
    depth: Length
    flange_width: Length
    web_thickness: Length
    flange_thickness: Length
    root_radius: Length
    #: The area A as the profile's own table publishes it, where that table publishes one
    #: and the geometry disagrees with it. ``None`` -- every EN 10365 IPE, HEA, HEB and HEM
    #: profile, whose tabulated area the geometry reproduces to 0.03% -- means the area the
    #: fillets give. See :meth:`section`.
    tabulated_area: Area | None = None

    def section(self) -> CrossSection:
        """The cross-section the structural screens take, bending about the strong axis.

        The second moments and the extreme fibre are the rolled geometry's: depth, flange,
        web and the four root fillets. The area is too, unless the profile carries a
        ``tabulated_area``, which wins.

        It wins because a publisher's area is mass-consistent and the geometry is not always
        so. On the British universal sections the nominal dimensions plus four fillets come
        out up to 2.2% heavy -- UC 254x254x73 is the widest gap -- while the tabulated area
        times steel's density reproduces the tabulated mass per metre to 0.05%. An area 2%
        high is a compression capacity 2% high, so the tabulated one is the one screened,
        and the shear form factor A/(h*t_w) is formed from the same A so that tau_max =
        k*V/A stays V over the web area.
        """
        rolled = CrossSection.rolled_i_section(
            depth=self.depth.quantity,
            flange_width=self.flange_width.quantity,
            flange_thickness=self.flange_thickness.quantity,
            web_thickness=self.web_thickness.quantity,
            root_radius=self.root_radius.quantity,
        )
        if self.tabulated_area is None:
            return rolled
        area = self.tabulated_area.quantity.to("mm**2").magnitude
        web = (
            self.depth.quantity.to("mm").magnitude * self.web_thickness.quantity.to("mm").magnitude
        )
        return CrossSection(
            area=Quantity(magnitude=area, unit="mm**2"),
            second_moment=rolled.second_moment,
            extreme_fibre=rolled.extreme_fibre,
            second_moment_transverse=rolled.second_moment_transverse,
            shear_form_factor=area / web,
        )

    def citations(self) -> dict[str, PropertyCitation]:
        """Every dimension's citation, keyed by property name — the evidence trail."""
        return {
            field: value.citation
            for field in type(self).model_fields
            if isinstance(value := getattr(self, field), QuantityProperty)
        }

    def __str__(self) -> str:
        dims = ", ".join(
            f"{symbol} {getattr(self, field).quantity.magnitude:g}"
            for symbol, field in (
                ("h", "depth"),
                ("b", "flange_width"),
                ("t_w", "web_thickness"),
                ("t_f", "flange_thickness"),
                ("r", "root_radius"),
            )
        )
        return f"{self.designation} ({dims} mm)"


_HSS_DESIGNATION = re.compile(r"HSS[\d./-]{1,12}(?:X[\d./-]{1,12}){1,2}")

#: AISC's rolled HSS corner, solved out of the Shapes Database's own columns rather than
#: recalled: an outside corner radius of twice the design wall reproduces every tabulated
#: area within 0.4% and second moment within 1%, over all 525 rectangular rows.
_HSS_CORNER_RADIUS_WALLS = 2.0


def canonical_uk_designation(text: str) -> str | None:
    """``UB 457x191x82`` for any spacing or case of it (likewise the UC columns), or
    ``None`` for something else. The serial size is three whole numbers, so a mass written
    ``82.0`` is not one of these names."""
    match = _UK_DESIGNATION.fullmatch(text)
    if match is None:
        return None
    family, depth, width, mass = match.groups()
    return f"{family.upper()} {int(depth)}x{int(width)}x{int(mass)}"


def canonical_hss_designation(text: str) -> str | None:
    """AISC's spelling of a rolled HSS (``HSS6X4X1/4``, ``HSS6.000X0.250``), or ``None``.

    A rectangular one is its depth, breadth and nominal wall, the wall as AISC writes it,
    a fraction. A round one is its outside diameter and wall to three decimals, so
    ``HSS6x0.25`` is ``HSS6.000X0.250``.
    """
    compact = re.sub(r"\s", "", text[:48]).upper().replace("×", "X")
    if _HSS_DESIGNATION.fullmatch(compact) is None:
        return None
    parts = compact[3:].split("X")
    if len(parts) == 2:
        try:
            return "HSS" + "X".join(f"{float(part):.3f}" for part in parts)
        except ValueError:
            return None
    return compact


_CHANNEL_DESIGNATION = re.compile(
    r"\s{0,8}(MC|C)\s{0,8}(\d{1,2}(?:\.\d+)?)\s{0,8}[xX×]\s{0,8}(\d{1,3}(?:\.\d+)?)\s{0,8}",
    re.IGNORECASE,
)


def canonical_channel_designation(text: str) -> str | None:
    """AISC's spelling of a rolled channel (``C15X33.9``, ``MC18X51.9``), or ``None``.

    A channel is its series, its nominal depth and its weight per foot, the way the Manual
    writes it. ``MC`` is matched before ``C`` so a miscellaneous channel is not read as an
    American Standard one of the same depth.
    """
    match = _CHANNEL_DESIGNATION.fullmatch(text)
    if match is None:
        return None

    def _number(token: str) -> str:
        value = float(token)
        return str(int(value)) if value.is_integer() else f"{value:g}"

    return f"{match.group(1).upper()}{_number(match.group(2))}X{_number(match.group(3))}"


class ChannelProfile(RevalidatedModel):
    """One rolled C or MC channel: the four dimensions its strong axis follows from, cited.

    ``depth`` is d, ``flange_width`` bf the reach from the back of the web to the flange
    tip, and ``web_thickness`` tw and ``flange_thickness`` tf the two thicknesses. The
    weak-axis second moment is not among them and is not derived: see
    :meth:`~anvilate.analysis.section.CrossSection.channel` for what the flange taper does
    to it, and why a channel column is refused rather than screened.
    """

    model_config = ConfigDict(extra="forbid", frozen=True)

    designation: Named
    depth: Length
    flange_width: Length
    web_thickness: Length
    flange_thickness: Length

    def section(self) -> CrossSection:
        """The cross-section the structural screens take, bending about the strong axis."""
        return CrossSection.channel(
            depth=self.depth.quantity,
            flange_width=self.flange_width.quantity,
            flange_thickness=self.flange_thickness.quantity,
            web_thickness=self.web_thickness.quantity,
        )

    def citations(self) -> dict[str, PropertyCitation]:
        """Every dimension's citation, keyed by property name — the evidence trail."""
        return {
            field: value.citation
            for field in type(self).model_fields
            if isinstance(value := getattr(self, field), QuantityProperty)
        }

    def __str__(self) -> str:
        dims = ", ".join(
            f"{symbol} {getattr(self, field).quantity.magnitude:g}"
            for symbol, field in (
                ("d", "depth"),
                ("b_f", "flange_width"),
                ("t_w", "web_thickness"),
                ("t_f", "flange_thickness"),
            )
        )
        return f"{self.designation} ({dims} mm)"


_ANGLE_DESIGNATION = re.compile(r"L[\d./-]{1,10}(?:X[\d./-]{1,10}){2}")

# A metric equal-leg angle as a member schedule writes it: two equal whole-millimetre legs
# and a thickness, as in ``L 100x100x10`` or ``L 45x45x4.5``. Bounded, because a spec field
# is a free string.
_EN_EQUAL_ANGLE = re.compile(
    rf"\s{{0,8}}L{_SEP}(\d{{2,3}})\s{{0,8}}[xX×]\s{{0,8}}(\d{{2,3}})\s{{0,8}}"
    rf"[xX×]\s{{0,8}}(\d{{1,2}}(?:\.\d)?)\s{{0,8}}",
    re.IGNORECASE,
)


def _metric_angle_legs(text: str) -> tuple[int, int, float] | None:
    """The two legs and the thickness of a metric angle name, or ``None``.

    Both legs must be at least 20 mm, which is what separates these names from AISC's: an
    AISC angle is written in inches, so its legs never reach 20, and its mixed fractions
    (``L6X3-1/2X1/2``) do not match the pattern at all.
    """
    match = _EN_EQUAL_ANGLE.fullmatch(text)
    if match is None:
        return None
    first, second, thickness = match.groups()
    if int(first) < 20 or int(second) < 20:
        return None
    return int(first), int(second), float(thickness)


def canonical_en_unequal_angle_designation(text: str) -> str | None:
    """``L 200x100x12`` for any spacing or case of it, or ``None`` for something else.

    The long leg is written first, as every publisher of these sections writes it, so
    ``L 100x200x12`` is not a designation and is not read as one. Equal legs belong to
    :func:`canonical_en_equal_angle_designation`.
    """
    legs = _metric_angle_legs(text)
    if legs is None:
        return None
    long_leg, short_leg, thickness = legs
    if long_leg <= short_leg:
        return None
    return f"L {long_leg}x{short_leg}x{thickness:g}"


def canonical_en_equal_angle_designation(text: str) -> str | None:
    """``L 100x100x10`` for any spacing or case of it, or ``None`` for something else.

    The two legs must be equal and at least 20 mm, which is what separates these names from
    AISC's: an AISC angle is written in inches, so its legs never reach 20, and its mixed
    fractions (``L6X3-1/2X1/2``) do not match here at all. An unequal metric angle is not
    one of these either -- that table is not bundled -- so it still reaches the AISC path.
    """
    legs = _metric_angle_legs(text)
    if legs is None:
        return None
    long_leg, short_leg, thickness = legs
    if long_leg != short_leg:
        return None
    return f"L {long_leg}x{short_leg}x{thickness:g}"


def canonical_angle_designation(text: str) -> str | None:
    """AISC's spelling of a rolled single angle (``L8X4X1``, ``L6X3-1/2X1/2``), or ``None``.

    An angle is its two legs and its thickness, the longer leg first, and any of the three
    may be written as a mixed fraction. The compact spelling is kept as the Manual writes
    it, the way a rectangular HSS's is: the fractions are the designation, not a rounding
    of it.
    """
    compact = re.sub(r"\s", "", text[:48]).upper().replace("×", "X")
    return compact if _ANGLE_DESIGNATION.fullmatch(compact) else None


class AngleProfile(RevalidatedModel):
    """One rolled single angle: its two legs and its thickness, each cited.

    ``depth`` is the leg standing up the reference y axis, which AISC names first and
    tabulates as ``b``; ``width`` is the other, its ``d``. An angle's legs are not tapered,
    so :meth:`~anvilate.analysis.section.CrossSection.angle` computes every property from
    these three — including the principal axes its legs are not.
    """

    model_config = ConfigDict(extra="forbid", frozen=True)

    designation: Named
    depth: Length
    width: Length
    thickness: Length

    def section(self) -> CrossSection:
        """The cross-section the structural screens take, with its principal axes."""
        return CrossSection.angle(
            depth=self.depth.quantity,
            width=self.width.quantity,
            thickness=self.thickness.quantity,
        )

    def citations(self) -> dict[str, PropertyCitation]:
        """Every dimension's citation, keyed by property name — the evidence trail."""
        return {
            field: value.citation
            for field in type(self).model_fields
            if isinstance(value := getattr(self, field), QuantityProperty)
        }

    def __str__(self) -> str:
        dims = ", ".join(
            f"{symbol} {getattr(self, field).quantity.magnitude:g}"
            for symbol, field in (("b", "depth"), ("d", "width"), ("t", "thickness"))
        )
        return f"{self.designation} ({dims} mm)"


class HollowProfile(RevalidatedModel):
    """One rolled HSS: its outside dimensions and design wall, each cited.

    ``depth`` is a round HSS's outside diameter, or a rectangular one's dimension along the
    load, which AISC names first; ``breadth`` is the other and is absent for a round one.
    ``wall_thickness`` is the design wall, which is what the section is computed on.

    ``outer_corner_radius`` and ``inner_corner_radius`` state a rectangular section's rolled
    corners when they are given (an EN 10210/10219 box, where the inside radius is not the
    AISC ``2·wall − wall`` rule). ``None`` means the AISC rolled-HSS corner (outside 2·wall),
    so an AISC shape built before these fields stays exactly as it was. They are derived from
    the wall by the forming standard's rule, so they carry no citation of their own.
    """

    model_config = ConfigDict(extra="forbid", frozen=True)

    designation: Named
    depth: Length
    wall_thickness: Length
    breadth: Length | None = None
    outer_corner_radius: Quantity | None = None
    inner_corner_radius: Quantity | None = None

    def section(self) -> CrossSection:
        """The cross-section the structural screens take, bending about the strong axis."""
        wall = self.wall_thickness.quantity
        if self.breadth is None:
            outer = self.depth.quantity.to("mm").magnitude
            return CrossSection.hollow_circular(
                outer_diameter=self.depth.quantity,
                inner_diameter=Quantity(magnitude=outer - 2 * wall.to("mm").magnitude, unit="mm"),
            )
        if self.outer_corner_radius is not None:
            corner = self.outer_corner_radius
        else:
            corner = Quantity(
                magnitude=_HSS_CORNER_RADIUS_WALLS * wall.to("mm").magnitude, unit="mm"
            )
        return CrossSection.hollow_rectangular(
            width=self.breadth.quantity,
            height=self.depth.quantity,
            wall_thickness=wall,
            corner_radius=corner,
            inner_corner_radius=self.inner_corner_radius,
        )

    def citations(self) -> dict[str, PropertyCitation]:
        """Every dimension's citation, keyed by property name — the evidence trail."""
        return {
            field: value.citation
            for field in type(self).model_fields
            if isinstance(value := getattr(self, field), QuantityProperty)
        }

    def __str__(self) -> str:
        wall = f"t {self.wall_thickness.quantity.magnitude:g}"
        if self.breadth is None:
            return f"{self.designation} (D {self.depth.quantity.magnitude:g}, {wall} mm)"
        return (
            f"{self.designation} (h {self.depth.quantity.magnitude:g}, "
            f"b {self.breadth.quantity.magnitude:g}, {wall} mm)"
        )


class UnknownProfileError(KeyError):
    """A requested profile designation has no record in the table."""

    def __init__(
        self, designation: str, suggestions: list[str], *, detail: str | None = None
    ) -> None:
        self.designation = designation
        self.suggestions = suggestions
        hint = f"; did you mean {', '.join(suggestions)}?" if suggestions else "."
        super().__init__(
            detail
            or (
                f"no record for profile {designation!r}{hint} This table holds the EN 10365 "
                "IPE, HEA, HEB and HEM series; any other section is declared by its properties"
            )
        )


def _neighbours(key: str, held: list[str], pattern: str) -> list[str]:
    """The held sizes either side of ``key`` in its own series, or ``[]``.

    ``pattern`` splits a designation into its series and the number that orders it (the
    depth of an IPE, the weight of a W12). For a well-formed name the table does not hold,
    these are what an engineer meant: `IPE 210` nearly names IPE 200 and IPE 220, while
    string similarity offered IPE 270 and IPE 240 ahead of either.
    """
    wanted = re.fullmatch(pattern, key)
    if wanted is None:
        return []
    series, size = wanted.group(1), float(wanted.group(2))
    sizes = sorted(
        (float(match.group(2)), name)
        for name in held
        if (match := re.fullmatch(pattern, name)) is not None and match.group(1) == series
    )
    below = [name for number, name in sizes if number < size][-1:]
    above = [name for number, name in sizes if number > size][:1]
    return below + above


def _profile_key(designation: str) -> tuple[str, int]:
    series, _, size = designation.partition(" ")
    return (series, int(size) if size.isdigit() else 0)


class ProfileTable:
    """IPE, HEA, HEB and HEM profiles keyed by designation (``IPE 200``, ``HEB 300``)."""

    def __init__(
        self,
        profiles: dict[str, RolledProfile],
        *,
        name: str | None = None,
        source: str | None = None,
        version: str | None = None,
        retrieved: str | None = None,
    ) -> None:
        self._profiles = profiles
        #: The bundled dataset's own name, source tabulation, version and retrieval date,
        #: for a card's evidence trail. ``None`` on a hand-built table (a test's), carried
        #: by the shipped :func:`default_profile_table`.
        self.dataset_name = name
        self.source = source
        self.version = version
        self.retrieved = retrieved

    def source_note(self) -> str | None:
        """The geometry table's source and version, for a card that resolves a profile.

        ``None`` when the table was built without the dataset block (a hand-made table in a
        test); the shipped :func:`default_profile_table` always carries it, so a screen that
        reads a bundled profile can state where its dimensions and version came from.
        """
        if self.source is None or self.version is None:
            return None
        named = f"{self.dataset_name} " if self.dataset_name else ""
        retrieved = f", retrieved {self.retrieved}" if self.retrieved else ""
        return f"{self.source} [{named}v{self.version}{retrieved}]"

    def has_profile(self, designation: str) -> bool:
        return canonical_designation(designation) in self._profiles

    def designations(self) -> list[str]:
        return sorted(self._profiles, key=_profile_key)

    def get(self, designation: str) -> RolledProfile:
        """The profile ``designation`` names, in any spacing or case.

        Raises :class:`UnknownProfileError`, with the entries it nearly named, for a name the
        table does not hold.
        """
        key = canonical_designation(designation)
        if key is not None and key in self._profiles:
            return self._profiles[key]
        probe = key or designation.strip()[:32].upper()
        nearest = _neighbours(probe, list(self._profiles), r"(IPE|HEA|HEB|HEM) (\d+)")
        raise UnknownProfileError(
            designation,
            nearest or difflib.get_close_matches(probe, self._profiles, n=3, cutoff=0.6),
        )

    def __len__(self) -> int:
        return len(self._profiles)


class AiscProfileDataRequired(LookupError):
    """An AISC shape was named before the non-redistributable AISC workbook was cached."""


class AiscProfileTable:
    """AISC W-shape and HSS geometry parsed from the user's verified local workbook."""

    def __init__(
        self,
        profiles: dict[str, RolledProfile],
        provenance: FetchProvenance,
        hollow: dict[str, HollowProfile] | None = None,
        channels: dict[str, ChannelProfile] | None = None,
        angles: dict[str, AngleProfile] | None = None,
    ) -> None:
        self._profiles = profiles
        self._hollow = hollow or {}
        self._channels = channels or {}
        self._angles = angles or {}
        self.provenance = provenance

    def designations(self) -> list[str]:
        return sorted(self._profiles)

    def hollow_designations(self) -> list[str]:
        return sorted(self._hollow)

    def channel_designations(self) -> list[str]:
        return sorted(self._channels)

    def angle_designations(self) -> list[str]:
        return sorted(self._angles)

    def get(
        self, designation: str
    ) -> RolledProfile | HollowProfile | ChannelProfile | AngleProfile:
        angle = canonical_angle_designation(designation)
        if angle is not None:
            if angle in self._angles:
                return self._angles[angle]
            suggestions = difflib.get_close_matches(angle, self._angles, n=3, cutoff=0.8)
            hint = f"; did you mean {', '.join(suggestions)}?" if suggestions else ""
            raise UnknownProfileError(
                designation,
                suggestions,
                detail=(
                    f"no AISC angle record for profile {designation!r}{hint}; an angle is "
                    "written longer leg, shorter leg, thickness, the fractions as the "
                    "Manual writes them (L8X4X1, L6X3-1/2X1/2). Declare its section "
                    "properties rather than substituting another shape"
                ),
            )
        channel = canonical_channel_designation(designation)
        if channel is not None:
            if channel in self._channels:
                return self._channels[channel]
            # Ordered by weight inside one depth series, as a W-shape is: someone who
            # wrote C10X31 wants a 10 in channel, not a 9 in one of about that weight.
            suggestions = _neighbours(
                channel, list(self._channels), r"((?:MC|C)[\d.]+)X([\d.]+)"
            ) or difflib.get_close_matches(channel, self._channels, n=3, cutoff=0.6)
            hint = f"; did you mean {', '.join(suggestions)}?" if suggestions else ""
            raise UnknownProfileError(
                designation,
                suggestions,
                detail=(
                    f"no AISC channel record for profile {designation!r}{hint}; a channel is "
                    "written series, depth, weight per foot (C15X33.9, MC18X51.9). Declare "
                    "its section properties rather than substituting another shape"
                ),
            )
        hss = canonical_hss_designation(designation)
        if hss is not None:
            if hss in self._hollow:
                return self._hollow[hss]
            suggestions = difflib.get_close_matches(hss, self._hollow, n=3, cutoff=0.8)
            hint = f"; did you mean {', '.join(suggestions)}?" if suggestions else ""
            raise UnknownProfileError(
                designation,
                suggestions,
                detail=(
                    f"no AISC HSS record for profile {designation!r}{hint}; a rectangular "
                    "one is written depth, breadth, wall (HSS6X4X1/4) and a round one "
                    "diameter, wall (HSS6.000X0.250). Declare its section properties "
                    "rather than substituting another shape"
                ),
            )
        key = canonical_aisc_designation(designation)
        if key is not None and key in self._profiles:
            return self._profiles[key]
        probe = key or designation.strip()[:32].upper()
        suggestions = _neighbours(
            probe, list(self._profiles), r"(W[\d.]+)X([\d.]+)"
        ) or difflib.get_close_matches(probe, self._profiles, n=3, cutoff=0.6)
        hint = f"; did you mean {', '.join(suggestions)}?" if suggestions else ""
        raise UnknownProfileError(
            designation,
            suggestions,
            detail=(
                f"no AISC W-shape record for profile {designation!r}{hint}; declare its "
                "section properties rather than substituting another shape"
            ),
        )

    def __len__(self) -> int:
        return len(self._profiles)


def _load_profiles(text: str) -> tuple[dict[str, RolledProfile], dict]:
    doc = parse_yaml(text)
    dataset = doc["dataset"]

    def _prop(value_mm: float, designation: str, what: str) -> dict:
        return {
            "quantity": {"magnitude": float(value_mm), "unit": "mm"},
            "citation": {
                "source": dataset["source"],
                "condition": f"{designation} {what}",
                "license": dataset["license"],
                "retrieved": dataset["retrieved"],
            },
        }

    fields = ("depth", "flange_width", "web_thickness", "flange_thickness", "root_radius")
    profiles: dict[str, RolledProfile] = {}
    for designation, row in doc["profiles"].items():
        if canonical_designation(designation) != designation:
            raise ValueError(f"profile key {designation!r} is not in canonical form")
        if len(row) != len(fields):
            raise ValueError(f"profile {designation} lists {len(row)} dimensions, not 5")
        profiles[designation] = RolledProfile.model_validate(
            {
                "designation": designation,
                **{
                    field: _prop(value, designation, field.replace("_", " "))
                    for field, value in zip(fields, row, strict=True)
                },
            }
        )
    return profiles, dataset


@cache
def default_profile_table() -> ProfileTable:
    """The bundled EN 10365 IPE, HEA, HEB and HEM profile table, with its source and version."""
    from importlib.resources import files

    text = (files("anvilate.standards") / "data" / "en_profiles.yaml").read_text(encoding="utf-8")
    profiles, dataset = _load_profiles(text)
    return ProfileTable(
        profiles,
        name=dataset["name"],
        source=dataset["source"],
        version=dataset["version"],
        retrieved=dataset["retrieved"],
    )


class EnHollowTable:
    """EN 10210/10219 circular hollow sections keyed by designation (``CHS 273 / 10``)."""

    def __init__(
        self,
        profiles: dict[str, HollowProfile],
        *,
        name: str | None = None,
        source: str | None = None,
        version: str | None = None,
        retrieved: str | None = None,
    ) -> None:
        self._profiles = profiles
        self.dataset_name = name
        self.source = source
        self.version = version
        self.retrieved = retrieved

    def source_note(self) -> str | None:
        """The hollow-section table's source and version, for a card's evidence trail."""
        if self.source is None or self.version is None:
            return None
        named = f"{self.dataset_name} " if self.dataset_name else ""
        retrieved = f", retrieved {self.retrieved}" if self.retrieved else ""
        return f"{self.source} [{named}v{self.version}{retrieved}]"

    def has_profile(self, designation: str) -> bool:
        return canonical_en_hollow_designation(designation) in self._profiles

    def designations(self) -> list[str]:
        return sorted(self._profiles, key=_hollow_key)

    def get(self, designation: str) -> HollowProfile:
        """The hollow section ``designation`` names, in any spacing or separator.

        Raises :class:`UnknownProfileError`, with the sizes it nearly named, for a tube the
        table does not hold.
        """
        key = canonical_en_hollow_designation(designation)
        if key is not None and key in self._profiles:
            return self._profiles[key]
        probe = key or designation.strip()[:32].upper()
        suggestions = difflib.get_close_matches(probe, self._profiles, n=3, cutoff=0.5)
        hint = f"; did you mean {', '.join(suggestions)}?" if suggestions else "."
        raise UnknownProfileError(
            designation,
            suggestions,
            detail=(
                f"no record for hollow section {designation!r}{hint} This table holds the "
                "EN 10210 circular, square and rectangular hollow sections, written "
                "`CHS D / t`, `SHS b / t` and `RHS h x b / t`"
            ),
        )

    def __len__(self) -> int:
        return len(self._profiles)


#: EN 10210-2:2019 §A.3 hot-finished corners: outside radius 1.5·t, inside radius 1.0·t.
_EN_HOT_OUTER_WALLS = 1.5
_EN_HOT_INNER_WALLS = 1.0


def _hollow_key(designation: str) -> tuple[str, float, float, float]:
    kind, depth, breadth, wall = _hollow_dimensions(designation)
    return (kind, depth, breadth or 0.0, wall)


def _hollow_dimensions(designation: str) -> tuple[str, float, float | None, float]:
    """``(kind, depth, breadth, wall)`` in mm of a canonical EN hollow designation: a circular
    ``("CHS", D, None, t)``, a square ``("SHS", b, b, t)`` or a rectangle ``("RHS", h, b, t)``.
    """
    circular = _EN_CHS.fullmatch(designation)
    if circular is not None:
        return "CHS", float(circular.group(1)), None, float(circular.group(2))
    square = _EN_SHS.fullmatch(designation)
    if square is not None:
        side = float(square.group(1))
        return "SHS", side, side, float(square.group(2))
    rectangle = _EN_RHS.fullmatch(designation)
    if rectangle is not None:
        return (
            "RHS",
            float(rectangle.group(1)),
            float(rectangle.group(2)),
            float(rectangle.group(3)),
        )
    raise ValueError(f"not an EN hollow designation: {designation!r}")


def _load_en_hollow(text: str) -> tuple[dict[str, HollowProfile], dict]:
    doc = parse_yaml(text)
    dataset = doc["dataset"]
    source = dataset["source"]

    def _prop(value_mm: float, designation: str, what: str) -> dict:
        return {
            "quantity": {"magnitude": float(value_mm), "unit": "mm"},
            "citation": {
                "source": source,
                "condition": f"{designation} {what}",
                "license": dataset["license"],
                "retrieved": dataset["retrieved"],
            },
        }

    def _mm_quantity(value_mm: float) -> Quantity:
        return Quantity(magnitude=value_mm, unit="mm")

    profiles: dict[str, HollowProfile] = {}
    for designation in (
        *doc.get("circular", ()),
        *doc.get("square", ()),
        *doc.get("rectangular", ()),
    ):
        key = canonical_en_hollow_designation(designation)
        if key != designation:
            raise ValueError(f"hollow designation {designation!r} is not in canonical form")
        kind, depth, breadth, wall = _hollow_dimensions(key)
        if breadth is None:  # CHS: a circular annulus, no corner
            record: dict = {
                "designation": key,
                "depth": _prop(depth, key, "outside diameter"),
                "wall_thickness": _prop(wall, key, "wall thickness"),
            }
        else:  # SHS/RHS: a box with the hot-finished EN 10210 corners, derived from t
            record = {
                "designation": key,
                "depth": _prop(depth, key, "depth"),
                "breadth": _prop(breadth, key, "breadth"),
                "wall_thickness": _prop(wall, key, "wall thickness"),
                "outer_corner_radius": _mm_quantity(_EN_HOT_OUTER_WALLS * wall),
                "inner_corner_radius": _mm_quantity(_EN_HOT_INNER_WALLS * wall),
            }
        profiles[key] = HollowProfile.model_validate(record)
    return profiles, dataset


@cache
def default_en_hollow_table() -> EnHollowTable:
    """The bundled EN 10210/10219 circular hollow section table, with its source and version."""
    from importlib.resources import files

    text = (files("anvilate.standards") / "data" / "en_hollow_sections.yaml").read_text(
        encoding="utf-8"
    )
    profiles, dataset = _load_en_hollow(text)
    return EnHollowTable(
        profiles,
        name=dataset["name"],
        source=dataset["source"],
        version=dataset["version"],
        retrieved=dataset["retrieved"],
    )


_XLSX_NS = "{http://schemas.openxmlformats.org/spreadsheetml/2006/main}"
_CELL_COLUMN = re.compile(r"[A-Z]+")
_AISC_COLUMNS = {
    "A": "Type",
    "C": "AISC_Manual_Label",
    "G": "d",
    "I": "Ht",
    "K": "OD",
    "L": "bf",
    "N": "B",
    "Q": "tw",
    "O": "b",
    "T": "tf",
    "V": "t",
    "X": "tdes",
    "Y": "kdes",
}


def _xlsx_value(cell: ElementTree.Element, shared: list[str]) -> str | None:
    value = cell.find(f"{_XLSX_NS}v")
    if value is None or value.text is None:
        return None
    if cell.get("t") == "s":
        return shared[int(value.text)]
    return value.text


def _aisc_rows(
    path: Path, kinds: tuple[str, ...] = ("W", "HSS", "C", "MC", "L")
) -> list[dict[str, str]]:
    """Read the pinned workbook's geometry for ``kinds`` without a spreadsheet dependency.

    ``kinds`` are the workbook's own shape-type codes. The library builds its tables from
    the W, HSS, C, MC and L rows; the other types are read only to check a claim about them.
    """
    try:
        with ZipFile(path) as workbook:
            strings = ElementTree.fromstring(workbook.read("xl/sharedStrings.xml"))
            shared = [
                "".join(node.text or "" for node in item.iter(f"{_XLSX_NS}t"))
                for item in strings.findall(f"{_XLSX_NS}si")
            ]
            with workbook.open("xl/worksheets/sheet2.xml") as sheet:
                rows: list[dict[str, str]] = []
                for _event, row in ElementTree.iterparse(sheet, events=("end",)):
                    if row.tag != f"{_XLSX_NS}row":
                        continue
                    values: dict[str, str] = {}
                    for cell in row.findall(f"{_XLSX_NS}c"):
                        reference = cell.get("r", "")
                        match = _CELL_COLUMN.match(reference)
                        if match is None or match.group() not in _AISC_COLUMNS:
                            continue
                        if (value := _xlsx_value(cell, shared)) is not None:
                            values[match.group()] = value
                    rows.append(values)
                    row.clear()
    except (BadZipFile, KeyError, ElementTree.ParseError, ValueError) as invalid:
        raise ValueError(
            f"{path} is not the pinned AISC Shapes Database v16.0 workbook: {invalid}"
        ) from invalid
    if not rows or any(rows[0].get(column) != heading for column, heading in _AISC_COLUMNS.items()):
        raise ValueError(
            f"{path} does not carry the expected AISC v16.0 geometry columns "
            f"{sorted(_AISC_COLUMNS.values())}"
        )
    return [row for row in rows[1:] if row.get("A") in kinds]


@cache
def _load_aisc_profiles(path: str, provenance_json: str) -> AiscProfileTable:
    provenance = FetchProvenance.model_validate_json(provenance_json)

    def _dimension(value_in: float, designation: str, field: str) -> QuantityProperty:
        return QuantityProperty(
            quantity=Quantity(magnitude=value_in * 25.4, unit="mm"),
            citation=PropertyCitation(
                source=provenance.source,
                condition=f"{designation} {field}, AISC database US customary column",
                license=provenance.license,
                retrieved=provenance.retrieved,
            ),
        )

    profiles: dict[str, RolledProfile] = {}
    hollow: dict[str, HollowProfile] = {}
    channels: dict[str, ChannelProfile] = {}
    angles: dict[str, AngleProfile] = {}
    for row in _aisc_rows(Path(path)):
        is_hss = row.get("A") == "HSS"
        is_channel = row.get("A") in ("C", "MC")
        is_angle = row.get("A") == "L"
        kind = "HSS" if is_hss else "channel" if is_channel else "angle" if is_angle else "W-shape"
        canonical = (
            canonical_hss_designation
            if is_hss
            else canonical_channel_designation
            if is_channel
            else canonical_angle_designation
            if is_angle
            else canonical_aisc_designation
        )
        try:
            designation = canonical(row["C"])
            if designation is None or designation != row["C"]:
                raise ValueError(f"non-canonical {kind} designation {row['C']!r}")
            if is_hss:
                wall = _dimension(float(row["X"]), designation, "design wall thickness")
                # A cell with no number in it is an en dash, which is how the workbook
                # says a round HSS has no height and a rectangular one no diameter.
                if _is_number(row.get("K")):
                    hollow[designation] = HollowProfile(
                        designation=designation,
                        depth=_dimension(float(row["K"]), designation, "outside diameter"),
                        wall_thickness=wall,
                    )
                else:
                    hollow[designation] = HollowProfile(
                        designation=designation,
                        depth=_dimension(float(row["I"]), designation, "height"),
                        breadth=_dimension(float(row["N"]), designation, "width"),
                        wall_thickness=wall,
                    )
                continue
            if is_channel:
                channels[designation] = ChannelProfile(
                    designation=designation,
                    depth=_dimension(float(row["G"]), designation, "depth"),
                    flange_width=_dimension(float(row["L"]), designation, "flange width"),
                    web_thickness=_dimension(float(row["Q"]), designation, "web thickness"),
                    flange_thickness=_dimension(float(row["T"]), designation, "flange thickness"),
                )
                continue
            if is_angle:
                angles[designation] = AngleProfile(
                    designation=designation,
                    depth=_dimension(float(row["O"]), designation, "longer leg"),
                    width=_dimension(float(row["G"]), designation, "shorter leg"),
                    thickness=_dimension(float(row["V"]), designation, "leg thickness"),
                )
                continue
            flange_thickness = float(row["T"])
            root_radius = float(row["Y"]) - flange_thickness
            profiles[designation] = RolledProfile(
                designation=designation,
                depth=_dimension(float(row["G"]), designation, "depth"),
                flange_width=_dimension(float(row["L"]), designation, "flange width"),
                web_thickness=_dimension(float(row["Q"]), designation, "web thickness"),
                flange_thickness=_dimension(flange_thickness, designation, "flange thickness"),
                root_radius=_dimension(root_radius, designation, "root radius (kdes - tf)"),
            )
        except (KeyError, TypeError, ValueError) as invalid:
            label = row.get("C", "<unnamed>")
            raise ValueError(f"invalid AISC {kind} row {label}: {_reason(invalid)}") from invalid
    if not profiles:
        raise ValueError("the AISC workbook contains no W-shape geometry")
    return AiscProfileTable(profiles, provenance, hollow, channels, angles)


def _is_number(cell: str | None) -> bool:
    try:
        float(cell)  # type: ignore[arg-type]
    except (TypeError, ValueError):
        return False
    return True


def _table_from_cached(path: Path, provenance: FetchProvenance) -> AiscProfileTable:
    return _load_aisc_profiles(path.as_posix(), provenance.model_dump_json())


def cached_aisc_profile_table(*, cache_dir: str | Path | None = None) -> AiscProfileTable | None:
    """Return the verified local AISC W-shape table, without making a network call."""
    found = cached_dataset(AISC_SHAPES_V16, cache_dir=cache_dir)
    if found is None:
        return None
    return _table_from_cached(*found)


def fetch_aisc_profile_table(
    *,
    retrieved: str,
    consent: bool = False,
    cache_dir: str | Path | None = None,
    opener: Callable[[str], bytes] | None = None,
) -> AiscProfileTable:
    """Fetch the official workbook once with consent, then parse its W-shape geometry."""
    found = fetch_dataset(
        AISC_SHAPES_V16,
        retrieved=retrieved,
        consent=consent,
        cache_dir=cache_dir,
        opener=opener,
    )
    return _table_from_cached(*found)


def resolve_profile(
    designation: str, *, cache_dir: str | Path | None = None
) -> RolledProfile | HollowProfile | ChannelProfile | AngleProfile | EnAngle | EnUnequalAngle:
    """Resolve a bundled EN profile or a fetched AISC shape, never fetching implicitly."""
    if canonical_designation(designation) is not None:
        return default_profile_table().get(designation)
    if (angle := canonical_en_equal_angle_designation(designation)) is not None:
        # A metric equal-leg angle: every property published, because a sharp-cornered
        # model of these reads the geometric second moment up to 4.7% high.
        from .en_equal_angles import default_en_equal_angle_table

        return default_en_equal_angle_table().get(angle)
    if (unequal := canonical_en_unequal_angle_designation(designation)) is not None:
        # An unequal angle's principal axis is published, because a sharp-cornered model
        # puts it up to 3.1% away and the minor principal moment 4.4% high.
        from .en_unequal_angles import default_en_unequal_angle_table

        return default_en_unequal_angle_table().get(unequal)
    if (uk := canonical_uk_designation(designation)) is not None:
        # A British universal beam or column: the same rolled I, from the EN 10365 table
        # that holds its dimensions. Imported here because that table's module builds its
        # profiles out of this one's :class:`RolledProfile`.
        if uk.startswith("UB "):
            from .en_universal_beams import default_universal_beam_table

            return default_universal_beam_table().get(uk).rolled_profile()
        from .en_universal_columns import default_universal_column_table

        return default_universal_column_table().get(uk).rolled_profile()
    if canonical_en_hollow_designation(designation) is not None:
        return default_en_hollow_table().get(designation)
    if (
        canonical_aisc_designation(designation) is None
        and canonical_hss_designation(designation) is None
        and canonical_channel_designation(designation) is None
        and canonical_angle_designation(designation) is None
    ):
        return default_profile_table().get(designation)
    table = cached_aisc_profile_table(cache_dir=cache_dir)
    if table is None:
        raise AiscProfileDataRequired(
            f"AISC shape {designation!r} needs the non-redistributable AISC Shapes "
            "Database v16.0. Fetch it once with `anvilate fetch aisc-shapes --consent` (in "
            "Python, `fetch_aisc_profile_table(retrieved=..., consent=True)`), or declare the "
            "section properties from a local source."
        )
    return table.get(designation)

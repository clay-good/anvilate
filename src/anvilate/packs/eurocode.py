"""Eurocode 3 steel beams: name an IPE, HEA, HEB or HEM, declare the effects, get a scorecard.

:class:`EurocodeBeam` names a bundled profile, and :func:`screen_eurocode_beam` checks it to
EN 1993-1-1:2005 in major-axis bending: section class, shear, bending with the shear
reduction, and lateral-torsional buckling by the general method of §6.3.2.2. Each entry
cites its clause and edition.

**The effects are design values.** M_Ed and V_Ed come from the project's own combination of
actions, so each check passes at a factor of one. Nothing here factors a load.

``shear_area`` A_v is derived from the profile by clause 6.2.6(3):
``en1993_resistance.i_section_shear_area`` gives A − 2·b·t_f + (t_w + 2·r)·t_f for a rolled
I-section (its root fillets), and ``hollow_section_shear_area`` gives 2·A/π for a tube and
A·h/(b+h) for a box. Declare ``shear_area`` only to override the derived value.

**What is declared, because nothing here can supply it:**

- ``critical_moment`` M_cr, which EN 1993-1-1 gives no formula for. Without it,
  lateral-torsional buckling is not evaluated, unless ``continuously_restrained`` says the
  compression flange is held along its whole length.
- ``yield_strength`` at the flange's thickness, up to S460.

**No annex is inferred.** γ_M0 and γ_M1 are EN 1993-1-1's recommended values unless the beam
overrides them, and an override needs its ``annex_source``. The card says which were used.

**The class chooses the modulus.** A class 1 or 2 section bends on W_pl and a class 3 one on
W_el. Class 3 happens at ordinary strengths: HEA 260, 280 and 300 are class 3 in S355. No
bundled profile is class 4 up to 460 MPa, and a stronger steel is refused. Eq. (1.54)'s shear
reduction is for a plastic section, so a class 3 section above half V_pl,Rd is not evaluated
in bending.

Not checked: deflection, web bearing and buckling under a concentrated load, shear buckling,
minor-axis bending, axial force and torsion.
"""

from __future__ import annotations

from math import pi

from pydantic import ConfigDict, model_validator

from .._models import Named, Provenance
from ..analysis.beam import i_section_plastic_section_modulus
from ..analysis.en1993_buckling import (
    buckling_reduction_factor,
    flexural_buckling_resistance,
    lateral_torsional_buckling_resistance,
    lateral_torsional_curve,
    lateral_torsional_slenderness,
    reference_slenderness,
    rolled_i_flexural_buckling_curve,
)
from ..analysis.en1993_classification import (
    PartStress,
    SectionClass,
    en1993_epsilon,
    rolled_box_section_class,
    rolled_i_section_class,
    tubular_section_class,
)
from ..analysis.en1993_resistance import (
    NationalAnnex,
    NationalParameter,
    bending_resistance,
    bending_resistance_with_shear,
    compression_resistance,
    hollow_section_shear_area,
    i_section_shear_area,
    national_annex,
    recommended_annex,
    shear_reduction_rho,
    shear_resistance,
)
from ..derivation import Derivation, DerivationAbsence, SymbolValue, Underived
from ..refusal import RefusalError, Remedy
from ..scorecard import CheckStatus, Need, Scorecard, ScorecardEntry, ValueSource
from ..standards.profiles import (
    HollowProfile,
    RolledProfile,
    UnknownProfileError,
    default_en_hollow_table,
    default_profile_table,
)
from ..standards.steel_grades import UnknownSteelGradeError, default_steel_grade_table
from ..units import Quantity
from ._guarded import GuardedInputs

__all__ = [
    "EurocodeBeam",
    "EurocodeColumn",
    "EurocodeHollowSection",
    "screen_eurocode_beam",
    "screen_eurocode_column",
    "screen_eurocode_hollow_section",
]

_STANDARD = "EN 1993-1-1:2005"
_CLASS_CLAUSE = f"{_STANDARD} 5.5.2(6), Table 5.2"
_SHEAR_CLAUSE = f"{_STANDARD} 6.2.6"
_BENDING_CLAUSE = f"{_STANDARD} 6.2.5 and 6.2.8"
_LTB_CLAUSE = f"{_STANDARD} 6.3.2.2"
_COMPRESSION_CLAUSE = f"{_STANDARD} 6.2.4"
_BUCKLING_CLAUSE = f"{_STANDARD} 6.3.1, Table 6.2"
_MAX_YIELD_MPA = 460.0

#: Steel's modulus of elasticity, EN 1993-1-1 §3.2.6: E = 210 000 N/mm².
_STEEL_E = Quantity(magnitude=210000.0, unit="MPa")

_PROFILE_SOURCE = "the member schedule's EN 10365 IPE, HEA, HEB or HEM designation"
_HOLLOW_SOURCE = "the member schedule's EN 10210 CHS, SHS or RHS designation"
_SHEAR_ALREADY_FAILED = "the shear check has already failed, so there is nothing to compute"
_STEEL_SOURCE = "the product standard's yield strength at the flange's thickness"
_ANNEX_SOURCE = "the National Annex clause the partial factor was read from"

_NEEDS_A_CRITICAL_MOMENT = Need(
    declaration="element_params.critical_moment",
    takes="the elastic critical moment M_cr, for the beam's restraints and moment diagram",
    dimension="[force] * [length]",
    units=("kN*m", "N*mm"),
    sources=(ValueSource.USER,),
)
_NEEDS_A_SMALLER_SHEAR = Need(
    declaration="element_params.design_shear",
    takes="a design shear of at most half V_pl,Rd, or a section of class 1 or 2",
    dimension="[force]",
    units=("kN", "N"),
    sources=(ValueSource.USER,),
)
_NEEDS_A_SMALLER_SHEAR_HOLLOW = Need(
    declaration="element_params.design_shear",
    takes="a design shear of at most half V_pl,Rd (this pack does not reduce a hollow "
    "section's bending for high shear)",
    dimension="[force]",
    units=("kN", "N"),
    sources=(ValueSource.USER,),
)


class _EurocodePackInputError(RefusalError, ValueError):
    """A Eurocode pack input that cannot be used without correction."""


def _refuse(message: str, *, subject: str, source: str) -> _EurocodePackInputError:
    return _EurocodePackInputError(
        message, remedies=(Remedy(action="replace", subject=subject, source=source),)
    )


class EurocodeBeam(GuardedInputs):
    """A rolled I or H beam in major-axis bending, with its design effects.

    ``design_moment`` and ``design_shear`` are M_Ed and V_Ed. They are screened together, so
    give values that act at the same section or the largest of each. ``gamma_m0`` and
    ``gamma_m1`` are left out to use the recommended values. ``annex_source`` is required
    with either of them and refused without one.
    """

    model_config = ConfigDict(extra="forbid", frozen=True, arbitrary_types_allowed=True)
    positive_fields = (
        "yield_strength",
        "design_moment",
        "design_shear",
        "shear_area",
        "critical_moment",
    )

    name: Named
    profile: Named
    #: The nominal yield strength f_y, or ``None`` to read it from ``grade`` at the profile's
    #: flange thickness. Exactly one of ``yield_strength`` and ``grade`` is declared.
    yield_strength: Quantity | None = None
    #: An EN 1993-1-1 Table 3.1 grade (``S355``, ``S460 N``), whose f_y is read at the
    #: profile's flange thickness. The alternative to a raw ``yield_strength``.
    grade: Named | None = None
    design_moment: Quantity
    design_shear: Quantity
    #: The shear area A_v. Left out, it is derived from the profile by EN 1993-1-1 §6.2.6(3)
    #: (``i_section_shear_area``); declare it only to override that.
    shear_area: Quantity | None = None
    critical_moment: Quantity | None = None
    continuously_restrained: bool = False
    gamma_m0: float | None = None
    gamma_m1: float | None = None
    annex_source: Provenance | None = None

    @model_validator(mode="after")
    def _a_beam_this_pack_can_screen(self) -> EurocodeBeam:
        for field, dimension in (
            ("yield_strength", "[pressure]"),
            ("design_moment", "[force] * [length]"),
            ("design_shear", "[force]"),
            ("shear_area", "[area]"),
            ("critical_moment", "[force] * [length]"),
        ):
            value = getattr(self, field)
            if value is not None and not value.has_dimension(dimension):
                raise _refuse(
                    f"{field} must be a {dimension} quantity; got {value.dimensionality}",
                    subject=field,
                    source="the drawing, the profile table or the structural analysis",
                )
        if (self.yield_strength is None) == (self.grade is None):
            raise _refuse(
                "declare the steel exactly once: either yield_strength (the nominal f_y) or "
                "grade (an EN 1993-1-1 Table 3.1 grade, whose f_y is read at the profile's "
                "flange thickness)",
                subject="yield_strength and grade",
                source=_STEEL_SOURCE,
            )
        if self._yield_strength().to("MPa").magnitude > _MAX_YIELD_MPA:
            raise _refuse(
                f"yield_strength is {self.yield_strength}, and {_STANDARD} covers steels up "
                f"to S460 ({_MAX_YIELD_MPA:g} MPa)",
                subject="yield_strength",
                source=_STEEL_SOURCE,
            )
        if self.continuously_restrained and self.critical_moment is not None:
            raise _refuse(
                "critical_moment is declared on a continuously restrained beam, which does "
                "not buckle laterally, so the two declarations contradict each other",
                subject="critical_moment",
                source="the restraint the structure gives the compression flange",
            )
        overridden = [f for f in ("gamma_m0", "gamma_m1") if getattr(self, f) is not None]
        if overridden and self.annex_source is None:
            raise _refuse(
                f"{' and '.join(overridden)} replaces a recommended value, so annex_source "
                "must cite the National Annex clause it came from",
                subject="annex_source",
                source=_ANNEX_SOURCE,
            )
        if self.annex_source is not None and not overridden:
            raise _refuse(
                "annex_source cites a National Annex, and neither gamma_m0 nor gamma_m1 is "
                "taken from it, so it would have no effect",
                subject="annex_source",
                source=_ANNEX_SOURCE,
            )
        self._annex()
        self._rolled()
        return self

    def _annex(self) -> NationalAnnex:
        """The recommended values, or the beam's cited overrides of them."""
        overrides = [
            (parameter, value, self.annex_source)
            for parameter, value in (
                (NationalParameter.GAMMA_M0, self.gamma_m0),
                (NationalParameter.GAMMA_M1, self.gamma_m1),
            )
            if value is not None
        ]
        if not overrides:
            return recommended_annex()
        return national_annex("user-supplied National Annex values", overrides=overrides)

    def _rolled(self) -> RolledProfile:
        try:
            return default_profile_table().get(self.profile)
        except UnknownProfileError as unknown:
            raise _refuse(
                f"profile {self.profile!r} is not a bundled IPE, HEA, HEB or HEM section: "
                f"{unknown.args[0]}",
                subject="profile",
                source=_PROFILE_SOURCE,
            ) from unknown

    def _yield_strength(self) -> Quantity:
        """The nominal f_y: the declared value, or the grade's at the profile's flange thickness.

        EN 1993-1-1 §3.2.1 reads f_y at the element's nominal thickness; the flange is the
        thicker element of a rolled I or H, so it gives the lower, governing value.
        """
        if self.yield_strength is not None:
            return self.yield_strength
        try:
            grade = default_steel_grade_table().get(self.grade)
        except UnknownSteelGradeError as unknown:
            raise _refuse(str(unknown), subject="grade", source=_STEEL_SOURCE) from unknown
        return grade.strength(self._rolled().flange_thickness.quantity)[0]

    def _shear_area(self) -> Quantity:
        """A_v: the declared value, or the profile's by EN 1993-1-1 §6.2.6(3)."""
        if self.shear_area is not None:
            return self.shear_area
        profile = self._rolled()
        return i_section_shear_area(
            area=profile.section().area,
            flange_width=profile.flange_width.quantity,
            flange_thickness=profile.flange_thickness.quantity,
            web_thickness=profile.web_thickness.quantity,
            root_radius=profile.root_radius.quantity,
        )


class EurocodeHollowSection(GuardedInputs):
    """A hot-finished EN 10210 hollow section in major-axis bending, with its design effects.

    ``profile`` names a bundled circular, square or rectangular hollow section (``CHS 273 / 5``,
    ``SHS 200 / 6.3``, ``RHS 200x100 / 8``). ``design_moment`` and ``design_shear`` are M_Ed
    and V_Ed; screened together, so give values that act at the same section or the largest of
    each. A closed section does not buckle laterally, so there is no critical moment to declare
    and no lateral-torsional check. ``gamma_m0`` is left out to use the recommended value, and
    ``annex_source`` is required with it and refused without it.
    """

    model_config = ConfigDict(extra="forbid", frozen=True, arbitrary_types_allowed=True)
    positive_fields = ("yield_strength", "design_moment", "design_shear")

    name: Named
    profile: Named
    #: The nominal yield strength f_y, or ``None`` to read it from ``grade`` at the section's
    #: wall thickness. Exactly one of ``yield_strength`` and ``grade`` is declared.
    yield_strength: Quantity | None = None
    #: An EN 1993-1-1 Table 3.1 grade (``S355``, ``S460 N``), whose f_y is read at the
    #: section's wall thickness. The alternative to a raw ``yield_strength``.
    grade: Named | None = None
    design_moment: Quantity
    design_shear: Quantity
    gamma_m0: float | None = None
    annex_source: Provenance | None = None

    @model_validator(mode="after")
    def _a_section_this_pack_can_screen(self) -> EurocodeHollowSection:
        for field, dimension in (
            ("yield_strength", "[pressure]"),
            ("design_moment", "[force] * [length]"),
            ("design_shear", "[force]"),
        ):
            value = getattr(self, field)
            if value is not None and not value.has_dimension(dimension):
                raise _refuse(
                    f"{field} must be a {dimension} quantity; got {value.dimensionality}",
                    subject=field,
                    source="the drawing, the section table or the structural analysis",
                )
        if (self.yield_strength is None) == (self.grade is None):
            raise _refuse(
                "declare the steel exactly once: either yield_strength (the nominal f_y) or "
                "grade (an EN 1993-1-1 Table 3.1 grade, whose f_y is read at the section's "
                "wall thickness)",
                subject="yield_strength and grade",
                source=_STEEL_SOURCE,
            )
        if self._yield_strength().to("MPa").magnitude > _MAX_YIELD_MPA:
            raise _refuse(
                f"yield_strength is {self.yield_strength}, and {_STANDARD} covers steels up "
                f"to S460 ({_MAX_YIELD_MPA:g} MPa)",
                subject="yield_strength",
                source=_STEEL_SOURCE,
            )
        if self.gamma_m0 is not None and self.annex_source is None:
            raise _refuse(
                "gamma_m0 replaces a recommended value, so annex_source must cite the "
                "National Annex clause it came from",
                subject="annex_source",
                source=_ANNEX_SOURCE,
            )
        if self.annex_source is not None and self.gamma_m0 is None:
            raise _refuse(
                "annex_source cites a National Annex, and gamma_m0 is not taken from it, so "
                "it would have no effect",
                subject="annex_source",
                source=_ANNEX_SOURCE,
            )
        self._annex()
        self._hollow()
        return self

    def _annex(self) -> NationalAnnex:
        """The recommended values, or the section's cited override of gamma_m0."""
        if self.gamma_m0 is None:
            return recommended_annex()
        return national_annex(
            "user-supplied National Annex values",
            overrides=[(NationalParameter.GAMMA_M0, self.gamma_m0, self.annex_source)],
        )

    def _hollow(self) -> HollowProfile:
        try:
            return default_en_hollow_table().get(self.profile)
        except UnknownProfileError as unknown:
            raise _refuse(
                f"profile {self.profile!r} is not a bundled EN 10210 hollow section: "
                f"{unknown.args[0]}",
                subject="profile",
                source=_HOLLOW_SOURCE,
            ) from unknown

    def _yield_strength(self) -> Quantity:
        """The nominal f_y: the declared value, or the grade's at the section's wall thickness.

        EN 1993-1-1 §3.2.1 reads f_y at the element's nominal thickness; a uniform-wall hollow
        section has the one thickness, so the wall governs.
        """
        if self.yield_strength is not None:
            return self.yield_strength
        try:
            grade = default_steel_grade_table().get(self.grade)
        except UnknownSteelGradeError as unknown:
            raise _refuse(str(unknown), subject="grade", source=_STEEL_SOURCE) from unknown
        return grade.strength(self._hollow().wall_thickness.quantity)[0]


class EurocodeColumn(GuardedInputs):
    """A rolled I or H section as an axially compressed member, with its design force.

    ``profile`` names a bundled IPE, HEA, HEB or HEM section. ``design_axial`` is the
    compression force N_Ed. ``buckling_length_major`` and ``buckling_length_minor`` are the
    effective buckling lengths L_cr about the major (y-y) and minor (z-z) axes — ``k·L`` for
    the end restraints, which EN 1993-1-1 does not give, so they are declared. ``gamma_m0``
    and ``gamma_m1`` are left out to use the recommended values; ``annex_source`` is required
    with either and refused without one. Only flexural buckling is screened: a torsional or
    flexural-torsional mode, and any bending, are the caller's to rule out.
    """

    model_config = ConfigDict(extra="forbid", frozen=True, arbitrary_types_allowed=True)
    positive_fields = (
        "yield_strength",
        "design_axial",
        "buckling_length_major",
        "buckling_length_minor",
    )

    name: Named
    profile: Named
    #: The nominal yield strength f_y, or ``None`` to read it from ``grade`` at the profile's
    #: flange thickness. Exactly one of ``yield_strength`` and ``grade`` is declared.
    yield_strength: Quantity | None = None
    #: An EN 1993-1-1 Table 3.1 grade (``S355``, ``S460 N``), whose f_y is read at the
    #: profile's flange thickness. The alternative to a raw ``yield_strength``.
    grade: Named | None = None
    design_axial: Quantity
    buckling_length_major: Quantity
    buckling_length_minor: Quantity
    gamma_m0: float | None = None
    gamma_m1: float | None = None
    annex_source: Provenance | None = None

    @model_validator(mode="after")
    def _a_column_this_pack_can_screen(self) -> EurocodeColumn:
        for field, dimension in (
            ("yield_strength", "[pressure]"),
            ("design_axial", "[force]"),
            ("buckling_length_major", "[length]"),
            ("buckling_length_minor", "[length]"),
        ):
            value = getattr(self, field)
            if value is not None and not value.has_dimension(dimension):
                raise _refuse(
                    f"{field} must be a {dimension} quantity; got {value.dimensionality}",
                    subject=field,
                    source="the drawing, the profile table or the structural analysis",
                )
        if (self.yield_strength is None) == (self.grade is None):
            raise _refuse(
                "declare the steel exactly once: either yield_strength (the nominal f_y) or "
                "grade (an EN 1993-1-1 Table 3.1 grade, whose f_y is read at the profile's "
                "flange thickness)",
                subject="yield_strength and grade",
                source=_STEEL_SOURCE,
            )
        if self._yield_strength().to("MPa").magnitude > _MAX_YIELD_MPA:
            raise _refuse(
                f"yield_strength is {self.yield_strength}, and {_STANDARD} covers steels up "
                f"to S460 ({_MAX_YIELD_MPA:g} MPa)",
                subject="yield_strength",
                source=_STEEL_SOURCE,
            )
        overridden = [f for f in ("gamma_m0", "gamma_m1") if getattr(self, f) is not None]
        if overridden and self.annex_source is None:
            raise _refuse(
                f"{' and '.join(overridden)} replaces a recommended value, so annex_source "
                "must cite the National Annex clause it came from",
                subject="annex_source",
                source=_ANNEX_SOURCE,
            )
        if self.annex_source is not None and not overridden:
            raise _refuse(
                "annex_source cites a National Annex, and neither gamma_m0 nor gamma_m1 is "
                "taken from it, so it would have no effect",
                subject="annex_source",
                source=_ANNEX_SOURCE,
            )
        self._annex()
        self._rolled()
        return self

    def _annex(self) -> NationalAnnex:
        """The recommended values, or the column's cited overrides of them."""
        overrides = [
            (parameter, value, self.annex_source)
            for parameter, value in (
                (NationalParameter.GAMMA_M0, self.gamma_m0),
                (NationalParameter.GAMMA_M1, self.gamma_m1),
            )
            if value is not None
        ]
        if not overrides:
            return recommended_annex()
        return national_annex("user-supplied National Annex values", overrides=overrides)

    def _rolled(self) -> RolledProfile:
        try:
            return default_profile_table().get(self.profile)
        except UnknownProfileError as unknown:
            raise _refuse(
                f"profile {self.profile!r} is not a bundled IPE, HEA, HEB or HEM section: "
                f"{unknown.args[0]}",
                subject="profile",
                source=_PROFILE_SOURCE,
            ) from unknown

    def _yield_strength(self) -> Quantity:
        """The nominal f_y: the declared value, or the grade's at the profile's flange thickness."""
        if self.yield_strength is not None:
            return self.yield_strength
        try:
            grade = default_steel_grade_table().get(self.grade)
        except UnknownSteelGradeError as unknown:
            raise _refuse(str(unknown), subject="grade", source=_STEEL_SOURCE) from unknown
        return grade.strength(self._rolled().flange_thickness.quantity)[0]


def _plastic_modulus(profile: RolledProfile) -> Quantity:
    """W_pl,y of a rolled I or H: its three plates plus the four root fillets.

    The fillet area and centroid are ``CrossSection.rolled_i_section``'s. Leaving the fillets
    out gives 1 238 cm³ for an IPE 400, where the JRC report prints 1 307.
    """
    plated = i_section_plastic_section_modulus(
        flange_width=profile.flange_width.quantity,
        total_height=profile.depth.quantity,
        flange_thickness=profile.flange_thickness.quantity,
        web_thickness=profile.web_thickness.quantity,
    )
    h = profile.depth.quantity.to("mm").magnitude
    t_f = profile.flange_thickness.quantity.to("mm").magnitude
    r = profile.root_radius.quantity.to("mm").magnitude
    fillet = (1 - pi / 4) * r * r
    centroid = r * (10 - 3 * pi) / (12 - 3 * pi)
    return Quantity(
        magnitude=plated.to("mm**3").magnitude + 4 * fillet * (h / 2 - t_f - centroid),
        unit="mm**3",
    )


def _factor_note(annex: NationalAnnex, parameter: NationalParameter) -> str:
    held = annex.of(parameter)
    origin = (
        "EN 1993-1-1's recommended value" if held.recommended else f"user-supplied: {held.source}"
    )
    return f"{parameter.value} = {held.value:g}, {origin}"


def _resisted(
    name: str,
    *,
    demand: Quantity,
    resistance: Quantity,
    unit: str,
    symbols: tuple[str, str],
    detail: str,
    reference: str,
) -> ScorecardEntry:
    """A design effect against a design resistance, which already holds the margin."""
    effect = Quantity(magnitude=demand.to(unit).magnitude, unit=unit)
    capacity = Quantity(magnitude=resistance.to(unit).magnitude, unit=unit)
    factor = capacity.magnitude / effect.magnitude
    demand_symbol, resistance_symbol = symbols
    return ScorecardEntry(
        name=name,
        status=CheckStatus.PASS if factor >= 1.0 else CheckStatus.FAIL,
        detail=detail,
        reference=reference,
        safety_factor=factor,
        required_safety_factor=1.0,
        derivation=Derivation(
            symbolic=f"SF = {resistance_symbol} / {demand_symbol}",
            inputs=(
                SymbolValue(
                    symbol=resistance_symbol,
                    description="design resistance, after its partial factor",
                    value=capacity,
                    unit=unit,
                ),
                SymbolValue(
                    symbol=demand_symbol,
                    description="design effect, as declared",
                    value=effect,
                    unit=unit,
                ),
            ),
            result=SymbolValue(symbol="SF", description="resistance over effect", value=factor),
            citation=reference,
        ),
    )


def screen_eurocode_beam(beam: EurocodeBeam) -> Scorecard:
    """Screen a :class:`EurocodeBeam` to EN 1993-1-1:2005 and return its scorecard.

    Four entries: section class, shear, bending and lateral-torsional buckling. A
    continuously restrained beam has no lateral-torsional entry. If the shear exceeds
    V_pl,Rd, bending fails too, because the section has no moment left to reduce.
    """
    profile, annex = beam._rolled(), beam._annex()
    yield_strength = beam._yield_strength()
    source_note = default_profile_table().source_note()
    geometry_note = f"; geometry from {source_note}" if source_note else ""
    if beam.grade is not None:
        flange_mm = profile.flange_thickness.quantity.to("mm").magnitude
        grade_note = (
            f"; f_y = {yield_strength.to('MPa').magnitude:g} MPa, read for {beam.grade} at the "
            f"{flange_mm:g} mm flange (EN 1993-1-1 Table 3.1)"
        )
    else:
        grade_note = ""
    height, width = profile.depth.quantity, profile.flange_width.quantity
    section_class, web_class, flange_class = rolled_i_section_class(
        height=height,
        width=width,
        web_thickness=profile.web_thickness.quantity,
        flange_thickness=profile.flange_thickness.quantity,
        root_radius=profile.root_radius.quantity,
        yield_strength=yield_strength,
        stress=PartStress.BENDING,
    )
    plastic = section_class <= SectionClass.CLASS_2
    if plastic:
        modulus, modulus_name = _plastic_modulus(profile), "W_pl"
    else:
        modulus, modulus_name = profile.section().section_modulus, "W_el"
    gamma_m0_note = _factor_note(annex, NationalParameter.GAMMA_M0)
    entries = [
        ScorecardEntry(
            name=f"{beam.name} section class",
            status=CheckStatus.PASS,
            detail=(
                f"{profile.designation} is class {int(section_class)} in major-axis bending "
                f"(web {int(web_class)}, flange {int(flange_class)}), so it bends on "
                f"{modulus_name} = {modulus.to('cm**3').magnitude:.1f} cm³"
                f"{grade_note}{geometry_note}"
            ),
            reference=_CLASS_CLAUSE,
            underived=Underived(
                kind=DerivationAbsence.LOOKUP,
                reason="the class is read from Table 5.2's limits on c/t",
            ),
        )
    ]

    shear_capacity = shear_resistance(
        shear_area=beam._shear_area(),
        yield_strength=yield_strength,
        partial_factor_m0=annex.gamma_m0,
    )
    entries.append(
        _resisted(
            f"{beam.name} shear",
            demand=beam.design_shear,
            resistance=shear_capacity,
            unit="kN",
            symbols=("V_Ed", "V_pl"),
            detail=f"plastic shear resistance on the declared shear area; {gamma_m0_note}",
            reference=_SHEAR_CLAUSE,
        )
    )

    bending_name = f"{beam.name} bending"
    shear_ratio = beam.design_shear.to("N").magnitude / shear_capacity.to("N").magnitude
    if shear_ratio > 1.0:
        entries.append(
            ScorecardEntry(
                name=bending_name,
                status=CheckStatus.FAIL,
                detail=(
                    "V_Ed exceeds V_pl,Rd, so the section fails in shear and has no bending "
                    "resistance to check"
                ),
                reference=_BENDING_CLAUSE,
                underived=Underived(
                    kind=DerivationAbsence.LOOKUP,
                    reason=_SHEAR_ALREADY_FAILED,
                ),
            )
        )
    else:
        rho = shear_reduction_rho(shear_force=beam.design_shear, shear_capacity=shear_capacity)
        if rho > 0.0 and not plastic:
            entries.append(
                ScorecardEntry(
                    name=bending_name,
                    status=CheckStatus.NOT_EVALUATED,
                    detail=(
                        "not evaluated — V_Ed exceeds half V_pl,Rd, so bending must be "
                        "reduced for shear, and the reduction this pack carries (Eq. 1.54) "
                        "is for a class 1 or 2 section"
                    ),
                    reference=_BENDING_CLAUSE,
                    needs=(_NEEDS_A_SMALLER_SHEAR,),
                )
            )
        else:
            if plastic:
                web_thickness = profile.web_thickness.quantity
                clear_web = (
                    height.to("mm").magnitude
                    - 2 * profile.flange_thickness.quantity.to("mm").magnitude
                )
                moment_capacity = bending_resistance_with_shear(
                    plastic_modulus=modulus,
                    web_area=Quantity(
                        magnitude=clear_web * web_thickness.to("mm").magnitude, unit="mm**2"
                    ),
                    web_thickness=web_thickness,
                    yield_strength=yield_strength,
                    partial_factor_m0=annex.gamma_m0,
                    shear_force=beam.design_shear,
                    shear_capacity=shear_capacity,
                )
            else:
                moment_capacity = bending_resistance(
                    section_class=section_class,
                    elastic_modulus=modulus,
                    yield_strength=yield_strength,
                    partial_factor_m0=annex.gamma_m0,
                )
            entries.append(
                _resisted(
                    bending_name,
                    demand=beam.design_moment,
                    resistance=moment_capacity,
                    unit="kN*m",
                    symbols=("M_Ed", "M_Rd"),
                    detail=(
                        f"cross-section bending on {modulus_name}, with a shear reduction of "
                        f"{rho:.3f}; {gamma_m0_note}"
                    ),
                    reference=_BENDING_CLAUSE,
                )
            )

    if not beam.continuously_restrained:
        ltb_name = f"{beam.name} lateral-torsional buckling"
        if beam.critical_moment is None:
            entries.append(
                ScorecardEntry(
                    name=ltb_name,
                    status=CheckStatus.NOT_EVALUATED,
                    detail=(
                        "not evaluated — EN 1993-1-1 gives no formula for the critical "
                        "moment, so declare `critical_moment`, or `continuously_restrained` "
                        "if the compression flange is held along its whole length"
                    ),
                    reference=_LTB_CLAUSE,
                    needs=(_NEEDS_A_CRITICAL_MOMENT,),
                )
            )
        else:
            slenderness = lateral_torsional_slenderness(
                section_modulus=modulus,
                yield_strength=yield_strength,
                critical_moment=beam.critical_moment,
            )
            curve = lateral_torsional_curve(height=height, width=width, rolled=True)
            chi = buckling_reduction_factor(slenderness=slenderness, curve=curve)
            entries.append(
                _resisted(
                    ltb_name,
                    demand=beam.design_moment,
                    resistance=lateral_torsional_buckling_resistance(
                        section_modulus=modulus,
                        yield_strength=yield_strength,
                        partial_factor_m1=annex.gamma_m1,
                        reduction=chi,
                    ),
                    unit="kN*m",
                    symbols=("M_Ed", "M_b"),
                    detail=(
                        f"general method, curve {curve.value}, slenderness "
                        f"{slenderness:.3f}, reduction {chi:.3f}; "
                        f"{_factor_note(annex, NationalParameter.GAMMA_M1)}"
                    ),
                    reference=_LTB_CLAUSE,
                )
            )
    return Scorecard(entries=tuple(entries))


def _hollow_class(hollow: HollowProfile, yield_strength: Quantity) -> tuple[SectionClass, str]:
    """A hollow section's class to EN 1993-1-1 Table 5.2, with a note of how it was read.

    A circular section is read from d/t on sheet 3 (limits in ε²); a square or rectangular one
    from the governing of its flange and web walls on sheets 1–2 (limits in ε).
    """
    if hollow.breadth is None:
        wall = hollow.wall_thickness.quantity
        d_over_t = hollow.depth.quantity.to("mm").magnitude / wall.to("mm").magnitude
        section_class = tubular_section_class(
            diameter_ratio=d_over_t, epsilon=en1993_epsilon(yield_strength=yield_strength)
        )
        return section_class, f"circular, d/t = {d_over_t:.1f}"
    section_class, flange_class, web_class = rolled_box_section_class(
        depth=hollow.depth.quantity,
        breadth=hollow.breadth.quantity,
        wall_thickness=hollow.wall_thickness.quantity,
        inner_corner_radius=hollow.inner_corner_radius,
        yield_strength=yield_strength,
        stress=PartStress.BENDING,
    )
    return section_class, f"box, flange {int(flange_class)}, web {int(web_class)}"


def screen_eurocode_hollow_section(section: EurocodeHollowSection) -> Scorecard:
    """Screen a :class:`EurocodeHollowSection` to EN 1993-1-1:2005 and return its scorecard.

    Three entries: section class, shear and bending. A closed section does not buckle
    laterally, so there is no lateral-torsional entry. If the shear exceeds V_pl,Rd, bending
    fails too; if it exceeds half V_pl,Rd, bending is not evaluated, because this pack does
    not carry a hollow section's high-shear bending reduction.
    """
    hollow, annex = section._hollow(), section._annex()
    yield_strength = section._yield_strength()
    geometry = hollow.section()
    source_note = default_en_hollow_table().source_note()
    geometry_note = f"; geometry from {source_note}" if source_note else ""
    if section.grade is not None:
        wall_mm = hollow.wall_thickness.quantity.to("mm").magnitude
        grade_note = (
            f"; f_y = {yield_strength.to('MPa').magnitude:g} MPa, read for {section.grade} at "
            f"the {wall_mm:g} mm wall (EN 1993-1-1 Table 3.1)"
        )
    else:
        grade_note = ""

    section_class, class_note = _hollow_class(hollow, yield_strength)
    plastic = section_class <= SectionClass.CLASS_2
    if plastic:
        modulus, modulus_name = geometry.plastic_modulus, "W_pl"
    else:
        modulus, modulus_name = geometry.section_modulus, "W_el"
    gamma_m0_note = _factor_note(annex, NationalParameter.GAMMA_M0)
    entries = [
        ScorecardEntry(
            name=f"{section.name} section class",
            status=(
                CheckStatus.PASS
                if section_class <= SectionClass.CLASS_3
                else CheckStatus.NOT_EVALUATED
            ),
            detail=(
                f"{hollow.designation} is class {int(section_class)} in major-axis bending "
                f"({class_note}), so it bends on {modulus_name} = "
                f"{modulus.to('cm**3').magnitude:.1f} cm³{grade_note}{geometry_note}"
                if section_class <= SectionClass.CLASS_3
                else (
                    f"not evaluated — {hollow.designation} is class 4 ({class_note}); an "
                    "effective cross-section (or EN 1993-1-6 for a slender tube) is not "
                    "carried by this pack"
                )
            ),
            reference=_CLASS_CLAUSE,
            underived=Underived(
                kind=DerivationAbsence.LOOKUP,
                reason="the class is read from Table 5.2's limits on d/t or c/t",
            ),
        )
    ]
    if section_class > SectionClass.CLASS_3:
        return Scorecard(entries=tuple(entries))

    shear_area = hollow_section_shear_area(
        area=geometry.area,
        depth=hollow.depth.quantity,
        breadth=None if hollow.breadth is None else hollow.breadth.quantity,
    )
    shear_capacity = shear_resistance(
        shear_area=shear_area,
        yield_strength=yield_strength,
        partial_factor_m0=annex.gamma_m0,
    )
    entries.append(
        _resisted(
            f"{section.name} shear",
            demand=section.design_shear,
            resistance=shear_capacity,
            unit="kN",
            symbols=("V_Ed", "V_pl"),
            detail=f"plastic shear resistance on A_v by §6.2.6(3); {gamma_m0_note}",
            reference=_SHEAR_CLAUSE,
        )
    )

    bending_name = f"{section.name} bending"
    shear_ratio = section.design_shear.to("N").magnitude / shear_capacity.to("N").magnitude
    if shear_ratio > 1.0:
        entries.append(
            ScorecardEntry(
                name=bending_name,
                status=CheckStatus.FAIL,
                detail=(
                    "V_Ed exceeds V_pl,Rd, so the section fails in shear and has no bending "
                    "resistance to check"
                ),
                reference=_BENDING_CLAUSE,
                underived=Underived(
                    kind=DerivationAbsence.LOOKUP,
                    reason=_SHEAR_ALREADY_FAILED,
                ),
            )
        )
    elif shear_ratio > 0.5:
        entries.append(
            ScorecardEntry(
                name=bending_name,
                status=CheckStatus.NOT_EVALUATED,
                detail=(
                    "not evaluated — V_Ed exceeds half V_pl,Rd, so bending must be reduced "
                    "for shear (§6.2.8), and this pack does not carry that reduction for a "
                    "hollow section"
                ),
                reference=_BENDING_CLAUSE,
                needs=(_NEEDS_A_SMALLER_SHEAR_HOLLOW,),
            )
        )
    else:
        moment_capacity = bending_resistance(
            section_class=section_class,
            yield_strength=yield_strength,
            partial_factor_m0=annex.gamma_m0,
            **({"plastic_modulus": modulus} if plastic else {"elastic_modulus": modulus}),
        )
        entries.append(
            _resisted(
                bending_name,
                demand=section.design_moment,
                resistance=moment_capacity,
                unit="kN*m",
                symbols=("M_Ed", "M_Rd"),
                detail=f"cross-section bending on {modulus_name}; {gamma_m0_note}",
                reference=_BENDING_CLAUSE,
            )
        )
    return Scorecard(entries=tuple(entries))


def screen_eurocode_column(column: EurocodeColumn) -> Scorecard:
    """Screen a :class:`EurocodeColumn` to EN 1993-1-1:2005 and return its scorecard.

    Four entries: section class (in compression), cross-section compression resistance, and
    flexural buckling about each of the major (y-y) and minor (z-z) axes. The governing
    buckling check is the weaker of the two. A class 4 section is reported not evaluated,
    because this pack carries no effective cross-section.
    """
    profile, annex = column._rolled(), column._annex()
    yield_strength = column._yield_strength()
    section = profile.section()
    area = section.area
    height, width = profile.depth.quantity, profile.flange_width.quantity
    flange = profile.flange_thickness.quantity
    source_note = default_profile_table().source_note()
    geometry_note = f"; geometry from {source_note}" if source_note else ""
    if column.grade is not None:
        flange_mm = flange.to("mm").magnitude
        grade_note = (
            f"; f_y = {yield_strength.to('MPa').magnitude:g} MPa, read for {column.grade} at "
            f"the {flange_mm:g} mm flange (EN 1993-1-1 Table 3.1)"
        )
    else:
        grade_note = ""

    section_class, web_class, flange_class = rolled_i_section_class(
        height=height,
        width=width,
        web_thickness=profile.web_thickness.quantity,
        flange_thickness=flange,
        root_radius=profile.root_radius.quantity,
        yield_strength=yield_strength,
        stress=PartStress.COMPRESSION,
    )
    entries = [
        ScorecardEntry(
            name=f"{column.name} section class",
            status=(
                CheckStatus.PASS
                if section_class <= SectionClass.CLASS_3
                else CheckStatus.NOT_EVALUATED
            ),
            detail=(
                f"{profile.designation} is class {int(section_class)} in uniform compression "
                f"(web {int(web_class)}, flange {int(flange_class)}){grade_note}{geometry_note}"
                if section_class <= SectionClass.CLASS_3
                else (
                    f"not evaluated — {profile.designation} is class 4 in compression; an "
                    "effective cross-section (§6.2.5.3) is not carried by this pack"
                )
            ),
            reference=_CLASS_CLAUSE,
            underived=Underived(
                kind=DerivationAbsence.LOOKUP,
                reason="the class is read from Table 5.2's limits on c/t for a compressed part",
            ),
        )
    ]
    if section_class > SectionClass.CLASS_3:
        return Scorecard(entries=tuple(entries))

    gamma_m0_note = _factor_note(annex, NationalParameter.GAMMA_M0)
    entries.append(
        _resisted(
            f"{column.name} compression",
            demand=column.design_axial,
            resistance=compression_resistance(
                area=area, yield_strength=yield_strength, partial_factor_m0=annex.gamma_m0
            ),
            unit="kN",
            symbols=("N_Ed", "N_c"),
            detail=f"cross-section resistance N_c,Rd = A·f_y/γ_M0; {gamma_m0_note}",
            reference=_COMPRESSION_CLAUSE,
        )
    )

    lambda_1 = reference_slenderness(elastic_modulus=_STEEL_E, yield_strength=yield_strength)
    gamma_m1_note = _factor_note(annex, NationalParameter.GAMMA_M1)
    radius_minor = section.radius_of_gyration_transverse or section.radius_of_gyration
    for axis_name, buckling_length, radius, minor_axis in (
        ("major-axis (y-y)", column.buckling_length_major, section.radius_of_gyration, False),
        ("minor-axis (z-z)", column.buckling_length_minor, radius_minor, True),
    ):
        slenderness = (buckling_length.to("mm").magnitude / radius.to("mm").magnitude) / lambda_1
        curve = rolled_i_flexural_buckling_curve(
            height=height,
            width=width,
            flange_thickness=flange,
            minor_axis=minor_axis,
            yield_strength=yield_strength,
        )
        entries.append(
            _resisted(
                f"{column.name} {axis_name} buckling",
                demand=column.design_axial,
                resistance=flexural_buckling_resistance(
                    area=area,
                    yield_strength=yield_strength,
                    partial_factor_m1=annex.gamma_m1,
                    slenderness=slenderness,
                    curve=curve,
                ),
                unit="kN",
                symbols=("N_Ed", "N_b"),
                detail=(
                    f"flexural buckling, curve {curve.value}, slenderness {slenderness:.3f}; "
                    f"{gamma_m1_note}"
                ),
                reference=_BUCKLING_CLAUSE,
            )
        )
    return Scorecard(entries=tuple(entries))

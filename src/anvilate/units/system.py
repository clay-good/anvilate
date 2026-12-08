"""Unit systems and their conventions.

Every Design Spec declares a unit system. The system drives which units values
render in, the default drawing-sheet standard, and the plausible units offered
when a bare number needs disambiguation.
"""

from __future__ import annotations

from enum import StrEnum

__all__ = ["UnitSystem"]


class UnitSystem(StrEnum):
    """The unit system a spec is authored and reported in."""

    SI = "SI"
    US = "US"

    @property
    def length_unit(self) -> str:
        return "mm" if self is UnitSystem.SI else "in"

    @property
    def force_unit(self) -> str:
        return "kN" if self is UnitSystem.SI else "kip"

    @property
    def stress_unit(self) -> str:
        return "MPa" if self is UnitSystem.SI else "ksi"

    @property
    def mass_unit(self) -> str:
        return "kg" if self is UnitSystem.SI else "lb"

    @property
    def moment_unit(self) -> str:
        """The conventional unit for a moment or torque in a calculation report.

        N·mm and kip·in, not N·m and kip·ft — deliberately the *self-consistent* pair
        rather than the more familiar one. A report's whole job is a substituted line a
        reviewer can follow, and σ = M/Z only reads right when the moment's length unit
        matches the section modulus's: 1500000.00 N·mm / 42000.00 mm³ = 35.7 MPa checks
        by hand, while 1500.00 N·m / 42000.00 mm³ does not. The magnitudes are larger and
        that is the price of arithmetic a reader can verify. An author who wants N·m for
        a particular symbol still pins it.
        """
        return "N*mm" if self is UnitSystem.SI else "kip*in"

    @property
    def area_unit(self) -> str:
        """The conventional unit for an area, mm² or in² — the square of :attr:`length_unit`.

        Unmapped until an audit found a US-system derivation printing "1.5 · 6.0 kN /
        5000.00 mm²" above a result in ksi: SI force over SI area against a US stress, a
        substituted line mixing two systems inside one equals sign.
        """
        return "mm**2" if self is UnitSystem.SI else "in**2"

    @property
    def second_moment_unit(self) -> str:
        """The conventional unit for a second moment of area, mm⁴ or in⁴.

        The fourth power of :attr:`length_unit`, which keeps M·c/I dimensionally legible
        alongside :attr:`moment_unit` and :attr:`length_unit` in the same line.
        """
        return "mm**4" if self is UnitSystem.SI else "in**4"

    @property
    def section_modulus_unit(self) -> str:
        """The conventional unit for a section modulus — or any volume — mm³ or in³.

        Unmapped until this line came out of an SI-system report:
        ``σ = M / Z = 169477.24 N·mm / 3.00 in³ = 3.45 MPa``. The moment had been converted
        and the section modulus had not, so a substituted line a reviewer is meant to check
        by hand mixed two systems inside one equals sign — the same defect the audits behind
        :attr:`area_unit` and :attr:`second_moment_unit` each found one dimension over.

        A volume shares this dimensionality and takes the same unit, which is right for
        both, so there is nothing to disambiguate the way a moment has to be told from an
        energy.
        """
        return "mm**3" if self is UnitSystem.SI else "in**3"

    @property
    def distributed_load_unit(self) -> str:
        """The conventional unit for a line load, N/mm or kip/in.

        The unit has to *compose*: ``w·L²/8`` with w here and L in :attr:`length_unit` must
        land in :attr:`moment_unit`, which divides by :attr:`section_modulus_unit` to give
        :attr:`stress_unit`. ``test_the_system_units_compose`` asserts that chain rather
        than describing it.

        **N/mm and the more familiar kN/m are the same unit** — 1 kN/m is 1 N/mm — so both
        compose and the choice between them is legibility rather than arithmetic. N/mm is
        spelled with the millimetre every other factor on the line is spelled with, which is
        the only thing separating them. (kN/mm is the spelling that genuinely does not
        compose, and the gate catches it.)
        """
        return "N/mm" if self is UnitSystem.SI else "kip/in"

    @property
    def density_unit(self) -> str:
        """The conventional unit for a mass density, kg/m³ or lb/ft³.

        The audits behind :attr:`area_unit`, :attr:`second_moment_unit` and
        :attr:`section_modulus_unit` each found one dimension that a document converted
        around. This one and the seven below it came out of the same question asked of
        every quantity the element corpus renders: a US pump report printed
        ``P_s = 1000.00 kg/m³ · 9.81 m/s² · 0.0500 m³/s · 787.402 in / 0.7`` -- one factor
        converted to inches and the rest left in SI, inside one equals sign.

        **These sit in the METRE family, not the millimetre one.** The bending units above
        are spelled in mm so that σ = M/Z composes; a density, a velocity and an
        acceleration are written in m by every text that states the formulas they appear
        in, and ρ·g·h in kg/mm³ is not a line any reviewer has ever checked. The two
        families meet only through a spelled-out substituted line, which is the thing a
        report prints.
        """
        return "kg/m**3" if self is UnitSystem.SI else "lb/ft**3"

    @property
    def unit_weight_unit(self) -> str:
        """The conventional unit for a weight density, kN/m³ or lbf/ft³ (pcf).

        A force over a volume, which is what a soil or concrete unit weight is: the
        shallow-footing bearing-capacity line carried ``18.00 kN/m³`` beside ``0.00290 ksi``
        and ``78.740 in``. Distinct from :attr:`density_unit` by dimension -- pint reads one
        as ``[mass] / [length] ** 3`` and the other as
        ``[mass] / [length] ** 2 / [time] ** 2`` -- so no caller has to say which it meant.
        """
        return "kN/m**3" if self is UnitSystem.SI else "lbf/ft**3"

    @property
    def areal_density_unit(self) -> str:
        """The conventional unit for a mass per unit area, kg/m² or lb/ft².

        A plate's mass per area, which a resonance check carries: the cover plate's first
        mode printed ``√(280.11 kip·in/(94.20 kg/m²·(11.811 in)⁴))`` -- the moment and the
        thickness converted, the areal density not.
        """
        return "kg/m**2" if self is UnitSystem.SI else "lb/ft**2"

    @property
    def velocity_unit(self) -> str:
        """The conventional unit for a speed, m/s or ft/s."""
        return "m/s" if self is UnitSystem.SI else "ft/s"

    @property
    def acceleration_unit(self) -> str:
        """The conventional unit for an acceleration, m/s² or ft/s².

        Standard gravity is the one that shows: a US report printed ``g = 9.81 m/s²`` in
        its own glossary of inputs, where a US document writes 32.17 ft/s².
        """
        return "m/s**2" if self is UnitSystem.SI else "ft/s**2"

    @property
    def volumetric_flow_unit(self) -> str:
        """The conventional unit for a volumetric flow, m³/s or ft³/s.

        **The self-consistent spelling, not the familiar one**, for the reason
        :attr:`moment_unit` is N·mm: US practice writes air flow in cfm and liquid flow in
        gpm, and which of the two is right is a fact about the FLUID and not about the
        dimension -- the same impasse :func:`~anvilate.units.format._is_written_as_energy`
        exists to get around for a moment and an energy. ft³/s needs no such decision and
        composes with :attr:`velocity_unit` and :attr:`area_unit`'s metre-family sibling,
        so a pump line's factors are all in one system and a reader converts once at the
        end if they want cfm.
        """
        return "m**3/s" if self is UnitSystem.SI else "ft**3/s"

    @property
    def power_density_unit(self) -> str:
        """The conventional unit for a power per unit area, W/m² or W/ft².

        W/ft² is what ASHRAE 90.1 states a lighting power density in, so this is the one
        place where the US convention and the self-consistent spelling agree outright. The
        lighting check printed its allowable in W/m² inside a US document.
        """
        return "W/m**2" if self is UnitSystem.SI else "W/ft**2"

    @property
    def stress_root_unit(self) -> str:
        """The conventional unit for the square root of a stress, MPa^0.5 or ksi^0.5.

        An odd dimension with one real user: the AGMA elastic coefficient C_p, which is a
        stress to the half power. A US gear-mesh card printed ``C_p = 190.27 MPa⁰⋅⁵`` above
        a contact stress in ksi.
        """
        return "MPa**0.5" if self is UnitSystem.SI else "ksi**0.5"

    @property
    def sheet_standard(self) -> str:
        """Default drawing-sheet series for this system."""
        return "ISO" if self is UnitSystem.SI else "ANSI"

    def plausible_units(self, dimension: str) -> list[str]:
        """Candidate units to offer when a physical quantity arrives without one.

        ``dimension`` is a coarse hint (``"force"``, ``"mass"``, ``"stress"``,
        ``"length"``). Candidates from both systems are offered so a user can
        answer in whichever they think in, but the project system's units lead.
        """
        table = {
            "force": {"SI": ["N", "kN"], "US": ["lbf", "kip"]},
            "mass": {"SI": ["g", "kg"], "US": ["lb"]},
            "stress": {"SI": ["MPa"], "US": ["psi", "ksi"]},
            "length": {"SI": ["mm", "m"], "US": ["in", "ft"]},
        }
        by_system = table.get(dimension)
        if by_system is None:
            return []
        mine = by_system[self.value]
        other = by_system["US" if self is UnitSystem.SI else "SI"]
        return mine + other

"""Calculation report: worked derivations, submittal document, and calc record."""

from __future__ import annotations

import json
import re
import socket
from xml.etree import ElementTree as ET

import pytest
from pydantic import ValidationError

from anvilate.derivation import DerivationAbsence
from anvilate.report import (
    CALC_RECORD_SCHEMA_VERSION,
    SCREENING_DISCLAIMER,
    CalculationReport,
    Derivation,
    ReportSection,
    SymbolValue,
    report_from_record,
)
from anvilate.report.mathml import formula_to_mathml
from anvilate.scorecard import CheckStatus, Direction, RepairHint, ScorecardEntry
from anvilate.spec import Provenanced
from anvilate.units import Quantity, UnitSystem, render

BENDING = Derivation(
    symbolic="σ_b = M · c / I",
    inputs=(
        SymbolValue(
            symbol="M",
            description="bending moment at the section",
            value=Quantity.parse("1500 N*m"),
        ),
        SymbolValue(
            symbol="c", description="distance to the extreme fibre", value=Quantity.parse("50 mm")
        ),
        SymbolValue(
            symbol="I",
            description="second moment of area",
            value=Quantity.parse("2.1e6 mm^4"),
            unit="mm^4",
        ),
    ),
    result=SymbolValue(
        symbol="σ_b", description="bending stress", value=Quantity.parse("35.7 MPa")
    ),
    citation="Shigley, Mechanical Engineering Design, 10th ed., Eq. 3-24",
)


def _report() -> CalculationReport:
    return CalculationReport(
        title="Conveyor bracket screening",
        project="Line 4 conveyor",
        date="2026-07-27",
        unit_system=UnitSystem.SI,
        standards=("AISC 360-22",),
        assumptions=(Provenanced.stated("Static load; no impact factor applied."),),
        sections=(
            ReportSection(
                entry=ScorecardEntry.from_safety_factor(
                    "bending yield", computed=1.85, required=1.5
                ),
                derivation=BENDING,
            ),
            ReportSection(
                entry=ScorecardEntry.from_safety_factor(
                    "tip deflection", computed=1.05, required=1.5
                ),
                inputs=(
                    SymbolValue(
                        symbol="δ", description="tip deflection", value=Quantity.parse("3.2 mm")
                    ),
                ),
            ),
        ),
    )


# -- derivations -----------------------------------------------------------


def test_derivation_shows_formula_substitution_and_result():
    symbolic, substituted, result = BENDING.lines(system=UnitSystem.SI)
    assert symbolic == "σ_b = M · c / I"
    # Every right-hand symbol becomes a value carrying its unit; the left-hand
    # symbol stays, because the reader is looking for what the formula produces.
    assert substituted == "σ_b = 1500000.00 N·mm · 50.00 mm / 2100000.00 mm⁴"
    assert result == "σ_b = 35.7 MPa"
    # And the substituted line EVALUATES to the result it is printed above. It did not
    # before: the moment rendered in N·m beside a second moment in mm⁴, so the line a
    # reviewer is meant to check by hand came out a thousandfold short of its own answer.
    assert 1500000.00 * 50.00 / 2100000.00 == pytest.approx(35.7, abs=0.05)


def test_substituted_values_always_carry_a_unit():
    substituted = BENDING.substituted(system=UnitSystem.SI)
    for value in ("1500000.00", "50.00", "2100000.00"):
        position = substituted.index(value) + len(value)
        assert substituted[position] == " ", f"{value} rendered without a unit"


def test_substitution_respects_symbol_boundaries():
    # "c" must not be substituted inside "C_d", and a substituted value must never
    # itself be rescanned (the "N" in a rendered force is not the symbol N).
    derivation = Derivation(
        symbolic="F = c · C_d · N",
        inputs=(
            SymbolValue(symbol="c", description="chord", value=2.0),
            SymbolValue(symbol="C_d", description="drag coefficient", value=0.8),
            SymbolValue(symbol="N", description="fin count", value=3.0),
        ),
        result=SymbolValue(symbol="F", description="force", value=Quantity.parse("10 N")),
        citation="user-supplied",
    )
    assert derivation.substituted() == "F = 2 · 0.8 · 3"


def test_undeclared_symbol_is_reported_not_silently_dropped():
    derivation = Derivation(
        symbolic="σ = N / A",
        inputs=(SymbolValue(symbol="N", description="axial load", value=Quantity.parse("1 kN")),),
        result=SymbolValue(symbol="σ", description="axial stress", value=Quantity.parse("1 MPa")),
        citation="Shigley, Eq. 3-1",
    )
    assert derivation.unresolved_symbols() == ("A",)
    # A derivation that cannot be fully substituted is not rendered as worked.
    assert not ReportSection(
        entry=ScorecardEntry.from_safety_factor("axial", computed=2.0, required=1.5),
        derivation=derivation,
    ).is_worked


def test_glossary_defines_every_symbol_including_the_result():
    glossary = BENDING.glossary(system=UnitSystem.SI)
    assert [row[0] for row in glossary] == ["M", "c", "I", "σ_b"]
    # No symbol is left bare: each carries a plain-language meaning and a value.
    assert all(description and value for _, description, value in glossary)


def test_derivation_renders_in_the_projects_unit_system():
    # The spec's US scenario: a bearing-stress derivation reads in kip and inches
    # and resolves to ksi, from the same quantities an SI project renders in
    # kN/mm/MPa.
    bearing = Derivation(
        symbolic="σ_p = P / (d · t)",
        inputs=(
            SymbolValue(symbol="P", description="bolt bearing load", value=Quantity.parse("40 kN")),
            SymbolValue(symbol="d", description="bolt diameter", value=Quantity.parse("20 mm")),
            SymbolValue(symbol="t", description="plate thickness", value=Quantity.parse("12 mm")),
        ),
        result=SymbolValue(
            symbol="σ_p", description="bearing stress", value=Quantity.parse("166.7 MPa")
        ),
        citation="AISC 360-22 J3.10",
    )
    us = bearing.substituted(system=UnitSystem.US)
    si = bearing.substituted(system=UnitSystem.SI)
    assert "kip" in us and "in" in us and "ksi" not in us  # inputs only on the RHS
    assert "ksi" in bearing.lines(system=UnitSystem.US)[2]
    assert "kN" in si and "mm" in si
    assert us != si


def test_a_declared_unit_system_beats_the_librarys_preferred_unit():
    """A preferred unit is the library's taste; the system is the reader's stated choice.

    It used to be the other way round, and eighty-seven preferred units across the packs
    meant a US-customary report rendered

        σ_b = 10.00 kN·m · 2.953 in / 28125000.00 mm⁴

    — three unit systems in one substituted line, arriving at ksi by conversions the
    document does not show. A reviewer cannot check that by hand, which is the only thing
    a substituted line is for. Nothing in the arithmetic wanted it: `render` already picks
    units that compose within a system, and the preference was destroying that.

    The preference still governs a document that declares no system, where a pack's
    per-discipline choice — kPa for a soil pressure, m for a pump head — is what a reader
    of that discipline expects and SI's canonical N·mm is not.
    """
    moment = SymbolValue(symbol="M", description="bending moment", value=Quantity.parse("1500 N*m"))
    # A moment follows the project's unit system like everything else — N·mm in SI,
    # kip·in in US — so a derivation never mixes systems inside one line.
    assert moment.rendered(system=UnitSystem.SI) == "1500000.00 N·mm"
    assert moment.rendered(system=UnitSystem.US) == "13.28 kip·in"

    preferred = SymbolValue(
        symbol="M", description="bending moment", value=Quantity.parse("1500 N*m"), unit="kN*m"
    )
    # With nothing declared, the preference is what shows — and the compound label reads
    # force-first the way every engineering document writes it, because Pint's own
    # alphabetical ordering is correct and unreadable.
    assert preferred.rendered() == "1.50 kN·m"
    # With a system declared, it does not.
    assert preferred.rendered(system=UnitSystem.SI) == "1500000.00 N·mm"
    assert preferred.rendered(system=UnitSystem.US) == "13.28 kip·in"


def test_no_substituted_line_mixes_unit_systems():
    """The defect stated as a property, over every derivation the packs build.

    A line that mixes systems is not a rendering nit: it is arithmetic a reviewer cannot
    follow, in the one part of the document that exists to be followed. This renders the
    structural pack's derivations under each system and requires every unit in the
    substituted line to belong to that system.
    """
    from anvilate.analysis import CrossSection
    from anvilate.packs.structural import (
        BeamMember,
        LoadType,
        Support,
        screen_beam_member,
    )

    si_only = ("mm", "N", "kN", "MPa", "GPa", "kPa", "Pa", "m", "kg", "N·mm", "kN·m")
    us_only = ("in", "ft", "kip", "ksi", "psi", "lbf", "lb")
    section = CrossSection.rectangular(
        width=Quantity.parse("100 mm"), height=Quantity.parse("150 mm")
    )
    card = screen_beam_member(
        BeamMember(
            name="rafter",
            section=section,
            length=Quantity.parse("4 m"),
            support=Support.SIMPLY_SUPPORTED,
            load_type=LoadType.DISTRIBUTED,
            load=Quantity.parse("5 kN/m"),
            material="ASTM-A36",
            deflection_limit=Quantity.parse("16 mm"),
        ),
        required_safety_factor=1.5,
    )
    worked = [entry.derivation for entry in card.entries if entry.derivation is not None]
    assert len(worked) >= 3, f"the pack rendered only {len(worked)} derivations to check"

    for system, forbidden in ((UnitSystem.US, si_only), (UnitSystem.SI, us_only)):
        for derivation in worked:
            line = derivation.substituted(system=system)
            stray = [unit for unit in forbidden if f" {unit}" in line or f"{unit} " in line]
            assert not stray, f"under {system.value} the line {line!r} carries {stray}"


# -- document --------------------------------------------------------------


def test_report_carries_the_basis_of_design():
    text = _report().to_text()
    for expected in (
        "Conveyor bracket screening",
        "Line 4 conveyor",
        "AISC 360-22",
        # The origin tag rides with the assumption; "(user-supplied)" used to be prose in
        # the sentence, which a reviewer could not distinguish from a library default.
        "Static load; no impact factor applied. [engineer stated]",
        "Shigley, Mechanical Engineering Design, 10th ed., Eq. 3-24",
    ):
        assert expected in text


def test_report_identifies_the_governing_check():
    report = _report()
    governing = report.governing()
    # Deflection runs at 1.05 against a required 1.5 — the tightest utilization.
    assert governing is not None and governing.name == "tip deflection"
    assert "governing check: tip deflection" in report.to_text()
    assert report.status is CheckStatus.FAIL


def test_governing_check_is_the_tightest_not_merely_the_lowest_factor():
    report = CalculationReport(
        title="t",
        sections=(
            # A larger factor can still be the governing check when its
            # requirement is higher: 3.0 against 4.0 is tighter than 2.0/2.5.
            ReportSection(
                entry=ScorecardEntry.from_safety_factor("rigging", computed=3.0, required=4.0)
            ),
            ReportSection(
                entry=ScorecardEntry.from_safety_factor("bracket", computed=2.0, required=2.5)
            ),
        ),
    )
    assert report.governing().name == "rigging"


def test_report_renders_over_margin_and_repair_hint():
    report = CalculationReport(
        title="Over-engineered bracket",
        sections=(
            ReportSection(
                entry=ScorecardEntry.from_safety_factor(
                    "bending", computed=8.7, required=2.0, upper=3.0
                )
            ),
            ReportSection(
                entry=ScorecardEntry.from_safety_factor(
                    "bolt bearing",
                    computed=0.9,
                    required=1.5,
                    repair_hint=RepairHint.solved(
                        "bolt_diameter", direction=Direction.INCREASE, value=16.0, unit="mm"
                    ),
                )
            ),
        ),
    )
    text = report.to_text()
    assert "OVER MARGIN  bending" in text
    assert "over-engineered" in text  # the band excess is surfaced, not hidden
    assert "repair: increase bolt_diameter to 16.01 mm" in text
    # A failing check keeps the card blocked; over-margin alone would not.
    assert report.status is CheckStatus.FAIL
    html = report.to_html()
    assert "OVER MARGIN" in html
    assert 'class="repair"' in html


def test_report_renders_a_fragility_warning_on_an_annotated_check():
    from anvilate.uncertainty import MarginUncertainty, Sensitivity

    fragile = MarginUncertainty(
        samples=20000,
        seed=1,
        required=1.5,
        mean=1.7,
        std=0.3,
        shortfall_probability=0.21,
        lower=1.3,
        upper=2.2,
        coverage=0.9,
        sensitivities=(Sensitivity(name="load", variance_share=0.87),),
    )
    report = CalculationReport(
        title="Bracket under load scatter",
        sections=(
            ReportSection(
                entry=ScorecardEntry.from_safety_factor(
                    "tension", computed=1.7, required=1.5
                ).model_copy(update={"uncertainty": fragile}),
            ),
        ),
    )
    text = report.to_text()
    # A nominal pass that the distribution fails 21% of the time is flagged FRAGILE.
    assert "uncertainty: P(below 1.50) = 21.0% over 20000 samples by monte_carlo — FRAGILE" in text
    # The method and the screening label ride with the number, never a bare probability.
    assert "Screening only — not a certified reliability analysis." in text
    assert report.status is CheckStatus.PASS  # deterministic verdict unchanged
    html = report.to_html()
    assert 'class="uncertainty fragile"' in html
    assert 'class="uncertainty-method"' in html
    assert "by monte_carlo" in html


def test_over_margin_only_report_is_not_blocked():
    report = CalculationReport(
        title="Comfortably clear",
        sections=(
            ReportSection(
                entry=ScorecardEntry.from_safety_factor(
                    "bending", computed=8.7, required=2.0, upper=3.0
                )
            ),
        ),
    )
    assert report.status is CheckStatus.OVER_MARGIN
    assert "OVER MARGIN" in report.to_text()


def test_check_without_derivation_falls_back_honestly():
    text = _report().to_text()
    fallback_section = text.split("FAIL  tip deflection")[1].split("Margin summary")[0]
    assert "derivation not rendered" in fallback_section
    # It shows the inputs it has, states the verdict, and invents no formula: the
    # only "=" in the section belongs to the input listing.
    assert "δ = 3.20 mm" in fallback_section
    assert "safety factor 1.05" in fallback_section
    assert fallback_section.count("=") == 1


def test_report_reports_its_derivation_coverage():
    assert _report().derivation_coverage() == (1, 2)


def test_disclaimer_is_always_present():
    report = _report()
    assert SCREENING_DISCLAIMER in report.to_text()
    assert "qualified engineer" in report.to_html()


def test_html_is_self_contained_and_escapes_user_text():
    report = CalculationReport(title="Bracket <script>alert(1)</script>", sections=())
    html = report.to_html()
    assert "<script>alert(1)</script>" not in html
    assert "&lt;script&gt;" in html
    # No external assets: an air-gapped reviewer opens the file and sees the report.
    for scheme in ("http://", "https://", "//cdn"):
        assert scheme not in html


def test_every_user_string_in_the_html_is_escaped_and_not_only_the_title():
    """The test above builds its report with `sections=()`, so it holds the title alone.

    `document.py` escapes user text at about twenty places, and the richest of them are in
    the check sections -- the entry name, its reference, the repair provenance, each symbol
    and description. Removing `escape()` from the check name (line 824) left all 413 tests
    in the ten files that render a report green; what caught it was a CLI test about
    escaping a spec name, which is a different subject and could reasonably be rewritten by
    someone who never looks at this file.

    So this fills the report's own user-supplied fields with markup at once, plus a check
    section and its input legend, and asserts that none of it survives raw. One test over a
    surface rather than one per escape call, so a field added to any of those arrives inside
    this gate rather than beside it.

    Measured coverage, because a gate's reach is worth stating rather than guessing at.
    Removing `escape()` from any of these fails this test: `self.title` (both the `<title>`
    and the `<h1>`), `section.entry.name`, `item.symbol` and `item.description`.

    Not covered, each for a reason found by trying it:

    - `lead.detail` and `waiting.name` want a check that did not run.
    - The typeset legend's `description` and `rendered` want a section carrying a
      `derivation`; with none, the fallback legend renders instead, which is the pair above.
    - `section.fallback_label` is the library's own label and no user text reaches it, so
      its `escape()` is belt-and-braces rather than a hole left open.

    A markup string is also not a formula: `formula_to_mathml` returns None for one, so the
    typeset branch is unreachable from here however the fixture is shaped.
    """
    from anvilate.derivation import SymbolValue
    from anvilate.report import ReportSection
    from anvilate.scorecard import Direction, RepairHint, ScorecardEntry

    markup = '<script>alert(1)</script><img src=x onerror=y>&"q"'
    entry = ScorecardEntry.from_safety_factor(
        markup,
        computed=1.0,
        required=2.0,
        repair_hint=RepairHint.solved(
            markup, direction=Direction.INCREASE, value=16.0, unit="mm", provenance=markup
        ),
    ).model_copy(update={"reference": markup})
    legend = (SymbolValue(symbol=markup, description=markup, value=1.0, unit="mm"),)
    report = CalculationReport(
        title=markup,
        project=markup,
        prepared_by=markup,
        revision=markup,
        standards=(markup,),
        assumptions=({"value": markup, "origin": "user_stated"},),
        sections=(ReportSection(entry=entry, inputs=legend),),
    )
    html = report.to_html(views_absent=markup, views_note=markup)

    # The metacharacters, not the attribute names: `onerror=` carries nothing to escape, so
    # it survives as plain text inside `&lt;img src=x onerror=y&gt;` and asserting its
    # absence would be a gate that cannot fail. `<`, `>`, `&` and `"` are the whole question.
    for raw in ("<script>", "<img", "</script>", 'q"'):
        assert raw not in html, f"{raw!r} reached the HTML unescaped"
    assert markup not in html, "a user string reached the HTML verbatim"
    assert html.count("&lt;script&gt;") >= 7, "the markup is not even being rendered"

    # The text and PDF surfaces are not markup and must keep it verbatim: escaping there
    # would be a different bug, printing `&lt;` to somebody reading a submittal.
    assert markup in report.to_text()


def test_margin_summary_states_the_computed_factor_before_the_required_minimum():
    # The single most-read line of the submittal. Swapping the two columns left the whole
    # suite green, so a report could render "1.50 vs 1.85 required" for a check that
    # actually ran 1.85 against a 1.50 minimum — a PASS row whose own numbers say FAIL.
    report = _report()
    text = report.to_text()
    # Bending runs 1.85 against a required 1.50; deflection 1.05 against 1.50.
    assert "  Result         Safety factor  Required  Check" in text
    assert "  PASS                    1.85  1.50      bending yield" in text
    assert "  FAIL                    1.05  1.50      tip deflection" in text
    # The two checks share a requirement but not a factor: an order swap cannot survive
    # both rows, and the row's verdict must agree with its own numbers.
    for line, verdict in (("bending yield", "PASS"), ("tip deflection", "FAIL")):
        row = next(r for r in text.splitlines() if r.endswith(line) and r.startswith("  "))
        status, computed, minimum = row.split()[:3]
        assert status == verdict
        assert (float(computed) >= float(minimum)) is (verdict == "PASS")

    # The HTML summary table is fed by the same rows and must carry the same order.
    html = report.to_html()
    assert html.index("1.85") < html.index("1.50")


def test_the_margin_summary_states_the_band_a_two_sided_check_was_held_to():
    """A row whose verdict says OVER MARGIN and whose numbers show a comfortable pass.

    The Required column showed only the floor, so an over-margin check read

        OVER MARGIN    net tension: 6.67 vs 2.00 required

    — the limit it satisfied, while the 4.00 it exceeded appeared nowhere in the table a
    reviewer actually scans. Shown whenever an upper bound was declared, not only when the
    check landed outside it, so what the column reports does not depend on the verdict.
    """
    from anvilate.report.document import CalculationReport, ReportSection
    from anvilate.scorecard import ScorecardEntry

    sections = tuple(
        ReportSection(entry=entry)
        for entry in (
            ScorecardEntry.from_safety_factor(
                "net tension", computed=6.67, required=2.0, upper=4.0
            ),
            ScorecardEntry.from_safety_factor(
                "web crippling", computed=3.1, required=2.0, upper=4.0
            ),
            ScorecardEntry.from_safety_factor("pin bearing", computed=2.4, required=2.0),
        )
    )
    report = CalculationReport(title="padeye", sections=sections)
    assert report._summary_rows() == (
        ("net tension", "6.67", "2.00–4.00", "OVER MARGIN"),
        ("web crippling", "3.10", "2.00–4.00", "PASS"),
        ("pin bearing", "2.40", "2.00", "PASS"),
    )
    text = report.to_text()
    assert "  OVER MARGIN             6.67  2.00–4.00  net tension" in text
    # The row's numbers agree with its verdict: 6.67 is outside 2.00-4.00, 3.10 is not.
    assert "  PASS                    3.10  2.00–4.00  web crippling" in text
    # And the same rows feed the HTML table.
    assert "2.00–4.00" in report.to_html()


def test_margin_summary_holds_its_fixed_two_decimal_precision():
    # The module promises a report renders byte-identically on every rebuild "so a diff
    # between two reports is an engineering change, never rendering noise". The precision
    # that promise rests on was itself unasserted, so a widening would dirty every
    # historical report diff without failing a test.
    rows = _report()._summary_rows()
    assert rows == (
        ("bending yield", "1.85", "1.50", "PASS"),
        ("tip deflection", "1.05", "1.50", "FAIL"),
    )


def test_rendering_is_byte_identical_across_rebuilds():
    # Two independently constructed reports render identically — nothing inside the
    # document is timestamped or ordered by chance, so a diff is an engineering change.
    assert _report().to_html() == _report().to_html()
    assert _report().to_text() == _report().to_text()


def test_rendering_makes_no_network_calls(monkeypatch):
    def _forbidden(*args, **kwargs):
        raise AssertionError("report rendering attempted a network call")

    monkeypatch.setattr(socket, "socket", _forbidden)
    monkeypatch.setattr(socket, "create_connection", _forbidden)
    report = _report()
    assert report.to_html()
    assert report.to_text()
    assert report.to_record()


# -- calc record -----------------------------------------------------------


def test_calc_record_round_trips():
    report = _report()
    record = report.to_record()
    assert record["schema_version"] == CALC_RECORD_SCHEMA_VERSION
    assert report_from_record(record) == report


def test_calc_record_round_trips_the_uncertainty_annotation():
    from anvilate.uncertainty import MarginUncertainty, Sensitivity

    annotated = CalculationReport(
        title="t",
        sections=(
            ReportSection(
                entry=ScorecardEntry.from_safety_factor(
                    "tension", computed=1.7, required=1.5
                ).model_copy(
                    update={
                        "uncertainty": MarginUncertainty(
                            samples=5000,
                            seed=2,
                            required=1.5,
                            mean=1.7,
                            std=0.3,
                            shortfall_probability=0.21,
                            lower=1.3,
                            upper=2.2,
                            coverage=0.9,
                            sensitivities=(Sensitivity(name="load", variance_share=0.87),),
                        )
                    }
                ),
            ),
        ),
    )
    restored = report_from_record(annotated.to_record())
    assert restored == annotated
    assert restored.sections[0].entry.is_fragile()


def test_calc_record_carries_full_precision_not_display_precision():
    report = CalculationReport(
        title="t",
        sections=(
            ReportSection(
                entry=ScorecardEntry.from_safety_factor("bearing", computed=1.234567, required=1.5),
                derivation=Derivation(
                    symbolic="σ = F / A",
                    inputs=(
                        SymbolValue(
                            symbol="F",
                            description="load",
                            value=Quantity(magnitude=1234.56789, unit="N"),
                        ),
                        SymbolValue(
                            symbol="A", description="area", value=Quantity.parse("100 mm^2")
                        ),
                    ),
                    result=SymbolValue(
                        symbol="σ",
                        description="bearing stress",
                        value=Quantity(magnitude=12.3456789, unit="MPa"),
                    ),
                    citation="Shigley, Eq. 3-1",
                ),
            ),
        ),
    )
    record = report.to_record()
    section = record["report"]["sections"][0]
    # The rendered page rounds; the record an external verifier recomputes from
    # keeps every digit.
    assert section["derivation"]["inputs"][0]["value"]["magnitude"] == 1234.56789
    assert section["derivation"]["result"]["value"]["magnitude"] == 12.3456789
    assert section["entry"]["safety_factor"] == 1.234567
    assert "1234.6 N" in report.to_text()


def test_calc_record_rejects_an_unreadable_schema_major():
    record = _report().to_record()
    record["schema_version"] = "99.0"
    with pytest.raises(ValueError, match="not readable by this build"):
        report_from_record(record)


def test_calc_record_requires_a_schema_version():
    with pytest.raises(ValueError, match="no schema_version"):
        report_from_record({"report": {}})


# -- checks that declare their own work ------------------------------------


def test_pack_checks_carry_their_derivation_to_the_report():
    from anvilate.packs.structural import LiftingLug, screen_lifting_lug

    lug = LiftingLug(
        name="padeye",
        width=Quantity.parse("80 mm"),
        hole_diameter=Quantity.parse("25 mm"),
        thickness=Quantity.parse("12 mm"),
        load=Quantity.parse("50 kN"),
        material="ASTM-A36",
    )
    entries = screen_lifting_lug(lug, required_safety_factor=2.0).entries
    # A section built from nothing but the entry renders the check's own work.
    report = CalculationReport(
        title="padeye",
        unit_system=UnitSystem.SI,
        sections=tuple(ReportSection(entry=entry) for entry in entries),
    )
    assert report.derivation_coverage() == (2, 2)
    text = report.to_text()
    assert "σ_p = P / (d · t)" in text
    assert "σ_p = 50.0 kN / (25.00 mm · 12.00 mm)" in text
    assert "σ_p = 166.7 MPa" in text


def test_column_derivation_names_the_regime_that_actually_governed():
    from anvilate.analysis import CrossSection
    from anvilate.packs.structural import ColumnMember, screen_column_member

    section = CrossSection.rectangular(
        width=Quantity.parse("50 mm"), height=Quantity.parse("50 mm")
    )

    def screen(length: str):
        member = ColumnMember(
            name="post",
            section=section,
            length=Quantity.parse(length),
            axial_load=Quantity.parse("40 kN"),
            material="ASTM-A36",
        )
        return screen_column_member(member, required_safety_factor=2.0).entries[0]

    slender = screen("3000 mm")
    # A slender column is on the AISC E3 elastic branch, F_cr = 0.877*F_e: the yield
    # strength is what decides WHICH branch, and does not appear in the branch itself.
    assert "AISC E3 elastic" in slender.name
    assert slender.derivation.symbolic == "F_cr = 0.877 * F_e"
    assert "F_y" not in slender.derivation.substituted()

    stocky = screen("500 mm")
    # A stocky one is on the inelastic branch, and there the yield strength is in the
    # formula twice — as the exponent's numerator and as the multiplier.
    assert "AISC E3 inelastic" in stocky.name
    assert stocky.derivation.symbolic == "F_cr = 0.658 ** (F_y / F_e) * F_y"
    assert any(item.symbol == "F_y" for item in stocky.derivation.inputs)


def test_mathematical_constants_are_not_missing_inputs():
    # π is not a value the caller supplies, so a formula naming it is still fully
    # worked; a superscript exponents the symbol rather than renaming it, and the
    # substituted value is bracketed so the exponent still applies to all of it.
    derivation = Derivation(
        symbolic="σ_cr = π² · E / λ²",
        inputs=(
            SymbolValue(symbol="E", description="elastic modulus", value=Quantity.parse("200 GPa")),
            SymbolValue(symbol="λ", description="slenderness ratio", value=207.846),
        ),
        result=SymbolValue(
            symbol="σ_cr", description="critical stress", value=Quantity.parse("45.7 MPa")
        ),
        citation="Shigley, Eq. 4-43",
    )
    assert derivation.unresolved_symbols() == ()
    assert derivation.substituted() == "σ_cr = π² · 200.0 GPa / (207.846)²"


def test_multi_character_symbol_is_reported_whole_when_undeclared():
    derivation = Derivation(
        symbolic="B_n = 0.85 · f′c · A₁",
        inputs=(
            SymbolValue(symbol="A₁", description="bearing area", value=Quantity.parse("1 mm^2")),
        ),
        result=SymbolValue(
            symbol="B_n", description="bearing strength", value=Quantity.parse("1 N")
        ),
        citation="ACI 318 §22.8.3",
    )
    # The undeclared symbol is named as itself, not split into "f" and "c".
    assert derivation.unresolved_symbols() == ("f′c",)


def test_exponent_brackets_the_substituted_value():
    # d² with d = 16 mm must render as "(16.00 mm)²" — "16.00 mm²" would read as an
    # area, which is a different quantity entirely.
    derivation = Derivation(
        symbolic="A = π · d² / 4",
        inputs=(
            SymbolValue(symbol="d", description="bolt diameter", value=Quantity.parse("16 mm")),
        ),
        result=SymbolValue(
            symbol="A", description="bolt shank area", value=Quantity.parse("201 mm^2")
        ),
        citation="geometry",
    )
    assert derivation.substituted() == "A = π · (16.00 mm)² / 4"


def test_beam_bending_derivation_names_the_load_case_behind_the_moment():
    from anvilate.analysis import CrossSection
    from anvilate.packs.structural import BeamMember, LoadType, Support, screen_beam_member

    member = BeamMember(
        name="joist",
        section=CrossSection.rectangular(
            width=Quantity.parse("100 mm"), height=Quantity.parse("150 mm")
        ),
        length=Quantity.parse("4 m"),
        support=Support.SIMPLY_SUPPORTED,
        load_type=LoadType.DISTRIBUTED,
        load=Quantity.parse("5 kN/m"),
        material="ASTM-A36",
    )
    bending = screen_beam_member(member, required_safety_factor=1.5).entries[0]
    derivation = bending.derivation
    # The flexure formula is the same for every support and load case; the moment
    # is the value that case produced, and it says which case that was.
    assert derivation.symbolic == "σ_b = M · c / I"
    assert derivation.unresolved_symbols() == ()
    moment = next(item for item in derivation.inputs if item.symbol == "M")
    assert "simply-supported" in moment.description
    assert "simply_supported" not in moment.description
    assert "distributed" in moment.description
    assert derivation.substituted() == "σ_b = 10.00 kN·m · 75.00 mm / 28125000.00 mm⁴"


def test_beam_deflection_derivation_only_where_a_closed_form_exists():
    from anvilate.analysis import CrossSection
    from anvilate.packs.structural import BeamMember, LoadType, Support, screen_beam_member

    section = CrossSection.rectangular(
        width=Quantity.parse("100 mm"), height=Quantity.parse("150 mm")
    )

    def deflection_entry(**overrides):
        fields = {
            "name": "b",
            "section": section,
            "length": Quantity.parse("4 m"),
            "support": Support.SIMPLY_SUPPORTED,
            "load_type": LoadType.DISTRIBUTED,
            "load": Quantity.parse("5 kN/m"),
            "material": "ASTM-A36",
            "deflection_limit": Quantity.parse("20 mm"),
        }
        member = BeamMember(**{**fields, **overrides})
        card = screen_beam_member(member, required_safety_factor=1.5)
        return next(e for e in card.entries if "deflection" in e.name)

    standard = deflection_entry()
    # The standard full-span case states the formula a reviewer can follow.
    assert standard.derivation.symbolic == "δ = 5·w·L⁴/(384·E·I)"
    assert standard.derivation.unresolved_symbols() == ()
    assert "2.96 mm" in standard.derivation.lines(system=UnitSystem.SI)[2]

    # An offset point load has a closed form of its own, and it names the offset — which
    # is why the symbols moved onto the case: the pack's old fixed F/L/E/I set left an `a`
    # standing where a number belongs, and the report refused to show it as worked.
    offset = deflection_entry(
        load_type=LoadType.POINT,
        load=Quantity.parse("10 kN"),
        load_position=Quantity.parse("1 m"),
    )
    assert offset.derivation.symbolic == "δ = F·b·√((L² − b²)³)/(9·√3·L·E·I)"
    assert offset.derivation.unresolved_symbols() == ()

    # A partial patch does not. Its peak is the elastic curve evaluated at a solved
    # position, and the entry says so rather than saying nothing.
    patch = deflection_entry(
        load_type=LoadType.DISTRIBUTED,
        load=Quantity.parse("5 kN/m"),
        loaded_length=Quantity.parse("1.5 m"),
    )
    assert patch.derivation is None
    assert patch.underived.kind is DerivationAbsence.NUMERIC_RESULT
    assert "slope vanishes" in patch.underived.reason


def test_cover_plate_derivation_only_for_the_closed_form_cases():
    from anvilate.packs.industrial import CoverPlate, PlateEdge, screen_cover_plate

    def bending(**overrides):
        fields = {
            "name": "manway",
            "diameter": Quantity.parse("500 mm"),
            "thickness": Quantity.parse("12 mm"),
            "pressure": Quantity.parse("0.4 MPa"),
            "material": "ASTM-A36",
            "edge": PlateEdge.CLAMPED,
        }
        card = screen_cover_plate(CoverPlate(**{**fields, **overrides}), required_safety_factor=1.5)
        return card.entries[0]

    clamped = bending().derivation
    assert clamped.symbolic == "σ = 3·q·R²/(4·t²)"
    assert clamped.substituted() == "σ = 3·0.400 MPa·(250.00 mm)²/(4·(12.00 mm)²)"

    # The simply-supported form carries Poisson's ratio, so it declares it.
    supported = bending(edge=PlateEdge.SIMPLY_SUPPORTED).derivation
    assert "ν" in supported.symbolic
    assert any(item.symbol == "ν" for item in supported.inputs)
    assert supported.unresolved_symbols() == ()

    # A CLAMPED rectangle is a closed form too — two coefficients read out of Roark
    # Table 11.4 — and the pack rendered it as a bare table for as long as the symbols
    # were assembled here from a fixed q/R/t set that only a round cover fits.
    rectangular = bending(
        diameter=None, length=Quantity.parse("600 mm"), width=Quantity.parse("400 mm")
    )
    assert rectangular.derivation.symbolic == "σ = β·q·b²/t²"
    assert rectangular.derivation.unresolved_symbols() == ()
    coefficient = next(item for item in rectangular.derivation.inputs if item.symbol == "β")
    assert "Table 11.4" in coefficient.description

    # A simply-supported rectangle sums a Navier series, so there is no one-line formula
    # for its stress. What the entry decides is still a quotient, and it shows that — with
    # the series named in the gloss, which is the part that is not arithmetic.
    navier = bending(
        diameter=None,
        length=Quantity.parse("600 mm"),
        width=Quantity.parse("400 mm"),
        edge=PlateEdge.SIMPLY_SUPPORTED,
    )
    assert navier.derivation.symbolic == "n = σ_allow/σ"
    assert navier.derivation.unresolved_symbols() == ()
    stress_symbol = next(item for item in navier.derivation.inputs if item.symbol == "σ")
    assert "double sine series" in stress_symbol.description

    # The flatness half is worked wherever the bending half is. It rendered its limit
    # with nothing behind it on every cover, including the ones whose centre deflection
    # is a single line.
    flat = screen_cover_plate(
        CoverPlate(
            name="manway",
            diameter=Quantity.parse("500 mm"),
            thickness=Quantity.parse("12 mm"),
            pressure=Quantity.parse("0.4 MPa"),
            material="ASTM-A36",
            edge=PlateEdge.CLAMPED,
            deflection_limit=Quantity.parse("2 mm"),
        ),
        required_safety_factor=1.5,
    )
    flatness = next(entry for entry in flat.entries if "flatness" in entry.name)
    assert flatness.derivation.symbolic == "w = q·R⁴/(64·D)"
    assert flatness.derivation.unresolved_symbols() == ()


def test_the_calc_record_is_strict_json_even_with_an_infinite_safety_factor():
    # to_record exists so another firm's QA script can re-verify the numbers. Python's json
    # writes Infinity and NaN as bare tokens that are not in the JSON grammar, so a
    # JavaScript, Go, or schema-validating reader rejects the file. It is reachable through
    # an ordinary PASSING check: an EN 1993-1-9 weld range below the cutoff does no damage,
    # so its safety factor is genuinely infinite.
    from anvilate.analysis import weld_fatigue_scorecard

    entry = weld_fatigue_scorecard(
        "weld fatigue",
        applied_cycles=[1.0e6],
        stress_ranges=[Quantity.parse("10 MPa")],
        detail_category=Quantity.parse("90 MPa"),
    )
    assert entry.status is CheckStatus.PASS
    assert entry.safety_factor == float("inf")

    base = _report()
    report = base.model_copy(
        update={"sections": (base.sections[0].model_copy(update={"entry": entry}),)}
    )
    text = json.dumps(report.to_record())
    assert "Infinity" not in text and "NaN" not in text

    # A strict reader (the JSON grammar has no constants beyond true/false/null) round-trips.
    def _reject(token):
        raise AssertionError(f"strict JSON reader rejects the bare token {token}")

    reloaded = json.loads(text, parse_constant=_reject)
    # The non-finite value is spelled as a token, not dropped. Nulling it lost the value:
    # `SymbolValue.value` is `Quantity | float` and `Quantity.magnitude` is `float`, so a
    # nulled record failed this build's own loader — the archived evidence for exactly the
    # strongest-passing checks was unrecoverable.
    assert reloaded["report"]["sections"][0]["entry"]["safety_factor"] == "__nonfinite:inf__"
    assert reloaded["report"]["sections"][0]["entry"]["status"] == "pass"
    assert "inf" in reloaded["report"]["sections"][0]["entry"]["detail"]

    # And it round-trips: the loaded report is the report that was written.
    restored = report_from_record(json.loads(text, parse_constant=_reject))
    assert restored.sections[0].entry.safety_factor == float("inf")
    assert restored.to_text() == report.to_text()

    # A finite record is untouched: full computed precision, not display precision.
    plain = json.loads(json.dumps(_report().to_record()), parse_constant=_reject)
    assert plain["report"]["sections"][0]["entry"]["safety_factor"] == pytest.approx(1.85, abs=0.01)


def test_a_record_carrying_an_infinite_derivation_value_reloads():
    # The nulling this replaced was undetectable on a safety factor alone (declared
    # `float | None`); it only bit on a Derivation, whose `value` has no None member.
    from anvilate.derivation import Derivation, SymbolValue

    derivation = Derivation(
        symbolic="n = N_R / N_E",
        inputs=(
            SymbolValue(symbol="N_R", description="cycles to failure", value=float("inf")),
            SymbolValue(symbol="N_E", description="applied cycles", value=2.0e6),
        ),
        result=SymbolValue(symbol="n", description="fatigue safety factor", value=float("inf")),
        citation="EN 1993-1-9",
    )
    entry = ScorecardEntry.from_safety_factor(
        "weld fatigue", computed=float("inf"), required=1.0
    ).model_copy(update={"derivation": derivation})
    base = _report()
    report = base.model_copy(
        update={"sections": (base.sections[0].model_copy(update={"entry": entry}),)}
    )
    record = json.loads(json.dumps(report.to_record()))
    restored = report_from_record(record)
    assert restored.sections[0].entry.derivation is not None
    assert restored.sections[0].entry.derivation.result.value == float("inf")
    assert restored.to_text() == report.to_text()


def test_the_governing_row_is_marked_by_position_not_by_name():
    # Two checks can share a name in a real submittal — the same detail screened at two
    # locations. Marking the governing row by name bolded both, presenting a PASSING row
    # as the controlling check of a FAILING card.
    failing = ScorecardEntry.from_safety_factor("bolt shear", computed=0.5, required=1.5)
    passing = ScorecardEntry.from_safety_factor("bolt shear", computed=4.0, required=1.5)
    report = CalculationReport(
        title="Duplicate names",
        sections=(ReportSection(entry=failing), ReportSection(entry=passing)),
    )
    assert report.status is CheckStatus.FAIL
    governing_rows = [
        line for line in report.to_html().splitlines() if 'tr class="governing"' in line
    ]
    assert len(governing_rows) == 1
    assert "FAIL" in governing_rows[0] and "0.50" in governing_rows[0]


# --- MathML typesetting -------------------------------------------------------------------


@pytest.mark.parametrize(
    ("formula", "expected"),
    [
        ("σ_b = M · c / I", "<mfrac>"),
        ("σ_vm = √(σ_t² + 3 · τ²)", "<msqrt>"),
        ("F_cr = 0.658 ** (F_y / F_e) * F_y", "<msup>"),
        ("τ = P / (n · π · d² / 4)", "<msup>"),
        ("σ_b = M · c / I", "<msub><mi>σ</mi><mi>b</mi></msub>"),
    ],
)
def test_the_structure_a_reviewer_reads_is_in_the_markup(formula, expected):
    math = formula_to_mathml(formula)
    assert math is not None
    assert expected in math


def test_the_emitted_element_is_well_formed_and_self_contained():
    math = formula_to_mathml("σ_b = M · c / I")
    assert math is not None
    ET.fromstring(math)  # valid XML, or a browser will not render it
    # No script, no stylesheet, no font, no fetch. MathML is laid out by the browser, which
    # is the reason it was chosen over MathJax: the report stays one air-gapped file.
    assert "script" not in math and "http" not in math.replace(
        "http://www.w3.org/1998/Math/MathML", ""
    )


@pytest.mark.parametrize(
    "formula",
    [
        "σ = ∑ F_i / A",  # a symbol outside the grammar
        "a = b = c",  # two equals signs
        "σ = M · / I",  # an operator with nothing to its right
        "σ = (M · c / I",  # unbalanced
        "σ = ",  # an empty side
    ],
)
def test_a_formula_outside_the_grammar_is_declined_not_guessed(formula):
    assert formula_to_mathml(formula) is None


def test_the_render_truth_tolerance_reads_the_exponents_in_its_own_line():
    """A flat 1% is not "the inputs' own rounding", and a cubed input proves it.

    A 4 mm spring wire prints as `0.157 in` — three significant figures — and cubed that is
    a 1.1% error before anything else in the line rounds. The gate reported it as a
    mismatch, which is the gate being wrong about a line that is right. The slack is read
    off the line now: each printed decimal contributes half its last place, and an exponent
    multiplies that contribution.

    Both directions matter. A linear line must NOT get looser, or a real defect walks
    through the widening this fixes.
    """
    from render_truth import Reading, _rounding_slack, disagrees

    cubed = "τ = 1.2525·8·0.0270 kip·0.945 in/(π·(0.157 in)³)"
    linear = "n = 124.0 MPa / 100.0 MPa"
    assert _rounding_slack(cubed) > 0.011
    assert _rounding_slack(linear) < 0.001

    # The line above, right, is accepted; the same line 3% out is still a finding.
    assert not disagrees(Reading(cubed, value=21.03, expected=20.8))
    assert disagrees(Reading(cubed, value=21.42, expected=20.8))
    # And the linear line keeps the 1% floor rather than the slack it computes.
    assert not disagrees(Reading(linear, value=1.245, expected=1.24))
    assert disagrees(Reading(linear, value=1.26, expected=1.24))

    # A whole-number coefficient has no last place and must contribute nothing, or every
    # formula with an 8 in it gets slack it has not earned.
    assert _rounding_slack("y = 8·3·2") == 0.0

    # And a DECIMAL coefficient contributes nothing either, which is the correction the
    # first draft of this needed. A load factor is exact — the code states 1.4, it is not a
    # measurement rounded to two figures — and reading it as rounded handed the ASCE
    # combination line 37% of tolerance off nothing but its own factors. What separates
    # them is the unit: a printed quantity carries one and a coefficient does not.
    assert _rounding_slack("U = 1.4 \u00b7 60 + 1.3 \u00b7 180 + 1.0 \u00b7 30") == 0.0
    assert _rounding_slack("k_a = min(1, 4.51\u00b7655^-0.265)") == 0.0
    assert _rounding_slack("\u03c3 = 3\u00b7(3 + 0.3)\u00b70.0500 MPa") > 0.0

    # An exponent on a parenthesised GROUP stands on everything inside it, not on the first
    # number in it. A bearing life cubes a ratio of two printed loads, and reading only the
    # numerator's rounding under-counted the doubt by the denominator's share: the line below
    # evaluates to 2,808 h under a printed 2,778 h, 1.1% apart, and the old model gave it the
    # 1% floor and called a rounding artifact a defect.
    ratio = "L10h = 10^6 / (60 \u00b7 86.4198) \u00b7 (3.15 kip / 1.29 kip)^3"
    assert _rounding_slack(ratio) == pytest.approx(3 * (0.005 / 3.15 + 0.005 / 1.29), rel=1e-9)
    assert not disagrees(Reading(ratio, value=2808.01, expected=2778.21))
    # Still a finding when the line is further out than its own figures can explain.
    assert disagrees(Reading(ratio, value=2900.0, expected=2778.21))


def test_spoken_leaves_the_choice_of_separator_to_the_caller():
    """`fixed_pinned` is a compound adjective; `yield_strength` is a noun phrase.

    Which separator is right is a fact about the sentence and not about the string, so
    :func:`~anvilate.units.spoken` takes it and has no default. A single mechanical rule
    would have written either "fixed pinned beam" or "specification-minimum", and both read
    as a machine trying to speak.
    """
    from anvilate.units import spoken

    assert spoken("fixed_pinned", joined_by="-") == "fixed-pinned"
    assert spoken("as_forged", joined_by="-") == "as-forged"
    assert spoken("yield_strength", joined_by=" ") == "yield strength"
    assert spoken("specification_minimum", joined_by=" ") == "specification minimum"
    # A value with nothing to join comes back unchanged rather than being decorated.
    assert spoken("typical", joined_by=" ") == "typical"


def test_scientific_notation_is_one_number_and_not_an_addition():
    """`1.74e+09` used to typeset as "1.74e, plus 09" — and the round trip could not see it.

    A bearing's rating life prints its required revolutions in scientific notation. The
    tokenizer read `1.74e` as a number, `+` as an operator and `09` as another number, so
    the report showed a fraction divided by 1.74e with 09 added to it: a formula in a
    submittal document saying something the check did not. The parse tree wrote back out as
    exactly the string it came from, so the round-trip guard passed it — it took rendering
    the page and looking at it to find, which is why the sweep in conftest.py now checks for
    a number token carrying a letter.
    """
    math = formula_to_mathml("U = x/1.74e+09")
    assert math is not None
    assert "<mn>1.74e</mn>" not in math
    assert "<mo>+</mo>" not in math
    # And it reads as what it means: 1.74 × 10⁹, with the leading zero of the exponent gone.
    assert "<mn>1.74</mn><mo>\u00d7</mo><msup><mn>10</mn><mrow><mn>9</mn></mrow></msup>" in math

    negative = formula_to_mathml("x = 2.5e-3\u00b7y")
    assert negative is not None and "<mn>\u22123</mn>" in negative

    # A trailing `e` with no exponent behind it is not scientific notation and is left alone.
    plain = formula_to_mathml("z = 2e\u00b7x")
    assert plain is not None and "<mn>2e</mn>" in plain


def test_a_caret_exponent_and_a_word_operator_typeset():
    """Two spellings the grammar did not take, both of them the point of their formula.

    `(P_crd/P_y)^0.6` is the Direct Strength Method's distortional curve and
    `F_c^(1/3)·F_e^(2/3)` the aluminium weld-affected blend; `min(1, 4.51·S_u^-0.265)` is
    the Marin surface factor. Sixteen lines across those three families were declined and
    rendered as plain text in a submittal document, and the sample-based gate could not see
    any of them.

    A caret is NOT normalised to `**`: the round trip compares the tree written back out
    against the author's own string, so the spelling has to survive.
    """
    from xml.etree import ElementTree as ET

    for formula in (
        "P_nd = (1 \u2212 0.25\u00b7(P_crd/P_y)^0.6)\u00b7(P_crd/P_y)^0.6\u00b7P_y",
        "F_rc = F_c^(1/3)\u00b7F_e^(2/3)",
        "k_a = min(1, 4.51\u00b7655^-0.265)",
        "x = max(a, b, c)",
    ):
        math = formula_to_mathml(formula)
        assert math is not None, formula
        ET.fromstring(math)

    # `min` is an upright operator, not the product of three italic symbols.
    assert 'mathvariant="normal"' in (formula_to_mathml("k_a = min(1, x)") or "")
    # And a name that merely starts with those letters is still a name.
    assert "mathvariant" not in (formula_to_mathml("y = minimum\u00b7x") or "")


def test_a_unit_with_a_fractional_exponent_typesets_and_round_trips():
    """`MPa\u2070\u22c5\u2075` — the AGMA elastic coefficient C_p is in \u221aMPa.

    The superscript run used to stop at the decimal point, the dot operator matched nothing
    in the grammar, and the whole derivation fell back to a line of plain text in the
    report. Both halves are pinned: the exponent reaches MathML as 0.5, and a run that is
    not a number is still declined rather than typeset as `.` or `0..5`.
    """
    from xml.etree import ElementTree as ET

    math = formula_to_mathml("C_p = 190.27 MPa\u2070\u22c5\u2075")
    assert math is not None
    ET.fromstring(math)
    assert "0.5" in math

    assert formula_to_mathml("C_p = 190.27 MPa\u22c5") is None
    assert formula_to_mathml("C_p = 190.27 MPa\u2070\u22c5\u2075\u22c5\u2075") is None
    # The whole-number case is untouched.
    assert formula_to_mathml("A = d\u00b2") is not None


def test_the_round_trip_guard_is_what_stops_a_wrong_rendering(monkeypatch):
    """Attack the guard: make the parse tree write back out as something else.

    The grammar check alone would not catch a parser that builds a *valid* tree of the
    wrong shape — a precedence bug reads `a / b · c` as `a / (b · c)` and emits a
    perfectly well-formed fraction of a formula the check never cited. The round trip is
    the only thing standing between that and a sealed document, so it is asserted to be
    load-bearing rather than assumed to be.
    """
    import anvilate.report.mathml as mathml_module

    assert formula_to_mathml("σ_b = M · c / I") is not None
    monkeypatch.setattr(mathml_module, "_unparse", lambda node: "something else entirely")
    assert formula_to_mathml("σ_b = M · c / I") is None


def test_a_declined_formula_falls_back_to_the_plain_text_line():
    # The report stays readable when the renderer declines, and the fallback carries the
    # derivation's own text. Note the two lines are decided independently: the symbolic
    # line here is outside the grammar, while the substituted line — where ∑F has become a
    # number — typesets normally.
    derivation = Derivation(
        symbolic="σ = ∑F / A",
        inputs=(
            SymbolValue(symbol="∑F", description="summed force", value=Quantity.parse("1 kN")),
            SymbolValue(symbol="A", description="area", value=Quantity.parse("10 mm**2")),
        ),
        result=SymbolValue(symbol="σ", description="stress", value=Quantity.parse("100 MPa")),
        citation="a source",
    )
    section = ReportSection(
        entry=ScorecardEntry.from_safety_factor("odd formula", computed=2.0, required=1.5),
        derivation=derivation,
    )
    assert section.is_worked, "the fallback under test is the renderer's, not the report's"
    html = CalculationReport(
        title="t", project="p", date="2026-08-25", sections=(section,)
    ).to_html()
    assert "<p>σ = ∑F / A</p>" in html


def test_a_unit_stays_with_its_number_across_a_division():
    """The precedence bug the round trip cannot see, pinned.

    A substituted line puts a value beside its unit with no operator. At the same
    precedence as division, "1.00 kN / 10.00 mm²" reads left to right as
    "(1.00 kN / 10.00) · mm²" — a stress drawn as a force over a number, times an area —
    and it writes back out as the identical string, so the round trip passes it. The
    numerator and denominator are asserted here by content, not by the emitted element
    count, because the failing rendering had the right number of elements.
    """
    math = formula_to_mathml("σ = 1.00 kN / 10.00 mm²")
    assert math is not None
    fraction = ET.fromstring(math).find("{http://www.w3.org/1998/Math/MathML}mfrac")
    assert fraction is not None
    numerator, denominator = list(fraction)
    assert "".join(numerator.itertext()) == "1.00kN"
    assert "".join(denominator.itertext()) == "10.00mm2"


def test_the_calculation_report_pages_rendered_block_is_the_reports_own():
    """`docs/calculation-reports.md` shows a rendered check, and nothing opened the page.

    The block is the page's whole claim — that a report shows the formula, the numbers
    put into it, the answer and the clause — so it is compared against the text the
    page's own worked block renders, line for line rather than by spot-checking numbers.
    """
    import re
    from pathlib import Path

    from anvilate.packs.structural import LiftingLug, screen_lifting_lug

    page = (Path(__file__).resolve().parent.parent / "docs" / "calculation-reports.md").read_text()

    lug = LiftingLug(
        name="padeye",
        width=Quantity.parse("80 mm"),
        hole_diameter=Quantity.parse("25 mm"),
        thickness=Quantity.parse("12 mm"),
        load=Quantity.parse("50 kN"),
        material="ASTM-A36",
    )
    card = screen_lifting_lug(lug, required_safety_factor=2.0)
    report = CalculationReport(
        title="Lifting padeye — screening calculations",
        project="Shop crane padeye, 50 kN",
        date="2026-07-27",
        unit_system=UnitSystem.SI,
        standards=("ASME BTH-1 — Design of Below-the-Hook Lifting Devices",),
        assumptions=(Provenanced.stated("Static lift; no impact or side-load factor applied."),),
        sections=tuple(ReportSection(entry=entry) for entry in card.entries),
    )

    shown = re.search(r"```\n(FAIL  padeye pin bearing\n(?:.|\n)*?)```", page)
    assert shown is not None, "the rendered check in docs/calculation-reports.md has moved"
    text = report.to_text()
    start = text.index("FAIL  padeye pin bearing")
    rendered = text[start : text.index("\n\n", start)]
    # Equality, not containment: a page that drops the trailing citation line, or the
    # repair hint, is still a substring of the rendering and is no longer the rendering.
    assert shown.group(1).rstrip("\n") == rendered

    # The unit-system argument the page makes in prose: the substituted line has to
    # evaluate to the result printed under it, which is why moments are in N·mm.
    line = re.search(
        r"`([\d.]+) N·mm · ([\d.]+) mm / ([\d.]+) mm⁴ = ([\d.]+) MPa`",
        page,
    )
    assert line is not None, "the page no longer shows the N·mm substituted line"
    moment, fibre, second_moment, stress = (float(g) for g in line.groups())
    assert moment * fibre / second_moment == pytest.approx(stress, abs=0.05)
    # And the same line in N·m, which is the mistake the sentence beside it describes.
    in_newton_metres = (moment / 1000.0) * fibre / second_moment
    assert stress / in_newton_metres == pytest.approx(1000.0, rel=1e-3)

    # The precision claim: 0.087 ksi displayed as 0.1 ksi is the percentage the page names.
    precision = re.search(
        r"a stress of ([\d.]+) ksi used to print as `([\d.]+) ksi`,\s+a (\d+)% error", page
    )
    assert precision is not None, "the page no longer states the small-value precision error"
    actual, displayed, claimed = precision.groups()
    error = 100.0 * abs(float(displayed) - float(actual)) / float(actual)
    assert error == pytest.approx(float(claimed), abs=0.5)
    # And the widening itself: that stress renders to a figure a reviewer can check
    # against, not to the one-decimal form the sentence describes as the old behavior.
    shown = render(Quantity.parse("0.6 MPa"), unit="ksi", pretty=True)
    assert float(shown.split()[0]) == pytest.approx(float(actual), abs=5e-4)


def test_the_report_declares_its_own_surface_rather_than_inheriting_the_viewers():
    """A sealed document sets its ground and its ink together, in whichever scheme it renders.

    Found by rendering a report and looking at it: the stylesheet set a text colour and
    no background, so in a dark-mode browser the whole document came out near-black on
    near-black. Both schemes now come from one token set, and each defines its ground and
    its ink as a pair, so neither can inherit the viewer's half of the pair.
    """
    import re

    html = _report().to_html()
    style = re.search(r"<style>(.*?)</style>", html, re.DOTALL)
    assert style is not None, "the report no longer carries a stylesheet"
    sheet = style.group(1)
    root = re.search(r"(?m)^:root \{(.*?)\}", sheet, re.DOTALL)
    assert root is not None and "color-scheme: light dark" in root.group(1)
    # On the root, not merely on the body: the canvas outside a max-width column is the
    # root's, so a background set only on `body` paints onto whatever the viewer's theme
    # puts behind it.
    assert re.search(r"(?m)^html \{[^}]*background: var\(--ground\)", sheet)
    assert re.search(r"(?m)^body \{[^}]*color: var\(--ink\)", sheet, re.DOTALL)
    for theme in ("light", "dark"):
        tokens = _theme_tokens(theme)
        ratio = _contrast(tokens["ink"], tokens["ground"])
        assert ratio >= 7.0, f"{theme}: ink on ground is only {ratio:.2f}:1"


def _annotated_report(**overrides):
    from anvilate.uncertainty import MarginUncertainty, Sensitivity

    fields = {
        "samples": 4096,
        "seed": 7,
        "required": 2.0,
        "mean": 2.4,
        "std": 0.2,
        "shortfall_probability": 0.031,
        "lower": 2.0,
        "upper": 2.8,
        "coverage": 0.9,
        "sensitivities": (Sensitivity(name="load", variance_share=1.0),),
        **overrides,
    }
    return CalculationReport(
        title="Annotated",
        sections=(
            ReportSection(
                entry=ScorecardEntry.from_safety_factor(
                    "tension", computed=2.4, required=2.0
                ).model_copy(update={"uncertainty": MarginUncertainty(**fields)}),
            ),
        ),
    )


def test_no_rendering_shows_a_probability_without_its_method_and_screening_label():
    """`uncertainty-quantification`'s "Method visible" scenario, held to both renderings.

    The requirement is that an annotation names the sampling method, the sample count and
    the screening label — "never a bare probability presented as a certified reliability
    figure". Both renderings printed the probability and the sample count and dropped the
    other two, while `MarginUncertainty` had carried `method` and `citation` all along with
    nothing consuming either. The sole place a reviewer meets the number is the document
    they sign.
    """
    report = _annotated_report()
    unc = report.sections[0].entry.uncertainty
    assert unc is not None
    for rendering in (report.to_text(), report.to_html()):
        assert "3.1%" in rendering, "the probability is not being rendered at all"
        assert unc.method in rendering
        assert "4096 samples" in rendering
        assert unc.citation in rendering


def test_the_label_a_rendering_shows_is_the_annotations_own():
    """A hardcoded "Monte Carlo, screening only" line passes the test above and becomes a lie
    the moment a second method exists — which is exactly what the requirement anticipates
    when it says FORM/SORM-class methods plug into the same contract. So the values are
    replaced with sentinels no source file contains and the renderings have to show those.

    `method` is a single-valued `Literal` today, so a sentinel cannot be constructed through
    the constructor; `model_construct` is pydantic's documented bypass and is the honest way
    to stand in for the second method that does not exist yet.
    """
    from anvilate.uncertainty import MarginUncertainty

    report = _annotated_report(citation="SENTINEL LABEL TEXT")
    entry = report.sections[0].entry
    annotated = MarginUncertainty.model_construct(
        **{**entry.uncertainty.__dict__, "method": "sentinel_method"}
    )
    report = CalculationReport(
        title=report.title,
        sections=(ReportSection(entry=entry.model_copy(update={"uncertainty": annotated})),),
    )
    for rendering in (report.to_text(), report.to_html()):
        assert "sentinel_method" in rendering
        assert "SENTINEL LABEL TEXT" in rendering
        assert "monte_carlo" not in rendering


def test_the_calc_record_carries_the_method_and_the_label_too():
    """An external verifier reads the record, not the rendering — the requirement's
    "sufficient to re-verify every number without parsing the rendered document"."""
    record = _annotated_report().to_record()
    annotation = record["report"]["sections"][0]["entry"]["uncertainty"]
    assert annotation["method"] == "monte_carlo"
    assert "Screening only" in annotation["citation"]


def test_an_assumption_shows_who_put_it_there():
    """`calculation-report`'s "assumptions and defaults in force (with origin tags)".

    The field was `tuple[str, ...]` while the model's own docstring said "with their
    origin", so an assumption the engineer asserted and one the library supplied rendered
    as the same bullet in the document that gets signed. `Provenanced[str]` was already the
    exact type — value, origin, and a rationale a default cannot omit.
    """
    report = CalculationReport(
        title="Mixed basis",
        assumptions=(
            Provenanced.stated("Static lift; no impact factor."),
            Provenanced.resolved("Yield 250 MPa for ASTM A36."),
            Provenanced.default(
                "Required safety factor 2.0.", rationale="ASME BTH-1 Design Category B"
            ),
        ),
        sections=(
            ReportSection(
                entry=ScorecardEntry.from_safety_factor("tension", computed=3.0, required=2.0)
            ),
        ),
    )
    for rendering in (report.to_text(), report.to_html()):
        assert "Static lift; no impact factor. [engineer stated]" in rendering
        assert "Yield 250 MPa for ASTM A36. [resolved from bundled data]" in rendering
        # A default shows the reason it was chosen, which `Provenanced` already requires.
        assert (
            "Required safety factor 2.0. [library default: ASME BTH-1 Design Category B]"
            in rendering
        )
    # The three read differently, which is the whole point of the tag.
    assert len(set(report._assumption_lines())) == 3


def test_a_bare_string_assumption_is_refused_rather_than_tagged_with_a_guess():
    """Defaulting an untagged assumption to "engineer stated" would put a claim about
    provenance into a signed document on nobody's authority."""
    with pytest.raises(ValidationError, match="It is not filled in for"):
        CalculationReport(title="Untagged", assumptions=("no impact factor",))


def test_an_empty_assumptions_list_still_names_the_heading():
    """The tagging must not have reintroduced the vanishing-heading defect: a report whose
    author declared none and one whose author forgot the section were the same document."""
    # Standards are declared so that "none declared" can only have come from the
    # assumptions. The first draft left both empty, and dropping the assumptions filler
    # entirely still passed — the standards heading was answering for it.
    report = CalculationReport(title="Nothing declared", standards=("AISC 360-22",))
    for rendering in (report.to_text(), report.to_html()):
        assert "Assumptions" in rendering
        assert "none declared" in rendering
    assert report._assumption_lines() == ("none declared",)


def test_the_calculation_report_page_states_the_precision_the_record_actually_keeps():
    """`docs/calculation-reports.md` contrasts a displayed figure with a recorded one.

    "the page may show `1234.6 N` while the record holds `1234.56789`" is the whole
    argument for the calc record existing, and both halves of it were prose. Held here
    against the two mechanisms the sentence names: the display rounds, and the record
    carries what was computed.
    """
    import re
    from pathlib import Path

    page = (Path(__file__).resolve().parent.parent / "docs" / "calculation-reports.md").read_text()
    claim = re.search(r"`([\d.]+) N` while the record holds `([\d.]+)`", page)
    assert claim is not None, "the record-precision sentence on calculation-reports.md has moved"
    displayed, held = claim.groups()
    assert float(displayed) != float(held), "the sentence only says something if they differ"

    shown = SymbolValue(
        symbol="P", description="pin load", value=Quantity.parse(f"{held} N"), unit="N"
    )
    assert shown.rendered() == f"{displayed} N"

    report = CalculationReport(
        title="Pin bearing",
        project="Record precision",
        date="2026-07-27",
        unit_system=UnitSystem.SI,
        sections=(
            ReportSection(
                entry=ScorecardEntry.from_safety_factor("bearing", computed=1.2, required=1.0),
                inputs=(shown,),
            ),
        ),
    )
    recorded = json.dumps(report.to_record())
    assert held in recorded, "the record is meant to carry the value at full precision"
    assert f'"{displayed}"' not in recorded


def test_a_derivation_with_no_inputs_is_refused():
    """A derivation is the formula *with its values in it*.

    With no inputs, `substituted()` returns the symbolic form unchanged — the
    reconstruction this type exists to replace, rendered under the heading of a worked
    calculation. Nothing this library writes ever built one, which is what let it stand.
    """
    with pytest.raises(ValidationError, match="at least 1 item"):
        Derivation(
            symbolic="σ = M / S",
            inputs=(),
            result=SymbolValue(
                symbol="σ", description="bending stress", value=Quantity.parse("120 MPa")
            ),
            citation="AISC 360-22 §F2",
        )


def test_a_repair_hint_carries_where_its_number_came_from():
    """The packs write a real sentence into `RepairHint.provenance` — "lug thickness inverse
    (σ ∝ 1/t, so SF ∝ t)" — and no rendering showed it.

    It is the difference between a value that solves the check exactly and a direction taken
    from a monotonicity declaration, and this is the document a reviewer signs. A hint with no
    provenance renders exactly as it did, which the second half holds.
    """
    from anvilate.report import ReportSection

    solved = ScorecardEntry.from_safety_factor(
        "lug tension",
        computed=1.0,
        required=2.0,
        repair_hint=RepairHint(
            parameter="thickness",
            direction=Direction.INCREASE,
            corrective_value=16.0,
            unit="mm",
            provenance="lug thickness inverse (σ ∝ 1/t, so SF ∝ t)",
        ),
    )
    assert ReportSection(entry=solved).repair_line() == (
        # 16, not 16.01: this hint is built directly, so its value is an exact 16.0 and
        # `written_value` leaves an integral figure alone. A hint from `solved` carries the
        # margin nudge and steps.
        "repair: increase thickness to 16 mm — from the lug thickness inverse (σ ∝ 1/t, so SF ∝ t)"
    )

    bare = ScorecardEntry.from_safety_factor(
        "lug tension",
        computed=1.0,
        required=2.0,
        repair_hint=RepairHint.directional("thickness", direction=Direction.INCREASE),
    )
    assert ReportSection(entry=bare).repair_line() == "repair: increase thickness"

    # A check with no hint renders no line at all, in every surface that asks.
    assert (
        ReportSection(
            entry=ScorecardEntry.from_safety_factor("lug tension", computed=3.0, required=2.0)
        ).repair_line()
        == ""
    )


def test_a_negative_value_does_not_drop_a_formula_out_of_the_grammar():
    """A sign in front of a value, which the grammar had no rule for.

    Every substituted line carrying a negative number fell outside the grammar, so the
    report rendered it as plain text — and negatives are not exotic here: an uplift demand,
    a counteracting load combination and a sagging moment all produce one. The load
    combination that surfaced it evaluates to −29.2 under 0.9D + 1.0W.

    The round-trip guard is what makes this safe to add: a sign parsed into the wrong shape
    would write back out as a different string and the renderer would decline rather than
    typeset something the check did not say.
    """
    from xml.etree import ElementTree as ET

    from anvilate.report.mathml import formula_to_mathml

    for formula in (
        "U = 0.9 · 12 + 1.0 · -40",
        "U = -29.2",
        "M = -12.5 kN·m",
        "ΔT = +4.0 K",
    ):
        math = formula_to_mathml(formula)
        assert math is not None, formula
        ET.fromstring(math)

    # A minus BETWEEN two values is still a subtraction, not a sign — the round trip is
    # what proves the tree did not change shape.
    binary = formula_to_mathml("x = 3 - 2")
    assert binary is not None
    assert "<mn>3</mn><mo>-</mo><mn>2</mn>" in binary
    assert "<mo>-</mo><mn>29.2</mn>" in formula_to_mathml("U = -29.2")

    # And the grammar has not become permissive: what it declined before, it still
    # declines. A doubled operator in particular — the shape a careless sign rule admits.
    assert formula_to_mathml("x = 3 · · 4") is None
    assert formula_to_mathml("x = (3") is None
    assert formula_to_mathml("ΔV% = 100 · I") is None


def test_a_units_slash_is_not_a_stacked_fraction():
    """A slash inside a value belongs to its unit; a slash in the formula is a division.

    Found by rendering a report and looking at it. A substituted line whose values carry
    compound units — the pump duty's ρ·g·Q·H/η is four of them — parses left-associatively
    into four nested divisions, and typeset as four nested fractions it came out three font
    sizes down and unreadable. The arithmetic was right the whole time, which is why the
    render-truth gate could not see it: the numbers agreed and the page was illegible.

    The test is the nesting depth, because that is the thing that was wrong.
    """
    from anvilate.report.mathml import formula_to_mathml

    def depth(markup: str) -> int:
        deepest = current = index = 0
        while index < len(markup):
            if markup.startswith("<mfrac>", index):
                current += 1
                deepest = max(deepest, current)
                index += 7
            elif markup.startswith("</mfrac>", index):
                current -= 1
                index += 8
            else:
                index += 1
        return deepest

    pump = formula_to_mathml("P_s = 1000.00 kg/m³ · 9.81 m/s² · 50.00 L/s · 20.000 m / 0.7")
    assert pump is not None
    assert depth(pump) == 1, "the unit slashes are being stacked again"
    assert "<mo>/</mo>" in pump

    # A value with nothing but a unit slash is not a fraction at all.
    assert depth(formula_to_mathml("V_oz = 237.50 L/s")) == 0

    # The formula's own divisions are still stacked, and being unit-SHAPED is not enough:
    # in the symbolic line every operand is a name, so "H / η" would qualify on shape
    # alone. A unit slash always has a number on its left.
    assert depth(formula_to_mathml("P_s = ρ · g · Q · H / η")) == 1
    assert depth(formula_to_mathml("σ_b = M · c / I")) == 1
    # And a division BY a value stays a fraction even with units on both sides.
    assert depth(formula_to_mathml("σ_b = 12.5 kN·m · 25.00 mm / 4166666.67 mm⁴")) == 1
    assert depth(formula_to_mathml("n = 124.0 MPa / 96.0 MPa")) == 1


def test_no_derivation_the_library_builds_typesets_more_than_two_fractions_deep():
    """The corpus-wide version, because one formula proves one formula.

    Two is the depth a genuinely nested division reaches — σ_t = P_t / (π · d² / 4) — and
    anything past it is a unit slash being stacked. Held over every line of every
    derivation the packs build, in the sample the render-truth gate uses.
    """
    import sys
    from pathlib import Path

    sys.path.insert(0, str(Path(__file__).resolve().parent))
    from anvilate.report.mathml import formula_to_mathml
    from test_contract import _sample_derivations

    def depth(markup: str) -> int:
        deepest = current = index = 0
        while index < len(markup):
            if markup.startswith("<mfrac>", index):
                current += 1
                deepest = max(deepest, current)
                index += 7
            elif markup.startswith("</mfrac>", index):
                current -= 1
                index += 8
            else:
                index += 1
        return deepest

    corpus = _sample_derivations()
    assert len(corpus) >= 20
    too_deep = []
    for label, derivation in corpus:
        for line in derivation.lines():
            markup = formula_to_mathml(line)
            if markup is not None and depth(markup) > 2:
                too_deep.append(f"{label}: {line}")
    assert not too_deep, "formulas typeset more than two fractions deep:\n  " + "\n  ".join(
        too_deep
    )


def test_the_symbol_legend_is_typeset_the_way_the_formula_above_it_is():
    """One symbol, one rendering. The legend printed the raw string beside the working.

    The derivation rendered `σ_b` as a subscript and the glossary row under it printed the
    literal `σ_b` — two spellings of one symbol in one document, and matching a symbol in the
    working to its row in the legend is exactly what a reviewer does with this table. Across
    library, every legend row whose symbol carries a subscript read that way.

    HTML only, and that is not an oversight: the text rendering has no MathML anywhere, so
    there `σ_b` in the legend matches `σ_b` in the formula. Each rendering is internally
    consistent, which is the property that matters.
    """
    html = _report().to_html()

    # The subscript reaches the legend, not just the working.
    assert html.count("<msub><mi>σ</mi><mi>b</mi></msub>") >= 2, (
        "the legend still prints a symbol the formula typesets"
    )
    legend_row = re.search(r"<tr><td>(.*?)</td><td>bending stress</td>", html, re.S)
    assert legend_row is not None, html
    assert legend_row.group(1).startswith("<math"), legend_row.group(1)
    assert 'display="inline"' in legend_row.group(1), (
        "a block-display formula inside a table cell breaks the row"
    )
    assert "σ_b" not in html, "the raw underscore spelling is still in the document"

    # The plain-text rendering is untouched, and there the raw spelling is the right one.
    text = _report().to_text()
    assert "σ_b" in text
    assert "<math" not in text


def test_a_legend_symbol_that_will_not_typeset_falls_back_to_text():
    """The same rule the derivation lines follow: decline rather than guess.

    A legend entry that is not the symbol the check cited is worse than a line of text, so a
    symbol the grammar cannot parse is escaped and printed as-is rather than dropped or
    approximated.
    """
    from anvilate.report.mathml import formula_to_mathml

    assert formula_to_mathml("σ_b", display="inline") is not None
    # `=` inside a symbol is outside the grammar; it must decline rather than emit something.
    assert formula_to_mathml("a = b = c") is None
    # And an unparseable symbol still reaches the document, escaped.
    odd = Derivation(
        symbolic="y = a<b",
        inputs=(
            SymbolValue(symbol="a<b", description="an odd symbol", value=Quantity.parse("1 mm")),
        ),
        result=SymbolValue(symbol="y", description="result", value=Quantity.parse("1 mm")),
        citation="Test",
    )
    section = ReportSection(
        entry=ScorecardEntry.from_safety_factor("odd", computed=2.0, required=1.5),
        derivation=odd,
    )
    html = CalculationReport(
        title="t", project="p", date="2026-01-01", unit_system=UnitSystem.SI, sections=(section,)
    ).to_html()
    # The LEGEND cell, not anywhere in the page: `symbolic` renders the same characters as
    # escaped text in the derivation block above, so a bare `in html` passes while the cell
    # is empty — which is exactly what the mutation that drops this fallback produces.
    cell = re.search(r"<tr><td>(.*?)</td><td>an odd symbol</td>", html, re.S)
    assert cell is not None, html
    assert cell.group(1) == "a&lt;b", (
        f"the legend cell for a symbol that will not typeset holds {cell.group(1)!r}; it must "
        f"carry the escaped symbol rather than nothing"
    )


def test_a_calc_record_read_back_from_disk_is_bounded():
    """`report_from_record` loads a document from a file, and nothing bounded what it read.

    A record is written to disk and reloaded — that is the whole point of one — so what comes
    back is content this library did not write on this run. A 2 MB `title` was accepted and
    rendered into 4 MB of HTML; 200,000 `standards` were accepted in 0.02 s. Same claim as
    the spec's front door and the scorecard's: a document states what a consumer at the far
    end of the call can answer.
    """
    from anvilate._models import _MAX_COLLECTION_ITEMS, _MAX_STRING_LENGTH
    from anvilate.report.document import CALC_RECORD_SCHEMA_VERSION

    def record(**report: object) -> dict:
        return {
            "schema_version": CALC_RECORD_SCHEMA_VERSION,
            "report": {"title": "Bracket", "sections": [], **report},
        }

    # A control AT each bound, so the bound the library states is the one under test.
    assert report_from_record(record(title="A" * _MAX_STRING_LENGTH)).title
    assert report_from_record(record(standards=["ASME"] * _MAX_COLLECTION_ITEMS)).standards

    with pytest.raises(ValidationError, match="does not state a string longer"):
        report_from_record(record(title="A" * (_MAX_STRING_LENGTH + 1)))
    with pytest.raises(ValidationError, match="does not state a collection of more"):
        report_from_record(record(standards=["ASME"] * (_MAX_COLLECTION_ITEMS + 1)))


def test_the_sources_a_signed_predicate_states_are_bounded():
    """`SourceRecord.sources` came out of a signed attestation predicate and out of a bundle.

    500,000 of them were accepted, and `__str__` — which the exported bundle prints — joined
    them into 1.5 MB on one line. `ref` and `name` were already bounded because they are
    citations; `sources` is a plain tuple of strings and had nothing.
    """
    from anvilate._models import _MAX_COLLECTION_ITEMS, _MAX_STRING_LENGTH
    from anvilate.evidence import SourceRecord

    def source_record(sources: tuple[str, ...]) -> SourceRecord:
        return SourceRecord.model_validate(
            {"ref": "AA-6061-T6", "kind": "material", "name": "6061-T6", "sources": sources}
        )

    assert source_record(("ASM Handbook",) * _MAX_COLLECTION_ITEMS)
    with pytest.raises(ValidationError, match="does not state a collection of more"):
        source_record(("ASM Handbook",) * (_MAX_COLLECTION_ITEMS + 1))
    with pytest.raises(ValidationError, match="does not state a string longer"):
        source_record(("A" * (_MAX_STRING_LENGTH + 1),))


def _figures(row: str) -> list[str]:
    """A summary row's two numeric cells, read after its result label."""
    from anvilate.report.document import _STATUS_LABEL

    body = row.strip()
    label = next(
        lab for lab in sorted(_STATUS_LABEL.values(), key=len, reverse=True) if body.startswith(lab)
    )
    return body[len(label) :].split()[:2]


def test_the_text_margin_summary_never_puts_two_absent_figures_into_a_sentence():
    """A grid cell and a sentence are not the same rendering of the same absence.

    `_summary_rows` serves both forms. In the HTML table an em dash under a column headed
    "Safety factor" reads correctly and conventionally. The text form put the same two cells
    into prose — `material resolution: — vs — required` — and on an ordinary document that is
    *every* row: a resolution check, a classification, a tier that did not run. Nine lines of
    it under a heading that says **Margin summary** is a table with no margins in it.

    Both halves are asserted, because dropping the rows is the other wrong answer: a check
    missing from the summary reads as one whose margin was not worth showing, and this
    library reports what did not run rather than leaving it out.
    """
    from pathlib import Path

    from anvilate.screening import screen_spec
    from anvilate.spec import load_spec_yaml

    root = Path(__file__).resolve().parent.parent
    bracket = load_spec_yaml((root / "examples" / "nema23_bracket.spec.yaml").read_text())
    padeye = load_spec_yaml((root / "examples" / "padeye.spec.yaml").read_text())

    for spec, expected in ((bracket, 0), (padeye, 2)):
        card = screen_spec(spec)
        report = CalculationReport(
            title="probe", sections=tuple(ReportSection(entry=e) for e in card.entries)
        )
        text = report.to_text()
        summary = text[text.index("Margin summary") :].splitlines()
        assert not any("— vs —" in line for line in summary), (
            f"a margin summary line compares one absent figure with another: {summary}"
        )
        # Every check is still in the table, as a grid row under the header: its result, a
        # figure or a dash under each numeric heading, and its name.
        header = next(i for i, line in enumerate(summary) if line.startswith("  Result  "))
        rows = summary[header + 1 : header + 1 + len(card.entries)]
        assert [row.rsplit("  ", 1)[-1] for row in rows] == [e.name for e in card.entries], (
            "the summary dropped a check rather than showing it"
        )
        figures = [_figures(row) for row in rows]
        assert sum(1 for factor, _required in figures if factor != "—") == expected

    # The grid form keeps the dash, which is what a numeric column under a header wants.
    html = CalculationReport(
        title="probe",
        sections=tuple(ReportSection(entry=e) for e in screen_spec(padeye).entries),
    ).to_html()
    table = html[html.index('<table class="summary">') :]
    assert '<td class="num">—</td><td class="num">—</td>' in table, (
        "the table lost the empty-cell rendering"
    )


def _ledgered_report() -> CalculationReport:
    from anvilate.margin import MarginAction, MarginEntry, MarginKind

    def entry(label, kind, value, origin, authority):
        return MarginEntry(
            label=label,
            kind=kind,
            value=value,
            quantity="lug tension",
            action=MarginAction.RAISES_DEMAND,
            origin=origin,
            authority=authority,
        )

    return _report().model_copy(
        update={
            "margins": (
                entry(
                    "design factor",
                    MarginKind.CODE_REQUIRED,
                    2.0,
                    "spec: constraints.min_safety_factor",
                    "ASME BTH-1-2020 §1-5",
                ),
                entry(
                    "design factor",
                    MarginKind.USER_ELECTED,
                    1.25,
                    "design review DR-12",
                    "user election: lead engineer",
                ),
                entry("sling angle", MarginKind.CONTINGENCY, 1.15, "spec: loads", "LP-7"),
                entry("dynamic", MarginKind.CONTINGENCY, 1.1, "rigging plan RP-3", "LP-7"),
            )
        }
    )


def test_the_report_renders_its_margin_ledger_in_text_and_html():
    report = _ledgered_report()
    text = report.to_text()
    ledger = text[text.index("Margin ledger") :]
    assert "cumulative x3.163 (2 x 1.25 x 1.15 x 1.1 = 3.163); code-required x2" in ledger
    assert "possible double count on lug tension" in ledger
    assert "rigging plan RP-3" in ledger and "spec: loads" in ledger
    # An obligation and a choice with the same label and different kinds never read alike.
    code, elected = (line for line in ledger.splitlines() if "design factor:" in line)
    assert "code-required" in code and "user-elected" in elected

    html = report.to_html()
    assert "<h2>Margin ledger</h2>" in html
    assert '<tr class="code_required"><td>design factor</td><td>code-required</td>' in html
    assert '<tr class="user_elected"><td>design factor</td><td>user-elected</td>' in html
    assert "possible double count on lug tension" in html
    # The ledger informs and never decides.
    assert report.status == _report().status


def test_a_report_with_no_margins_says_so_rather_than_omitting_the_section():
    report = _report()
    text = report.to_text()
    assert "Margin ledger\n-------------\n  none declared\n" in text
    assert '<h2>Margin ledger</h2><p class="none">none declared</p>' in "".join(
        report.to_html().splitlines()
    )


def test_the_calc_record_carries_the_margin_ledger_back():
    report = _ledgered_report()
    record = json.loads(json.dumps(report.to_record()))
    assert record["schema_version"] == "1.6"
    assert report_from_record(record) == report


def _budgeted_report() -> CalculationReport:
    from anvilate.budget import Budget, CombinationRule, Contributor, LimitBasis
    from anvilate.units import Quantity

    def term(name, value, basis, source):
        return Contributor(
            name=name,
            value=Quantity(magnitude=value, unit="mm"),
            source=source,
            basis=basis,
        )

    budget = Budget(
        name="hook travel",
        quantity="vertical deflection",
        limit=Quantity(magnitude=3.0, unit="mm"),
        limit_basis=LimitBasis.REQUIREMENT,
        limit_source="lift plan LP-9",
        rule=CombinationRule.WORST_CASE,
        contributors=(
            term("sling stretch", 1.4, "estimated", "vendor data"),
            term("padeye bending", 0.9, "calculated", "T1 screen"),
        ),
    )
    return _report().model_copy(update={"budgets": (budget.evaluate(),)})


def test_the_report_itemizes_each_budget_in_text_and_html():
    report = _budgeted_report()
    text = report.to_text()
    section = text[text.index("Performance budgets") : text.index("Margin ledger")]
    assert "hook travel (vertical deflection) by worst case: 2.30 mm against 3.00 mm" in section
    assert "margin 0.700 mm; governing: sling stretch [PASS]" in section
    assert "    sling stretch: 1.40 mm, 60.9% of total (vendor data)" in section

    html = report.to_html()
    assert "<h2>Performance budgets</h2>" in html
    assert "<th>Contributor</th><th>Value</th><th>Source</th><th>Share</th>" in html
    assert (
        '<td>sling stretch</td><td class="num">1.40 mm</td><td>vendor data</td>'
        '<td class="num">60.9%</td>'
    ) in html


def test_a_budget_renders_in_the_readers_unit_system():
    from anvilate.units import UnitSystem

    report = _budgeted_report().model_copy(update={"unit_system": UnitSystem.US})
    text = report.to_text()
    assert "0.0906 in against 0.118 in" in text
    assert "mm" not in text[text.index("Performance budgets") : text.index("Margin ledger")]


def test_a_report_with_no_budgets_says_so_rather_than_omitting_the_section():
    assert "Performance budgets\n-------------------\n  none declared\n" in _report().to_text()
    assert '<h2>Performance budgets</h2><p class="none">none declared</p>' in "".join(
        _report().to_html().splitlines()
    )


def test_an_unevaluated_budget_states_its_reason_in_the_report():
    from anvilate.budget import Budget, Contributor, LimitBasis
    from anvilate.units import Quantity

    budget = Budget(
        name="hook travel",
        quantity="vertical deflection",
        limit=Quantity(magnitude=3.0, unit="mm"),
        limit_basis=LimitBasis.ASSUMPTION,
        limit_source="working figure pending LP-9",
        rule=None,
        contributors=(
            Contributor(
                name="sling stretch",
                value=Quantity(magnitude=1.4, unit="mm"),
                source="vendor data",
                basis="estimated",
            ),
        ),
    )
    report = _report().model_copy(update={"budgets": (budget.evaluate(),)})
    text = report.to_text()
    assert "no combination rule is declared" in text
    assert "sling stretch:" not in text  # nothing itemized from a budget that did not run


def test_the_report_states_what_nobody_looked_at_beside_the_verdict():
    from anvilate.failure_modes import coverage
    from anvilate.scorecard import CheckStatus, Scorecard, ScorecardEntry

    card = Scorecard(
        entries=(ScorecardEntry(name="joint bolt shear", status=CheckStatus.PASS, detail="fine"),)
    )
    report = _report().model_copy(
        update={"failure_modes": coverage(card, {"element": "bolted_connection"})}
    )
    text = report.to_text()
    section = text[text.index("Failure modes") : text.index("Margin ledger")]
    assert "bolt self-loosening: no check; left to transverse vibration (Junker) test" in section
    assert "catalogue is a floor" in section
    assert "%" not in section, "a coverage figure with no denominator hides the gap"
    assert "<h2>Failure modes</h2>" in report.to_html()


def test_a_report_with_no_coverage_says_so_rather_than_omitting_the_section():
    text = _report().to_text()
    assert "Failure modes\n-------------\n  no coverage report was supplied" in text
    assert '<h2>Failure modes</h2><p class="none">no coverage report was supplied</p>' in "".join(
        _report().to_html().splitlines()
    )


# --- colour is never the only carrier, and the palette survives colour-vision deficiency ---

# Machado, Oliveira & Fernandes, "A Physiologically-based Model for Simulation of Color
# Vision Deficiency", IEEE TVCG 15(6), 2009 — Table 1, severity 1.0, applied in linear RGB.
_CVD = {
    "protanopia": (
        (0.152286, 1.052583, -0.204868),
        (0.114503, 0.786281, 0.099216),
        (-0.003882, -0.048116, 1.051998),
    ),
    "deuteranopia": (
        (0.367322, 0.860646, -0.227968),
        (0.280085, 0.672501, 0.047413),
        (-0.011820, 0.042940, 0.968881),
    ),
    "tritanopia": (
        (1.255528, -0.076749, -0.178779),
        (-0.078411, 0.930809, 0.147602),
        (0.004733, 0.691367, 0.303900),
    ),
    "typical": ((1, 0, 0), (0, 1, 0), (0, 0, 1)),
}
# CIE76 ΔE at which two small text colours read as different at a glance. A just-noticeable
# difference is about 2.3; 20 is this project's practice default for "a different status",
# not a cited threshold.
_DISTINCT_DELTA_E = 20.0
_WCAG_AA_TEXT = 4.5  # WCAG 2.x, 1.4.3 contrast (minimum) for normal text
_WCAG_NON_TEXT = 3.0  # WCAG 2.x, 1.4.11 non-text contrast (focus indicators)


def _linear(hex_colour: str) -> tuple[float, float, float]:
    digits = hex_colour.lstrip("#")
    if len(digits) == 3:
        digits = "".join(ch * 2 for ch in digits)
    channels = [int(digits[i : i + 2], 16) / 255 for i in (0, 2, 4)]
    return tuple(c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4 for c in channels)  # type: ignore[return-value]


def _luminance(rgb: tuple[float, float, float]) -> float:
    return 0.2126 * rgb[0] + 0.7152 * rgb[1] + 0.0722 * rgb[2]


def _lab(rgb: tuple[float, float, float]) -> tuple[float, float, float]:
    x = (0.4124 * rgb[0] + 0.3576 * rgb[1] + 0.1805 * rgb[2]) / 0.95047
    y = _luminance(rgb)
    z = (0.0193 * rgb[0] + 0.1192 * rgb[1] + 0.9505 * rgb[2]) / 1.08883

    def f(t: float) -> float:
        return t ** (1 / 3) if t > 0.008856 else 7.787 * t + 16 / 116

    return (116 * f(y) - 16, 500 * (f(x) - f(y)), 200 * (f(y) - f(z)))


def _seen(rgb: tuple[float, float, float], matrix) -> tuple[float, ...]:  # type: ignore[no-untyped-def]
    mixed = (sum(m * c for m, c in zip(row, rgb, strict=True)) for row in matrix)
    return tuple(min(1.0, max(0.0, value)) for value in mixed)


def _theme_tokens(theme: str) -> dict[str, str]:
    """Every colour token one scheme defines, read from the live CSS."""
    import re

    from anvilate.report.document import _STYLESHEET

    if theme == "light":
        block = re.search(r"(?m)^:root \{(.*?)\}", _STYLESHEET, re.DOTALL)
    else:
        block = re.search(
            r"prefers-color-scheme: dark\) \{\s*:root \{(.*?)\}", _STYLESHEET, re.DOTALL
        )
    assert block is not None, f"the stylesheet defines no {theme} token set"
    return dict(re.findall(r"--([\w-]+): (#[0-9a-fA-F]{3,6});", block.group(1)))


def _contrast(first: str, second: str) -> float:
    lighter, darker = sorted(
        (_luminance(_linear(first)), _luminance(_linear(second))), reverse=True
    )
    return (lighter + 0.05) / (darker + 0.05)


def _stylesheet_colours(theme: str = "light") -> tuple[dict[str, str], str, str]:
    """The status colours, the body text and the page background of one scheme."""
    tokens = _theme_tokens(theme)
    status = {
        name.removeprefix("status-"): colour
        for name, colour in tokens.items()
        if name.startswith("status-")
    }
    return status, tokens["ink"], tokens["ground"]


def test_the_status_palette_stays_distinct_under_colour_vision_deficiency():
    """Interaction-quality 4.2, checked in CI rather than asserted in a style guide."""
    import itertools

    # Presentation-craft 3.3: both schemes, from the one token set, checked the same way.
    for theme in ("light", "dark"):
        status, text, page = _stylesheet_colours(theme)
        assert set(status) == {"fail", "pass", "over_margin", "warning"}, (theme, status)
        accent = _theme_tokens(theme)["accent"]
        for name, colour in status.items():
            ratio = _contrast(colour, page)
            assert ratio >= _WCAG_AA_TEXT, (
                f"{theme}: {name} {colour} is {ratio:.2f}:1 against {page}"
            )
        # The accent draws only the focus outline, a non-text element.
        ratio = _contrast(accent, page)
        assert ratio >= _WCAG_NON_TEXT, f"{theme}: accent {accent} is {ratio:.2f}:1"
        palette = {**status, "body text": text, "accent": accent}
        for view, matrix in _CVD.items():
            for (a, first), (b, second) in itertools.combinations(palette.items(), 2):
                one = _lab(_seen(_linear(first), matrix))
                two = _lab(_seen(_linear(second), matrix))
                distance = sum((p - q) ** 2 for p, q in zip(one, two, strict=True)) ** 0.5
                assert distance >= _DISTINCT_DELTA_E, (
                    f"{theme}: {a} {first} and {b} {second} are ΔE {distance:.1f} apart"
                    f" for {view} vision"
                )


def test_every_colour_the_sheet_paints_text_in_is_legible_on_its_surface():
    """The gate above checks the colours it names; this checks the colours the sheet uses.

    `_stylesheet_colours` hands back the four status colours, the body ink and the accent --
    a picked set, and the sheet paints text in more than that. `.uncertainty`, `.source`,
    `.domain` and `.correlation` are `--ink-muted`; `--ink-faint` carries the uncertainty
    method, the correlation record, a fallback note and the view captions. Both clear AA
    today in both schemes, and nothing held them there, so a palette edit could have taken
    the small print under the bar while every named colour still passed.

    The variables are read from the `color:` declarations themselves, so a new one is covered
    the moment it is used rather than when somebody remembers to add it here.
    """
    import re

    from anvilate.report.document import _STYLESHEET, _VIEWS_STYLESHEET

    sheet = _STYLESHEET + "\n" + _VIEWS_STYLESHEET
    painted = set(re.findall(r"(?<!background-)color:\s*var\(--([a-z_-]+)\)", sheet))
    assert len(painted) >= 7, f"the colour reader found {sorted(painted)}; it has stopped matching"
    for theme in ("light", "dark"):
        tokens = _theme_tokens(theme)
        page = tokens["ground"]
        for name in sorted(painted):
            if name == "accent":
                continue  # the focus outline, held to the non-text bar above
            ratio = _contrast(tokens[name], page)
            assert ratio >= _WCAG_AA_TEXT, (
                f"{theme}: --{name} {tokens[name]} is {ratio:.2f}:1 against {page}, and the "
                f"sheet paints text in it"
            )


def test_the_only_surface_under_the_sheets_text_is_the_page():
    """What makes the check above complete, rather than merely true.

    Every ratio there is against `--ground`. `--band` is painted on one thing, the header
    table's label cells, and the text in them is `--ink` (17:1 light, 12:1 dark). A rule
    that painted a second surface under coloured text would leave that check passing and
    incomplete, which is the harder kind of stale -- so the premise is asserted, and a new
    painted surface fails here until somebody says what text sits on it.
    """
    import re

    from anvilate.report.document import _STYLESHEET, _VIEWS_STYLESHEET

    sheet = _STYLESHEET + "\n" + _VIEWS_STYLESHEET
    surfaces = set(re.findall(r"background:\s*var\(--([a-z_-]+)\)", sheet))
    assert surfaces == {"ground", "band"}, sorted(surfaces)
    assert "table.header th { background: var(--band); }" in sheet, (
        "the banded surface has moved off the header label cells, so the text over it is no "
        "longer just --ink: give these tests the new pairing"
    )
    assert not re.search(r"table\.header th[^{]*\{[^}]*[^-]color:", sheet)
    for theme in ("light", "dark"):
        tokens = _theme_tokens(theme)
        assert _contrast(tokens["ink"], tokens["band"]) >= _WCAG_AA_TEXT


def test_the_contrast_reader_agrees_with_wcags_own_worked_values():
    """A formula that returned 21 for everything would pass every gate above."""
    assert _contrast("#000000", "#ffffff") == pytest.approx(21.0, abs=0.01)
    assert _contrast("#ffffff", "#ffffff") == pytest.approx(1.0, abs=0.01)
    # 1.4.3's own examples: #777 on white is 4.48 and fails, #767676 is 4.54 and passes.
    assert _contrast("#777777", "#ffffff") == pytest.approx(4.48, abs=0.01)
    assert _contrast("#767676", "#ffffff") == pytest.approx(4.54, abs=0.01)
    assert _WCAG_AA_TEXT == 4.5 and _WCAG_NON_TEXT == 3.0


def test_every_status_the_report_colours_also_says_in_words():
    """Interaction-quality 4.1: colour is a second channel, never the only one."""
    import re

    from anvilate.report.document import _STATUS_LABEL

    html = _report().to_html()
    spans = re.findall(r'<span class="status">([^<]*)</span>', html)
    assert len(spans) >= 2, "the report rendered no status to check"
    assert all(span in _STATUS_LABEL.values() and span.strip() for span in spans), spans


def test_the_report_prints_as_a_document() -> None:
    """Presentation-craft 5.1: headers repeat, derivations stay whole, figures line up."""
    import re

    from anvilate.report.document import _STYLESHEET

    print_rules = re.search(r"@media print \{(.*)\}\s*$", _STYLESHEET, re.S)
    assert print_rules is not None, "the stylesheet has no print rules"
    body = print_rules.group(1)
    assert "thead { display: table-header-group; }" in body
    assert re.search(r"\.derivation[^{]*\{ break-inside: avoid;", body)
    assert "tabular-nums" in _STYLESHEET
    # Every column-header row is a <thead>, or it would not repeat across a page break.
    html = _report().to_html()
    assert "<thead><tr><th>" in html
    assert not re.search(r"<table[^>]*>\s*<tr><th>[^<]*</th><th>", html)


def test_every_column_of_values_is_set_right_aligned_in_fixed_width_figures() -> None:
    """Presentation-craft 1.2: numbers line up at the decimal, units at the column's end."""
    import re

    from anvilate.report.document import _STYLESHEET

    assert "td.num, th.num { text-align: right; white-space: nowrap; }" in _STYLESHEET
    html = _report().to_html()
    rows = re.findall(r"<tr[^>]*><td>[^<]*</td><td([^>]*)>[\d.]+</td>", html)
    assert rows, "the summary rendered no factor column"
    assert all(attributes == ' class="num"' for attributes in rows)
    glossary_values = re.findall(r'<td class="num">([^<]*)</td></tr>', html)
    assert len(glossary_values) >= 3


def test_identical_input_renders_identical_figures_in_separate_processes() -> None:
    """Presentation-craft 1.4: the same report, rendered twice from scratch, is byte-identical.

    Within one process this is close to a tautology — shared caches, one hash seed — so each
    render runs in its own interpreter with its own hash randomisation.
    """
    import os
    import subprocess
    import sys
    from pathlib import Path

    tests = Path(__file__).resolve().parent
    script = (
        f"import hashlib, sys; sys.path.insert(0, {str(tests)!r}); "
        "from test_report import _report; r = _report(); "
        "print(hashlib.sha256((r.to_html() + r.to_text()).encode()).hexdigest())"
    )
    digests = set()
    for seed in ("1", "2"):
        environment = {**os.environ, "PYTHONHASHSEED": seed}
        out = subprocess.run(
            [sys.executable, "-c", script],
            capture_output=True,
            text=True,
            check=True,
            env=environment,
            timeout=120,
        )
        digests.add(out.stdout.strip())
    assert len(digests) == 1, digests


def test_the_report_reads_in_order_for_a_screen_reader() -> None:
    """Interaction-quality 4.3: headings in order, headed tables, a text alternative for
    every typeset formula."""
    import re

    html = _report().to_html()
    assert '<html lang="en">' in html
    levels = [int(level) for level in re.findall(r"<h([1-6])", html)]
    assert levels and levels[0] == 1
    assert all(later - earlier <= 1 for earlier, later in zip(levels, levels[1:], strict=False))
    tables = re.findall(r"<table.*?</table>", html, re.S)
    assert tables and all("<th>" in table for table in tables)
    formulas = re.findall(r"<math[^>]*>", html)
    assert formulas and all('alttext="' in tag for tag in formulas)
    assert 'alttext="σ sub b = M · c / I"' in html


# Presentation-craft 3.1: the report is built from an enumerated vocabulary. Every element
# here encodes content, structure or grouping; nothing on the list is ornament.
_VISUAL_ELEMENTS = frozenset(
    {
        # the document shell
        "html", "head", "meta", "title", "style", "body",
        # headings, prose and grouping
        "h1", "h2", "p", "ul", "li", "section", "div", "span", "strong",
        # tables
        "table", "thead", "tr", "th", "td",
        # typeset equations (MathML Core)
        "math", "mrow", "mi", "mn", "mo", "mfrac", "msqrt", "msub", "msup", "mspace",
        # drawings of the part on the part sheet: the geometry is information, not ornament
        "figure", "img", "figcaption",
    }
)  # fmt: skip
# Typography, spacing, rules and the scheme; nothing that paints an image or a shadow.
_STYLE_PROPERTIES = frozenset(
    {
        "color-scheme", "color", "background", "font-family", "font-size", "font-style",
        "font-weight", "font-variant-numeric", "letter-spacing", "max-width", "margin",
        "margin-top", "padding", "padding-bottom", "padding-top", "border", "border-top",
        "border-bottom", "border-collapse", "text-align", "white-space", "outline",
        "outline-offset", "display", "break-inside", "break-after", "page-break-inside",
        "page-break-after",
    }
)  # fmt: skip
_ORNAMENT = ("gradient", "url(", "shadow", "image", "animation", "transition", "filter")


def _rendered_corpus() -> list[str]:
    drawing = b'<svg xmlns="http://www.w3.org/2000/svg" width="8" height="8"/>'
    return [
        build().to_html()
        for build in (_report, _annotated_report, _ledgered_report, _budgeted_report)
    ] + [
        _report().to_html(views=(("iso", drawing),)),
        _report().to_html(views_absent="no geometry pattern for this element"),
    ]


def _css_rules(sheet: str) -> list[tuple[str, str, list[tuple[str, str]]]]:
    """(context, selector, declarations) for every rule; context is "print" or ""."""
    import re

    rules = []
    for match in re.finditer(r"([^{}]+)\{([^{}]*)\}", sheet):
        opened = sheet.rfind("@media", 0, match.start())
        context = "print" if opened >= 0 and sheet.startswith("@media print", opened) else ""
        declarations = [
            (name.strip(), value.strip())
            for name, _, value in (
                part.partition(":") for part in match.group(2).split(";") if part.strip()
            )
        ]
        rules.append((context, match.group(1).strip(), declarations))
    return rules


def _elements_in(html: str) -> set[str]:
    from html.parser import HTMLParser

    seen: set[str] = set()

    class _Collect(HTMLParser):
        def handle_starttag(self, tag, attrs):  # type: ignore[no-untyped-def]
            seen.add(tag)
            assert "style" not in dict(attrs), f"<{tag}> carries an inline style"

    _Collect().feed(html)
    return seen


def test_every_rendered_element_is_in_the_enumerated_vocabulary():
    """Presentation-craft 3.1: restraint is a gate, not a reviewer's taste."""
    import re
    from pathlib import Path

    seen: set[str] = set()
    for html in _rendered_corpus():
        seen |= _elements_in(html)
    # The floor: the corpus reached the tables, the equations and the prose.
    assert {"table", "td", "math", "p", "h2", "section"} <= seen, seen
    assert seen <= _VISUAL_ELEMENTS, f"outside the vocabulary: {sorted(seen - _VISUAL_ELEMENTS)}"
    # Branches the corpus does not reach are read from the renderer's own literals.
    source_dir = Path(__file__).parents[1] / "src" / "anvilate" / "report"
    literal: set[str] = set()
    for path in source_dir.glob("*.py"):
        literal |= set(re.findall(r"<([a-z][a-z0-9]*)[\s>/]", path.read_text()))
    assert len(literal) >= 20, literal
    assert literal <= _VISUAL_ELEMENTS, (
        f"outside the vocabulary: {sorted(literal - _VISUAL_ELEMENTS)}"
    )


def test_the_stylesheet_uses_only_the_enumerated_properties_and_no_ornament():
    """Presentation-craft 3.1: no gradient, shadow, image or animation reaches the page."""
    from anvilate.report.document import _STYLESHEET, _VIEWS_STYLESHEET

    rules = _css_rules(_STYLESHEET) + _css_rules(_VIEWS_STYLESHEET)
    assert len(rules) >= 30, len(rules)
    for _, selector, declarations in rules:
        for name, value in declarations:
            if name.startswith("--"):
                continue
            assert name in _STYLE_PROPERTIES, f"{selector}: {name} is outside the vocabulary"
            for token in _ORNAMENT:
                assert token not in value, f"{selector}: {name}: {value} is ornament"


def test_status_colours_carry_status_and_the_accent_marks_focus_only():
    """Presentation-craft 3.2: one accent, reserved; status colours never decorate."""
    import re

    from anvilate.report.document import _STYLESHEET

    used = {"accent": [], "status": []}
    for context, selector, declarations in _css_rules(_STYLESHEET):
        for name, value in declarations:
            if selector == ":root":
                continue
            if context == "print":
                # Print is monochrome: ink is the only colour a page may carry.
                assert not re.search(r"var\(|#(?!000\b)", value), f"print {selector}: {value}"
                continue
            assert "#" not in value, f"{selector}: {name}: {value} bypasses the tokens"
            for status in re.findall(r"var\(--status-(\w+)\)", value):
                used["status"].append(status)
                assert selector == f".{status} .status", (
                    f"{selector} uses the {status} status colour outside its status mark"
                )
            if "var(--accent)" in value:
                used["accent"].append(selector)
                assert selector == ":focus-visible", f"{selector} uses the reserved accent"
    assert used["accent"] == [":focus-visible"], used
    assert sorted(used["status"]) == ["fail", "over_margin", "pass", "warning"], used
    # Exactly one accent per scheme, and nothing else in the token set is chromatic.
    for theme in ("light", "dark"):
        tokens = _theme_tokens(theme)
        assert [name for name in tokens if "accent" in name] == ["accent"], tokens
        for name, colour in tokens.items():
            if name == "accent" or name.startswith("status-"):
                continue
            digits = colour.lstrip("#")
            if len(digits) == 3:
                digits = "".join(c * 2 for c in digits)
            channels = [int(digits[i : i + 2], 16) for i in (0, 2, 4)]
            assert max(channels) - min(channels) <= 0x10, (
                f"{theme}: --{name} {colour} is not neutral"
            )


# Motion and animation, in every spelling a stylesheet or a page could carry one.
_MOTION = re.compile(
    r"<script|\btransition\b|\banimation\b|@keyframes|setInterval|setTimeout|"
    r"requestAnimationFrame|<marquee|\bblink\b",
    re.IGNORECASE,
)


def test_nothing_in_the_report_moves_so_reduced_motion_has_nothing_to_remove():
    """presentation-craft 4.1/4.2 for the one rendered surface that exists.

    The spec allows motion only to show that one change caused another, bounded, and never on
    a timer, and requires a reduced-motion preference to remove all of it. A static document
    satisfies both by carrying none, and this makes that a checked fact rather than an
    accident of nobody having added a transition yet: every report shape here is rendered
    and searched, and a planted transition is caught.
    """
    import anvilate.report.document as document

    reports = [_report(), _annotated_report(), _ledgered_report(), _budgeted_report()]
    for report in reports:
        html = report.to_html()
        assert html.count("<style>") == 1, "the stylesheet the search covers is not the whole page"
        found = _MOTION.findall(html)
        assert not found, f"the report carries motion: {found}"

    planted = document._STYLESHEET + "\ntd { transition: color 0.2s; }"
    original = document._STYLESHEET
    try:
        document._STYLESHEET = planted
        assert _MOTION.search(_report().to_html()), "the search cannot see a planted transition"
    finally:
        document._STYLESHEET = original


def test_the_printed_margin_summary_aligns_its_figures_on_the_decimal():
    """calculation-report: "The margin summary scans on paper". The PDF typesets this grid.

    Each figure used to follow its check's name in a sentence, so no two decimal points
    shared a column. Held over a card whose factors run from one digit to three, with a band.
    """
    entries = (
        ScorecardEntry.from_safety_factor("a", computed=1.5, required=2.0),
        ScorecardEntry.from_safety_factor(
            "a much longer check name", computed=123.25, required=2.0
        ),
        ScorecardEntry.from_safety_factor("band", computed=6.7, required=12.0, upper=40.0),
        ScorecardEntry.from_safety_factor("missing", computed=None, required=2.0, unavailable="no"),
    )
    text = CalculationReport(
        title="t", sections=tuple(ReportSection(entry=entry) for entry in entries)
    ).to_text()
    summary = text[text.index("Margin summary") :].splitlines()
    header = next(i for i, line in enumerate(summary) if line.startswith("  Result  "))
    rows = summary[header + 1 : header + 1 + len(entries)]
    factor_points = {row.index(".", 16) for row in rows if _figures(row)[0] != "—"}
    required_points = {row.index(".", row.index(_figures(row)[1])) for row in rows}
    assert len(factor_points) == 1, rows
    assert len(required_points) == 1, rows


def test_an_empty_report_says_it_holds_no_checks_rather_than_drawing_an_empty_table():
    """presentation-craft: a designed empty state. The grid's header over no rows, beside an
    overall NOT EVALUATED, left the reader to guess why."""
    report = CalculationReport(title="Nothing screened")
    text = report.to_text()
    summary = text[text.index("Margin summary") : text.index("Performance budgets")]
    assert "no checks were screened in this document" in summary
    assert "Safety factor" not in summary
    html = report.to_html()
    assert '<table class="summary">' not in html
    assert '<p class="none">no checks were screened in this document' in html


def _sheet_verdict(*entries) -> str:
    """The verdict block of a part sheet built from these entries, as plain text."""
    from anvilate.report import CalculationReport, ReportSection

    html = CalculationReport(
        title="part sheet",
        sections=tuple(ReportSection(entry=entry) for entry in entries),
    ).to_html(views_absent="not drawn here")
    block = re.search(r'<section class="verdict (\w+)">(.*?)</section>', html, re.S)
    assert block is not None, "a part sheet states its verdict in a verdict block"
    text = block.group(1) + " " + re.sub(r"<[^>]+>", "", block.group(2))
    return " ".join(text.split())


def test_a_failing_sheet_counts_the_failures_and_quotes_the_governing_check():
    from anvilate.scorecard import CheckStatus, ScorecardEntry

    text = _sheet_verdict(
        ScorecardEntry.from_safety_factor("pin bearing", computed=0.4, required=2.0),
        ScorecardEntry.from_safety_factor("net tension", computed=3.0, required=2.0),
        ScorecardEntry(name="T0 geometry", status=CheckStatus.NOT_EVALUATED, detail="no solid"),
    )
    assert text.startswith("fail FAIL — 1 of 3 checks fail; governing check: pin bearing")
    assert "safety factor 0.40 vs required minimum 2.00" in text
    assert "Also not run: T0 geometry — no solid" in text


def test_an_unjudged_sheet_leads_with_the_declaration_it_needs():
    """Nothing failed, so the reader's next step is to declare something: the sheet leads with
    the open check that names a declaration, not the generic one the governing order picks."""
    from anvilate.scorecard import CheckStatus, Need, ScorecardEntry, ValueSource

    need = Need(
        declaration="element_type",
        takes="the element the part is",
        units=(),
        sources=(ValueSource.USER,),
    )
    text = _sheet_verdict(
        ScorecardEntry(name="T0 geometry", status=CheckStatus.NOT_EVALUATED, detail="no solid"),
        ScorecardEntry(
            name="T1 analytical",
            status=CheckStatus.NOT_EVALUATED,
            detail="declare element_type",
            needs=(need,),
        ),
        ScorecardEntry.from_safety_factor("material", computed=3.0, required=2.0),
    )
    assert text.startswith("not_evaluated NOT EVALUATED — 2 of 3 checks could not run; next step")
    assert "next step: T1 analytical" in text and "declare element_type" in text


def test_a_passing_sheet_names_its_governing_check_and_margin():
    from anvilate.scorecard import ScorecardEntry

    text = _sheet_verdict(
        ScorecardEntry.from_safety_factor("bending", computed=1.9, required=1.5),
        ScorecardEntry.from_safety_factor("shear", computed=4.0, required=1.5),
    )
    assert text.startswith("pass PASS — all 2 checks pass; governing check: bending")
    assert "safety factor 1.90" in text


def test_a_sheet_with_no_checks_states_no_verdict():
    text = _sheet_verdict()
    assert "no checks ran, so this sheet states no verdict" in text
    assert "governing" not in text

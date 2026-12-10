"""The edition-difference registry: what became of a cited clause, read off the publisher."""

from __future__ import annotations

import re
from pathlib import Path

import pytest

from anvilate.standards.edition_differences import (
    EditionChange,
    compare_editions,
    default_edition_differences,
)

_SRC = Path(__file__).resolve().parents[1] / "src" / "anvilate"
_COMPARISON = "https://www.aisc.org/media/myzl4doa/2022-to-2016-spec-comparison.pdf"


def _cited_aisc_360_16_clauses() -> set[str]:
    found: set[str] = set()
    for path in _SRC.rglob("*.py"):
        found |= set(re.findall(r"AISC 360-16 (§[A-Z]\d+(?:\.\d+)*)", path.read_text("utf-8")))
    return found


def test_every_clause_the_library_cites_under_360_16_has_a_registered_answer():
    """A check pinned to AISC 360-16 says what became of its clause in 360-22. A new pinned
    citation fails here until its entry is read off the comparison document."""
    cited = _cited_aisc_360_16_clauses()
    assert len(cited) >= 10, cited
    registered = {key.split(" ", 2)[2] for key in default_edition_differences().designations()}
    assert cited <= registered, sorted(cited - registered)


def test_a_renumbered_clause_names_its_successor_and_its_source():
    """AISC 360-16 §J3.6 is bolt strength; in 360-22 bolt strength is §J3.7, and §J3.6 is
    bolt spacing. The comparison says so on page 19."""
    comparison = compare_editions("AISC 360-16 §J3.6 (bolt shear)", "22")
    difference = comparison.difference
    assert difference is not None
    assert difference.change is EditionChange.RENUMBERED and difference.successor == "§J3.7"
    assert difference.page == 19 and _COMPARISON in difference.source
    assert "maximum spacing and edge distance" in difference.summary
    assert comparison.statement.startswith("AISC 360-16 §J3.6 → AISC 360-22 §J3.7: renumbered")


def test_a_revised_coefficient_is_stated():
    difference = compare_editions("AISC 360-16 §F6", "22").difference
    assert difference.change is EditionChange.REVISED
    assert "0.69 multiplier in Equation F6-4 is 0.70" in difference.summary


def test_no_entry_is_stated_as_no_entry_and_never_as_agreement():
    comparison = compare_editions("AISC 360-16 §F2.2", "22")
    assert comparison.difference is None
    assert comparison.statement.startswith("no difference is registered")
    assert "not that the editions agree" in comparison.statement
    assert str(comparison) == comparison.statement
    # And an entry for the wrong target edition is not borrowed.
    assert compare_editions("AISC 360-16 §J3.6", "10").difference is None


@pytest.mark.parametrize("written", ["22", " 22", "22 ", "360-22", "AISC 360-22", "AISC 360 - 22"])
def test_the_target_edition_is_read_however_the_standard_is_written(written):
    """`AISC 360-22` and `22 ` were told "no difference is registered" for a clause whose
    difference is registered: the lookup matched the spelling, not the edition."""
    comparison = compare_editions("AISC 360-16 §F6", written)
    assert comparison.difference is not None, comparison.statement
    assert comparison.to_edition == "22"


@pytest.mark.parametrize(
    "written",
    [
        "AISC 360-16 § F6",
        "AISC 360-16 F6",
        "AISC 360-16 Section F6",
        "AISC 360-16 Sect. F6",
        "AISC 360-16 §f6",
        "AISC 360-16 Chapter F, §F6",
        "AISC 360-16 §F6 (doubly symmetric I, minor axis)",
    ],
)
def test_the_clause_is_read_however_it_is_written(written):
    """Each of these was told "no difference is registered" for §F6, which has one."""
    difference = compare_editions(written, "22").difference
    assert difference is not None and difference.key == "AISC 360-16 §F6"


@pytest.mark.parametrize(
    "written", ["AISC 360-16 §F6.1", "AISC 360-16 Eq. F6-4", "AISC 360-16 Chapter F"]
)
def test_a_subclause_or_an_equation_does_not_borrow_its_clauses_entry(written):
    """§F6's change may be in a subclause other than the one cited, so it is not inherited."""
    assert compare_editions(written, "22").difference is None


def test_the_publishers_own_designation_finds_the_same_entry():
    """AISC writes its specification ANSI/AISC 360, and this registry was read off that
    document; the citation is still stated the way it was written."""
    comparison = compare_editions("ANSI/AISC 360-16 §F6", "ANSI/AISC 360-22")
    assert comparison.difference is not None
    assert comparison.difference.key == "AISC 360-16 §F6"
    assert compare_editions("ANSI/AISC 360-16 §F6", "AISC 360-22").difference is not None
    assert comparison.citation == "ANSI/AISC 360-16 §F6"


@pytest.mark.parametrize(
    ("written", "reason"),
    [
        ("", "names no edition"),
        ("  ", "names no edition"),
        ("ASCE 7-22", "AISC 360"),
        ("60-22", "AISC 360"),
    ],
)
def test_a_target_edition_that_is_none_or_another_standards_is_refused(written, reason):
    with pytest.raises(ValueError, match=reason):
        compare_editions("AISC 360-16 §F6", written)


def test_a_citation_without_an_edition_cannot_be_compared():
    """ "AISC 360 §J3.6" is bolt strength in one edition and bolt spacing in the next."""
    with pytest.raises(ValueError, match="names no edition"):
        compare_editions("AISC 360 §J3.6", "22")


def test_unchanged_is_claimed_only_with_a_page_behind_it():
    """The comparison lists only revised sections, so "unchanged" is the publisher's claim
    for an unlisted section; each such entry still cites where it would have appeared."""
    entries = [
        default_edition_differences().get(k) for k in default_edition_differences().designations()
    ]
    unchanged = [e for e in entries if e.change is EditionChange.UNCHANGED]
    assert {e.clause for e in unchanged} >= {"§D2", "§H1.2", "§J4.2", "§J4.3", "§J8", "§L3"}
    assert {e.standard for e in unchanged} == {"AISC 360"}
    for entry in entries:
        assert entry.summary.strip()
        # Scoped to the standard it is about. These two lines held every entry to AISC's
        # 37-page comparison document while every entry was AISC's, which is a gate as wide
        # as one publisher: the first row read off another document would have failed here
        # for being read off another document.
        if entry.standard == "AISC 360":
            assert 1 <= entry.page <= 37, entry
            assert _COMPARISON in entry.source


def _minor_axis(edition: str):  # type: ignore[no-untyped-def]
    from anvilate.analysis import aisc_minor_axis_flexural_strength
    from anvilate.units import Quantity

    # A slender flange: b_f/(2 t_f) = 30 against λ_rf = √(200000/345) = 24.1.
    return aisc_minor_axis_flexural_strength(
        flange_width=Quantity.parse("300 mm"),
        flange_thickness=Quantity.parse("5 mm"),
        yield_strength=Quantity.parse("345 MPa"),
        elastic_modulus=Quantity.parse("200 GPa"),
        plastic_section_modulus=Quantity.parse("400000 mm^3"),
        elastic_section_modulus=Quantity.parse("250000 mm^3"),
        edition=edition,
    )


def test_a_check_implemented_under_both_editions_reports_both_results():
    """effectivity 3.4: both results, both clause references, and the registry citation.
    F6-4's multiplier is 0.69 in 360-16 and 0.70 in 360-22, so a slender flange's M_n moves
    by exactly 0.70/0.69, M_n = F_cr·S_y = 0.69·E/λ²·S_y = 0.69 · 200000 / 900 · 250000."""
    sixteen, twenty_two = _minor_axis("16"), _minor_axis("22")
    assert sixteen.to("kN*m").magnitude == pytest.approx(0.69 * 200000 / 900 * 250000 / 1e6)
    assert twenty_two.magnitude / sixteen.magnitude == pytest.approx(0.70 / 0.69, rel=1e-12)
    assert _minor_axis("2022") == twenty_two

    comparison = compare_editions("AISC 360-16 §F6", "22", evaluate=_minor_axis)
    assert comparison.results == (("AISC 360-16", sixteen), ("AISC 360-22", twenty_two))
    statement = str(comparison)
    assert statement.startswith("AISC 360-16 §F6 evaluates under AISC 360-16: 38.3333")
    assert "under AISC 360-22: 38.8889" in statement
    assert "AISC 360-16 §F6 → AISC 360-22 §F6: revised" in statement and "p. 9" in statement


def test_an_edition_the_check_does_not_implement_is_refused():
    with pytest.raises(ValueError, match="edition must be written"):
        _minor_axis("10")


def test_every_spelling_the_edition_refusal_quotes_is_one_it_accepts():
    """A refusal that names a spelling is a promise that the spelling works.

    This one printed "(AISC 360-16 or 360-22, also written 2016 or 2022)" -- which reads as
    a list of acceptable inputs, the "also written" clause making the earlier items look
    like spellings too. `edition="360-16"`, the form the message itself printed, was refused.
    "16" and "22" are the library's own tokens (`EditionDifference.from_edition`); "AISC
    360-16" is a citation designation, which is a different thing and not an edition.

    So the message now quotes only what it takes, and this reads the quoted spellings back
    out of it and feeds each one in. Nothing here hardcodes "16" or "2016": a message that
    starts naming a third spelling has to make that spelling work.
    """
    import re

    with pytest.raises(ValueError, match="edition must be written") as refused:
        _minor_axis("360-16")
    message = str(refused.value)
    quoted = re.findall(r"'([^']+)'", message)
    offered = [q for q in quoted if q != "360-16"]
    assert offered, f"the refusal quotes no spelling at all: {message}"

    for spelling in offered:
        _minor_axis(spelling)  # raises if the message offered something it will not take

    # The rule is "quote only what you accept", so the standard's own name may still appear
    # as a gloss -- unquoted, as "for AISC 360-16". An earlier draft of this test also
    # asserted the absence of "AISC" from a punctuation-stripped copy of the message, which
    # tested the comma rather than the property.
    assert "360-16" not in offered, f"the message offers the form it refuses: {message}"


def _cited_en_1993_1_1_citations() -> set[str]:
    """Every EN 1993-1-1:2005 citation the Eurocode pack pins, as the pack spells it.

    Read from the module's own constants rather than from its text: the pack builds each
    one as an f-string over a shared designation, so no source line holds the citation a
    scorecard entry actually carries.
    """
    from anvilate.packs import eurocode

    return {
        value
        for value in vars(eurocode).values()
        if isinstance(value, str) and value.startswith("EN 1993-1-1:2005 ")
    }


def test_the_eurocode_clauses_the_pack_pins_answer_through_their_own_citation_strings():
    """The pack writes its citations as a Eurocode does -- "EN 1993-1-1:2005 6.2.6", with no
    section mark -- and the registry's clause grammar wanted a chapter letter, so every one
    of them was told no difference is registered. That is the registry's answer for a clause
    it does not hold, and it was an answer about the spelling."""
    cited = {c.removeprefix("EN 1993-1-1:2005 ") for c in _cited_en_1993_1_1_citations()}
    answered = {
        clause
        for clause in cited
        if compare_editions(f"EN 1993-1-1:2005 {clause}", "2022").difference is not None
    }
    # Pinned both ways. The pack cites a clause in its own compound spelling -- "6.2.5 and
    # 6.2.8", "6.3.1, Table 6.2" -- and the registry reads the first clause of it, so a
    # citation reaching the registry is what is asserted here and not a tidy clause list.
    assert answered == {
        "5.5.2(6), Table 5.2",
        "6.2.5 and 6.2.8",
        "6.2.6",
        "6.3.1, Table 6.2",
        "6.3.2.2",
        "6.3.3, Annex B",
    }, sorted(answered)
    # §6.2.4, compression resistance of a cross-section, is the one the pack pins that
    # nothing free says anything about. It gets the registry's own answer, which is that
    # nothing is registered -- not that the editions agree.
    assert cited - answered == {"6.2.4"}, sorted(cited - answered)


@pytest.mark.parametrize(
    "written",
    ["EN 1993-1-1:2005 6.2.6", "EN 1993-1-1:2005 §6.2.6", "EN 1993-1-1:2005 Section 6.2.6",
     "EN 1993-1-1:2005 6.2.6 (shear)", "EN 1993-1-1:2005 clause 6.2.6"],
)  # fmt: skip
def test_one_eurocode_clause_is_one_answer_however_the_citation_spells_it(written):
    """Two spellings of one clause must not be two answers, and one of them must not be no
    answer. The registry holds the clause as its publisher writes it."""
    difference = compare_editions(written, "2022").difference
    assert difference is not None, written
    assert (difference.clause, difference.successor) == ("6.2.6", "8.2.6")


def test_a_eurocode_entry_renders_its_own_designation_and_not_a_hyphenated_one():
    """The key and the rendering were built from a hardcoded hyphen, which is right for
    AISC 360-16 and wrong for every standard whose edition is a colon suffix."""
    difference = compare_editions("EN 1993-1-1:2005 6.3.2", "2022").difference
    assert difference.designation == "EN 1993-1-1:2005"
    assert difference.key == "EN 1993-1-1:2005 6.3.2"
    assert str(difference).startswith("EN 1993-1-1:2005 6.3.2 → EN 1993-1-1:2022 8.3.2: revised")
    assert "EN 1993-1-1-2005" not in str(difference)
    # And the hyphenated standard is unchanged by the field that made this possible.
    aisc = compare_editions("AISC 360-16 §J3.6", "22").difference
    assert aisc.designation == "AISC 360-16" and aisc.separator == "-"


def test_every_eurocode_entry_is_revised_and_cites_its_own_document():
    """No row here is `renumbered`: that kind carries the publisher's statement that the
    text came across unchanged, and nothing free says so about any of these clauses."""
    table = default_edition_differences()
    entries = [table.get(k) for k in table.designations() if k.startswith("EN 1993-1-1")]
    assert len(entries) == 9
    for entry in entries:
        assert entry.change is EditionChange.REVISED, entry.key
        assert entry.separator == ":"
        assert (entry.from_edition, entry.to_edition) == ("2005", "2022")
        assert _COMPARISON not in entry.source
        assert "contents list" in entry.summary
        assert entry.source.startswith(("CEN,", "Knobloch,", "Bureau,"))
        assert "https://" in entry.source


def test_a_draft_figure_is_reported_as_the_drafts():
    """The published 2022 text could not be read from here. Where an entry carries a number
    it carries the document that printed it, and that document is the 2020 draft."""
    difference = compare_editions("EN 1993-1-1:2005 5.5.2", "2022").difference
    assert "prEN 1993-1-1:2020" in difference.summary
    assert "not the published 2022 text" in difference.summary
    assert "33/38/42 became 28/34/38" in difference.summary


def test_the_sub_clause_of_a_registered_clause_does_not_borrow_its_entry():
    """6.2.9.1 is cited three times in the library and 6.2.9 is not registered at all;
    neither may answer from 6.2.5's entry or from each other's.

    6.3.2.2 and 6.3.2.3 are not in this list, and that is the same rule from the other
    side: they answer because each has a row of its own, written because the pack pins
    them. Neither borrows 6.3.2's.
    """
    for clause in ("6.2.9", "6.2.9.1", "6.2.4", "8.3.2", "6.3.1.1"):
        comparison = compare_editions(f"EN 1993-1-1:2005 {clause}", "2022")
        assert comparison.difference is None, clause
        assert "not that the editions agree" in comparison.statement


def test_a_row_key_the_loader_does_not_read_is_not_silently_dropped():
    """The loader names the keys it reads, so any other one in a row is ignored: a summary
    under `note:` or a page under `pages:` would be data nobody serves. Only the byte
    digest notices that, and a digest says the file changed and not what it lost."""
    from anvilate._models import parse_yaml

    path = _SRC / "standards" / "data" / "edition_differences.yaml"
    document = parse_yaml(path.read_text("utf-8"))
    read = {"standard", "from", "to", "clause", "successor", "change", "summary", "page",
            "source", "separator"}  # fmt: skip
    for row in document["differences"]:
        assert set(row) <= read, (row["clause"], sorted(set(row) - read))
        assert {
            "standard",
            "from",
            "to",
            "clause",
            "successor",
            "change",
            "summary",
            "page",
        } <= set(row), row["clause"]

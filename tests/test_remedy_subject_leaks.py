"""A refusal that escapes a helper names a keyword the caller cannot pass.

Two gates already read remedy subjects statically: `test_remedy_subjects.py` holds every
subject outside `analysis/` to something public in its own module, and
`test_refusal_remedies_analysis.py` holds the strict form inside it. Both ask whether a
subject resolves WHERE IT IS WRITTEN. This one asks a question neither can: whether it
resolves for the caller who received it, which is a different function.

`Remedy`'s own docstring says the three fields exist so a caller can act on the next step
"without parsing prose". `tests/test_guard_sweep.py` already requires that a subject name
SOME parameter of the function -- and one right name satisfies that while a second is wrong,
so three correct names hide a fourth the caller has no way to supply.

This sweeps the wider population: every public analysis function `_uniformly_callable` can
build a succeeding call for, with one argument at a time pushed negative and to zero. 4,374
refusals fire. Two properties are checked, and the library already keeps both almost
everywhere:

- the subject names the argument that was actually broken (4,400 of 4,410 in the first
  measurement, and the ten exceptions are pair orderings and overflow levers, where there is
  no single violator to name);
- every name in a list-style subject is a parameter of the function that was CALLED.

The second has exactly three exceptions, all one shape: a refusal raised inside a helper and
left to escape. A helper cannot know its caller's spelling for the same quantity, so the
caller is handed a keyword that is not in their signature.

Two premises of this file were wrong before they were right, and both failed quietly:

- "the subject should name every parameter its message blames" reported 526 refusals across
  218 functions. It is backwards. The idiom is `for subject, magnitude in (("velocity", v),
  ("characteristic_length", d))`, where the message states the shared RULE and the subject
  names the one input that broke it. That is the better design, and the library is right.
- reading the parameter list off the BOUND ARGUMENTS instead of the signature reported eleven
  phantom names, eight of which were parameters with defaults that the binder never bound.
"""

from __future__ import annotations

import re

from anvilate.refusal import RefusalError
from anvilate.units import Quantity
from test_fraction_guards import _uniformly_callable

# Words a subject may carry that are not parameter names.
_CONNECTIVES = frozenset(
    {
        "and",
        "or",
        "the",
        "a",
        "an",
        "of",
        "in",
        "at",
        "to",
        "for",
        "with",
        "its",
        "both",
        "each",
        "every",
        "all",
        "their",
        "value",
        "values",
        "pair",
        "pairs",
        "it",
    }
)

#: A caller whose refusal names a CALLEE's parameter. The sweep below asks a stronger
#: question than "does the subject name some parameter": does every name in a list-style
#: subject belong to the signature the caller actually called? A helper cannot know its
#: caller's spelling, so a refusal raised inside one and left to escape names a keyword the
#: caller has no way to pass. Downward-only: each of these is a known leak, and a new one
#: is a failure.
#:
#: These three were found by sweeping 4,374 fired refusals, and each is a delegation:
_LEAKED_HELPER_SUBJECTS = {
    # names elastic_modulus, which this caller supplies inside `properties`
    "aluminum.aluminum_compression_strength": "the local-buckling helper",
    # names `pressure`, which is `differential` here
    "optomechanics.window_pressure_focus_shift": "the circular-plate deflection",
    # names `cut_length`, which is `hole_diameter` here
    "sheetmetal.round_hole_punching_force": "shear_cutting_force",
}


def _phantom_subject_names(refusal: RefusalError, parameters: set[str]) -> list[str]:
    """Names in a list-style subject that the called function has no parameter for.

    Only a subject that is a pure list of identifiers is read this way. A subject carrying
    the offending value ("the lead_angle value -2.0") or a noun ("the worm_starts count")
    is a sentence, and its other words claim nothing about the signature -- reading those as
    parameter names reported eleven functions, eight of which were this rule's own fault.
    """
    stray: list[str] = []
    for remedy in refusal.remedies:
        subject = str(remedy.subject)
        if re.search(r"[0-9]", subject):
            continue
        # A list is punctuated. "carbon mass fraction" and "carbon content" are noun
        # phrases whose words are identifier-shaped and mean nothing about the signature;
        # reading them as lists reported five more functions that were fine.
        if "," not in subject and not re.search(r"(?<![\w])and(?![\w])", subject):
            continue
        words = [w for w in re.split(r"[,\s]+", subject) if w and w not in _CONNECTIVES]
        if len(words) < 2 or not all(re.fullmatch(r"[a-z][a-z0-9_]*", w) for w in words):
            continue
        # At least one real parameter, or this is not a list of them at all.
        if not set(words) & parameters:
            continue
        stray.extend(w for w in words if w not in parameters)
    return sorted(set(stray))


def _is_unreconciled(label: str, stray: list[str]) -> bool:
    """Whether a phantom name is a failure or a known, recorded leak.

    A separate function because the SWEEP cannot exercise this decision: every phantom the
    library currently has is reconciled, so the reporting branch never runs, and suppressing
    it passed every test -- a surviving mutation, the same shape as a gate whose threshold no
    input touches. `test_an_unrecorded_phantom_is_a_failure` presses on it with a label the
    library does not have.
    """
    return bool(stray) and label not in _LEAKED_HELPER_SUBJECTS


def test_an_unrecorded_phantom_is_a_failure():
    """The reporting decision, from both sides."""
    assert _is_unreconciled("acoustics.some_new_function", ["pressure"])
    assert not _is_unreconciled("acoustics.some_new_function", [])
    # And each recorded leak is excused by NAME, so renaming one does not excuse it.
    for recorded in _LEAKED_HELPER_SUBJECTS:
        assert not _is_unreconciled(recorded, ["cut_length"])
    assert _is_unreconciled("sheetmetal.round_hole_punching_force_v2", ["cut_length"])


def _spoiled(value: object, kind: str) -> object | None:
    """One argument pushed out of range, keeping its dimension."""
    if isinstance(value, Quantity):
        magnitude = {"negative": -abs(value.magnitude) - 1.0, "zero": 0.0}[kind]
        return Quantity(magnitude=magnitude, unit=str(value.pint.units))
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    if isinstance(value, int):
        return {"negative": -1, "zero": 0}[kind]
    return {"negative": -abs(value) - 1.0, "zero": 0.0}[kind]


def _sweep() -> tuple[list[str], set[str], int]:
    """Every refusal this population fires, and whose subject names a phantom."""
    import inspect

    failures: list[str] = []
    leaked: set[str] = set()
    fired = 0
    for label, function, arguments in _uniformly_callable():
        # From the SIGNATURE, not from the bound arguments: a parameter with a default is
        # absent from the call and present in the function.
        parameters = set(inspect.signature(function).parameters)
        for name in arguments:
            for kind in ("negative", "zero"):
                spoiled = _spoiled(arguments[name], kind)
                if spoiled is None:
                    continue
                try:
                    function(**{**arguments, name: spoiled})
                except RefusalError as refusal:
                    fired += 1
                    stray = _phantom_subject_names(refusal, parameters)
                    if stray:
                        leaked.add(label)
                        if _is_unreconciled(label, stray):
                            failures.append(
                                f"{label}({name}={kind}): subject names {stray}, which this "
                                "function has no parameter for"
                            )
                    break
                except Exception:  # noqa: BLE001 - other slips are test_guard_sweep's subject
                    continue
    return failures, leaked, fired


def test_no_refusal_names_a_keyword_its_caller_cannot_pass():
    failures, leaked, fired = _sweep()
    # The floor first: a binder that stopped building calls would report nothing wrong.
    assert fired > 3_500, f"only {fired} refusals fired; the sweep has stopped reaching them"
    assert not failures, (
        f"{len(failures)} refusals name a parameter of a helper rather than of the function "
        "the caller called; refuse in the caller's own terms, or reconcile it in "
        f"_LEAKED_HELPER_SUBJECTS:\n  " + "\n  ".join(failures)
    )
    # Downward-only: a reconciled leak that has been fixed, or is no longer reached, has
    # stopped standing for anything and the line goes.
    healed = sorted(set(_LEAKED_HELPER_SUBJECTS) - leaked)
    assert not healed, (
        "these no longer leak a callee's parameter name, or are no longer swept; strike "
        f"them from _LEAKED_HELPER_SUBJECTS: {healed}"
    )


def test_the_subject_reader_tells_a_list_from_a_sentence():
    """By text. Each of these was a false hit of some draft of `_phantom_subject_names`."""

    def refusal(subject: str) -> RefusalError:
        from anvilate.refusal import Remedy

        return RefusalError(
            "x", remedies=(Remedy(action="correct", subject=subject, source="a source"),)
        )

    parameters = {"velocity", "characteristic_length", "lead_angle", "worm_starts"}
    # A list of names, one of which is not a parameter: the thing this is for.
    assert _phantom_subject_names(
        refusal("velocity, characteristic_length, and pressure"), parameters
    ) == ["pressure"]
    # A list of names that are all parameters.
    assert not _phantom_subject_names(refusal("velocity and characteristic_length"), parameters)
    # A sentence carrying the offending value is not a list of names.
    assert not _phantom_subject_names(refusal("the lead_angle value -2.0"), parameters)
    assert not _phantom_subject_names(refusal("the worm_starts count -1"), parameters)
    # A single name, right or wrong, is the existing gate's business, not this one.
    assert not _phantom_subject_names(refusal("velocity"), parameters)
    # An unpunctuated noun phrase is not a list, however identifier-shaped its words.
    assert not _phantom_subject_names(refusal("carbon mass fraction"), {"carbon"})
    assert not _phantom_subject_names(refusal("worm_starts count"), {"worm_starts"})
    # A subject naming no parameter at all is not read as a list of them.
    assert not _phantom_subject_names(refusal("the bundled table and its edition"), parameters)

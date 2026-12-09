"""A refusal's remedy names what to act on (interaction-quality 2.2, 2.3)."""

from __future__ import annotations

import ast
import re

from conftest import library_sources

_IMPERATIVE = (
    r"(?:declare|supply|pass|state|add|provide|set|give|specify|use|fix|correct|change|"
    r"remove|name|delete|install|choose|pick|rename|lower|raise|increase|reduce|run)"
)
# An imperative whose object is only a pronoun, or nothing: "declare it", "fix this", a
# sentence that ends on the verb. The reader is told to act and not told on what.
_SUBJECTLESS = re.compile(
    rf"(?:^|[;.:—-]\s*|\band\s+|\bor\s+)({_IMPERATIVE})\s+"
    r"(it|this|that|them|one|something|these|those)\b"
    rf"|(?:^|[;.:—]\s*)({_IMPERATIVE})\s*[.;]?\s*$",
    re.IGNORECASE,
)
# An imperative with a real object — what the floor below counts, so a detector that stopped
# matching anything would fail rather than report a clean library.
_WITH_A_SUBJECT = re.compile(
    rf"(?:^|[;.:—]\s*|\band\s+|\bor\s+){_IMPERATIVE}\s+(?:the|a|an|each|every|its|`)\b",
    re.IGNORECASE,
)


def _message(node: ast.expr) -> str | None:
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        return node.value
    if isinstance(node, ast.JoinedStr):
        return "".join(v.value if isinstance(v, ast.Constant) else "{}" for v in node.values)
    if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Add):
        return (_message(node.left) or "") + (_message(node.right) or "")
    return None


def _refusals() -> list[tuple[str, str]]:
    found = []
    for path, tree in library_sources():
        for node in ast.walk(tree):
            if isinstance(node, ast.Raise) and isinstance(node.exc, ast.Call) and node.exc.args:
                text = _message(node.exc.args[0])
                if text is not None:
                    found.append((f"{path.name}:{node.lineno}", text))
    return found


def test_every_remedy_a_refusal_gives_names_what_to_act_on() -> None:
    refusals = _refusals()
    assert len(refusals) >= 5000, f"the scan read only {len(refusals)} refusal messages"
    remedies = [text for _, text in refusals if _WITH_A_SUBJECT.search(text)]
    assert len(remedies) >= 25, f"the detector recognised only {len(remedies)} remedies"
    subjectless = [
        f"{where}: {text[:100]!r}" for where, text in refusals if _SUBJECTLESS.search(text)
    ]
    assert subjectless == [], (
        "these refusals tell the reader to act and not on what — name the declaration, "
        f"the value or the file: {subjectless}"
    )


def test_the_remedy_gate_catches_a_pronoun_and_a_bare_imperative() -> None:
    """The attack: the two shapes it forbids are caught, and a named subject is not."""
    assert _SUBJECTLESS.search("a blank line reads as declared; state it or leave it out")
    assert _SUBJECTLESS.search("the store is stale; delete this")
    assert _SUBJECTLESS.search("no material was named. Declare.")
    assert not _SUBJECTLESS.search("declare constraints.min_safety_factor")
    assert not _SUBJECTLESS.search("state the assumption or leave the line out")


def test_a_raised_refusal_cannot_exist_without_a_structured_remedy() -> None:
    """The first raised-refusal contract: action, subject, and source are all required."""
    import pytest
    from pydantic import ValidationError

    from anvilate.refusal import RefusalError, Remedy

    with pytest.raises(ValidationError, match="blank"):
        Remedy(action="supply", subject=" ", source="the design basis")
    with pytest.raises(ValueError, match="at least one structured remedy"):
        RefusalError("cannot continue", remedies=())
    with pytest.raises(ValueError, match="cannot be blank"):
        Remedy.rendered(
            action="correct",
            subject="the rejected field",
            source="the published schema",
            text=" ",
        )

    rendered = Remedy.rendered(
        action="correct",
        subject="the rejected field",
        source="the published schema",
        text="keep this established repair text exactly",
    )
    assert str(rendered) == "keep this established repair text exactly"
    assert rendered.model_dump() == {
        "action": "correct",
        "subject": "the rejected field",
        "source": "the published schema",
    }


def _pack_screens() -> list[tuple[str, object, object]]:
    """Every pack screen with the element model its first parameter takes."""
    import importlib
    import inspect

    from anvilate.modules import MODULE_MANIFESTS

    found = []
    for manifest in MODULE_MANIFESTS.manifests:
        module = importlib.import_module(f"anvilate.packs.{manifest.id}")
        for screen in manifest.screens:
            function = getattr(module, screen)
            first = next(iter(inspect.signature(function).parameters.values()), None)
            annotation = None if first is None else first.annotation
            model = getattr(module, annotation, None) if isinstance(annotation, str) else annotation
            found.append((f"{manifest.id}.{screen}", function, model))
    return found


def test_a_gap_that_says_which_field_to_declare_names_a_field_that_exists() -> None:
    """A remedy naming `applied_lod` is an instruction the reader cannot carry out.

    Over the reasons a screen gives for a check it could not run (`unavailable=`), against
    the fields of the element that screen takes — read from its own signature, so a reason
    moved to another screen is checked against that screen's element. A reason may also name
    something else the reader can act on, such as the screen to use instead, so a symbol the
    pack exports counts too; what fails is a name that is neither.
    """
    import ast
    import importlib
    import re

    from conftest import library_sources

    models = {}
    for name, _function, model in _pack_screens():
        if model is not None and hasattr(model, "model_fields"):
            models[name.split(".")[1]] = (name, set(model.model_fields))
    assert len(models) >= 20, sorted(models)

    named = 0
    wrong = []
    for path, tree in library_sources():
        if path.parent.name != "packs":
            continue
        for function in ast.walk(tree):
            if not isinstance(function, ast.FunctionDef) or function.name not in models:
                continue
            where, fields = models[function.name]
            pack = importlib.import_module(f"anvilate.packs.{path.stem}")
            for node in ast.walk(function):
                if not isinstance(node, ast.Call):
                    continue
                for keyword in node.keywords:
                    if keyword.arg != "unavailable":
                        continue
                    reason = " ".join(
                        part.value
                        for part in ast.walk(keyword.value)
                        if isinstance(part, ast.Constant) and isinstance(part.value, str)
                    )
                    for field in re.findall(r"`([a-z_]+)`", reason):
                        named += 1
                        if field not in fields and not hasattr(pack, field):
                            wrong.append(
                                f"{where} names `{field}`, which is neither a field of its "
                                "element nor a symbol its pack carries"
                            )
    assert named >= 15, f"only {named} field names were read out of the gaps' reasons"
    assert not wrong, wrong


_SUBJECT_PARTS = re.compile(r",\s*|\s+and\s+|\s+or\s+|/")


def _subject_tokens(subject: str) -> list[str]:
    """The parameters one subject names.

    A subject may name a RELATION between parameters, because many refusals are about
    one: "pressure, diameter, and allowable_stress must be positive". Each name in such a
    list has to be a real parameter, so the list is split rather than skipped — the Oxford
    comma leaves "and allowable_stress", which is the same name.
    """
    out = []
    for part in _SUBJECT_PARTS.split(subject):
        part = re.sub(r"^(?:and|or)\s+", "", part.strip())
        if part:
            out.append(part)
    return out


def _literal_subjects(fn: ast.AST) -> list[tuple[str, int]]:
    found = []
    for node in ast.walk(fn):
        if isinstance(node, ast.Call):
            for kw in node.keywords:
                if kw.arg == "subject" and isinstance(kw.value, ast.Constant):
                    if isinstance(kw.value.value, str):
                        found.append((kw.value.value, node.lineno))
    return found


_A_NAME = re.compile(r"^[a-z][a-z0-9]*(?:_[a-z0-9]+)*$")


def _all_parameters(fn: ast.AST) -> set[str]:
    """Every parameter of a helper, positional ones included.

    What a shared helper is CHECKED against, as opposed to what it is checked FOR: a
    private helper may take its arguments positionally (`_check_thin_wall_scope(radius_mm,
    thickness_mm, label, subject)`) and still carry a subject that has to agree with every
    caller. Scoping the whole sweep to keyword-only functions skipped 495 of those pairs
    and three real defects with them.
    """
    args = fn.args
    return {a.arg for a in args.posonlyargs + args.args + args.kwonlyargs}


def _keyword_only(fn: ast.AST) -> set[str] | None:
    """This library's analysis front door: every argument keyword-only, no mapping to read.

    `None` for anything else — a method, a document reader taking one mapping, a function
    with positional arguments — because there a subject may legitimately name a key of
    something passed in rather than an argument of the call.
    """
    if not isinstance(fn, ast.FunctionDef | ast.AsyncFunctionDef):
        return None
    args = fn.args
    if args.args or args.posonlyargs or args.vararg or not args.kwonlyargs:
        return None
    return {k.arg for k in args.kwonlyargs}


def _constant_arguments(call: ast.Call, helper: ast.AST) -> set[str]:
    """The helper parameters this call site fills with a literal.

    A value the caller cannot influence is not the caller's to correct. `lead_angle` calls
    the shared screw geometry as `_geometry(mean_diameter, lead, 0.0)`, so the friction
    refusals in it cannot fire from there at all and a subject naming
    `friction_coefficient` implicates nothing of the caller's. Without this the sweep
    reports that call, and the only honest alternatives would be an allowlist or a
    refactor of working code.
    """
    names = [a.arg for a in helper.args.posonlyargs + helper.args.args]
    fixed = {
        name
        for name, value in zip(names, call.args, strict=False)
        if isinstance(value, ast.Constant)
    }
    return fixed | {kw.arg for kw in call.keywords if kw.arg and isinstance(kw.value, ast.Constant)}


def _defaulted_subject(fn: ast.AST) -> str | None:
    """The literal a `subject` parameter falls back to.

    Threading the caller's name down replaces a literal with `subject=subject`, which an
    AST sweep cannot read — so without this the sweep goes blind to the defect the moment
    it is fixed, and a caller silently dropping back to the default would pass. The
    default is checked against exactly those callers that do not pass one.
    """
    args = fn.args
    names = [a.arg for a in args.posonlyargs + args.args]
    for name, default in zip(names[len(names) - len(args.defaults) :], args.defaults, strict=True):
        if name == "subject" and isinstance(default, ast.Constant):
            if isinstance(default.value, str):
                return default.value
    for name, default in zip([a.arg for a in args.kwonlyargs], args.kw_defaults, strict=True):
        if name == "subject" and isinstance(default, ast.Constant):
            if isinstance(default.value, str):
                return default.value
    return None


def _supplies_subject(call: ast.Call, helper: ast.AST) -> bool:
    positional = [a.arg for a in helper.args.posonlyargs + helper.args.args]
    if "subject" in positional[: len(call.args)]:
        return True
    return any(kw.arg == "subject" for kw in call.keywords)


def test_a_refusals_subject_names_a_parameter_the_caller_actually_has() -> None:
    """`subject=` is how an agent is told which input to correct, so a subject naming
    something the function does not take is a repair nobody can apply.

    Two readings, and the second is the one that found everything. A function's own
    subject is checked against its own parameters, which is clean across the library — a
    name written beside the signature it has to agree with stays right. A **shared private
    helper's** subject is checked against every same-module caller's parameters, which is
    where a name goes wrong invisibly, because it is written away from that signature and
    is right for one caller:

    - the ASME head forms serve an ellipsoidal head (`diameter`) and a torispherical one
      (`crown_radius`), and one guard named both;
    - `rc_beam_nominal_moment` takes `steel_area` while the two sections sharing its
      stress-block guard take `tension_steel_area`;
    - a guard shared by a function GIVEN a quantity and one that COMPUTES it named the
      computed one for both — the nucleate-boiling pair, and two wall sizers whose
      critical-ratio refusal told the caller to correct the wall it had just returned;
    - a guard shared by a function taking a scalar and one taking a COLLECTION of them
      named the scalar: `open_section_torsion_constant` takes `rectangles`,
      `composite_curved_beam_stress` takes `strips`, `render_plate_3mf` takes `objects`.

    Each now threads the caller's own name down, beside the label most of them already
    threaded for the message.

    Three exclusions, each because the subject is then not naming an argument at all. The
    helper is not held to being keyword-only, only its callers: a reader that takes one
    mapping may legitimately name a key of it, while a private helper may be positional
    and still shares a subject (scoping the whole sweep to keyword-only functions skipped
    495 pairs and four defects). A subject token that is not an identifier is prose, and
    `element_params.profile` is a path in the Design Spec. And a parameter the call site
    fills with a literal is excused, because a value the caller cannot influence is not
    the caller's to correct.
    """
    direct: list[str] = []
    shared: list[str] = []
    checked = 0
    for path, tree in library_sources():
        functions = {
            node.name: node
            for node in tree.body
            if isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef)
        }
        callers: dict[str, set[str]] = {name: set() for name in functions}
        constant: dict[tuple[str, str], set[str]] = {}
        takes_default: dict[str, set[str]] = {}
        for name, fn in functions.items():
            for node in ast.walk(fn):
                if isinstance(node, ast.Call) and isinstance(node.func, ast.Name):
                    if node.func.id in callers and node.func.id != name:
                        callers[node.func.id].add(name)
                        constant[node.func.id, name] = _constant_arguments(
                            node, functions[node.func.id]
                        )
                        if not _supplies_subject(node, functions[node.func.id]):
                            takes_default.setdefault(node.func.id, set()).add(name)
        for name, fn in functions.items():
            front_door = _keyword_only(fn)
            if front_door is None and not name.startswith("_"):
                continue
            if front_door is None and not callers[name]:
                continue
            params = _all_parameters(fn) if front_door is None else front_door
            inherited = _defaulted_subject(fn)
            reached = [(subject, line, None) for subject, line in _literal_subjects(fn)]
            if inherited is not None:
                reached.append((inherited, fn.lineno, takes_default.get(name, set())))
            for subject, line, only in reached:
                tokens = [t for t in _subject_tokens(subject) if _A_NAME.match(t)]
                checked += 1
                if name.startswith("_"):
                    for caller in sorted(callers[name] if only is None else only):
                        reachable = _keyword_only(functions[caller])
                        if reachable is None:
                            continue
                        excused = reachable | constant.get((name, caller), set())
                        stray = [t for t in tokens if t not in excused]
                        if stray:
                            shared.append(
                                f"{path.name}:{line} {name} called by {caller}: "
                                f"subject={subject!r} names {stray}, which {caller} "
                                f"does not take"
                            )
                else:
                    stray = [t for t in tokens if t not in params]
                    if stray:
                        direct.append(
                            f"{path.name}:{line} {name}: subject={subject!r} names {stray}"
                        )
    assert checked >= 3000, f"the sweep read only {checked} literal subjects"
    assert direct == [], direct
    assert shared == [], shared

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


def test_a_refusals_subject_names_a_parameter_the_caller_actually_has() -> None:
    """`subject=` is how an agent is told which input to correct, so a subject naming
    something the function does not take is a repair nobody can apply.

    Two readings, and the second is the one that found anything. A function's own subject
    is checked against its own parameters. A **shared private helper's** subject is checked
    against every same-module caller's parameters, because that is where a name goes wrong
    invisibly: the ASME head forms are shared between an ellipsoidal head, which takes a
    `diameter`, and a torispherical one, which takes a `crown_radius`, and one guard named
    both — so each caller was told to correct a parameter it does not have. The same shape
    sat in `rc_beam_nominal_moment`, whose steel is `steel_area` and whose shared guard
    said `tension_steel_area`. Both now pass the caller's own name down.

    A dotted subject is excused: `element_params.profile` names a path in the Design Spec
    document, which is what a reader of that document should say.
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
        for name, fn in functions.items():
            for node in ast.walk(fn):
                if isinstance(node, ast.Call) and isinstance(node.func, ast.Name):
                    if node.func.id in callers and node.func.id != name:
                        callers[node.func.id].add(name)
        for name, fn in functions.items():
            params = _keyword_only(fn)
            if params is None:
                continue
            for subject, line in _literal_subjects(fn):
                tokens = [t for t in _subject_tokens(subject) if "." not in t]
                checked += 1
                if name.startswith("_"):
                    for caller in sorted(callers[name]):
                        reachable = _keyword_only(functions[caller])
                        if reachable is None:
                            continue
                        stray = [t for t in tokens if t not in params | reachable]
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

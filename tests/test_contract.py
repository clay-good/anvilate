"""The analysis-library contract gates (openspec: analysis-library).

Four promises the library makes are enforced here rather than by convention:

- the public surface is explicitly enumerated (``docs/api/analysis-public-surface.txt``),
  so an addition is a deliberate act and a removal has to face the deprecation policy;
- every analysis module is listed in the package docstring's module index, so a module
  cannot ship without appearing in the API docs;
- the package aggregate ``__all__`` and the per-module ``__all__`` lists agree, so a
  symbol cannot be public in a module yet silently missing from ``anvilate.analysis``;
- every analysis module is exercised by at least one runnable example under
  ``examples/``, so no module ships as bare API with no demonstrated decision.
"""

from __future__ import annotations

import ast
import importlib
import inspect
import math
import pkgutil
import re
import types
from pathlib import Path

import pytest

import anvilate as anvilate_pkg
import anvilate.analysis as analysis_pkg
from conftest import library_sources, parsed_source, source_text

_REPO = Path(__file__).resolve().parent.parent
_MANIFEST = _REPO / "docs" / "api" / "analysis-public-surface.txt"
_EXAMPLES = _REPO / "examples"
_TESTS = Path(__file__).resolve().parent


def _module_names() -> list[str]:
    """The public analysis modules — the shipped surface these gates are about.

    A leading underscore means a shared implementation detail rather than a physics
    module: it has no place in the API table of contents and no example of its own.
    ``test_a_private_analysis_module_exports_nothing`` is what keeps that exclusion
    from becoming a way to ship public surface unnoticed.
    """
    return sorted(
        m.name for m in pkgutil.iter_modules(analysis_pkg.__path__) if not m.name.startswith("_")
    )


def _private_module_names() -> list[str]:
    return sorted(
        m.name for m in pkgutil.iter_modules(analysis_pkg.__path__) if m.name.startswith("_")
    )


def _live_surface() -> set[str]:
    """The public surface as ``module.symbol`` lines, from each module's __all__."""
    surface = set()
    for name in _module_names():
        module = importlib.import_module(f"anvilate.analysis.{name}")
        for symbol in module.__all__:
            surface.add(f"{name}.{symbol}")
    return surface


def _manifest_surface() -> set[str]:
    lines = _MANIFEST.read_text().splitlines()
    return {line.strip() for line in lines if line.strip() and not line.startswith("#")}


def test_every_module_declares_its_public_surface():
    for name in _module_names():
        module = importlib.import_module(f"anvilate.analysis.{name}")
        assert hasattr(module, "__all__"), (
            f"anvilate.analysis.{name} has no __all__; every analysis module must "
            "declare its public surface explicitly"
        )


def test_package_aggregate_matches_module_alls():
    per_module = set()
    for name in _module_names():
        per_module |= set(importlib.import_module(f"anvilate.analysis.{name}").__all__)
    aggregate = set(analysis_pkg.__all__)
    missing = sorted(per_module - aggregate)
    stray = sorted(aggregate - per_module)
    assert not missing, (
        f"public in a module __all__ but not re-exported by anvilate.analysis: {missing}"
    )
    assert not stray, f"in anvilate.analysis.__all__ but no module claims them: {stray}"


def test_every_aggregate_symbol_resolves():
    for symbol in analysis_pkg.__all__:
        assert getattr(analysis_pkg, symbol, None) is not None, (
            f"anvilate.analysis.__all__ names {symbol!r} but it does not resolve"
        )


def test_public_surface_matches_manifest():
    live = _live_surface()
    manifest = _manifest_surface()
    added = sorted(live - manifest)
    removed = sorted(manifest - live)
    message = []
    if added:
        message.append(f"new public symbols not in the manifest (add them deliberately): {added}")
    if removed:
        message.append(
            "symbols in the manifest but gone from the code (removals require a "
            f"deprecation path per the analysis-library spec): {removed}"
        )
    assert not message, (
        "public surface drifted from docs/api/analysis-public-surface.txt\n" + "\n".join(message)
    )


def test_every_module_has_a_runnable_example():
    example_text = "\n".join(p.read_text() for p in _EXAMPLES.glob("*.py"))
    uncovered = []
    for name in _module_names():
        symbols = importlib.import_module(f"anvilate.analysis.{name}").__all__
        pattern = re.compile(r"\b(" + "|".join(map(re.escape, symbols)) + r")\b")
        if not pattern.search(example_text):
            uncovered.append(name)
    assert not uncovered, f"analysis modules with no runnable example under examples/: {uncovered}"


def test_a_private_analysis_module_exports_nothing():
    """The exclusion above is only safe while a private module is genuinely private."""
    for name in _private_module_names():
        module = importlib.import_module(f"anvilate.analysis.{name}")
        assert getattr(module, "__all__", None) == [], (
            f"anvilate.analysis.{name} is private (leading underscore) but declares "
            f"__all__ = {getattr(module, '__all__', None)!r}; a module with public "
            "symbols must be public, so the manifest, docstring and example gates see it"
        )


def test_every_module_is_listed_in_the_package_docstring():
    # The package docstring is the library's table of contents: one ``- :mod:`` bullet
    # per analysis module. A module that ships without its bullet is invisible to
    # anyone reading the API docs, and the manifest gate above cannot see the omission
    # because it only compares symbols.
    listed = set(
        re.findall(r"^- :mod:`~anvilate\.analysis\.(\w+)`", analysis_pkg.__doc__ or "", re.M)
    )
    modules = set(_module_names())
    unlisted = sorted(modules - listed)
    stale = sorted(listed - modules)
    assert not unlisted, (
        "analysis modules with no ``- :mod:`` bullet in the anvilate.analysis package "
        f"docstring: {unlisted}"
    )
    assert not stale, (
        f"the anvilate.analysis package docstring lists modules that no longer exist: {stale}"
    )


def test_no_exported_symbol_shadows_its_own_module():
    # The package re-exports every module's symbols into one flat namespace, so a function
    # whose name equals a module stem rebinds the package attribute over the submodule:
    # ``import anvilate.analysis.radiation_pressure as m`` then binds the *function*, and
    # ``m.photon_momentum`` raises AttributeError. The manifest and __all__ gates above cannot
    # see this, because both sides of the comparison agree -- only the attribute type differs.
    modules = set(_module_names())
    assert len(modules) > 200, f"the module sweep found only {len(modules)}"
    shadowed = sorted(modules & set(analysis_pkg.__all__))
    assert not shadowed, (
        "exported symbols that collide with an analysis module name, making "
        f"``import anvilate.analysis.<name> as m`` return the function instead: {shadowed}"
    )
    # And prove the property directly rather than only by name comparison.
    for name in _module_names():
        attribute = getattr(analysis_pkg, name)
        assert isinstance(attribute, types.ModuleType), (
            f"anvilate.analysis.{name} resolves to {attribute!r}, not the submodule"
        )


# --- The same contract, for the cross-cutting layers ----------------------------------
#
# Every gate above scopes to ``anvilate.analysis``. That was right when the analysis
# library was the whole shipped surface, and it stopped being right as the cross-cutting
# layers grew: fifteen top-level modules now export 134 public symbols under no contract at
# all. The practice had held anyway — all ten already declared ``__all__`` and documented
# every callable — but nothing was enforcing it, and an unenforced convention is one
# careless commit from being a former convention.

_CORE_MANIFEST = _REPO / "docs" / "api" / "core-public-surface.txt"


def _core_module_names() -> list[str]:
    """The top-level, non-package modules of ``anvilate`` — the cross-cutting layers."""
    return sorted(m.name for m in pkgutil.iter_modules(anvilate_pkg.__path__) if not m.ispkg)


def _core_live_surface() -> set[str]:
    surface = set()
    for name in _core_module_names():
        module = importlib.import_module(f"anvilate.{name}")
        for symbol in module.__all__:
            surface.add(f"{name}.{symbol}")
    return surface


def test_every_core_module_declares_its_public_surface():
    for name in _core_module_names():
        module = importlib.import_module(f"anvilate.{name}")
        assert hasattr(module, "__all__"), (
            f"anvilate.{name} has no __all__; every shipped module must declare its "
            "public surface explicitly, not leave it to whatever happens to be importable"
        )


def test_the_core_public_surface_matches_its_manifest():
    """Growing the top-level public surface is a deliberate act with a diff."""
    live = _core_live_surface()
    recorded = {
        line.strip()
        for line in _CORE_MANIFEST.read_text().splitlines()
        if line.strip() and not line.startswith("#")
    }
    added = sorted(live - recorded)
    removed = sorted(recorded - live)
    assert not added, (
        "public symbols in a top-level module's __all__ with no line in "
        f"docs/api/core-public-surface.txt: {added}"
    )
    assert not removed, (
        f"docs/api/core-public-surface.txt names symbols that no longer exist: {removed}"
    )


def test_every_core_module_is_listed_in_the_package_docstring():
    """The package docstring is the library's table of contents, and it was half a list.

    Four modules shipped in one session without a bullet between them. The manifest gate
    cannot see that omission — it compares symbols, and a module absent from the docstring
    still exports its symbols correctly. This is the gate that sees it.
    """
    listed = set(re.findall(r"^- :mod:`anvilate\.(\w+)`", anvilate_pkg.__doc__ or "", re.M))
    modules = set(_core_module_names())
    unlisted = sorted(modules - listed)
    assert not unlisted, (
        "top-level modules with no ``- :mod:`` bullet in the anvilate package docstring: "
        f"{unlisted}"
    )


def test_every_public_core_callable_has_a_docstring():
    undocumented = []
    for name in _core_module_names():
        module = importlib.import_module(f"anvilate.{name}")
        for symbol in module.__all__:
            obj = getattr(module, symbol)
            if not (inspect.isfunction(obj) or inspect.isclass(obj)):
                continue
            if not (obj.__doc__ or "").strip():
                undocumented.append(f"{name}.{symbol}")
    assert not undocumented, (
        f"public callables in the cross-cutting layers with no docstring: {undocumented}"
    )


def test_the_core_surface_gates_can_actually_detect_what_they_claim_to():
    """Prove the gates fail on a violation, rather than trusting that they would.

    A manifest gate that compares two sets built from the same source passes forever.
    These build the live side from the imported modules and the recorded side from the
    file on disk, so the comparison is real — and this asserts that by perturbing each
    side in turn.
    """
    live = _core_live_surface()
    assert live, "the live core surface came back empty, so every comparison is vacuous"
    recorded = {
        line.strip()
        for line in _CORE_MANIFEST.read_text().splitlines()
        if line.strip() and not line.startswith("#")
    }
    # An added symbol and a removed one are each visible from exactly one side.
    assert sorted((live | {"explore.brand_new_symbol"}) - recorded) == ["explore.brand_new_symbol"]
    assert sorted((recorded | {"explore.deleted_symbol"}) - live) == ["explore.deleted_symbol"]
    # And the docstring gate reads a real table of contents, not an empty string.
    listed = set(re.findall(r"^- :mod:`anvilate\.(\w+)`", anvilate_pkg.__doc__ or "", re.M))
    assert "explore" in listed and "verification" in listed
    assert "not_a_module" not in listed


def test_every_public_callable_has_a_docstring():
    for symbol in analysis_pkg.__all__:
        obj = getattr(analysis_pkg, symbol)
        if callable(obj):
            assert obj.__doc__, f"public callable anvilate.analysis.{symbol} has no docstring"


# -- derivation coverage ---------------------------------------------------
#
# The calculation-report spec requires a check to declare the work behind its
# verdict. Coverage is being backfilled pack by pack, so the gate below pins the
# checks that already declare a derivation: adding one is free, and dropping one
# fails the build. The pending list is the remaining work, named rather than
# silently absent.

_CHECKS_WITH_DERIVATIONS = {
    "bending",
    "block shear",
    "bolt shear",
    "bolt tension",
    "buckling",
    "combined tension+shear",
    "concrete bearing",
    "edge tear-out",
    "gross yielding",
    "net rupture",
    "interaction",
    "net tension",
    "pin bearing",
    "plate bearing",
    "plate bending",
    "joist shear",
    "shear rupture",
    "shear yielding",
    "weld shear",
}


def _structural_entries():
    """One scorecard entry per structural-pack check, from a screened assembly."""
    from anvilate.analysis import CrossSection
    from anvilate.packs.structural import (
        BasePlate,
        BeamColumnMember,
        BeamMember,
        BoltedConnection,
        ColumnMember,
        ConcreteBearing,
        GussetPlate,
        LiftingLug,
        LoadType,
        ShearPlate,
        Support,
        TensionMember,
        WeldedConnection,
        screen_base_plate,
        screen_beam_column,
        screen_beam_member,
        screen_bolted_connection,
        screen_column_member,
        screen_concrete_bearing,
        screen_gusset_plate,
        screen_lifting_lug,
        screen_shear_plate,
        screen_tension_member,
        screen_welded_connection,
    )
    from anvilate.units import Quantity

    section = CrossSection.rectangular(
        width=Quantity.parse("50 mm"), height=Quantity.parse("50 mm")
    )
    entries = []
    entries.extend(
        screen_beam_member(
            BeamMember(
                name="joist",
                section=CrossSection.rectangular(
                    width=Quantity.parse("100 mm"), height=Quantity.parse("150 mm")
                ),
                length=Quantity.parse("4 m"),
                support=Support.SIMPLY_SUPPORTED,
                load_type=LoadType.DISTRIBUTED,
                load=Quantity.parse("5 kN/m"),
                material="ASTM-A36",
            ),
            required_safety_factor=1.5,
        ).entries
    )
    entries.extend(
        screen_lifting_lug(
            LiftingLug(
                name="lug",
                width=Quantity.parse("80 mm"),
                hole_diameter=Quantity.parse("25 mm"),
                thickness=Quantity.parse("12 mm"),
                load=Quantity.parse("50 kN"),
                material="ASTM-A36",
            ),
            required_safety_factor=2.0,
        ).entries
    )
    entries.extend(
        screen_column_member(
            ColumnMember(
                name="post",
                section=section,
                length=Quantity.parse("3000 mm"),
                axial_load=Quantity.parse("40 kN"),
                material="ASTM-A36",
            ),
            required_safety_factor=2.0,
        ).entries
    )
    entries.extend(
        screen_concrete_bearing(
            ConcreteBearing(
                name="pedestal",
                bearing_area=Quantity.parse("40000 mm^2"),
                support_area=Quantity.parse("250000 mm^2"),
                concrete_strength=Quantity.parse("28 MPa"),
                load=Quantity.parse("600 kN"),
            ),
            required_safety_factor=2.0,
        ).entries
    )
    entries.extend(
        screen_bolted_connection(
            BoltedConnection(
                name="clevis",
                bolt_diameter=Quantity.parse("16 mm"),
                shear_planes=2,
                plate_thickness=Quantity.parse("10 mm"),
                load=Quantity.parse("60 kN"),
                edge_distance=Quantity.parse("30 mm"),
                tension=Quantity.parse("25 kN"),
                bolt_material="ASTM-A36",
                plate_material="ASTM-A36",
            ),
            required_safety_factor=1.5,
        ).entries
    )
    entries.extend(
        screen_welded_connection(
            WeldedConnection(
                name="seam",
                leg_size=Quantity.parse("8 mm"),
                weld_length=Quantity.parse("160 mm"),
                load=Quantity.parse("50 kN"),
                electrode_strength=Quantity.parse("483 MPa"),
            ),
            required_safety_factor=2.0,
        ).entries
    )
    entries.extend(
        screen_tension_member(
            TensionMember(
                name="tie",
                gross_area=Quantity.parse("1200 mm^2"),
                net_area=Quantity.parse("1000 mm^2"),
                shear_lag_factor=0.85,
                load=Quantity.parse("200 kN"),
                material="ASTM-A36",
            ),
            required_safety_factor=1.5,
        ).entries
    )
    entries.extend(
        screen_base_plate(
            BasePlate(
                name="bp",
                width=Quantity.parse("300 mm"),
                depth=Quantity.parse("300 mm"),
                axial_load=Quantity.parse("500 kN"),
                concrete_strength=Quantity.parse("25 MPa"),
                plate_thickness=Quantity.parse("25 mm"),
                cantilever=Quantity.parse("75 mm"),
                plate_material="ASTM-A36",
            ),
            required_safety_factor=1.5,
        ).entries
    )
    entries.extend(
        screen_gusset_plate(
            GussetPlate(
                name="gusset",
                net_shear_area=Quantity.parse("3000 mm^2"),
                net_tension_area=Quantity.parse("1200 mm^2"),
                load=Quantity.parse("400 kN"),
                material="ASTM-A36",
            ),
            required_safety_factor=2.0,
        ).entries
    )
    entries.extend(
        screen_shear_plate(
            ShearPlate(
                name="tab",
                gross_shear_area=Quantity.parse("2400 mm^2"),
                net_shear_area=Quantity.parse("1800 mm^2"),
                load=Quantity.parse("250 kN"),
                material="ASTM-A36",
            ),
            required_safety_factor=1.5,
        ).entries
    )
    entries.extend(
        screen_beam_column(
            BeamColumnMember(
                name="bc",
                section=section,
                length=Quantity.parse("3 m"),
                axial_load=Quantity.parse("300 kN"),
                moment=Quantity.parse("20 kN*m"),
                material="ASTM-A36",
            ),
            required_safety_factor=1.5,
        ).entries
    )
    return entries


def test_checks_that_declare_a_derivation_keep_declaring_one():
    missing = [
        entry.name
        for entry in _structural_entries()
        if entry.derivation is None
        and any(check in entry.name for check in _CHECKS_WITH_DERIVATIONS)
    ]
    assert not missing, (
        f"these checks used to carry a worked derivation and no longer do: {missing}"
    )


def test_declared_derivations_are_fully_substitutable():
    # A derivation whose formula names a symbol it never declares would render a
    # bare symbol where a value belongs, so the report would refuse to show it as
    # worked. Catch that here rather than in a silently-degraded report.
    for entry in _structural_entries():
        if entry.derivation is None:
            continue
        assert entry.derivation.unresolved_symbols() == (), (
            f"{entry.name} declares a formula using symbols it never supplies: "
            f"{entry.derivation.unresolved_symbols()}"
        )


def test_declared_derivations_cite_their_source():
    for entry in _structural_entries():
        if entry.derivation is not None:
            assert entry.derivation.citation, f"{entry.name} has a derivation with no citation"


def _fold(node: ast.AST, constants: dict[str, object]) -> object | None:
    """The numeric value of an expected-value expression, or None if it is not one.

    ``ast.literal_eval`` raises on anything that is not a bare literal, and the gate used
    to swallow that and move on — so every expression-valued expectation was invisible.
    This folds the arithmetic a test actually writes (a product, a power, a negation) and
    resolves module-level constants defined in the same file.
    """
    if isinstance(node, ast.Constant):
        return node.value if isinstance(node.value, (int, float)) else None
    if isinstance(node, ast.Name):
        return constants.get(node.id)
    if isinstance(node, ast.UnaryOp) and isinstance(node.op, (ast.USub, ast.UAdd)):
        inner = _fold(node.operand, constants)
        if inner is None:
            return None
        return -inner if isinstance(node.op, ast.USub) else inner
    if isinstance(node, ast.BinOp):
        left, right = _fold(node.left, constants), _fold(node.right, constants)
        if left is None or right is None:
            return None
        try:
            if isinstance(node.op, ast.Mult):
                return left * right
            if isinstance(node.op, ast.Div):
                return left / right
            if isinstance(node.op, ast.Pow):
                return left**right
            if isinstance(node.op, ast.Add):
                return left + right
            if isinstance(node.op, ast.Sub):
                return left - right
        except (ArithmeticError, TypeError, ValueError):  # pragma: no cover - not an expectation
            return None
    return None


def _disarmed_approx_sites(root: Path | None = None) -> list[str]:
    """Every pytest.approx call whose rel= is swamped by the default abs=1e-12 floor."""
    offenders: list[str] = []
    base = _TESTS if root is None else root
    for path in sorted(base.rglob("test_*.py")):
        tree = parsed_source(path)
        constants: dict[str, object] = {}
        for node in tree.body:
            if isinstance(node, ast.Assign) and len(node.targets) == 1:
                target = node.targets[0]
                if isinstance(target, ast.Name):
                    value = _fold(node.value, {})
                    if value is not None:
                        constants[target.id] = value
        for node in ast.walk(tree):
            if not isinstance(node, ast.Call):
                continue
            func = node.func
            name = func.attr if isinstance(func, ast.Attribute) else getattr(func, "id", None)
            if name != "approx":
                continue
            if any(keyword.arg == "abs" for keyword in node.keywords):
                continue
            # The keyword form has no positional args at all, so requiring one skipped it.
            expected_node = (
                node.args[0]
                if node.args
                else next((kw.value for kw in node.keywords if kw.arg == "expected"), None)
            )
            if expected_node is None:
                continue
            expected = _fold(expected_node, constants)
            if isinstance(expected, (int, float)) and 0 < abs(expected) < 1e-9:
                offenders.append(f"{path.name}:{node.lineno} approx({expected!r}) with no abs=")
    return offenders


def test_no_assertion_is_disarmed_by_the_approx_absolute_floor():
    # pytest.approx applies a DEFAULT abs=1e-12 alongside whatever rel= is written, and
    # takes whichever tolerance is looser. On a sub-nanoscale quantity that floor is
    # enormous relative to the value itself — for a 1.67e-27 kg proton mass it is 1e15
    # times the number — so the rel= is silently disarmed and the assertion degenerates
    # to "the answer is small". That is a silent green of exactly the kind this library
    # exists to refuse: a formula wrong by orders of magnitude still passes.
    #
    # Fix such a site by asserting in a scaled unit (pm, ps, pW, u) so the magnitude is
    # order-one, or by passing an explicit abs= sized to the value. Comparisons against
    # a literal zero are exempt: there the absolute floor is the whole point.
    offenders = sorted(_disarmed_approx_sites())
    assert not offenders, (
        "these assertions are swamped by pytest.approx's default abs=1e-12, so their rel= "
        f"tolerance does nothing; assert in a scaled unit or pass an explicit abs=: {offenders}"
    )


def test_the_approx_gate_sees_the_forms_it_used_to_walk_past(tmp_path):
    """The reader has to read what is written, not only what is spelled as a bare literal.

    The gate resolved its expected value with ``ast.literal_eval`` and skipped anything
    that raised — which is *every* expression. ``approx(1.67 * 1e-27)``, ``approx(10**-27)``
    and ``approx(PROTON_MASS)`` all slipped through, as did the ``approx(expected=...)``
    keyword form (no positional args at all) and every file in a ``tests/`` subdirectory.
    An audit instrumented pytest.approx over the whole suite and found 38 live disarmed
    sites, none of them visible to this gate, because each was written as an expression.

    So the gate now folds constant arithmetic, resolves module-level constants in the same
    file, and reads the keyword form. This test is the proof: each form below must be
    caught, and the order-one control must not be.
    """
    sample = tmp_path / "test_sample.py"
    sample.write_text(
        "PROTON_MASS = 1.6726e-27\n"
        "def test_a():\n"
        "    assert x == pytest.approx(1.67e-27)\n"  # bare literal, caught before
        "    assert x == pytest.approx(1.67 * 1e-27)\n"  # folded product
        "    assert x == pytest.approx(10**-27)\n"  # folded power
        "    assert x == pytest.approx(-1.67e-27)\n"  # folded unary minus
        "    assert x == pytest.approx(PROTON_MASS)\n"  # module-level constant
        "    assert x == pytest.approx(expected=1.67e-27)\n"  # keyword form
        "    assert x == pytest.approx(1.67e-27, abs=1e-30)\n"  # armed: not an offender
        "    assert x == pytest.approx(9.81)\n"  # order-one: not an offender
        "    assert x == pytest.approx(0.0)\n"  # zero is exempt by design
    )
    caught = sorted(_disarmed_approx_sites(root=tmp_path))
    assert len(caught) == 6, caught
    for line in (3, 4, 5, 6, 7, 8):
        assert any(f":{line} " in site for site in caught), (line, caught)
    for line in (9, 10, 11):
        assert not any(f":{line} " in site for site in caught), (line, caught)

    # And a subdirectory is not a hiding place.
    nested = tmp_path / "nested"
    nested.mkdir()
    (nested / "test_deep.py").write_text("def test_b():\n    assert x == pytest.approx(1.67e-27)\n")
    assert any("test_deep.py" in site for site in _disarmed_approx_sites(root=tmp_path))


def _citation_authorities() -> list[str]:
    path = _REPO / "docs" / "api" / "citation-authorities.txt"
    return [
        line.strip()
        for line in path.read_text(encoding="utf-8").splitlines()
        if line.strip() and not line.startswith("#")
    ]


def _uncited_manifest() -> set[str]:
    path = _REPO / "docs" / "api" / "uncited-symbols.txt"
    return {
        line.strip()
        for line in path.read_text(encoding="utf-8").splitlines()
        if line.strip() and not line.startswith("#")
    }


def _uncited_symbols() -> set[str]:
    """Public analysis symbols naming no source, in their own docstring or their module's."""
    import importlib
    import inspect

    authorities = _citation_authorities()

    def cited(text: str) -> bool:
        return any(token in text for token in authorities)

    missing: set[str] = set()
    for entry in _manifest_surface():
        module_name, _, symbol = entry.partition(".")
        try:
            module = importlib.import_module(f"anvilate.analysis.{module_name}")
            obj = getattr(module, symbol)
        except (ImportError, AttributeError):  # pragma: no cover - the surface gate catches this
            continue
        own = inspect.getdoc(obj) or ""
        if cited(own):
            continue
        # A module-level `Sources:` line covers the symbols that were in the module when
        # it was written, and those are enumerated. It must NOT silently cover a symbol
        # added later — otherwise a new check ships uncited into any backfilled module,
        # which is the opposite of what this gate is for.
        if cited(inspect.getdoc(module) or "") and entry in _module_cited_manifest():
            continue
        missing.add(entry)
    return missing


def _module_cited_manifest() -> set[str]:
    """Symbols whose only citation is their module's docstring — the recorded baseline."""
    path = _REPO / "docs" / "api" / "module-cited-symbols.txt"
    return {
        line.strip()
        for line in path.read_text(encoding="utf-8").splitlines()
        if line.strip() and not line.startswith("#")
    }


#: The module-cited baseline, which may only come down. An entry means a public check does
#: not say where its formula came from in its OWN docstring; the fix is to say, not to add
#: a line. Nothing enforced that before: a spurious entry was accepted in silence, so the
#: list that "should shrink, never grow" was a list anybody could grow.
_MODULE_CITED_CEILING = 1284


def test_every_authority_token_credits_something():
    """`citation-authorities.txt`, read the other way.

    The citation gate matches a token as a SUBSTRING of a docstring, so the list is the
    gate's whole vocabulary and a token on it that credits nothing is not harmless: it is a
    word that will satisfy the gate the first time anyone writes it for any reason, with no
    source named. The file's header says not to add a token to make a failure go away;
    this is the half that notices.

    Seven tokens were struck when this was written — AWWA, CSA, `EN ISO`, JIS, Mischke,
    Vesic and `Wen-Yu` — crediting not one symbol between them. Three of them did appear
    elsewhere in `src/`, which is how they looked alive: two in registries with nothing to
    do with citation, and `Wen-Yu` in a scope refusal naming a correlation this library
    does not implement.
    """
    import importlib
    import inspect

    authorities = _citation_authorities()
    assert len(authorities) >= 180, f"only {len(authorities)} authorities were read"
    credits: dict[str, int] = dict.fromkeys(authorities, 0)
    reached = 0
    for entry in _manifest_surface():
        module_name, _, symbol = entry.partition(".")
        try:
            module = importlib.import_module(f"anvilate.analysis.{module_name}")
            obj = getattr(module, symbol)
        except (ImportError, AttributeError):
            continue
        reached += 1
        text = f"{inspect.getdoc(obj) or ''}\n{inspect.getdoc(module) or ''}"
        for token in authorities:
            if token in text:
                credits[token] += 1
    assert reached >= 1500, f"only {reached} symbols were reached, so a token looks dead"
    dead = sorted(token for token, count in credits.items() if not count)
    assert not dead, (
        f"{len(dead)} citation authorities credit no symbol at all: {dead}. Each is a word "
        "that will satisfy the citation gate the first time it is written for any reason. "
        "Strike it — or, if the source really is cited, find out why the token does not "
        "match the docstring that cites it (a spelling, an accent, a line break)"
    )


def test_the_module_cited_baseline_is_real_debt_and_only_comes_down():
    """`module-cited-symbols.txt`, read the other way.

    The file says it "should shrink, never grow", and nothing held it to that: appending a
    line was accepted in silence, so a new public check with no citation of its own could
    be waved through by listing it. Two directions close that. Every entry must still BE
    debt — a symbol on the analysis surface whose own docstring names no source — and the
    count may only come down.
    """
    import importlib
    import inspect

    listed = _module_cited_manifest()
    surface = set(_manifest_surface())
    authorities = _citation_authorities()
    assert len(listed) >= 900, f"only {len(listed)} entries were read"

    missing = sorted(listed - surface)
    assert not missing, (
        f"{len(missing)} entries of docs/api/module-cited-symbols.txt are not on the public "
        f"analysis surface at all: {missing[:8]}. A line for a symbol that does not exist "
        "exempts nothing and hides that the baseline has moved"
    )
    own_cited = []
    for entry in sorted(listed):
        module_name, _, symbol = entry.partition(".")
        try:
            obj = getattr(importlib.import_module(f"anvilate.analysis.{module_name}"), symbol)
        except (ImportError, AttributeError):
            continue
        own = inspect.getdoc(obj) or ""
        hits = [token for token in authorities if token in own]
        # The eponym rule, the same way the citation gate applies it. Without it this gate
        # read `Stokes' creeping-flow limit` and `the Johnson noise voltage` as citations
        # and told me to strike five entries that are not paid at all: an eponym naming a
        # QUANTITY is not a source, which is the whole subject of the section below.
        if hits and not (len(hits) == 1 and _only_names_a_quantity(hits[0], own)):
            own_cited.append(entry)
    assert not own_cited, (
        f"{len(own_cited)} entries now name their source in their OWN docstring and are no "
        f"longer module-cited: {own_cited[:8]}. Strike them and lower the ceiling — that is "
        "the debt being paid, and a list that keeps paid entries cannot be read as a debt"
    )
    assert len(listed) <= _MODULE_CITED_CEILING, (
        f"{len(listed)} module-cited symbols, over the {_MODULE_CITED_CEILING} this held "
        "before. The baseline only comes down: a new public check that does not say where "
        "its formula came from is a docstring to write, not a line to add here"
    )


# --- An eponym is a person and a quantity, and the gate cannot tell them apart ---------
#
# `Young` was struck from citation-authorities.txt after it shipped: it matched "Young's
# modulus" and credited three elastic-wave functions to a material property. That was one
# token, and the shape is a family. `Poisson` credits fourteen symbols that name Poisson's
# ratio as an *input*; `Reynolds` credits seven that mention the Reynolds number; and
# `pipe_flow.reynolds_number` is credited for naming its own output.

# The nouns that make an eponym a quantity rather than a work. Deliberately short: an
# eponymous *law*, *equation*, *solution* or *correlation* names where the formula came
# from and is a citation — `Lamé stresses`, `Paris law`, `Sabine equation`. A `number`, a
# `ratio`, a `modulus` and a `combination` are things that merely appear in one.
_QUANTITY_NOUN = re.compile(r"(?:numbers?|ratios?|moduli|modulus|groups?|combinations?)")


def _only_names_a_quantity(token: str, text: str) -> bool:
    """True when every occurrence of ``token`` in ``text`` is `<token> <quantity noun>`."""
    seen = 0
    for match in re.finditer(re.escape(token), text):
        seen += 1
        # The hyphen matters: "Newman & Raju stress-intensity factor" and "Wahl
        # stress-correction factor" are attributions, and the noun that follows the
        # eponym there is the head of a compound, not the quantity itself.
        following = re.match(r"(?:\u2019s|'s)?\s*(\w+)(-?)", text[match.end() : match.end() + 30])
        if not following or following.group(2):
            return False
        if not _QUANTITY_NOUN.fullmatch(following.group(1).lower()):
            return False
    return seen > 0


def _falsely_credited_symbols() -> set[str]:
    """Public symbols whose only authority token appears only as the name of a quantity."""
    authorities = _citation_authorities()
    module_cited = _module_cited_manifest()
    flagged: set[str] = set()
    for entry in _manifest_surface():
        module_name, _, symbol = entry.partition(".")
        try:
            module = importlib.import_module(f"anvilate.analysis.{module_name}")
            obj = getattr(module, symbol)
        except (ImportError, AttributeError):  # pragma: no cover - the surface gate catches this
            continue
        text = inspect.getdoc(obj) or ""
        if entry in module_cited:
            text = text + "\n" + (inspect.getdoc(module) or "")
        hits = [token for token in authorities if token in text]
        if len(hits) == 1 and _only_names_a_quantity(hits[0], text):
            flagged.add(entry)
    return flagged


def _eponym_manifest() -> set[str]:
    path = _REPO / "docs" / "api" / "eponym-credited-symbols.txt"
    return {
        line.strip()
        for line in path.read_text(encoding="utf-8").splitlines()
        if line.strip() and not line.startswith("#")
    }


def _eponym_debt_failure(flagged: set[str], listed: set[str]) -> str | None:
    """The rule as a function of two sets, so each direction can be made to fire."""
    unlisted = sorted(flagged - listed)
    if unlisted:
        return (
            "these public symbols name no source: their only citation token is an eponym "
            "appearing as the name of a quantity — Poisson's ratio, the Reynolds number — "
            "which is what `Young` was struck from the authorities list for. Name the "
            "source in the symbol's own docstring; do NOT add a line to "
            "docs/api/eponym-credited-symbols.txt:\n  " + "\n  ".join(unlisted)
        )
    struck = sorted(listed - flagged)
    if struck:
        return (
            "these are recorded as falsely credited and are not any more. Strike them from "
            "docs/api/eponym-credited-symbols.txt so the list can only shrink:\n  "
            + "\n  ".join(struck)
        )
    return None


def test_no_symbol_is_credited_to_an_eponym_that_names_a_quantity():
    """A ratchet over the citations that are not citations, in both directions."""
    flagged = _falsely_credited_symbols()
    assert len(flagged) <= 40, (
        f"{len(flagged)} symbols are falsely credited; the rule has widened rather than "
        "the library having got worse"
    )
    complaint = _eponym_debt_failure(flagged, _eponym_manifest())
    assert complaint is None, complaint


def test_the_eponym_rule_tells_an_attribution_from_a_quantity():
    """The rule's own discriminator, on the phrases it was written against.

    Getting this backwards is the expensive direction: a rule that calls `Paris law` a
    false credit sends someone to rewrite a citation that was right.
    """
    assert _only_names_a_quantity("Reynolds", "as a function of the Reynolds number")
    assert _only_names_a_quantity("Poisson", "and Poisson's ratio nu describe the disc")
    assert _only_names_a_quantity("Mises", "the input to the von Mises combination")
    # An eponymous law, solution, equation or correlation IS the attribution.
    assert not _only_names_a_quantity("Paris", "the Paris law da/dN = C(dK)^m")
    assert not _only_names_a_quantity("Lame", "The exact Lame stresses at the bore")
    assert not _only_names_a_quantity("Sabine", "Sabine equation for reverberation time")
    assert not _only_names_a_quantity("Wahl", "the Wahl stress-correction factor")
    # One good mention anywhere in the docstring is enough to keep the credit.
    assert not _only_names_a_quantity(
        "Reynolds", "the Reynolds number, from Reynolds, *An Experimental Investigation*"
    )
    assert not _only_names_a_quantity("Reynolds", "no mention at all")


def test_every_new_public_check_names_its_source():
    """The citation gate, held as a ratchet: the debt can only go down.

    "Every check cites its clause" is the library's contract, and a little over a third
    of the public surface does not yet keep it. Backfilling all of it at once would mean
    attaching sources to formulas nobody re-read, which is worse than an honest gap. So
    the outstanding symbols are enumerated in ``docs/api/uncited-symbols.txt`` and this
    test holds the line in both directions: a NEW public symbol must name a source, and a
    listed symbol that has since been cited must be struck off. Neither the list nor the
    silence can drift.
    """
    uncited = _uncited_symbols()
    recorded = _uncited_manifest()

    newly_uncited = sorted(uncited - recorded)
    assert not newly_uncited, (
        "public analysis symbols that name no source and are not recorded as known debt.\n"
        "Name the source in the docstring (or the module's, if the whole module follows "
        "one text) using a token from docs/api/citation-authorities.txt — do NOT add the "
        "symbol to docs/api/uncited-symbols.txt:\n  " + "\n  ".join(newly_uncited)
    )

    now_cited = sorted(recorded - uncited)
    assert not now_cited, (
        "these symbols are recorded as uncited but now name a source. Strike them from "
        "docs/api/uncited-symbols.txt so the debt stays honest:\n  " + "\n  ".join(now_cited)
    )


def test_the_citation_gate_can_actually_detect_a_missing_source():
    """A gate nobody has watched fail is a gate nobody knows works."""
    authorities = _citation_authorities()

    def cited(text: str) -> bool:
        return any(token in text for token in authorities)

    assert cited("The AISC 360-22 §F2 flexural strength.")
    assert cited("Roark's Formulas for Stress and Strain, Table 8.1.")
    assert cited("The Terzaghi bearing capacity.")
    # A docstring that explains the physics beautifully and never says where it came
    # from is exactly what this gate is for.
    assert not cited(
        "The stress in a member, which is the load over the area — a relation so "
        "familiar that nobody writes down where it comes from."
    )
    assert not cited("")


_INVERSE_NAME = re.compile(
    r"(^)(required_|minimum_|min_|max_|size_)|_for_|_from_|_needed|_to_reach"
)


def _inverse_sections() -> dict[str, list[str]]:
    """The inventory's lines, by the heading they sit under."""
    path = _REPO / "docs" / "api" / "design-inverses.txt"
    sections: dict[str, list[str]] = {}
    heading = ""
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if line.startswith("## "):
            heading = "round-tripped" if line.startswith("## round-tripped") else "not yet paired"
            sections.setdefault(heading, [])
            continue
        if not line or line.startswith("#"):
            continue
        sections.setdefault(heading, []).append(line)
    return sections


def _inverse_inventory() -> tuple[dict[str, str], set[str]]:
    """The recorded (inverse -> forward) pairs, and the symbols recorded as unpaired."""
    paired: dict[str, str] = {}
    unpaired: set[str] = set()
    for lines in _inverse_sections().values():
        for line in lines:
            if " -> " in line:
                inverse, forward = line.split(" -> ", 1)
                paired[inverse.strip()] = forward.strip()
            else:
                unpaired.add(line)
    return paired, unpaired


def test_the_inverse_inventorys_two_headings_say_what_is_under_them():
    """Every pair sat under `not yet paired` while `round-tripped` was empty.

    The reader of that file was told nothing round-trips, while fifteen things did — and
    the gate could not see it, because it read a `->` anywhere in the file and never
    looked at the heading above the line. The headings are the file's own claim about
    itself, so they are checked like any other claim.
    """
    sections = _inverse_sections()
    assert set(sections) == {"round-tripped", "not yet paired"}, sections.keys()

    stragglers = [line for line in sections["not yet paired"] if " -> " in line]
    assert not stragglers, (
        "these name a forward check and sit under `not yet paired`, so the file reads as "
        f"though they are unwritten work: {stragglers}. Move them under `round-tripped`"
    )
    bare = [line for line in sections["round-tripped"] if " -> " not in line]
    assert not bare, (
        "these sit under `round-tripped` and name no forward check, so there is nothing "
        f"a round trip could be against: {bare}"
    )
    assert len(sections["round-tripped"]) >= 15, "the round-tripped section is all but empty"
    assert sections["not yet paired"], "the debt section is empty, which is not what it means"


def test_no_inverse_is_recorded_as_its_own_forward():
    """A self-pairing satisfies the both-halves-are-called gate by naming one function twice.

    `fin_array_count_for_resistance` was recorded as inverting itself, because the array
    resistance it inverts was not a public symbol at all — so its round-trip test
    reassembled the formula by hand and the AST gate below, which requires both halves to
    be called, saw one name and was satisfied. That is a gate keyed on its own subject.
    """
    paired, _ = _inverse_inventory()
    circular = sorted(inverse for inverse, forward in paired.items() if inverse == forward)
    assert not circular, (
        f"these are recorded as inverting themselves: {circular}. An inverse whose forward "
        "check is not a public symbol is not paired — write the forward, or record the "
        "bare name under `not yet paired`"
    )


def test_every_inverse_shaped_symbol_has_a_recorded_pairing_decision():
    """A design inverse must not ship without a decision about what it inverts.

    The contract is that an inverse lands its forward check at exactly the required
    margin — an overshoot is a silent cost, an undershoot a silent failure. The pairs are
    hand-verified because automatic pairing resolved only 14 of 156 candidates here, and
    a wrong pairing tested automatically would be worse than no test. So the inventory is
    a declaration, and this gate only insists that the declaration is complete: every
    inverse-shaped public symbol is either paired and round-tripped, or recorded as not
    yet paired.
    """
    paired, unpaired = _inverse_inventory()
    recorded = set(paired) | unpaired
    candidates = {
        entry for entry in _manifest_surface() if _INVERSE_NAME.search(entry.split(".", 1)[1])
    }

    unrecorded = sorted(candidates - recorded)
    assert not unrecorded, (
        "inverse-shaped public symbols with no entry in docs/api/design-inverses.txt. "
        "Add each one: '<inverse> -> <forward>' with a round-trip test in "
        "tests/test_design_inverses.py, or the bare name if it is a conversion rather "
        "than a design inverse:\n  " + "\n  ".join(unrecorded)
    )

    # The pattern itself has to keep working. Narrowing it — dropping `required_`, say —
    # shrinks the candidate set to a subset of what is already recorded, so
    # `candidates - recorded` stays empty and the gate goes green while silently ceasing
    # to notice every future `required_*` inverse. A mutation pass walked straight
    # through that, so each alternative is asserted to still match something recorded.
    for fragment, example in (
        ("required_", "section.required_section_modulus"),
        ("_for_", "torsion.shaft_diameter_for_torque"),
        ("_from_", "dynamics.natural_frequency_from_deflection"),
        ("minimum_", "wire_rope.minimum_sheave_diameter_for_bending_stress"),
    ):
        assert example in recorded, f"the inventory lost its {fragment!r} exemplar"
        assert _INVERSE_NAME.search(example.split(".", 1)[1]), (
            f"_INVERSE_NAME no longer matches {example!r}, so the gate has stopped "
            f"discovering {fragment!r} inverses entirely"
        )

    # The name pattern is a discovery heuristic, not the definition: a pair recorded
    # deliberately may not look inverse-shaped (asme_b313_pipe_wall_thickness is the
    # rating inverse of asme_b313_pipe_pressure and matches nothing). So staleness is
    # checked against the public surface, not against the heuristic.
    stale = sorted(recorded - _manifest_surface())
    assert not stale, (
        "docs/api/design-inverses.txt names symbols that are no longer on the public "
        "surface:\n  " + "\n  ".join(stale)
    )


def test_every_recorded_inverse_pairing_resolves_and_is_round_tripped():
    paired, _ = _inverse_inventory()
    surface = _manifest_surface()
    for inverse, forward in sorted(paired.items()):
        assert inverse in surface, f"{inverse} is paired but is not on the public surface"
        assert forward in surface, f"{inverse} is paired to {forward}, which is not public"

    # Every paired inverse must actually be exercised by the round-trip suite, or the
    # pairing is a claim nobody checks. This reads that suite's own DECLARATION rather
    # than grepping its text: the text search was satisfied by a comment, and an audit
    # slipped a nonsense pairing past it with a single "# TODO: round-trip ... someday".
    import test_design_inverses

    untested = sorted(set(paired) - test_design_inverses.ROUND_TRIPPED)
    assert not untested, (
        "these inverses are recorded as paired but no round-trip test names them:\n  "
        + "\n  ".join(untested)
    )

    # ...and the DECLARATION itself has to correspond to tests that exist and exercise
    # the recorded PAIR. Two holes were walked through before this existed: a brand-new
    # public inverse with no round-trip test at all passed every gate on one line in
    # design-inverses.txt plus one string in ROUND_TRIPPED; and rewriting a pairing to an
    # unrelated forward (`required_section_modulus -> fin_array_count_for_resistance`)
    # stayed green, because the round-trip tests hardcode their own pairs and never read
    # the file the gate is checking. So this reads the suite's actual test bodies and
    # requires some single test to name BOTH halves of each recorded pair.
    import ast

    tree = ast.parse((_REPO / "tests" / "test_design_inverses.py").read_text(encoding="utf-8"))
    per_test: list[set[str]] = []
    for node in tree.body:
        if isinstance(node, ast.FunctionDef) and node.name.startswith("test_"):
            names = {
                child.id if isinstance(child, ast.Name) else child.attr
                for child in ast.walk(node)
                if isinstance(child, (ast.Name, ast.Attribute))
            }
            per_test.append(names)

    # The reader has to have read something, and this goes BEFORE the check it protects,
    # not after. An earlier draft said "if the AST walk stopped finding tests, every
    # pairing above would pass vacuously" and put the floor last — but an empty walk makes
    # every pairing UNEXERCISED, so the check below fails first and blames 122 pairings
    # for a broken reader. A floor written after the finding it guards cannot fire.
    assert len(per_test) >= 12, (
        f"only {len(per_test)} round-trip tests were discovered — the reader has stopped "
        f"reading, and nothing below is looking at the suite it thinks it is"
    )

    unexercised: list[str] = []
    for inverse, forward in sorted(paired.items()):
        if inverse not in test_design_inverses.ROUND_TRIPPED:
            continue
        inverse_symbol = inverse.split(".", 1)[1]
        forward_symbol = forward.split(".", 1)[1]
        if not any(inverse_symbol in names and forward_symbol in names for names in per_test):
            unexercised.append(f"{inverse} -> {forward}")
    assert not unexercised, (
        "these pairings are declared in ROUND_TRIPPED but no single test in "
        "tests/test_design_inverses.py calls both halves, so the pairing recorded in "
        "docs/api/design-inverses.txt is a claim nobody checks:\n  " + "\n  ".join(unexercised)
    )


def _perturbed(value: object) -> object | None:
    """The same value, moved. ``None`` means this kind of value cannot be moved."""
    from anvilate.units import Quantity

    if isinstance(value, Quantity):
        return Quantity(magnitude=value.magnitude * 1.01, unit=str(value.unit))
    if isinstance(value, bool):
        return None
    if isinstance(value, float):
        return value * 1.01
    if isinstance(value, int):
        return value + 1
    if isinstance(value, tuple):
        moved = tuple(_perturbed(item) for item in value)
        return None if any(item is None for item in moved) else moved
    return None


def _moving_wrapper(function, seen: dict[str, str], label: str):
    """``function``, with a wrong answer — every number it returns nudged off its value."""

    def wrapper(**kwargs):
        answer = function(**kwargs)
        moved = _perturbed(answer)
        if moved is not None:
            seen[label] = type(answer).__name__
            return moved
        # A structured answer (the key-length inverse returns one): move every field.
        fields = getattr(type(answer), "model_fields", None)
        if fields and hasattr(answer, "model_copy"):
            update = {
                name: _perturbed(getattr(answer, name, None))
                for name in fields
                if _perturbed(getattr(answer, name, None)) is not None
            }
            if update:
                seen[label] = f"{type(answer).__name__}({len(update)} fields)"
                return answer.model_copy(update=update)
        seen[label] = f"UNMOVED {type(answer).__name__}"
        return answer

    return wrapper


def _tests_naming_both_halves() -> dict[str, list[str]]:
    """For each recorded pairing, the round-trip tests that call both of its halves."""
    import ast

    paired, _ = _inverse_inventory()
    tree = ast.parse((_REPO / "tests" / "test_design_inverses.py").read_text(encoding="utf-8"))
    per_test = {
        node.name: {
            child.id if isinstance(child, ast.Name) else child.attr
            for child in ast.walk(node)
            if isinstance(child, (ast.Name, ast.Attribute))
        }
        for node in tree.body
        if isinstance(node, ast.FunctionDef) and node.name.startswith("test_")
    }
    return {
        inverse: [
            name
            for name, names in per_test.items()
            if inverse.split(".", 1)[1] in names and forward.split(".", 1)[1] in names
        ]
        for inverse, forward in paired.items()
    }


def _sweep_pairings(wrap) -> tuple[list[str], dict[str, str], list[str]]:
    """Replace each paired inverse with ``wrap(it)`` and report which pairings notice.

    Returns the pairings that did not notice, what kind of answer each inverse returned,
    and the pairings no test could be run for at all — kept apart from the survivors,
    because "nothing noticed" and "nothing ran" are different failures.
    """
    import anvilate.analysis as analysis
    import test_design_inverses

    survivors: list[str] = []
    seen: dict[str, str] = {}
    untested: list[str] = []
    for inverse, tests in sorted(_tests_naming_both_halves().items()):
        if not tests:
            untested.append(inverse)
            continue
        symbol = inverse.split(".", 1)[1]
        original = getattr(analysis, symbol)
        setattr(analysis, symbol, wrap(original, seen, inverse))
        try:
            noticed = False
            for name in tests:
                try:
                    getattr(test_design_inverses, name)()
                except Exception:  # noqa: BLE001 — any failure is the test noticing
                    noticed = True
                    break
        finally:
            setattr(analysis, symbol, original)
        if not noticed:
            survivors.append(f"{inverse}  [{', '.join(tests)}]")
    return survivors, seen, untested


def test_every_recorded_pairing_notices_a_wrong_answer_from_its_inverse():
    """A round trip can close on nothing at all.

    The pairing gates above check that a test names both halves. They cannot check that it
    would fail if the inverse were wrong — and one written in this session would not have:
    an expansion temperature fed to a turbine efficiency reader that is the same algebra
    rearranged closes for ANY value, so the loop survived its own mutation, and so did the
    function it ran through. The return leg has to read something the forward chain did not
    supply.

    So every recorded pairing is swept here: give the inverse a wrong answer — every number
    it returns nudged 1% off, fields and all — and require some test that names both halves
    to notice.
    """
    survivors, moved, untested = _sweep_pairings(_moving_wrapper)
    # Before anything else: did the sweep run? An AST walk that stops finding tests leaves
    # every pairing "untested", and the check below then blames the inventory for it.
    # The count is of pairings WITH a test — `_tests_naming_both_halves` is keyed by
    # pairing, so its length is the inventory's size and cannot move when the walk breaks.
    with_a_test = sum(1 for tests in _tests_naming_both_halves().values() if tests)
    assert with_a_test >= 120, (
        f"the reader found round-trip tests for only {with_a_test} recorded pairings; it "
        "has stopped reading the suite, and nothing below is measuring what it claims to"
    )
    assert not untested, (
        "no round-trip test calls both halves of these recorded pairings, so the sweep "
        "could not run at all:\n  " + "\n  ".join(untested)
    )
    # The sweep's own blind spot, checked FIRST: an answer this cannot move is a pairing it
    # did not test, and it would otherwise be reported as a vacuous round trip — the true
    # diagnosis (the perturbation is broken) hidden behind the wrong one.
    unmoved = sorted(name for name, kind in moved.items() if kind.startswith("UNMOVED"))
    assert not unmoved, (
        "the perturbation could not move these inverses' answers, so they were swept "
        "vacuously — teach _perturbed their return type:\n  " + "\n  ".join(unmoved)
    )
    assert not survivors, (
        "these pairings are recorded as round-tripped, but their tests pass unchanged with "
        "the inverse returning a wrong answer, so the round trip closes on nothing:\n  "
        + "\n  ".join(survivors)
    )
    assert len(moved) >= 120, (
        f"only {len(moved)} pairings had their answer moved; the inventory holds more"
    )


def test_the_wrong_answer_sweep_is_measuring_the_wrong_answer():
    """The attack on the gate above: with the inverse left ALONE, every pairing must
    survive. If some pairing 'notices' an unchanged answer, its test is failing for a
    reason that has nothing to do with the perturbation, and the sweep is measuring that
    instead."""

    def unchanged(function, seen: dict[str, str], label: str):
        def wrapper(**kwargs):
            answer = function(**kwargs)
            seen[label] = type(answer).__name__
            return answer

        return wrapper

    survivors, seen, untested = _sweep_pairings(unchanged)
    assert seen and not untested
    assert len(survivors) == len(seen), (
        f"{len(seen) - len(survivors)} of {len(seen)} pairings failed with their inverse "
        f"untouched, so the sweep above is not measuring the wrong answer it injects"
    )


_SUBPACKAGE_MANIFEST = _REPO / "docs" / "api" / "subpackage-public-surface.txt"


def _subpackage_names() -> list[str]:
    """Every subpackage of ``anvilate`` except ``analysis``, which has its own manifest."""
    return sorted(
        info.name
        for info in pkgutil.iter_modules(anvilate_pkg.__path__)
        if info.ispkg and info.name != "analysis"
    )


def _subpackage_live_surface() -> tuple[set[str], int]:
    """The public surface of the subpackages, and how many modules it was read from."""
    surface: set[str] = set()
    modules = 0
    for package_name in _subpackage_names():
        package = importlib.import_module(f"anvilate.{package_name}")
        for symbol in getattr(package, "__all__", ()) or ():
            surface.add(f"{package_name}.{symbol}")
        modules += 1
        for info in pkgutil.walk_packages(package.__path__, f"anvilate.{package_name}."):
            module = importlib.import_module(info.name)
            modules += 1
            short = info.name[len("anvilate.") :]
            for symbol in getattr(module, "__all__", ()) or ():
                surface.add(f"{short}.{symbol}")
    return surface, modules


def test_every_subpackage_module_declares_its_public_surface():
    for package_name in _subpackage_names():
        package = importlib.import_module(f"anvilate.{package_name}")
        for info in pkgutil.walk_packages(package.__path__, f"anvilate.{package_name}."):
            module = importlib.import_module(info.name)
            assert hasattr(module, "__all__"), (
                f"{info.name} has no __all__; every shipped module must declare its public "
                "surface explicitly, not leave it to whatever happens to be importable"
            )


def test_the_subpackage_public_surface_matches_its_manifest():
    """The manifest contract reached the top-level modules and the analysis library only.

    `core-public-surface.txt` walks `pkgutil.iter_modules(...)` and keeps `not m.ispkg`, so
    it covers 25 modules and skips every package. `analysis` has its own manifest. That
    left EIGHT subpackages — export, packs, report, skills, spec, standards, tolerance,
    units — and 265 public symbols with no gate at all, including all 24 discipline-pack
    screens and every model they take. Growing the public surface was a deliberate act
    with a diff in two thirds of the library and a side effect in the rest.
    """
    live, modules = _subpackage_live_surface()
    recorded = {
        line.strip()
        for line in _SUBPACKAGE_MANIFEST.read_text(encoding="utf-8").splitlines()
        if line.strip() and not line.startswith("#")
    }
    # The walk itself, FIRST. A discovery that stops descending empties `live`, and the
    # comparison below then reports every line in the file as a symbol that no longer
    # exists — true of nothing, and it buries the actual failure under 445 names.
    assert modules >= 45, (
        f"only {modules} subpackage modules were walked; the library has more, and a "
        f"manifest gate that stops finding modules passes on a subset"
    )
    assert len(live) >= 400, (
        f"only {len(live)} subpackage public names were discovered against a manifest of "
        f"{len(recorded)}; the walk has stopped reading __all__"
    )
    added = sorted(live - recorded)
    removed = sorted(recorded - live)
    assert not added, (
        "public symbols in a subpackage module's __all__ with no line in "
        "docs/api/subpackage-public-surface.txt:\n  " + "\n  ".join(added)
    )
    assert not removed, (
        "docs/api/subpackage-public-surface.txt names symbols that no longer exist:\n  "
        + "\n  ".join(removed)
    )


def test_the_manifest_contract_reaches_every_package_in_the_library():
    """The attack on the gate above: it can only hold what it enumerates.

    `analysis` is excluded because it has its own manifest — so that exclusion is checked,
    not assumed, and a NEW subpackage lands in the gate above rather than in nobody's.
    """
    packages = {info.name for info in pkgutil.iter_modules(anvilate_pkg.__path__) if info.ispkg}
    assert "analysis" in packages
    # Comparing `packages` against `_subpackage_names()` would be a tautology — that
    # function IS `packages` minus analysis, so the assertion could not fail whatever
    # either side did. Read the FILES instead: every package must actually be represented
    # in a manifest, which a package walked to nothing, or excluded by some future
    # exclusion list, would not be.
    subpackage_lines = {
        line.strip()
        for line in _SUBPACKAGE_MANIFEST.read_text(encoding="utf-8").splitlines()
        if line.strip() and not line.startswith("#")
    }
    analysis_lines = _manifest_surface()
    unrepresented = sorted(
        name
        for name in packages
        if not (
            any(line.startswith(f"{name}.") for line in subpackage_lines)
            or (name == "analysis" and analysis_lines)
        )
    )
    assert not unrepresented, (
        "these packages have no line in any public-surface manifest, so their surface can "
        f"grow without a diff: {unrepresented}"
    )


_LEVER_MANIFEST = _REPO / "docs" / "api" / "repair-levers.txt"
#: A screen is a public entry point that judges something and returns a card.
_SCREEN_NAME = re.compile(r"^screen_|_scorecard$")


def _public_screens() -> dict[str, tuple[object, Path]]:
    """Every public screen, as ``module.symbol`` -> (the function, its module's file).

    The file comes back with the function because `geotechnical` is the name of BOTH an
    analysis module and a pack, and resolving the path from the name alone silently read
    the analysis one — losing every geotechnical lever while the gate stayed green.
    """
    import anvilate.packs as packs_pkg

    screens: dict[str, tuple[object, Path]] = {}
    sources = [(f"anvilate.analysis.{name}", name) for name in sorted(_module_names())]
    sources += [
        (f"anvilate.packs.{info.name}", info.name)
        for info in pkgutil.iter_modules(packs_pkg.__path__)
        if not info.name.startswith("_")
    ]
    # And the top-level modules. Leaving them out was not a judgement call, it was the
    # census being written while looking at the two places screens were known to live:
    # `screening.screen_spec` is the LIBRARY'S FRONT DOOR — the function `anvilate check`
    # runs — and it sat outside the inventory that says it covers every screen.
    sources += [(f"anvilate.{name}", name) for name in _core_module_names()]
    for dotted, short in sources:
        module = importlib.import_module(dotted)
        path = Path(module.__file__)
        for symbol in getattr(module, "__all__", ()):
            if _SCREEN_NAME.search(symbol) and callable(getattr(module, symbol, None)):
                screens[f"{short}.{symbol}"] = (getattr(module, symbol), path)
    return screens


#: A hint whose parameter name is not a literal where it is built. The names come from
#: the helper's callers instead — see `_levers_constructed`.
_PARAMETERIZED = "\x00parameterized"


def _levers_constructed(module_path: Path) -> dict[str, set[tuple[str, str]]]:
    """Per module-level function, the ``(parameter, kind)`` hints it can construct.

    Resolved through the module's own call graph: a screen almost never builds the hint
    itself — `screen_lifting_lug` calls `_thickness_repair_hint`, `screen_base_plate`
    builds it inline — so a check scoped to the screen's own body would see one of those
    and not the other.
    """
    import ast

    tree = ast.parse(module_path.read_text(encoding="utf-8"))
    direct: dict[str, set[tuple[str, str]]] = {}
    calls: dict[str, set[str]] = {}
    passed: dict[str, dict[str, set[str]]] = {}
    for node in tree.body:
        if not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            continue
        made: set[tuple[str, str]] = set()
        called: set[str] = set()
        passed.setdefault(node.name, {})
        for child in ast.walk(node):
            if not isinstance(child, ast.Call):
                continue
            func = child.func
            if (
                isinstance(func, ast.Attribute)
                and isinstance(func.value, ast.Name)
                and func.value.id == "RepairHint"
                and func.attr in ("solved", "directional")
                and child.args
            ):
                if isinstance(child.args[0], ast.Constant):
                    made.add((child.args[0].value, func.attr))
                else:
                    # A helper that takes the parameter NAME as data — `_with_area_hints`
                    # builds one hint per limit state from a mapping. The name is not a
                    # literal here; it is a literal at each CALL of this helper, so mark
                    # the kind and pick the names up there.
                    made.add((_PARAMETERIZED, func.attr))
            if isinstance(func, ast.Name):
                called.add(func.id)
                # The lever names a parameterized helper builds hints from, taken from
                # this call's KEYWORD arguments only. Two filters, and both earn their
                # place: the card being wrapped is a positional argument and carries every
                # derivation symbol in the screen ("F_y", "A_gv", "R_n"), and an entry name
                # ("tab shear yielding") is not identifier-shaped. So a helper that takes
                # its lever names by keyword is verifiable and one that does not claims
                # nothing — which fails as a lever the file records and the source cannot
                # supply, rather than passing quietly.
                passed[node.name].setdefault(func.id, set()).update(
                    literal.value
                    for keyword in child.keywords
                    for literal in ast.walk(keyword)
                    if isinstance(literal, ast.Constant)
                    and isinstance(literal.value, str)
                    and literal.value.isidentifier()
                )
        direct[node.name] = made
        calls[node.name] = called
        passed.setdefault(node.name, {})

    def resolve(name: str, seen: frozenset[str] = frozenset()) -> set[tuple[str, str]]:
        if name in seen or name not in direct:
            return set()
        found = set(direct[name])
        for callee in calls[name]:
            inherited = resolve(callee, seen | {name})
            for parameter, kind in inherited:
                if parameter is not _PARAMETERIZED:
                    found.add((parameter, kind))
                    continue
                # The callee builds hints from names it is handed: take them from this
                # call. A helper called with no identifier-shaped literal claims nothing,
                # which shows up as a lever the file records and the source cannot supply.
                for literal in passed[name].get(callee, set()):
                    found.add((literal, kind))
        return found

    return {name: resolve(name) for name in direct}


def _screen_module_path(qualified: str) -> Path:
    module_name = qualified.split(".", 1)[0]
    analysis = _REPO / "src" / "anvilate" / "analysis" / f"{module_name}.py"
    return (
        analysis
        if analysis.exists()
        else _REPO / "src" / "anvilate" / "packs" / f"{module_name}.py"
    )


def _lever_inventory() -> tuple[dict[str, set[tuple[str, str]]], set[str]]:
    """The recorded levers per screen, and the screens recorded as having none."""
    recorded: dict[str, set[tuple[str, str]]] = {}
    without: set[str] = set()
    for line in _LEVER_MANIFEST.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or line.startswith("## "):
            continue
        if " -> " in line:
            screen, lever = line.split(" -> ", 1)
            parameter, _, kind = lever.partition(" (")
            recorded.setdefault(screen.strip(), set()).add(
                (parameter.strip(), kind.rstrip(")").strip())
            )
        else:
            without.add(line)
    return recorded, without


def test_the_screen_census_finds_every_function_that_returns_a_card():
    """The attack on the census the lever gates rest on: it discovers screens by NAME.

    `_SCREEN_NAME` is a heuristic — `^screen_` or `_scorecard$` — and the premise it stands
    in for is "a public entry point that judges something and returns a card". A screen
    named any other way would be outside the inventory, outside its gates, and outside the
    count the shipped agent skill quotes, with nothing failing.

    So the premise is checked directly: every public function in the analysis library and
    the packs whose RETURN ANNOTATION mentions a Scorecard must be in the census, and the
    census must not name a function that returns something else. They agree exactly today,
    at 51 — including two that return a tuple of entries rather than a card.
    """
    import anvilate.packs as packs_pkg

    returns_a_card: set[str] = set()
    sources = [(f"anvilate.analysis.{name}", name) for name in sorted(_module_names())]
    sources += [
        (f"anvilate.packs.{info.name}", info.name)
        for info in pkgutil.iter_modules(packs_pkg.__path__)
        if not info.name.startswith("_")
    ]
    sources += [(f"anvilate.{name}", name) for name in _core_module_names()]
    for dotted, short in sources:
        module = importlib.import_module(dotted)
        for symbol in getattr(module, "__all__", ()):
            function = getattr(module, symbol, None)
            if not inspect.isfunction(function):
                continue
            try:
                annotation = inspect.signature(function, eval_str=True).return_annotation
            except Exception:  # noqa: BLE001 — an unresolvable annotation is not a screen
                continue
            if "Scorecard" in repr(annotation):
                returns_a_card.add(f"{short}.{symbol}")

    census = set(_public_screens())
    assert len(returns_a_card) >= 45, (
        f"only {len(returns_a_card)} card-returning functions were found by annotation; the "
        f"reader has stopped resolving return types and this check is comparing two "
        f"heuristics to each other"
    )
    unnamed = sorted(returns_a_card - census)
    assert not unnamed, (
        "these public functions return a scorecard but are not named like a screen, so the "
        "repair-lever inventory and its gates never see them. Rename them `screen_*` or "
        "`*_scorecard`, or widen `_SCREEN_NAME`:\n  " + "\n  ".join(unnamed)
    )
    not_a_screen = sorted(census - returns_a_card)
    assert not not_a_screen, (
        "these are named like a screen but do not return a scorecard, so the census is "
        f"padded with things the inventory cannot describe: {not_a_screen}"
    )


def _tests_exercising_a_lever() -> dict[str, list[tuple[str, str]]]:
    """For each recorded lever, the (module, test) pairs that name its screen AND parameter."""
    wanted = {
        (screen.split(".", 1)[1], parameter)
        for screen, levers in _lever_inventory()[0].items()
        for parameter, _ in levers
    }
    found: dict[str, list[tuple[str, str]]] = {f"{s}:{p}": [] for s, p in wanted}
    for path in sorted((_REPO / "tests").glob("test_*.py")):
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if not (isinstance(node, ast.FunctionDef) and node.name.startswith("test_")):
                continue
            names = {
                child.id if isinstance(child, ast.Name) else child.attr
                for child in ast.walk(node)
                if isinstance(child, (ast.Name, ast.Attribute))
            }
            literals = {
                child.value
                for child in ast.walk(node)
                if isinstance(child, ast.Constant) and isinstance(child.value, str)
            }
            for screen, parameter in wanted:
                if screen in names and (parameter in literals or parameter in names):
                    found[f"{screen}:{parameter}"].append((path.stem, node.name))
    return found


def test_every_solved_repair_lever_has_a_test_that_notices_a_wrong_value():
    """A hint test that passes with the wrong number is worth nothing.

    The same argument as the design-inverse sweep, one layer up: these gates check that a
    lever is RECORDED and that the screen builds it. They cannot check that anybody would
    notice if the value were wrong — and a solved hint's whole claim is the value.

    So every solved lever is swept: `RepairHint.solved` is made to return a value 5% off
    (and 5% the other way, since a test asserting only "> the original" would survive one
    direction), and some test that names both the screen and the parameter has to fail.
    """
    import importlib

    from anvilate.scorecard import RepairHint

    by_lever = _tests_exercising_a_lever()
    inventory = _lever_inventory()[0]
    # `directional` publishes no value to be wrong about; `aggregated` forwards one whose
    # correctness belongs to the screen that computed it.
    directional = {
        f"{screen.split('.', 1)[1]}:{parameter}"
        for screen, levers in inventory.items()
        for parameter, kind in levers
        if kind in ("directional", "aggregated")
    }
    # ...and that label has to be earned: an aggregated parameter must be one some OTHER
    # screen offers, or it is a way of ducking the sweep for a lever nothing else computes.
    computed = {
        parameter
        for screen, levers in inventory.items()
        for parameter, kind in levers
        if kind != "aggregated"
    }
    orphaned = sorted(
        f"{screen} -> {parameter}"
        for screen, levers in inventory.items()
        for parameter, kind in levers
        if kind == "aggregated" and parameter not in computed
    )
    assert not orphaned, (
        "these levers are labelled `aggregated` but no other screen computes them, so the "
        "label exempts a value nothing checks:\n  " + "\n  ".join(orphaned)
    )
    untested = sorted(k for k, v in by_lever.items() if not v and k not in directional)
    assert not untested, (
        "no test names both the screen and the parameter of these solved levers, so "
        "nothing is checking the value they publish:\n  " + "\n  ".join(untested)
    )

    original = RepairHint.solved.__func__
    # A one-element list because the closure below reads it and the sweep rewrites
    # it: a plain name here reads as unused to the linter and rebinds nothing.
    factor = [1.0]

    def wrong(cls, parameter, *, direction, value, unit=None, provenance=None, whole=False):
        moved = value * factor[0]
        if whole:
            moved = float(int(moved)) if moved == int(moved) else float(int(moved) + 1)
        return original(
            cls,
            parameter,
            direction=direction,
            value=moved,
            unit=unit,
            provenance=provenance,
            whole=whole,
        )

    survivors: list[str] = []
    swept = 0
    RepairHint.solved = classmethod(wrong)
    try:
        for lever, tests in sorted(by_lever.items()):
            if lever in directional or not tests:
                continue
            swept += 1
            noticed = False
            for module_name, test_name in tests:
                module = importlib.import_module(module_name)
                for scale in (1.05, 0.95):
                    factor[0] = scale
                    try:
                        getattr(module, test_name)()
                    except Exception:  # noqa: BLE001 — any failure is the test noticing
                        noticed = True
                        break
                if noticed:
                    break
            if not noticed:
                survivors.append(f"{lever}  [{', '.join(n for _, n in tests)}]")
    finally:
        RepairHint.solved = classmethod(original)

    assert swept >= 25, (
        f"only {swept} solved levers were swept; the inventory holds more, and a sweep "
        f"that stops finding its subject passes"
    )
    assert not survivors, (
        "these levers publish a value that no test would notice being wrong:\n  "
        + "\n  ".join(survivors)
    )


def test_no_repair_provenance_repeats_the_article_the_renderer_supplies():
    """The report writes "— from the ", so a provenance has to be a noun phrase.

    Two ways it can fail, and this repository has met both by reading the rendered page.

    It began with an article: "from the **the** resistive half of the drop", "from the
    **the** line current the run carries". Both were mine, written an hour apart, and
    nothing saw them, because every assertion about that line checks a substring sitting
    after the join.

    Or it was a SENTENCE rather than a phrase: "from the **τ falls monotonically with wire
    diameter** over a spring index of 4 to 12". Three of the spring and gear hints read that
    way in an exported evidence bundle. The tell is mechanical — a semicolon joins two
    independent clauses, and a noun phrase naming where a value came from has no use for
    one. All 44 provenances in the library are noun phrases; only those three carried a
    semicolon, so the rule costs nothing and would have caught them.
    """
    provenances: list[tuple[str, str]] = []
    for path, tree in library_sources():
        for node in ast.walk(tree):
            if not (
                isinstance(node, ast.Call)
                and isinstance(node.func, ast.Attribute)
                and isinstance(node.func.value, ast.Name)
                and node.func.value.id == "RepairHint"
            ):
                continue
            for keyword in node.keywords:
                if keyword.arg != "provenance":
                    continue
                value = keyword.value
                if isinstance(value, ast.Constant) and isinstance(value.value, str):
                    provenances.append((path.name, value.value))
                elif isinstance(value, ast.JoinedStr) and value.values:
                    head = value.values[0]
                    # An f-string opening with an interpolation cannot start with an
                    # article, and its leading literal is the only part this can judge.
                    if isinstance(head, ast.Constant) and isinstance(head.value, str):
                        provenances.append((path.name, head.value))

    assert len(provenances) >= 15, (
        f"only {len(provenances)} repair provenances were read; the library writes more, "
        f"and a census that stops finding its subject passes"
    )
    doubled = sorted(
        f"{where}: {text}"
        for where, text in provenances
        if text.lower().startswith(("the ", "a ", "an "))
    )
    sentences = sorted(f"{where}: {text}" for where, text in provenances if ";" in text)
    assert not sentences, (
        'a repair hint\'s provenance is rendered after "— from the ", so it is a noun '
        "phrase naming where the value came from. A semicolon joins two independent "
        "clauses, which means a sentence got in:\n  " + "\n  ".join(sentences)
    )
    assert not doubled, (
        'a repair hint\'s provenance is rendered after "— from the ", so one that opens '
        "with an article says it twice:\n  " + "\n  ".join(doubled)
    )
    # And the sentence the renderer builds is the one this is about.
    from anvilate.report import ReportSection
    from anvilate.scorecard import Direction, RepairHint, ScorecardEntry

    line = ReportSection(
        entry=ScorecardEntry.from_safety_factor(
            "c",
            computed=1.0,
            required=2.0,
            repair_hint=RepairHint.solved(
                "t", direction=Direction.INCREASE, value=1.0, provenance="worked example"
            ),
        )
    ).repair_line()
    assert line.endswith("— from the worked example"), line


def test_every_public_screen_records_whether_it_offers_a_repair_lever():
    """A screen with no lever is a recorded gap, not an oversight.

    The repair layer is the difference between "this failed" and "move this, to here",
    and it reached three of the library's screens before anyone counted. This is the
    same contract design-inverses.txt holds over the inverses: a decision per screen,
    written down, with a diff when it changes.
    """
    screens = _public_screens()
    recorded, without = _lever_inventory()
    listed = set(recorded) | without
    assert len(screens) >= 45, (
        f"only {len(screens)} public screens were discovered; the library has more, and a "
        f"census that stops finding its subject passes"
    )
    assert not (set(recorded) & without), (
        "these screens are recorded both as having a lever and as having none: "
        f"{sorted(set(recorded) & without)}"
    )
    missing = sorted(set(screens) - listed)
    assert not missing, (
        "public screens with no line in docs/api/repair-levers.txt. Record the lever a "
        "failing check offers ('<screen> -> <parameter> (solved|directional)'), or the "
        "bare name if it offers none yet:\n  " + "\n  ".join(missing)
    )
    stale = sorted(listed - set(screens))
    assert not stale, (
        "docs/api/repair-levers.txt names screens that are no longer public:\n  "
        + "\n  ".join(stale)
    )


def test_each_section_of_the_lever_manifest_holds_only_the_lines_it_is_named_for():
    """The two headings are a claim about what is under them, so they are checked.

    Nothing was reading them. A screen with no lever was filed under `## levers` and the
    census still passed, because every other gate here parses the whole file and takes a
    line's shape -- bare name, or `name -> parameter (kind)` -- as the whole truth. A
    heading no gate reads is a heading that will drift, and this file's two are the first
    thing a reader uses to see how much of the surface offers a lever at all.
    """
    section = ""
    misfiled: list[str] = []
    seen: set[str] = set()
    for line in _LEVER_MANIFEST.read_text().splitlines():
        line = line.strip()
        if line.startswith("## "):
            section = line[3:]
            seen.add(section)
            continue
        if not line or line.startswith("#"):
            continue
        has_lever = " -> " in line
        if section == "levers" and not has_lever:
            misfiled.append(f"{line!r} is a bare name under '## levers'")
        if section == "no lever recorded" and has_lever:
            misfiled.append(f"{line!r} records a lever under '## no lever recorded'")
    assert seen == {"levers", "no lever recorded"}, (
        f"docs/api/repair-levers.txt has sections {sorted(seen)}; this gate knows two, so "
        "a new one needs its own rule here rather than passing unread"
    )
    assert not misfiled, (
        "lines under the wrong heading in docs/api/repair-levers.txt:\n  " + "\n  ".join(misfiled)
    )


def test_every_recorded_repair_lever_is_one_the_screen_actually_offers():
    """Both directions: a recorded lever must be constructed, and a constructed one recorded."""
    screens = _public_screens()
    recorded, without = _lever_inventory()
    by_path: dict[Path, dict[str, set[tuple[str, str]]]] = {}
    wrong: list[str] = []
    unrecorded: list[str] = []
    resolved = 0
    for qualified, (_, path) in sorted(screens.items()):
        symbol = qualified.split(".", 1)[1]
        if path not in by_path:
            by_path[path] = _levers_constructed(path)
        built = by_path[path].get(symbol, set())
        resolved += len(built)
        claimed = recorded.get(qualified, set())
        # An `aggregated` row forwards a member's lever, so it matches whichever kind the
        # resolver actually found for that parameter — the screen does not decide it.
        aggregated = {p for p, kind in claimed if kind == "aggregated"}
        claimed = {(p, k) for p, k in claimed if p not in aggregated} | {
            (p, k) for p, k in built if p in aggregated
        }
        for parameter, kind in sorted(claimed - built):
            wrong.append(f"{qualified} -> {parameter} ({kind})")
        for parameter, kind in sorted(built - claimed):
            unrecorded.append(f"{qualified} -> {parameter} ({kind})")
        missing_source = sorted(aggregated - {p for p, _ in built})
        assert not missing_source, (
            f"{qualified} records these as aggregated but does not forward them at all: "
            f"{missing_source}"
        )
    # FIRST, and counting what the RESOLVER found rather than what the file says. Counting
    # the file's own rows here would have been a floor on the wrong quantity: it cannot
    # move when the call-graph walk stops working, which is the failure it is guarding.
    assert resolved >= 8, (
        f"the call-graph walk resolved only {resolved} repair hints across the whole "
        f"library; it has stopped following the helper a screen builds its hint in, and "
        f"every check below is comparing the file against an empty set"
    )
    assert not wrong, (
        "these levers are recorded in docs/api/repair-levers.txt but the screen never "
        "builds them — a wrong parameter, a wrong kind, or a hint that was removed:\n  "
        + "\n  ".join(wrong)
    )
    assert not unrecorded, (
        "these screens build a repair hint that docs/api/repair-levers.txt does not "
        "record, so the file understates what the library offers:\n  " + "\n  ".join(unrecorded)
    )
    assert len(without) >= 1, "no screen is recorded as lacking a lever, which cannot be true"

    # The docs page argues from these three numbers, and a count in prose expires the
    # moment a lever is wired. Gate it against the file it describes, both figures.
    page = (_REPO / "docs" / "repair-feedback.md").read_text(encoding="utf-8")
    total_levers = sum(len(levers) for levers in recorded.values())
    for figure, subject in (
        (f"all {len(screens)} public screens", "screens"),
        (f"{total_levers} levers across {len(recorded)} of them", "levers and their screens"),
        (f"{len(without)} recorded as having none", "screens with no lever"),
    ):
        assert figure in page, (
            f"docs/repair-feedback.md no longer says '{figure}' — the page's count of "
            f"{subject} has drifted from docs/api/repair-levers.txt"
        )


def _movable_fields(annotation: object, depth: int = 2) -> set[str]:
    """The field names a caller can set on ``annotation``, through containers and unions.

    `screen_structure` takes a list of a union of eleven member models, and the lever it
    offers belongs to one of those members — so an annotation walk that stops at the
    parameter's own type reports it as unreachable when the caller sets it every day.
    """
    import typing

    if depth < 0:
        return set()
    found: set[str] = set()
    fields = getattr(annotation, "model_fields", None)
    if fields:
        found |= set(fields)
        for field in fields.values():
            found |= _movable_fields(field.annotation, depth - 1)
    for argument in typing.get_args(annotation):
        found |= _movable_fields(argument, depth - 1)
    return found


def test_every_repair_lever_names_something_the_caller_can_move():
    """A lever the caller cannot act on is no better than silence.

    The parameter has to be a keyword argument of the screen, or a field of a model the
    screen takes — a hint naming an internal is a remedy nobody can apply.
    """
    screens = _public_screens()
    recorded, _ = _lever_inventory()
    unreachable: list[str] = []
    checked = 0
    for qualified, levers in sorted(recorded.items()):
        function = screens[qualified][0]
        # eval_str, because `from __future__ import annotations` makes every annotation a
        # string and a check that skips strings checks nothing at all here.
        signature = inspect.signature(function, eval_str=True)
        movable = set(signature.parameters)
        for parameter in signature.parameters.values():
            movable |= _movable_fields(parameter.annotation)
        for name, kind in sorted(levers):
            checked += 1
            if name not in movable:
                unreachable.append(f"{qualified} -> {name} ({kind})")
    assert not unreachable, (
        "these repair levers name something that is neither an argument of the screen "
        "nor a field of a model it takes, so the caller has nothing to change:\n  "
        + "\n  ".join(unreachable)
    )
    assert checked >= 8, f"only {checked} levers were checked; the inventory holds more"


# One evaluator, in `tests/render_truth.py`, shared with the session-wide sweep in
# `conftest.py`. Two copies of a substitution this delicate is two things to keep in step,
# and the sample here is the narrower reader of the two: what an author runs while writing
# one screen, not the census.
from render_truth import VALUE_UNIT as _VALUE_UNIT  # noqa: E402
from render_truth import disagrees as _disagrees  # noqa: E402
from render_truth import expand_roots as _expand_roots  # noqa: E402
from render_truth import read_line as _read_line  # noqa: E402
from render_truth import superscript_exponents as _superscript_exponents  # noqa: E402


def _sample_derivations() -> list[tuple[str, object]]:
    """Derivations built by the packs, harvested from a representative set of screens."""
    from anvilate.analysis import CrossSection
    from anvilate.packs import industrial, structural
    from anvilate.units import Quantity

    def q(text: str) -> Quantity:
        return Quantity.parse(text)

    out: list[tuple[str, object]] = []
    section = CrossSection.rectangular(width=q("50 mm"), height=q("100 mm"))
    for support in structural.Support:
        for load_type in (structural.LoadType.POINT, structural.LoadType.DISTRIBUTED):
            kwargs = {}
            if support is structural.Support.OVERHANG:
                kwargs["overhang_length"] = q("0.5 m")
            member = structural.BeamMember(
                name="b",
                section=section,
                length=q("3 m"),
                support=support,
                load=q("6 kN") if load_type is structural.LoadType.POINT else q("2 N/mm"),
                load_type=load_type,
                material="ASTM-A36",
                **kwargs,
            )
            for entry in structural.screen_beam_member(member, required_safety_factor=1.5).entries:
                if entry.derivation is not None:
                    out.append(
                        (f"{support.value}/{load_type.value} {entry.name}", entry.derivation)
                    )
    lug = structural.LiftingLug(
        name="lug",
        width=q("80 mm"),
        hole_diameter=q("25 mm"),
        thickness=q("12 mm"),
        load=q("50 kN"),
        material="ASTM-A36",
    )
    for entry in structural.screen_lifting_lug(lug, required_safety_factor=2.0).entries:
        if entry.derivation is not None:
            out.append((f"lug {entry.name}", entry.derivation))
    cover = industrial.CoverPlate(
        name="c",
        pressure=q("400 kPa"),
        thickness=q("12 mm"),
        material="ASTM-A36",
        diameter=q("500 mm"),
    )
    for entry in industrial.screen_cover_plate(cover, required_safety_factor=1.5).entries:
        if entry.derivation is not None:
            out.append((f"cover {entry.name}", entry.derivation))
    # Every structural screen, not a hand-picked few. The sample used to be three
    # screens, and the one defect this gate has ever missed — a substituted line 25%
    # high whenever the ACI §22.8.3 confinement cap bound — was in a screen the sample
    # did not reach. A render-truth gate is only as wide as what it renders.
    for entry in _structural_entries():
        if entry.derivation is not None:
            out.append((f"structural {entry.name}", entry.derivation))
    # Both sides of every branch that changes the formula. A capped confinement factor
    # evaluates a DIFFERENT expression from an uncapped one, so rendering only the
    # uncapped case leaves the capped one unwatched. The same goes for the two AISC E3
    # branches, whose formulas share no term at all.
    for label, length in (("slender", "3 m"), ("stocky", "500 mm")):
        column = structural.ColumnMember(
            name="post",
            section=section,
            length=q(length),
            axial_load=q("40 kN"),
            material="ASTM-A36",
        )
        for entry in structural.screen_column_member(column, required_safety_factor=2.0).entries:
            if entry.derivation is not None:
                out.append((f"column {label} {entry.name}", entry.derivation))
    for label, support_area in (("capped", "250000 mm**2"), ("uncapped", "90000 mm**2")):
        bearing = structural.ConcreteBearing(
            name="pedestal",
            bearing_area=q("40000 mm**2"),
            support_area=q(support_area),
            concrete_strength=q("28 MPa"),
            load=q("500 kN"),
        )
        for entry in structural.screen_concrete_bearing(
            bearing, required_safety_factor=1.5
        ).entries:
            if entry.derivation is not None:
                out.append((f"bearing {label} {entry.name}", entry.derivation))
    out.extend(_discipline_pack_derivations())
    return out


def _discipline_pack_derivations() -> list[tuple[str, object]]:
    """One screen from every other pack that writes a derivation.

    The render-truth gate is only as wide as what it renders, and the sample above reached
    the structural and industrial packs only — so the hydraulics, geotechnical, electrical,
    lighting, ventilation and noise formulas were rendered by nothing and checked by
    nothing. `test_every_pack_that_writes_a_derivation_is_in_the_render_truth_sample`
    holds this list against the packs that actually build one.
    """
    from anvilate.packs import (
        electrical,
        geotechnical,
        hydraulics,
        lighting,
        machinery,
        masonry,
        noise_exposure,
        parts,
        ventilation,
    )
    from anvilate.units import Quantity

    def q(text: str) -> Quantity:
        return Quantity.parse(text)

    cards = [
        (
            "hydraulics pump",
            hydraulics.screen_pump_duty(
                hydraulics.PumpDuty(
                    flow_rate=q("0.05 m**3/s"),
                    total_head=q("20 m"),
                    fluid_density=q("1000 kg/m**3"),
                    efficiency=0.70,
                    motor_rating=q("18.5 kW"),
                    npsh_available=q("5.6 m"),
                    npsh_required=q("4 m"),
                )
            ),
        ),
        (
            "hydraulics pipe",
            hydraulics.screen_pipe_run(
                hydraulics.PipeRun(
                    flow_rate=q("0.05 m**3/s"),
                    diameter=q("0.15 m"),
                    length=q("100 m"),
                    roughness=q("0.045 mm"),
                    fitting_loss_coefficient=5.0,
                    kinematic_viscosity=q("1e-6 m**2/s"),
                    available_head=q("10 m"),
                )
            ),
        ),
        (
            "footing",
            geotechnical.screen_shallow_footing(
                geotechnical.ShallowFooting(
                    width=q("2 m"),
                    length=q("3 m"),
                    embedment_depth=q("1.2 m"),
                    applied_load=q("900 kN"),
                    cohesion=q("20 kPa"),
                    friction_angle=28.0,
                    unit_weight=q("18 kN/m**3"),
                )
            ),
        ),
        (
            "wall",
            geotechnical.screen_retaining_wall(
                geotechnical.RetainingWall(
                    retained_height=q("4 m"),
                    backfill_unit_weight=q("19 kN/m**3"),
                    backfill_friction_angle=32.0,
                    vertical_load=q("180 kN/m"),
                    load_arm=q("1.4 m"),
                    base_friction_coefficient=0.5,
                )
            ),
        ),
        # Both sides of the effective-stress floor: dry, and drowned so the clamp binds.
        (
            "slope dry",
            geotechnical.screen_infinite_slope(
                geotechnical.InfiniteSlope(
                    cohesion=q("20 kPa"),
                    friction_angle=30.0,
                    unit_weight=q("19 kN/m**3"),
                    depth=q("2.5 m"),
                    slope_angle=35.0,
                )
            ),
        ),
        (
            "slope drowned",
            geotechnical.screen_infinite_slope(
                geotechnical.InfiniteSlope(
                    cohesion=q("20 kPa"),
                    friction_angle=30.0,
                    unit_weight=q("19 kN/m**3"),
                    depth=q("2.5 m"),
                    slope_angle=35.0,
                    pore_pressure=q("500 kPa"),
                )
            ),
        ),
        (
            "pile",
            geotechnical.screen_driven_pile(
                geotechnical.DrivenPile(
                    diameter=q("450 mm"),
                    length=q("14 m"),
                    undrained_shear_strength=q("60 kPa"),
                    adhesion_factor=0.55,
                    applied_load=q("300 kN"),
                    factor_of_safety=2.5,
                )
            ),
        ),
        # Both sides of the reactance branch: the reactive term renders as zero without one.
        (
            "feeder resistive",
            electrical.screen_feeder(
                electrical.Feeder(
                    load_power=q("75 kW"),
                    power_factor=0.85,
                    line_voltage=q("400 V"),
                    resistivity=q("1.72e-8 ohm*m"),
                    one_way_length=q("80 m"),
                    conductor_area=q("70 mm**2"),
                    conductor_ampacity=q("180 A"),
                )
            ),
        ),
        (
            "feeder reactive",
            electrical.screen_feeder(
                electrical.Feeder(
                    load_power=q("75 kW"),
                    power_factor=0.85,
                    line_voltage=q("400 V"),
                    resistivity=q("1.72e-8 ohm*m"),
                    one_way_length=q("80 m"),
                    conductor_area=q("70 mm**2"),
                    conductor_ampacity=q("180 A"),
                    reactance=q("0.008 ohm"),
                )
            ),
        ),
        (
            "lighting",
            lighting.screen_lighting(
                lighting.LightingInstallation(
                    luminaire_count=24,
                    lumens_per_luminaire=q("4800 lumen"),
                    input_watts_per_luminaire=q("36 W"),
                    coefficient_of_utilization=0.62,
                    light_loss_factor=0.8,
                    floor_area=q("300 m**2"),
                    required_illuminance=q("300 lux"),
                    allowable_power_density=q("9 W/m**2"),
                )
            ),
        ),
        (
            "ventilation",
            ventilation.screen_ventilation(
                ventilation.VentilationZone(
                    people_outdoor_rate=q("2.5 L/s"),
                    occupancy=40,
                    area_outdoor_rate=q("0.3 L/s/m**2"),
                    floor_area=q("300 m**2"),
                    zone_air_distribution_effectiveness=0.8,
                    provided_outdoor_airflow=q("300 L/s"),
                    room_volume=q("900 m**3"),
                    required_air_changes=1.0,
                )
            ),
        ),
        (
            "compression spring",
            machinery.screen_compression_spring(
                machinery.HelicalCompressionSpring(
                    wire_diameter=q("3 mm"),
                    mean_coil_diameter=q("24 mm"),
                    active_coils=20.0,
                    total_coils=22.0,
                    free_length=q("200 mm"),
                    operating_force=q("120 N"),
                    shear_modulus=q("79.3 GPa"),
                    elastic_modulus=q("207 GPa"),
                    allowable_shear_stress=q("700 MPa"),
                )
            ),
        ),
        (
            "angle bracket",
            parts.screen_angle_bracket(
                parts.AngleBracket(
                    name="bracket",
                    base_length=q("60 mm"),
                    upright_height=q("80 mm"),
                    width=q("50 mm"),
                    thickness=q("5 mm"),
                    base_holes=(
                        parts.Hole(tag="b1", x=q("10 mm"), y=q("0 mm"), diameter=q("6.6 mm")),
                    ),
                    load=q("1 kN"),
                    load_height=q("60 mm"),
                    allowable_bending=q("150 MPa"),
                    allowable_bearing=q("250 MPa"),
                )
            ),
        ),
        (
            "clevis",
            parts.screen_clevis(
                parts.Clevis(
                    name="clevis",
                    width=q("40 mm"),
                    gap=q("20 mm"),
                    depth=q("30 mm"),
                    height=q("50 mm"),
                    base_thickness=q("12 mm"),
                    pin_diameter=q("12 mm"),
                    pin_height=q("34 mm"),
                    load=q("20 kN"),
                    pin_allowable_shear=q("240 MPa"),
                    allowable_bearing=q("250 MPa"),
                    allowable_tension=q("250 MPa"),
                    allowable_shear=q("145 MPa"),
                )
            ),
        ),
        (
            "shaft key",
            machinery.screen_shaft_key(
                machinery.ShaftKey(
                    shaft_diameter=q("40 mm"),
                    key_width=q("12 mm"),
                    key_height=q("8 mm"),
                    key_length=q("10 mm"),
                    torque=q("400 N*m"),
                    allowable_shear=q("100 MPa"),
                    allowable_bearing=q("180 MPa"),
                )
            ),
        ),
        (
            "rolling bearing",
            machinery.screen_rolling_bearing(
                machinery.RollingBearing(
                    dynamic_load_rating=q("35.1 kN"),
                    static_load_rating=q("19.3 kN"),
                    radial_load=q("4.2 kN"),
                    axial_load=q("1.1 kN"),
                    radial_factor=0.56,
                    axial_factor=1.45,
                    speed=q("1450 rpm"),
                    required_life_hours=q("20000 hour"),
                    required_static_factor=1.5,
                )
            ),
        ),
        (
            "gear mesh",
            machinery.screen_gear_mesh(
                machinery.SpurGearMesh(
                    pinion_teeth=18,
                    gear_teeth=54,
                    module=q("2 mm"),
                    face_width=q("40 mm"),
                    pressure_angle=20.0,
                    pinion_torque=q("180 N*m"),
                    bending_geometry_factor=0.34,
                    contact_geometry_factor=0.115,
                    allowable_bending_stress=q("250 MPa"),
                    allowable_contact_stress=q("1100 MPa"),
                    pinion_modulus=q("207 GPa"),
                    gear_modulus=q("207 GPa"),
                    overload_factor=1.25,
                    dynamic_factor=1.3,
                    load_distribution_factor=1.2,
                )
            ),
        ),
        (
            "shaft",
            machinery.screen_shaft(
                machinery.TransmissionShaft(
                    diameter=q("40 mm"),
                    bending_moment=q("250 N*m"),
                    torque=q("400 N*m"),
                    yield_strength=q("370 MPa"),
                    length=q("600 mm"),
                    shear_modulus=q("79.3 GPa"),
                    allowable_twist=q("0.5 degree"),
                    endurance_limit=q("200 MPa"),
                    ultimate_strength=q("690 MPa"),
                )
            ),
        ),
        # Both sides of the h/r = 99 crossover, where §8.2.4 changes formula.
        (
            "masonry slender",
            masonry.screen_masonry_wall(
                masonry.MasonryWall(
                    masonry_strength=q("13.8 MPa"),
                    slenderness_ratio=110.0,
                    axial_stress=q("1.2 MPa"),
                    flexural_stress=q("0.9 MPa"),
                )
            ),
        ),
        (
            "masonry stocky",
            masonry.screen_masonry_wall(
                masonry.MasonryWall(
                    masonry_strength=q("13.8 MPa"),
                    slenderness_ratio=84.0,
                    axial_stress=q("1.2 MPa"),
                    flexural_stress=q("0.9 MPa"),
                )
            ),
        ),
        (
            "noise",
            noise_exposure.screen_noise_exposure(
                noise_exposure.WorkerNoiseExposure(
                    machine_levels=(88.0, 84.0), exposure_duration=q("6 hour")
                )
            ),
        ),
        # Boundary cases, from a sweep of the new derivations across their extremes. Each
        # is a branch or a term that the ordinary case above leaves at a value where an
        # error would not show: a reactive term that is zero, an occupancy that is zero, a
        # single-source noise level that never enters the logarithmic sum, an efficiency
        # at the top of its range.
        (
            "feeder unity power factor",
            electrical.screen_feeder(
                electrical.Feeder(
                    load_power=q("75 kW"),
                    power_factor=1.0,
                    line_voltage=q("400 V"),
                    resistivity=q("1.72e-8 ohm*m"),
                    one_way_length=q("80 m"),
                    conductor_area=q("70 mm**2"),
                    conductor_ampacity=q("180 A"),
                    reactance=q("0.05 ohm"),
                )
            ),
        ),
        (
            "ventilation unoccupied",
            ventilation.screen_ventilation(
                ventilation.VentilationZone(
                    people_outdoor_rate=q("2.5 L/s"),
                    occupancy=0,
                    area_outdoor_rate=q("0.3 L/s/m**2"),
                    floor_area=q("300 m**2"),
                    zone_air_distribution_effectiveness=1.0,
                    provided_outdoor_airflow=q("300 L/s"),
                    room_volume=q("900 m**3"),
                    required_air_changes=1.0,
                )
            ),
        ),
        (
            "noise single source",
            noise_exposure.screen_noise_exposure(
                noise_exposure.WorkerNoiseExposure(
                    machine_levels=(85.0,), exposure_duration=q("8 hour")
                )
            ),
        ),
        (
            "pump near-ideal",
            hydraulics.screen_pump_duty(
                hydraulics.PumpDuty(
                    flow_rate=q("0.05 m**3/s"),
                    total_head=q("20 m"),
                    fluid_density=q("1000 kg/m**3"),
                    efficiency=0.99,
                    motor_rating=q("18.5 kW"),
                    npsh_available=q("4.4 m"),
                    npsh_required=q("4 m"),
                )
            ),
        ),
        # Both sides of the §8.2.4 crossover, one step apart, where the two curves meet.
        (
            "masonry at the crossover",
            masonry.screen_masonry_wall(
                masonry.MasonryWall(
                    masonry_strength=q("13.8 MPa"),
                    slenderness_ratio=98.999,
                    axial_stress=q("1.2 MPa"),
                    flexural_stress=q("0.9 MPa"),
                )
            ),
        ),
        (
            "masonry past the crossover",
            masonry.screen_masonry_wall(
                masonry.MasonryWall(
                    masonry_strength=q("13.8 MPa"),
                    slenderness_ratio=99.001,
                    axial_stress=q("1.2 MPa"),
                    flexural_stress=q("0.9 MPa"),
                )
            ),
        ),
    ]
    out = [
        (f"{label} {entry.name}", entry.derivation)
        for label, card in cards
        for entry in card.entries
        if entry.derivation is not None
    ]
    out.extend(_load_combination_derivations())
    out.extend(_pressure_vessel_derivations())
    out.extend(_spectrum_and_lifter_derivations())
    out.extend(_material_and_carbon_derivations())
    return out


def _material_and_carbon_derivations() -> list[tuple[str, object]]:
    """The four NDS margins and an itemised embodied-carbon estimate.

    The bearing value is here for its symbol as much as its formula: NDS writes it F'_c⊥,
    and the perpendicular sign has to be a name character in both the substituter and the
    MathML grammar or the line substitutes correctly and then falls back to plain text.
    """
    from anvilate.analysis.nds_timber import (
        nds_bearing_scorecard,
        nds_bending_scorecard,
        nds_compression_scorecard,
        nds_shear_scorecard,
    )
    from anvilate.units import Quantity

    def q(text: str) -> Quantity:
        return Quantity.parse(text)

    entries = [
        (
            "nds bending",
            nds_bending_scorecard(
                "header bending", bending_stress=q("8 MPa"), adjusted_bending_value=q("12.4 MPa")
            ),
        ),
        (
            "nds shear",
            nds_shear_scorecard(
                "header shear", shear_stress=q("0.7 MPa"), adjusted_shear_value=q("1.2 MPa")
            ),
        ),
        (
            "nds bearing",
            nds_bearing_scorecard(
                "end bearing", bearing_stress=q("2 MPa"), adjusted_bearing_value=q("4 MPa")
            ),
        ),
        (
            "nds compression",
            nds_compression_scorecard(
                "post compression",
                compression_stress=q("5 MPa"),
                adjusted_compression_value=q("9.5 MPa"),
            ),
        ),
    ]
    from anvilate.analysis import (
        CarbonFactor,
        ModuleScope,
        carbon_contribution,
        embodied_carbon_estimate,
        embodied_carbon_scorecard,
    )

    # More than one contribution, because the sum is written out term by term and a
    # one-item estimate would render a "sum" with nothing to add.
    factors = {
        "steel, hot-rolled section": 1.55,
        "aluminium, extruded": 8.60,
        "polymer, injection moulded": 3.10,
    }
    contributions = [
        carbon_contribution(
            label=material.split(",")[0],
            mass=q(f"{10.0 * index} kg"),
            factor=CarbonFactor(
                material=material,
                value=value,
                scope=ModuleScope.A1_A3,
                source="generic federal dataset, cited by the engineer of record",
                band_low=0.75,
                band_high=1.50,
            ),
        )
        for index, (material, value) in enumerate(factors.items(), start=1)
    ]
    entries.append(
        (
            "embodied carbon",
            embodied_carbon_scorecard(
                "assembly",
                estimate=embodied_carbon_estimate(contributions),
                budget=q("500 kg"),
            ),
        )
    )
    return [(label, entry.derivation) for label, entry in entries if entry.derivation is not None]


def _spectrum_and_lifter_derivations() -> list[tuple[str, object]]:
    """The Miner sum and the two BTH-1 margins.

    The spectrum includes a block below the cutoff, whose endurance is infinite: its term
    is a finite count over `inf`, which is zero, and rendering it is how the report says
    "this block does no damage" rather than dropping a block from a sum it was part of.
    """
    from anvilate.analysis.fatigue import weld_fatigue_scorecard
    from anvilate.analysis.lifting_device import (
        DesignCategory,
        ServiceClass,
        bth1_fatigue_scorecard,
        bth1_member_scorecard,
    )
    from anvilate.units import Quantity

    def q(text: str) -> Quantity:
        return Quantity.parse(text)

    entries = [
        (
            "weld spectrum",
            weld_fatigue_scorecard(
                "weld fatigue",
                stress_ranges=[q("80 MPa"), q("45 MPa"), q("15 MPa")],
                applied_cycles=[2.0e5, 1.0e6, 5.0e6],
                detail_category=q("90 MPa"),
            ),
        ),
        (
            "bth1 member",
            bth1_member_scorecard(
                "lug net tension",
                stress=q("96 MPa"),
                allowable=q("124 MPa"),
                category=DesignCategory.B,
            ),
        ),
        (
            "bth1 fatigue",
            bth1_fatigue_scorecard(
                "lug fatigue",
                service_class=ServiceClass.CLASS_2,
                stress_range=q("48 MPa"),
                allowable_stress_range=q("69 MPa"),
            ),
        ),
    ]
    return [(label, entry.derivation) for label, entry in entries if entry.derivation is not None]


def _pressure_vessel_derivations() -> list[tuple[str, object]]:
    """The three pressure-equipment scorecards that render a formula.

    These live in `anvilate.analysis`, not in a pack, so the pack-coverage gate does not
    reach them — and a formula the render-truth gate never evaluates is a formula nothing
    checks, whichever package it lives in.
    """
    from anvilate.analysis import (
        AllowableStress,
        asme_b313_branch_reinforcement,
        asme_b313_branch_reinforcement_scorecard,
        asme_b313_pressure_scorecard,
        asme_ug37_nozzle_reinforcement,
        asme_ug37_reinforcement_scorecard,
    )
    from anvilate.units import Quantity

    def q(text: str) -> Quantity:
        return Quantity.parse(text)

    allowable = AllowableStress(
        value=q("138 MPa"), temperature=q("477.6 K"), material="A106-B", source="Table A-1"
    )
    entries = [
        (
            "b313 pressure",
            asme_b313_pressure_scorecard(
                "process line",
                design_pressure=q("5 MPa"),
                design_temperature=q("477.6 K"),
                outside_diameter=q("114.3 mm"),
                nominal_wall=q("6.02 mm"),
                allowable=allowable,
                corrosion_allowance=q("1.5 mm"),
            ),
        ),
        (
            "b313 branch",
            asme_b313_branch_reinforcement_scorecard(
                "branch opening",
                reinforcement=asme_b313_branch_reinforcement(
                    run_outside_diameter=q("406.40 mm"),
                    run_wall=q("4.18 mm"),
                    run_pressure_design_thickness=q("3.78 mm"),
                    branch_outside_diameter=q("26.7 mm"),
                    branch_wall=q("2.51 mm"),
                    branch_pressure_design_thickness=q("0.25 mm"),
                    mechanical_allowance=q("0 mm"),
                ),
            ),
        ),
        (
            "ug37 nozzle",
            asme_ug37_reinforcement_scorecard(
                "nozzle opening",
                reinforcement=asme_ug37_nozzle_reinforcement(
                    shell_thickness=q("12 mm"),
                    shell_required_thickness=q("8 mm"),
                    nozzle_outside_diameter=q("168.3 mm"),
                    nozzle_thickness=q("10.97 mm"),
                    nozzle_required_thickness=q("4 mm"),
                    corrosion_allowance=q("1.5 mm"),
                    weld_leg=q("8 mm"),
                ),
            ),
        ),
    ]
    return [(label, entry.derivation) for label, entry in entries if entry.derivation is not None]


def _load_combination_derivations() -> list[tuple[str, object]]:
    """One entry per ASCE 7 combination set, including the counteracting case.

    The combination derivation builds its symbolic line from the governing combination's
    own factors, so a template error would show up only on the combination that governs —
    which is why the uplift case is here beside the gravity one.
    """
    from anvilate.loads import (
        LoadNature,
        asce7_asd_basic,
        asce7_lrfd_basic,
        asce7_lrfd_seismic,
        combination_scorecard,
    )

    cases = (
        (
            "gravity",
            asce7_lrfd_basic(),
            {LoadNature.DEAD: 12.0, LoadNature.LIVE: 30.0, LoadNature.SNOW: 8.0},
            90.0,
            False,
        ),
        ("uplift", asce7_lrfd_basic(), {LoadNature.DEAD: 12.0, LoadNature.WIND: -40.0}, 30.0, True),
        ("asd", asce7_asd_basic(), {LoadNature.DEAD: 12.0, LoadNature.LIVE: 30.0}, 60.0, False),
        (
            "seismic",
            asce7_lrfd_seismic(s_ds=0.9),
            {LoadNature.DEAD: 12.0, LoadNature.LIVE: 30.0, LoadNature.SEISMIC: 25.0},
            90.0,
            False,
        ),
    )
    out: list[tuple[str, object]] = []
    for label, combinations, loads, capacity, minimize in cases:
        entry = combination_scorecard(
            label,
            combinations=combinations,
            loads=loads,
            capacity=capacity,
            required=1.0,
            minimize=minimize,
        )
        if entry.derivation is not None:
            out.append((f"combination {label}", entry.derivation))
    return out


def test_every_pack_that_writes_a_derivation_is_in_the_render_truth_sample():
    """A pack that builds a formula nothing renders is a formula nothing checks.

    The sample was hand-written, so a new pack's derivations joined the library without
    joining the gate that evaluates them. This reads the packages rather than a list of
    names: any pack module whose source constructs a `Derivation` has to turn up in the
    sample, and the sample has to be non-trivial for each.
    """
    import anvilate.packs as packs_pkg

    writing = {
        name
        for _, name, _ in pkgutil.iter_modules(packs_pkg.__path__)
        if not name.startswith("_")
        and "Derivation(" in (Path(packs_pkg.__path__[0]) / f"{name}.py").read_text("utf-8")
    }
    assert len(writing) >= 6, f"only {len(writing)} packs write a derivation; the pattern moved"

    sampled = {
        derivation.citation
        for _, derivation in _sample_derivations()
        if derivation.citation is not None
    }
    missing: list[str] = []
    for name in sorted(writing):
        module = importlib.import_module(f"anvilate.packs.{name}")
        cited = {
            value
            for attribute, value in vars(module).items()
            if attribute.endswith("_REFERENCE") and isinstance(value, str)
        }
        if cited and not (cited & sampled):
            missing.append(f"{name} (cites {sorted(cited)[0]!r} and renders in no sample)")
    assert not missing, (
        "these packs build derivations the render-truth gate never evaluates. Add a screen "
        "to _discipline_pack_derivations:\n  " + "\n  ".join(missing)
    )


def test_the_render_truth_gate_can_actually_see_a_fractional_unit_exponent():
    """The sibling mechanism, and it was broken in the same shape as the radical.

    A unit with a fractional power renders as three glyphs — ``MPa\u2070\u22c5\u2075`` — and
    the value-unit pattern captured ``190.27 MPa``, leaving the exponent outside the
    parentheses. The line then parsed cleanly into ``kN**0.5/mm``, and the conversion to the
    printed ``MPa`` failed and was **silently skipped**, so the AGMA elastic coefficient's
    whole derivation went unchecked in both unit systems while the gate cleared its floor.

    Two things are asserted here because two things were wrong: that the exponent survives
    into the expression, and that the conversion failure is now reported rather than dropped.
    """
    from anvilate.units.registry import UREG

    assert _superscript_exponents("190.27 MPa\u2070\u22c5\u2075") == "190.27 MPa**0.5"
    assert _superscript_exponents("d\u00b3") == "d**3"
    assert _superscript_exponents("2 * 3") == "2 * 3"

    line = _VALUE_UNIT.sub(r"(\1 \2)", _superscript_exponents("190.27 MPa\u2070\u22c5\u2075"))
    assert line == "(190.27 MPa**0.5)", line
    assert UREG.parse_expression(line).to(UREG.Unit("MPa**0.5")).magnitude == pytest.approx(190.27)

    # Without the rewrite the exponent is stranded and the dimension is wrong. That used to
    # reach the conversion and be dropped; the assertion the gate now makes is that such a
    # line is named, so this pins the wrong dimension rather than the silence.
    stranded = _VALUE_UNIT.sub(r"(\1 \2)", "190.27 MPa\u2070\u22c5\u2075")
    assert stranded.startswith("(190.27 MPa)"), stranded


def test_the_render_truth_gate_reads_a_prefixed_ohm_as_one_unit():
    """`kΩ` matched as the unit `k` with Ω left outside the parentheses, and pint read the
    bare `k` as Boltzmann's constant: a voltage-drop line with a kΩ term became unreadable
    the first time a sweep re-spelled a resistance in kohm."""
    from anvilate.units.registry import UREG

    line = _VALUE_UNIT.sub(r"(\1 \2)", "52.36 A * (0.0480 Ω * 0.85 + 0.000100 kΩ * 0.526783)")
    assert "(0.000100 kΩ)" in line
    assert UREG.parse_expression(line).to("V").magnitude == pytest.approx(
        52.36 * (0.0480 * 0.85 + 0.1 * 0.526783)
    )


def test_the_render_truth_gate_can_actually_see_a_square_root():
    """The checker has to evaluate what the line says, radicals included.

    This is the gate-mechanism half of the render-truth check, and it is here because
    the mechanism was broken: pint dropped the radical, so \u221a(4) evaluated as 4. Any
    formula with a square root in it was being compared against a number the line does
    not say, and the ACI confined-bearing derivation hid a 25% mismatch behind it.
    """
    assert _expand_roots("0.85 * (28 MPa) * \u221a((250000 mm**2)/(40000 mm**2))") == (
        "0.85 * (28 MPa) * (((250000 mm**2)/(40000 mm**2))**0.5)"
    )
    assert _expand_roots("a * b") == "a * b"

    from anvilate.units.registry import UREG

    radical = "\u221a((250000 mm**2)/(40000 mm**2))"
    expanded = UREG.parse_expression(_expand_roots(radical))
    assert math.isclose(float(expanded), 2.5)

    # What pint does with the radical *itself* depends on the interpreter, and the claim
    # here is that neither answer can be trusted. On 3.11 it drops the character and returns
    # 6.25 — the ratio, unrooted, which is the silent wrong number this expansion exists to
    # prevent. On 3.12 the rewritten tokenizer hands the character to the unit lookup and it
    # raises. Asserting the 3.11 behaviour alone made this test a claim about CPython's
    # tokenizer, and it failed the first time the suite met 3.12.
    try:
        plain = float(UREG.parse_expression(radical))
    except Exception:  # noqa: BLE001 - any refusal is the acceptable outcome
        plain = None
    assert plain is None or math.isclose(plain, 6.25)
    assert plain != 2.5, "pint answered the radical correctly; the expansion is now dead code"


def test_every_derivation_the_library_builds_evaluates_to_its_own_result():
    """A substituted line must multiply out to the result printed under it.

    The calculation report tells a reviewer to check the arithmetic by hand, and
    docs/citations.md tells them a mismatch is a bug worth reporting. Until this test
    existed the only assertion of that property was a hardcoded literal for one SI
    fixture, so the claim was a claim. This walks every derivation the packs actually
    build, in BOTH unit systems, and evaluates the substituted line with pint.

    It was written because an audit found eighteen live mismatches, up to 13% off:
    `decimals_for` fixed the printed precision per dimension rather than per value, so a
    working stress of 0.087 ksi printed as "0.1 ksi" and the error landed in the very
    line a reviewer is told to check.
    """
    from anvilate.units import UnitSystem

    derivations = _sample_derivations()
    assert len(derivations) >= 10, "the sample got too small to be meaningful"

    checked = 0
    mismatches: list[str] = []
    unreadable: list[str] = []
    for label, derivation in derivations:
        for system in (UnitSystem.SI, UnitSystem.US):
            reading = _read_line(derivation, system)
            if reading is None:
                continue
            if reading.problem is not None:
                unreadable.append(
                    f"{label} [{system.value}]: {reading.substituted} — {reading.problem}"
                )
                continue
            checked += 1
            if _disagrees(reading):
                mismatches.append(
                    f"{label} [{system.value}]: {reading.substituted} -> printed "
                    f"{reading.expected}, line evaluates to {reading.value:.6g}"
                )

    assert not unreadable, (
        "substituted lines the checker could not evaluate. A render-truth gate that skips "
        "what it cannot read reports coverage it does not have — this is how both §H1.1 "
        "derivations went unchecked in both unit systems while the gate still cleared its "
        "floor, and how a fractional-power unit did it again a month later:\n  "
        + "\n  ".join(unreadable)
    )
    assert checked >= 20, f"only {checked} substituted lines were checkable"
    assert not mismatches, (
        "substituted lines that do not evaluate to the result printed under them:\n  "
        + "\n  ".join(mismatches)
    )


def test_every_pack_input_model_inherits_the_magnitude_guard():
    """A pack model that validates dimensions and not magnitudes is a silent green waiting.

    ``TensionMember`` bounded ``net_area`` against ``gross_area`` by their ordering and
    never against zero. A net area of −500 mm² — what you get by deducting one bolt hole
    too many — satisfies that ordering trivially and screened to a **passing** scorecard
    on both AISC §D2 limit states. Twenty of the twenty-three pack input models had the
    same shape: dimension checked, magnitude not.

    So the guard lives in one place and this asserts nobody skipped it. A model that
    genuinely needs a signed field declares it in ``signed_fields``, which is a
    declaration a reader can see rather than an omission they cannot.
    """
    import importlib
    import inspect
    import pkgutil

    from pydantic import BaseModel

    import anvilate.packs as packs
    from anvilate.packs._guarded import GuardedInputs
    from anvilate.units import Quantity

    unguarded: list[str] = []
    guarded = 0
    for module_info in pkgutil.iter_modules(packs.__path__):
        module = importlib.import_module(f"anvilate.packs.{module_info.name}")
        for name, obj in vars(module).items():
            if not (inspect.isclass(obj) and issubclass(obj, BaseModel)):
                continue
            if obj.__module__ != module.__name__ or obj is GuardedInputs:
                continue
            carries_quantity = any(
                info.annotation is Quantity or "Quantity" in str(info.annotation)
                for field, info in obj.model_fields.items()
                if field != "signed_fields"
            )
            if not carries_quantity:
                continue
            if issubclass(obj, GuardedInputs):
                guarded += 1
            else:
                unguarded.append(f"{module_info.name}.{name}")

    assert not unguarded, (
        "pack input models carrying Quantity fields that do not inherit "
        "anvilate.packs._guarded.GuardedInputs, so a negative or non-finite magnitude "
        "reaches the screen unchecked:\n  " + "\n  ".join(sorted(unguarded))
    )
    assert guarded >= 20, (
        f"only {guarded} guarded models found — the discoverer stopped discovering"
    )


def test_the_pack_magnitude_guard_actually_rejects_what_it_claims_to():
    """A guard nobody has watched fail is a guard nobody knows works.

    Including the two live defects that motivated it: the negative net area that screened
    to a pass, and the negative bearing area that reached √(A₂/A₁) and came back complex.
    """
    from pydantic import ValidationError

    from anvilate.packs.structural import ConcreteBearing, TensionMember
    from anvilate.units import Quantity

    def q(text: str) -> Quantity:
        return Quantity.parse(text)

    with pytest.raises(ValidationError, match="must not be negative"):
        TensionMember(
            name="t",
            gross_area=q("2000 mm**2"),
            net_area=q("-500 mm**2"),
            load=q("50 kN"),
            material="ASTM-A36",
        )
    with pytest.raises(ValidationError, match="must not be negative"):
        ConcreteBearing(
            name="p",
            bearing_area=q("-250000 mm**2"),
            support_area=q("250000 mm**2"),
            concrete_strength=q("28 MPa"),
            load=q("500 kN"),
        )
    with pytest.raises(ValidationError, match="must be a finite quantity"):
        TensionMember(
            name="t",
            gross_area=q("2000 mm**2"),
            net_area=Quantity(magnitude=float("nan"), unit="mm**2"),
            load=q("50 kN"),
            material="ASTM-A36",
        )
    # A declared signed field is exempt, and stays exempt: the library's contract is that
    # a non-positive DEMAND screens to NOT_EVALUATED rather than raising at construction.
    # Turning that into an exception would be the guard/scorecard pairing bug again.
    member = TensionMember(
        name="t",
        gross_area=q("2000 mm**2"),
        net_area=q("1500 mm**2"),
        load=q("-50 kN"),
        material="ASTM-A36",
    )
    assert member.load.magnitude == -50.0


def _evidence_references() -> set[str]:
    """Every reference string the packs put into a scorecard entry or a derivation.

    Built here rather than read off the session collector, because a test cannot know how
    much of the suite has run before it. The RATCHET reads the collector (tests/conftest.py)
    and so sees the whole library; this deterministic set is what other tests compare
    against.
    """
    refs: set[str] = set()
    for entry in _structural_entries():
        if entry.reference:
            refs.add(entry.reference)
        if entry.derivation is not None and entry.derivation.citation:
            refs.add(entry.derivation.citation)
    for _, derivation in _sample_derivations():
        if derivation.citation:
            refs.add(derivation.citation)
    return refs


def test_the_effectivity_ratchet_reads_the_whole_library():
    """The gate this replaced built its own reference set, and the set was too small.

    It reached the structural pack plus whatever the render-truth sample happened to
    include, so the debt read as six references while the library was building
    twenty-two — and every one of the sixteen it could not see was a real editionless
    citation. The ratchet now runs off the session collector in tests/conftest.py; what
    is held here is its rule, and the fact that the collector records what the packs
    attach. The two directions of the ratchet itself need the whole suite and are
    asserted there.
    """
    import conftest

    # Act first, then observe: how much of the suite has already run is not knowable, so
    # the probe supplies its own citations rather than assuming somebody else's.
    produced = _evidence_references()
    assert len(produced) >= 10
    observed = conftest._observed_citations()
    unseen = sorted(produced - observed)
    assert not unseen, (
        "these references were just produced by the packs and the collector did not "
        "record them:\n  " + "\n  ".join(unseen)
    )

    # The rule itself, on data rather than on the library: a body with an edition is not
    # debt, a body without one is, and a textbook is neither.
    probes = {
        "AISC 360-16 Ch. F": False,
        "ACI 318-19 §22.8.3": False,
        "EN 1993-1-9:2005 Table 8.1": False,
        "ASME BTH-1 §3-3": True,
        "NEC 310.16 — conductor ampacity": True,
        "BS 7910 / R6 Option 1 failure assessment diagram": True,
        "Roark's Formulas, Table 11.4": False,
        "Timoshenko plate theory": False,
    }
    assert conftest._editionless_citations(set(probes)) == {
        text for text, debt in probes.items() if debt
    }
    # And the manifest is the shape the ratchet reads: one clause per non-comment line.
    manifest = conftest._editionless_manifest()
    assert "NDS" in manifest and all(not text.startswith("#") for text in manifest)


def test_the_effectivity_parser_knows_a_eurocode_number_from_a_year():
    """The one place a year-shaped token is not an edition.

    Eurocodes are EN 1990 through EN 1999 — document numbers that read exactly like
    years. Reading "EN 1993-1-9" as the 1993 edition of something called EN would record
    a wrong edition for every Eurocode citation in the library, silently and plausibly.
    Their real edition is the colon suffix, ``EN 1993-1-9:2005``.
    """
    from anvilate.standards.effectivity import names_a_standard, parse_citation

    assert parse_citation("EN 1993-1-9 Table 8.1") is None
    versioned = parse_citation("EN 1993-1-9:2005 Table 8.1")
    assert versioned is not None
    assert versioned.standard == "EN 1993-1-9"
    assert versioned.edition == "2005"
    assert parse_citation("EN 1990:2002") == parse_citation("EN 1990:2002")

    # The ordinary forms still work, and a part number is not an edition.
    for text, standard, edition in (
        ("AISC 360-16 Ch. E", "AISC 360", "16"),
        ("ACI 318-19 §22.8.3", "ACI 318", "19"),
        ("ASCE 7-22 §2.3.6", "ASCE 7", "22"),
        ("Aluminum Design Manual 2020 Part I §B.4", "Aluminum Design Manual", "2020"),
    ):
        parsed = parse_citation(text)
        assert parsed is not None and (parsed.standard, parsed.edition) == (standard, edition)
    assert parse_citation("ISO 286-2") is None  # a part, not an edition
    assert parse_citation("ASME B31.3") is None

    # A textbook is a complete citation and is not effectivity debt.
    assert names_a_standard("Timoshenko plate theory") is None
    assert names_a_standard("Roark's Formulas for Stress and Strain, Table 8.1") is None
    assert names_a_standard("ASME BTH-1 §3-3") == "ASME"


def test_no_pack_ever_says_certified_about_a_user_s_design():
    """A screening tool must not use the vocabulary of certification about its output.

    This called itself "the library-wide half" and was not: it sweeps the structural
    pack's entries plus a hand-reached derivation sample, about thirty renderings, and
    every other pack was outside it. The library-wide sweep is in tests/conftest.py, over
    every entry the suite builds, and widening this one into it is what found `stamped`
    firing on a near-net *stamping*.

    This stays as the fast subset a `pytest tests/test_contract.py` still runs. It fires
    on positive evidence, so checking a subset is honest; what it may not do is claim to
    be the whole library.

    Docstrings are out of scope for the same reason as in the review suite — prose about
    the policy has to be able to name the thing it prohibits.
    """
    from anvilate.review import PROHIBITED_ASSURANCE_LANGUAGE

    renderings: list[tuple[str, str]] = []
    for entry in _structural_entries():
        renderings.append((entry.name, entry.detail))
        if entry.reference:
            renderings.append((entry.name, entry.reference))
    for label, derivation in _sample_derivations():
        if derivation.citation:
            renderings.append((label, derivation.citation))
        renderings.append((label, derivation.result.description))

    offenders = [
        f"{where}: {phrase!r} in {text!r}"
        for where, text in renderings
        for phrase in PROHIBITED_ASSURANCE_LANGUAGE
        if phrase in text.lower()
    ]
    assert not offenders, (
        "these renderings use the language of certification about a user's design:\n  "
        + "\n  ".join(offenders)
    )
    assert len(renderings) >= 30, (
        f"only {len(renderings)} renderings were swept — the discoverer has stopped "
        f"discovering and this gate is passing on an empty set"
    )


def test_every_declared_derivation_typesets():
    """The MathML renderer, held against the corpus rather than against examples.

    A formula the renderer declines falls back to plain text — honest, but it is a
    submittal document losing its stacked fractions, so the library's own derivations are
    required to typeset. A new one written outside the grammar fails here, where the author
    can widen the grammar or reword the formula, rather than silently rendering as a line
    of text in somebody's report.
    """
    from xml.etree import ElementTree as ET

    from anvilate.report.mathml import formula_to_mathml

    corpus = _sample_derivations()
    assert len(corpus) >= 20, f"the derivation corpus came back with {len(corpus)}; too few"
    declined = []
    for label, derivation in corpus:
        for line in derivation.lines():
            math = formula_to_mathml(line)
            if math is None:
                declined.append(f"{label}: {line}")
            else:
                # Valid XML, or the report is not a document a browser can open.
                ET.fromstring(math)
    assert not declined, "derivations the MathML renderer declined:\n" + "\n".join(declined)


def test_the_published_citation_debt_percentage_is_the_real_one():
    """A number that lives only in prose has no gate on it, and this one went stale every
    time the debt was paid down.

    ``docs/citations.md`` told a reader what fraction of the public analysis surface named
    no source. It was written at 23% and still read 23% after 89 symbols had been paid off,
    then failed for real on the next four batches. The debt is now zero, so the claim the
    page has to keep changed shape: it must say the surface is covered, and say it with the
    count the manifest actually holds. If a symbol is ever uncited again the percentage
    branch takes over, because a page that implies coverage the library does not have is
    the failure this guards either way.
    """
    uncited = len(_uncited_manifest())
    total = len(_manifest_surface())
    assert total > 1000, "the surface came back implausibly small, so the claim is vacuous"
    page = (_REPO / "docs" / "citations.md").read_text()

    if uncited == 0:
        assert f"{total:,} public analysis symbols now" in page, (
            "the debt is paid and docs/citations.md does not say so, or says it with a "
            f"different count than the {total:,} symbols the manifest holds"
        )
        assert "does not\n  yet name a source" not in page, (
            "docs/citations.md still describes an outstanding debt that is paid"
        )
        return

    actual = 100.0 * uncited / total
    published = re.search(r"About (\d+)% of the public analysis surface does not", page)
    assert published is not None, (
        f"{uncited} symbols name no source and docs/citations.md no longer states the "
        "debt as a percentage. Restore the sentence rather than letting the page imply "
        "coverage the library does not have"
    )
    claimed = float(published.group(1))
    assert abs(claimed - actual) < 1.0, (
        f"docs/citations.md says {claimed:.0f}% of the analysis surface is uncited; it is "
        f"{actual:.1f}% ({uncited} of {total}). Move the sentence when you move the debt"
    )


def test_every_allowed_empty_parameter_set_names_a_test_that_exists():
    """The conftest allow-list, held against the tree it describes.

    `_EMPTY_PARAMETER_SETS_ALLOWED` excuses two parametrized gates whose list is empty
    because everything they swept has been built. The excuse is keyed on a test function
    name, and a name is the kind of thing that rots: rename or delete either test and the
    entry silently excuses nothing, so the next empty parameter set at that name goes
    unreported.

    This does not assert that they still skip. They stop skipping the day either list grows
    an entry again, which is the good outcome, and
    `test_the_unbuilt_list_is_the_specs_own_minimum_minus_what_is_backed` is what fails if
    that happens without anyone noticing.
    """
    import re

    root = Path(__file__).resolve().parent.parent
    conftest = (root / "tests" / "conftest.py").read_text(encoding="utf-8")
    declared = set(
        re.findall(
            r'"(\w+)"',
            re.search(r"_EMPTY_PARAMETER_SETS_ALLOWED = frozenset\(\s*\{([^}]*)\}", conftest).group(
                1
            ),
        )
    )
    assert declared, "the conftest gate no longer declares an allow-list"

    defined = set()
    for path in sorted((root / "tests").glob("test_*.py")):
        defined.update(re.findall(r"^def (test_\w+)", path.read_text(encoding="utf-8"), re.M))
    missing = sorted(declared - defined)
    assert not missing, (
        f"these names are excused an empty parameter set and are not tests any more: {missing}"
    )


def test_every_test_file_is_counted_where_the_page_claims_it():
    """The isolation measurement's population, which grows every time a test file is added.

    `docs/contributing-analysis.md` records that all 236 test files pass alone, each in its
    own process -- the direct measurement of order-independence, made because this project
    has no `pytest-randomly` and so has only ever run the suite in one order. The claim is
    worth nothing if the number drifts away from the tree it describes.

    This holds the count only. Whether they still pass alone is a quarter-hour of processes
    and is not run here; the page says so.
    """
    import re

    page = (
        Path(__file__).resolve().parent.parent / "docs" / "contributing-analysis.md"
    ).read_text()
    stated = re.search(r"\*\*all (\d+) test files pass\s+alone\*\*", " ".join(page.split()))
    assert stated is not None, "the isolation measurement on the contributing page has moved"
    actual = len(list((Path(__file__).resolve().parent).glob("test_*.py")))
    assert int(stated.group(1)) == actual, (
        f"the page says {stated.group(1)} test files pass alone; the tree has {actual}. "
        f"Re-run the per-file sweep before moving the number -- a new file has not been "
        f"shown to pass by itself just because the suite is green."
    )

    # The page tells the reader that `-p no:randomly` does nothing here, so it had better
    # not be a dependency: a reader who installs it would find the advice wrong.
    import importlib.metadata as metadata

    try:
        metadata.version("pytest-randomly")
    except metadata.PackageNotFoundError:
        pass
    else:  # pragma: no cover - only if someone adds the plugin
        raise AssertionError(
            "pytest-randomly is installed now, so the contributing page's claim that "
            "`-p no:randomly` disables a plugin that is not installed is false"
        )


def test_the_contributing_pages_two_traps_are_arithmetic_it_can_check():
    """`docs/contributing-analysis.md` teaches two conversion traps and a survey number.

    The temperature one carries its own worked factor — a delta read through the absolute
    scale, cubed — and the raise-site survey is a count of the shipped tree that drifts
    every time a guard is added. Neither had a gate.
    """
    import ast
    import re

    page = " ".join(
        (Path(__file__).resolve().parent.parent / "docs" / "contributing-analysis.md")
        .read_text()
        .split()
    )

    trap = re.search(
        r"carries the ([\d.]+) offset into a delta\. In a cubic correlation that was a "
        r"factor of ([\d,]+)",
        page,
    )
    assert trap is not None, "the temperature trap on the contributing page has moved"
    offset = float(trap.group(1))
    claimed = float(trap.group(2).replace(",", ""))
    # The factor is exact for one delta, and the page's own arithmetic names which:
    # ((ΔT + offset)/ΔT)³ = claimed has a single positive root.
    delta = offset / (claimed ** (1.0 / 3.0) - 1.0)
    assert ((delta + offset) / delta) ** 3 == pytest.approx(claimed, rel=1e-4)
    assert delta == pytest.approx(10.0, abs=0.05), (
        "the page's factor no longer corresponds to a round temperature difference"
    )
    from anvilate.units import Quantity

    assert Quantity(magnitude=delta, unit="degC").to("K").magnitude == pytest.approx(
        delta + offset, abs=1e-9
    ), "the offset the page names is not the one the registry applies"

    survey = re.search(r"around (\d+)% of the roughly ([\d,]+) `raise` sites", page)
    assert survey is not None, "the raise-site survey on the contributing page has moved"
    sites = 0
    for _module, tree in library_sources():
        sites += sum(isinstance(node, ast.Raise) for node in ast.walk(tree))
    stated = float(survey.group(2).replace(",", ""))
    assert sites == pytest.approx(stated, rel=0.05), (
        f"the page says roughly {stated:.0f} raise sites and the tree has {sites}"
    )


def _names_the_library(node: ast.AST) -> bool:
    """Whether ``node`` contains the string ``"anvilate"`` as a literal.

    Constants rather than `ast.unparse`: unparsing every assignment in every test module
    made this gate the slowest test in the suite at 13 s, which is more than the parsing it
    exists to save. Walking for `ast.Constant` asks the same question and costs nothing.
    """
    return any(
        isinstance(child, ast.Constant)
        and isinstance(child.value, str)
        and "anvilate" in child.value
        for child in ast.walk(node)
    )


def _library_bound_names(tree: ast.AST) -> set[str]:
    """Names bound to an expression that mentions the library, at any level of ``tree``."""
    return {
        target.id
        for node in ast.walk(tree)
        if isinstance(node, ast.Assign) and _names_the_library(node.value)
        for target in node.targets
        if isinstance(target, ast.Name)
    }


def _sweeps_the_library(function: ast.AST, module_names: frozenset[str] = frozenset()) -> bool:
    """Whether the function walks every module under ``src/anvilate``.

    The receiver of the ``.rglob`` is usually a local — ``package = ... / "src" / "anvilate"``
    then ``package.rglob("*.py")`` — so asking only whether the receiver *expression* names
    the library saw almost none of them. The first draft did exactly that, found nothing, and
    passed while eighteen sweeps were parsing the tree themselves: a detector narrower than
    its own sentence, which is why the count below is asserted before the offenders are.
    """
    globs = [
        node
        for node in ast.walk(function)
        if isinstance(node, ast.Call)
        and isinstance(node.func, ast.Attribute)
        # `glob` too, because one sweep puts the library in the *pattern*:
        # `.glob("src/anvilate/**/*.py")`.
        and node.func.attr in {"rglob", "glob"}
    ]
    if not globs:
        # The pre-filter that keeps this cheap: most functions in this suite glob nothing,
        # and asking anything else about them is work thrown away.
        return False
    library_names = _library_bound_names(function) | module_names
    for node in globs:
        if _names_the_library(node.func.value) or (node.args and _names_the_library(node.args[0])):
            return True
        receiver = node.func.value
        if isinstance(receiver, ast.Name) and receiver.id in library_names:
            return True
    return False


def _calls_ast_parse(function: ast.AST) -> bool:
    return any(
        isinstance(node, ast.Call)
        and isinstance(node.func, ast.Attribute)
        and node.func.attr == "parse"
        and ast.unparse(node.func.value) == "ast"
        for node in ast.walk(function)
    )


# The one sweep that must parse the library fresh, and why. Everything else reads a tree
# somebody has already built.
_MUST_PARSE_ITSELF = {
    "test_no_shipped_module_carries_an_invalid_escape_sequence": (
        "it catches the SyntaxWarning raised *during* parsing, and a tree the cache built "
        "earlier has already emitted and swallowed it"
    ),
}


def test_the_library_is_parsed_once_and_not_once_per_sweep():
    """Eighteen sweeps in this suite walk every module under `src/anvilate`, and each parsed
    all 320 of them from scratch.

    Parsing is what those sweeps cost: one full `ast.walk` over the tree is 0.6 s and
    building it is 2.5 s. `conftest.parsed_source` builds each module's tree once for the
    session — over these five files alone that is 6,544 requests served by 392 parses.

    So the rule is that a sweep asks the cache. A test that needs a tree nobody else has
    touched says so in `_MUST_PARSE_ITSELF` with the reason, and there is exactly one.
    """
    offenders: list[str] = []
    sweeps: list[str] = []
    names: set[str] = set()
    for path in sorted((_REPO / "tests").glob("*.py")):
        text = path.read_text(encoding="utf-8")
        # Every test name, for the exemption check below, read off the text rather than a
        # tree — the modules that glob nothing are never parsed at all.
        names.update(re.findall(r"^\s*(?:async )?def (test_[a-z0-9_]+)", text, re.M))
        if "glob(" not in text:
            continue
        tree = ast.parse(text)
        # `_SRC = _REPO / "src" / "anvilate"` is a module-level constant in three of these
        # files, so the binding a sweep's receiver refers to is not inside the function.
        module_names = frozenset(_library_bound_names(tree))
        for node in ast.walk(tree):
            if not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                continue
            if node.name in _MUST_PARSE_ITSELF:
                continue
            # The docstring is prose and this question is about code. Reading the whole
            # source segment made this gate flag *itself*: it sweeps `tests/`, and its
            # docstring says the word "anvilate" while explaining what it is for. The same
            # trap the `fallback_label` sweep fell into one session earlier.
            # Node structure, not unparsed text. Two drafts of this flagged *itself*: the
            # first because its docstring says "anvilate", the second because its own string
            # literals are "rglob(" and "anvilate". What is being asked is whether the
            # function calls `.rglob` on a path under the library and calls `ast.parse` —
            # both of which are shapes, and neither of which a string constant can be.
            if not _sweeps_the_library(node, module_names):
                continue
            sweeps.append(f"{path.name}:{node.name}")
            if _calls_ast_parse(node):
                offenders.append(f"{path.name}:{node.name}")
    # The floor, asserted before the offenders. A detector that stopped recognising a sweep
    # would report an empty list and read as a clean bill of health — which is what the first
    # draft of this test did.
    assert len(sweeps) >= 10, f"the scan found only {len(sweeps)} sweeps of the library"
    assert offenders == [], (
        "these sweep the library and parse it themselves; call `conftest.parsed_source` so "
        f"the tree is built once for the session: {offenders}"
    )

    # Attack the gate, in both directions: the exemption has to name a test that exists and
    # really does parse, or it is a line excusing nothing. `names` is collected in the loop
    # above rather than by walking the suite again — a second parse of every test module is
    # exactly the cost this gate exists to remove.
    for exempt, reason in _MUST_PARSE_ITSELF.items():
        assert exempt in names, f"{exempt} is exempt and no longer exists; strike it off"
        assert reason, exempt


def test_no_shipped_module_carries_an_invalid_escape_sequence():
    """A docstring with `\\*` in it is a non-raw string Python is deprecating.

    Found by a page gate that walks the tree with `ast.parse`: `nds_timber` wrote F_b\\*
    in a plain docstring, which is a `SyntaxWarning` today and a `SyntaxError` later. The
    fix is one `r` prefix, and this is the check that says when another appears.
    """
    import ast
    import warnings

    offenders: list[str] = []
    parsed = 0
    for module in (Path(__file__).resolve().parent.parent / "src" / "anvilate").rglob("*.py"):
        parsed += 1
        with warnings.catch_warnings(record=True) as caught:
            warnings.simplefilter("always")
            ast.parse(module.read_text())
        offenders += [f"{module.name}: {w.message}" for w in caught]
    assert parsed > 200, f"the sweep parsed only {parsed} modules; the root has moved"
    assert not offenders, f"modules parse with warnings: {offenders}"


# The pages whose distinctive numbers are facts about the world rather than about this
# library: published package versions verified against PyPI on a stated date, a paper's
# reported results, and dated research write-ups quoting other people's published figures.
# Nothing here can recompute any of them, and a gate that pretended to would be checking
# that a literal equals itself.
#
# Paths are relative to `docs/`, because the sweep below is **recursive**. It was not, and
# `docs/research/` — two write-ups denser in numbers than most of the library's own pages —
# was invisible to it: not gated, not excused, just below the level the glob looked at.
_PAGES_WHOSE_NUMBERS_ARE_EXTERNAL = frozenset(
    {
        "export-targets.md",  # dependency versions, re-verified against PyPI by hand
        "valid-is-not-correct.md",  # an arXiv identifier and that paper's own figures
        "research/2026-07-27-capability-research.md",  # other projects' published figures
        "research/2026-07-27-capability-research-wave-2.md",  # likewise
        "research/2026-10-19-capability-research-wave-3.md",  # likewise
        "research/2026-12-09-topology-seed-libraries.md",  # PyPI install metadata
        "research/2026-12-10-mesher-licences.md",  # PyPI licence metadata
        "research/2026-12-10-open-task-census.md",  # task counts, read on the date
        "research/2026-12-10-compile-spec-removal.md",  # MCP problem counts, measured
        "research/2026-12-10-issue-14-dfm-modules.md",  # surface and schema counts
    }
)


def test_every_docs_page_that_argues_from_a_number_is_opened_by_a_test():
    """The ratchet under this session's sweep: a page's numbers need a test that reads it.

    A number quoted only in prose has no gate on it, and the sweep that found nineteen
    such pages is worth keeping rather than repeating. "Distinctive" is a decimal with two
    or more fraction digits or a comma-grouped integer — enough to be a claim and not a
    section number — and a page counts as opened when some test names its filename.
    """
    import ast
    import re

    root = Path(__file__).resolve().parent.parent
    # A page counts as opened only when a test names it in a *string literal*. The first
    # version of this gate searched the raw source, and `timber-screening.md` — the page
    # carrying more numbers than any other — passed it on a mention inside a comment.
    # A gate satisfiable by a comment is the substring-gate failure one level up.
    suite = "\n".join(
        literal.value
        for module in (root / "tests").glob("*.py")
        for literal in ast.walk(ast.parse(module.read_text()))
        if isinstance(literal, ast.Constant) and isinstance(literal.value, str)
    )
    distinctive = re.compile(r"(?<![\w.])(\d{1,3}(?:,\d{3})+|\d+\.\d{2,})(?![\w])")

    for name in _PAGES_WHOSE_NUMBERS_ARE_EXTERNAL:
        assert (root / "docs" / name).exists(), f"the allow-list names {name}, which is gone"

    ungated = sorted(
        str(page.relative_to(root / "docs"))
        for page in (root / "docs").rglob("*.md")
        if page.name not in suite
        and distinctive.search(page.read_text())
        and str(page.relative_to(root / "docs")) not in _PAGES_WHOSE_NUMBERS_ARE_EXTERNAL
    )
    assert not ungated, (
        f"these pages argue from numbers no test reads: {ungated}. Open the page in a test "
        "and hold its figures against what the library computes, or add it to "
        "_PAGES_WHOSE_NUMBERS_ARE_EXTERNAL with the reason."
    )

    # The allow-list earns its place: both pages really do carry such numbers, so an entry
    # cannot sit there excusing a page that has nothing to excuse.
    for name in _PAGES_WHOSE_NUMBERS_ARE_EXTERNAL:
        assert distinctive.search((root / "docs" / name).read_text()), (
            f"{name} is excused from the sweep and carries no number to excuse"
        )


def test_the_package_docstrings_quoted_constants_are_the_functions_own():
    """`anvilate.analysis`'s docstring writes four coefficients out in full.

    They belong to functions in other modules, so nothing tied the summary to the code:
    the same lens as the docs and example sweeps, one level in. Each is recovered from
    the function that applies it rather than compared against a literal.
    """
    import math
    import re

    from anvilate import analysis
    from anvilate.units import Quantity

    prose = " ".join((analysis.__doc__ or "").split())

    def _quoted(pattern: str) -> float:
        match = re.search(pattern, prose)
        assert match is not None, f"the analysis docstring no longer states {pattern}"
        return float(match.group(1))

    # The two 1/7-power-law plate coefficients: C = value·Re^-0.2, so the coefficient is
    # the returned number times Re^0.2.
    flow = {
        "freestream_velocity": Quantity.parse("10 m/s"),
        "kinematic_viscosity": Quantity.parse("1.5e-5 m**2/s"),
    }
    reynolds = 10.0 * 2.0 / 1.5e-5
    local = analysis.turbulent_skin_friction_coefficient(distance=Quantity.parse("2 m"), **flow)
    average = analysis.turbulent_plate_drag_coefficient(plate_length=Quantity.parse("2 m"), **flow)
    assert local * reynolds**0.2 == pytest.approx(
        _quoted(r"C_f = ([\d.]+)/Re_x\^\(1/5\)"), rel=1e-9
    )
    assert average * reynolds**0.2 == pytest.approx(
        _quoted(r"C_D = ([\d.]+)/Re_L\^\(1/5\)"), rel=1e-9
    )

    # The moist-air humidity coefficient: v grows linearly in W, so two humidity ratios
    # give the slope, and the coefficient is the slope over the dry-air intercept.
    air = {"temperature": Quantity.parse("293.15 K"), "pressure": Quantity.parse("101325 Pa")}
    dry = analysis.moist_air_specific_volume(humidity_ratio=0.0, **air).to("m**3/kg").magnitude
    humid = analysis.moist_air_specific_volume(humidity_ratio=0.01, **air).to("m**3/kg").magnitude
    # The docstring rounds the molar-mass ratio to three places; the module carries it
    # in full, so the check is to the digits the summary prints.
    assert (humid - dry) / (0.01 * dry) == pytest.approx(_quoted(r"\(1 \+ ([\d.]+)·W\)"), abs=5e-4)

    # The coaxial constant: Z_0·√ε_r/ln(b/a) is it, by construction of the formula.
    impedance = (
        analysis.coaxial_characteristic_impedance(
            inner_radius=Quantity.parse("1 mm"),
            outer_radius=Quantity.parse("3 mm"),
            relative_permittivity=2.25,
        )
        .to("ohm")
        .magnitude
    )
    assert impedance * math.sqrt(2.25) / math.log(3.0) == pytest.approx(
        _quoted(r"Z_0 = \(([\d.]+)/√ε_r\)"), abs=5e-3
    )


def test_the_ci_skip_gate_allows_exactly_what_the_scheduled_jobs_install():
    """`tests/conftest.py` fails a CI run that skips a gate for a missing package.

    Its allow-list is the packages only the scheduled jobs install, and an entry no job
    backs would excuse a skip forever. So the list is held against the workflow: every
    allowed import is installed by a scheduled job, and every package those jobs install
    is allowed. `lxml.etree` is the import name beside the distribution's own.
    """
    import re

    root = Path(__file__).resolve().parent.parent
    workflow = (root / ".github" / "workflows" / "ci.yml").read_text()
    conftest = (root / "tests" / "conftest.py").read_text()

    allowed = set(
        re.findall(
            r'"([\w.]+)"',
            re.search(r"_SCHEDULED_ONLY_IMPORTS = frozenset\(\s*\{([^}]*)\}", conftest).group(1),
        )
    )
    assert allowed, "the conftest gate no longer declares an allow-list"

    import tomllib

    pyproject = tomllib.loads((root / "pyproject.toml").read_text(encoding="utf-8"))
    dev = {
        re.split(r"[<>=!~\[; ]", entry, maxsplit=1)[0]
        for entry in pyproject["project"]["optional-dependencies"]["dev"]
    }
    assert "pytest" in dev, dev

    # Every extra package a scheduled job installs, from its own install step.
    scheduled = set()
    for job in re.split(r"\n  (?=\w[\w-]*:)", workflow)[1:]:
        if "github.event_name == 'schedule'" not in job:
            continue
        # `.[dev]` or bare `.`: the adapters job cannot take the dev extra (build123d needs
        # the NumPy 2 that pyCUFSM cannot run on), so it names its test runner itself.
        for install in re.findall(r'run: pip install -e (?:"\.\[dev\]"|\.)([^\n]*)', job):
            for token in install.split():
                requirement = token.strip('"')
                # A version pin ("numpy<2") constrains a package something else already
                # pulls in; it adds no import a test could skip on. The dev extra's own
                # packages are what every job has, so naming one adds nothing scheduled-only.
                if not any(char in requirement for char in "<>=!~") and requirement not in dev:
                    scheduled.add(requirement)
    assert scheduled, "no scheduled job installs an extra package any more"

    aliases = {"lxml": {"lxml", "lxml.etree"}}
    expected = {name for package in scheduled for name in aliases.get(package, {package})}
    assert allowed == expected, (
        f"the conftest allow-list is {sorted(allowed)} and the scheduled jobs install "
        f"{sorted(scheduled)}; an allowed import no job installs excuses a skip forever"
    )


# --- The refusal a bare number gets ----------------------------------------------------
#
# The library's whole premise is that it takes dimensioned quantities, so the single most
# likely way to call it wrong is to pass a number. Measured on 2026-08-29, 1,524 of about
# 1,740 public analysis functions answered that with
# `AttributeError: 'float' object has no attribute 'has_dimension'` — the guard calling a
# method on the thing it was checking. That names no parameter, no expected dimension, and
# no library; it reads as an internal slip, which is exactly what it was.


def _probe_kwargs(signature):
    """Every required parameter bound to a bare ``1.0``, or ``None`` if there are none."""
    kwargs = {}
    for parameter in signature.parameters.values():
        if parameter.default is not inspect.Parameter.empty:
            continue
        if parameter.kind in (parameter.VAR_POSITIONAL, parameter.VAR_KEYWORD):
            continue
        kwargs[parameter.name] = 1.0
    return kwargs or None


def test_every_public_analysis_function_refuses_a_bare_number_by_name():
    """A refusal that names nothing is the failure this gate exists to catch.

    Every required parameter is bound to ``1.0`` and the call made. Returning is allowed —
    a dimensionless correlation legitimately takes plain floats. Raising is allowed. What
    is not allowed is raising something that names neither the parameter nor what was
    wanted: an `AttributeError` off a guard, a `KeyError` off a table lookup, a `TypeError`
    off `len()` or an unpack.

    Two halves, because either alone is satisfiable by accident. The class must be
    `ValueError` — the class every other refusal in the package uses, and the one a caller
    is told to catch — **and** the message must name one of the parameters, so that a bare
    `raise ValueError("bad input")` does not pass. The floor on the number probed is here
    for the third way a gate like this goes quiet: covering nothing and saying so in green.
    """
    probed, failures = [], []
    for name in sorted(analysis_pkg.__all__):
        function = getattr(analysis_pkg, name, None)
        if not inspect.isfunction(function):
            continue
        try:
            signature = inspect.signature(function)
        except (TypeError, ValueError):  # pragma: no cover - every signature resolves today
            continue
        kwargs = _probe_kwargs(signature)
        if kwargs is None:
            continue
        probed.append(name)
        try:
            function(**kwargs)
        except ValueError as refusal:
            if not any(parameter in str(refusal) for parameter in kwargs):
                failures.append(f"{name}: refusal names no parameter: {refusal}")
        except Exception as slip:  # noqa: BLE001 - the class is the thing under test
            failures.append(f"{name}: {type(slip).__name__}: {slip}")

    assert len(probed) > 1500, (
        f"only {len(probed)} public analysis functions were probed; this gate covers the "
        "surface or it covers nothing"
    )
    assert not failures, (
        f"{len(failures)} public function(s) answer a bare number with something other "
        "than a ValueError naming the parameter:\n  " + "\n  ".join(sorted(failures)[:25])
    )


def test_every_public_analysis_function_refuses_a_wrapped_number_by_naming_the_mistake():
    """The mirror of the sweep above, and in this library the likelier mistake of the two.

    A caller told that everything here is a `Quantity` wraps the parameters that are *not*
    quantities — a ratio, a count, an angle in degrees. Every required parameter is bound to
    a quantity with an absurd dimension and the call made; 213 functions answered with the
    interpreter's own sentence, `'<' not supported between instances of 'Quantity' and
    'int'`, which names neither the parameter nor the mistake.

    They were not 213 separate defects. `Quantity` defined no ordering, no arithmetic and no
    numeric conversions at all, so the interpreter was answering for it in every one of
    them; defining those operators to refuse fixed all 213 in one file and could regress
    nothing, because each of them raised before.

    The assertion here is weaker than the bare-number gate's on purpose, and the reason is
    worth stating: an operator does not know the parameter it was reached through, so it
    cannot name one. It names the mistake and the number to pass instead. Requiring a
    parameter name here would be requiring the 170 call sites the one-file fix replaced.
    """
    from anvilate.units import Quantity

    absurd = Quantity(magnitude=1.0, unit="candela")
    probed, failures = [], []
    for name in sorted(analysis_pkg.__all__):
        function = getattr(analysis_pkg, name, None)
        if not inspect.isfunction(function):
            continue
        try:
            signature = inspect.signature(function)
        except (TypeError, ValueError):  # pragma: no cover - every signature resolves today
            continue
        parameters = [
            p.name
            for p in signature.parameters.values()
            if p.default is inspect.Parameter.empty
            and p.kind not in (p.VAR_POSITIONAL, p.VAR_KEYWORD)
        ]
        if not parameters:
            continue
        probed.append(name)
        try:
            function(**dict.fromkeys(parameters, absurd))
        except ValueError:
            continue
        except Exception as slip:  # noqa: BLE001 - the class is the thing under test
            failures.append(f"{name}: {type(slip).__name__}: {slip}")

    assert len(probed) > 1500, (
        f"only {len(probed)} public analysis functions were probed; this gate covers the "
        "surface or it covers nothing"
    )
    assert not failures, (
        f"{len(failures)} public function(s) answer a quantity where a plain number belongs "
        "with something other than a ValueError:\n  " + "\n  ".join(sorted(failures)[:25])
    )


# --- The installed metadata is a snapshot, and the BOM is derived from it ---------------


def _normalized_requirement(requirement: str) -> str:
    """A requirement with its distribution name normalized as PEP 503 does, specifier intact.

    The build backend writes ``pdfminer.six`` into METADATA as ``pdfminer-six``: the same
    distribution, spelled the normalized way. Comparing names literally reported that as a
    dependency both missing and invented, on a fresh install where nothing had drifted.
    """
    name = re.match(r"\s*([A-Za-z0-9][A-Za-z0-9._-]*)", requirement)
    if name is None:
        return requirement.strip()
    normal = re.sub(r"[-_.]+", "-", name.group(1)).lower()
    return normal + requirement[name.end() :].strip()


def _requirements_by_extra(requirements):
    """``{extra or None: {requirement without its marker}}``, normalised for comparison."""
    grouped: dict[str | None, set[str]] = {}
    for requirement in requirements:
        head, _, marker = requirement.partition(";")
        extra = re.search(r"""extra\s*==\s*['"]([^'"]+)['"]""", marker)
        grouped.setdefault(extra.group(1) if extra else None, set()).add(
            _normalized_requirement(head)
        )
    return grouped


def test_the_installed_metadata_still_says_what_pyproject_declares():
    """`EnvironmentBOM.of_this_environment()` reads the *installed* dependency list.

    `importlib.metadata.requires` does not read `pyproject.toml`. It reads the snapshot
    written into `.dist-info/METADATA` at install time, and an editable install — the shape
    every contributor here works in — does not rewrite that snapshot when the project's
    dependencies change. So a dependency added to `pyproject.toml` is invisible to the BOM
    until somebody reinstalls, and nothing says so.

    That is not hypothetical. This checkout sat with `export = ["ezdxf>=1.1"]` declared,
    ezdxf 1.4.4 installed and importable, `anvilate.export.dxf` able to write a DXF — and
    the attestation for that bundle naming only pint, pydantic and pyyaml. The provenance
    record was missing the library that wrote the artifact. The only thing that noticed was
    `test_dev_tooling_is_not_reported_as_having_produced_the_bundle`, which reads as an
    accusation against the BOM code and sends you into `attestation.py` rather than to
    `pip install`.

    Names *and* specifiers are compared, per extra. setuptools copies each requirement's
    specifier through verbatim and appends the marker, but writes the *name* in its PEP 503
    normalized form (``pdfminer.six`` becomes ``pdfminer-six``), so names are normalized on
    both sides before they are compared. What this does **not** hold
    is the environment itself: a declared dependency can still be absent or at a version
    outside its own bound, and the BOM leaves an uninstalled one out by design.
    """
    import tomllib
    from importlib.metadata import PackageNotFoundError, requires

    with (_REPO / "pyproject.toml").open("rb") as handle:
        project = tomllib.load(handle)["project"]
    declared = {None: {_normalized_requirement(r) for r in project["dependencies"]}}
    for extra, entries in (project.get("optional-dependencies") or {}).items():
        declared[extra] = {_normalized_requirement(r) for r in entries}

    try:
        installed = _requirements_by_extra(requires("anvilate") or ())
    except PackageNotFoundError:  # pragma: no cover - anvilate is installed in every dev env
        pytest.fail("anvilate is not installed, so nothing can read a BOM off this environment")

    drift = []
    for extra in sorted(set(declared) | set(installed), key=lambda e: (e is not None, e or "")):
        where = "dependencies" if extra is None else f"optional-dependencies.{extra}"
        missing = sorted(declared.get(extra, set()) - installed.get(extra, set()))
        invented = sorted(installed.get(extra, set()) - declared.get(extra, set()))
        if missing:
            drift.append(f"{where}: declared but not in the installed metadata: {missing}")
        if invented:
            drift.append(f"{where}: in the installed metadata but no longer declared: {invented}")

    assert not drift, (
        "the installed distribution metadata has drifted from pyproject.toml, so every "
        "bill of materials this environment attests is derived from a stale dependency "
        "list:\n  " + "\n  ".join(drift) + "\n\nReinstall to refresh the snapshot:\n"
        "  pip install -e . --no-deps"
    )


def test_every_pytest_step_in_ci_counts_the_tests_it_actually_names():
    """`grep -qE "^N passed"` is what stops a scheduled job going green on a skip.

    It is also a hand-typed number sitting beside a hand-typed list of node ids, and the two
    drift in the direction that matters: add a test to the list, leave the count alone, and
    the step still passes while proving one fewer thing than it says. The scheduled job
    would catch it — a week later, in a run nobody is watching. This catches it here.

    The number is what pytest *collects*, which is not the length of the list: one of the
    node ids the fetch step names is parametrized and counts twice. So the ids are handed to
    a real collection rather than counted, which also settles whether each one still exists —
    pytest errors on a node id it cannot find, and a renamed test is the quieter half of
    this. Only steps that name their tests exactly are held; a `-k` step has no list.
    """
    import subprocess
    import sys

    workflow = (_REPO / ".github" / "workflows" / "ci.yml").read_text(encoding="utf-8")
    steps = re.findall(
        r"(?s)\n      - name: ([^\n]+)\n(.*?)(?=\n      - name: |\n\n  |\Z)", workflow
    )
    wanted: list[tuple[str, list[str], int]] = []
    for name, body in steps:
        expected = re.search(r'grep -qE "\^(\d+) passed"', body)
        if expected is None:
            continue
        named = re.findall(r'"(tests/[\w/]+\.py::\w+)"', body)
        assert named, f"the {name!r} step counts passes but names no test to run"
        wanted.append((name, named, int(expected.group(1))))
    checked = [name for name, _named, _count in wanted]

    # One collection over the union, not one per step. Four steps meant four pytest
    # subprocesses, each paying a full import and collection — 12.5 s, the slowest test in
    # the suite. `--collect-only -q` prints one node id per line, so a step's count is the
    # ids that belong to it, which is the same number pytest would report for that step
    # alone including its parametrized expansions.
    every_id = sorted({node for _name, named, _count in wanted for node in named})
    collected = subprocess.run(
        [sys.executable, "-m", "pytest", "--collect-only", "-q", "--no-header", *every_id],
        cwd=_REPO,
        capture_output=True,
        text=True,
    )
    assert collected.returncode == 0, (
        f"a CI step names a test pytest cannot collect:\n{collected.stdout[-2000:]}"
    )
    ids = [line.strip() for line in collected.stdout.splitlines() if "::" in line]
    assert ids, collected.stdout[-2000:]

    for name, named, count in wanted:
        matched = [
            node
            for node in ids
            if any(node == want or node.startswith(f"{want}[") for want in named)
        ]
        # Which id failed to resolve, rather than pytest's own error dump — the renamed test
        # is the quieter half of this gate and it should say the name.
        unresolved = [
            want
            for want in named
            if not any(node == want or node.startswith(f"{want}[") for node in ids)
        ]
        assert not unresolved, f"the {name!r} step names tests that no longer exist: {unresolved}"
        assert len(matched) == count, (
            f"the {name!r} step collects {len(matched)} test(s) and requires "
            f"'{count} passed'; the difference is the number of checks it "
            "reports as run without running them"
        )

    assert len(checked) >= 2, (
        f"only {len(checked)} CI step(s) count their passes; this gate covers the steps "
        "that prove a scheduled job did not skip, and there are more than one"
    )


def test_every_counted_ci_step_greps_a_line_its_own_pytest_prints(tmp_path):
    """The count above was right and the grep could never match it.

    `^4 passed` needs the summary at the start of a line, which is `pytest -q`'s spelling;
    without `-q` pytest prints `===== 4 passed in 1.39s =====`. The four counted steps ran
    without it, so the schema job failed on its first step every week from the day the
    count was added — its tests all passing — and the validation step behind it never ran.
    The previous gate checked the number and never asked whether the line exists.

    So each step's own pytest flags are run over that many trivial tests, and its own
    pattern must match the output — and must not match when one of them is skipped, which
    is the outcome the count exists to refuse.
    """
    import subprocess
    import sys

    workflow = (_REPO / ".github" / "workflows" / "ci.yml").read_text(encoding="utf-8")
    steps = re.findall(
        r"(?s)\n      - name: ([^\n]+)\n(.*?)(?=\n      - name: |\n\n  |\Z)", workflow
    )
    counted = []
    for name, body in steps:
        grep = re.search(r'grep -qE "(\^(\d+) passed)"', body)
        if grep is None:
            continue
        flags = re.search(r"\n\s*pytest((?: -[\w-]+)*)", body)
        assert flags is not None, f"the {name!r} step counts passes but runs no pytest"
        counted.append((name, grep.group(1), int(grep.group(2)), flags.group(1).split()))
    assert len(counted) >= 4, f"only {len(counted)} counted CI steps found: {counted}"

    def run(flags: list[str], passing: int, skipped: int) -> str:
        suite = tmp_path / f"p{passing}s{skipped}_{'_'.join(f.strip('-') for f in flags)}"
        suite.mkdir(exist_ok=True)  # two steps may share flags and a count
        tests = [f"def test_pass_{index}():\n    pass\n" for index in range(passing)]
        tests += [
            f"import pytest\ndef test_skip_{index}():\n    pytest.skip('absent')\n"
            for index in range(skipped)
        ]
        (suite / "test_counted.py").write_text("\n".join(tests), encoding="utf-8")
        return subprocess.run(
            [sys.executable, "-m", "pytest", *flags, "-p", "no:cacheprovider", str(suite)],
            cwd=suite,
            capture_output=True,
            text=True,
        ).stdout

    for name, pattern, count, flags in counted:
        clean = run(flags, count, 0)
        assert re.search(pattern, clean, re.MULTILINE), (
            f"the {name!r} step greps {pattern!r}, and `pytest {' '.join(flags)}` prints "
            f"no such line when all {count} pass:\n{clean[-400:]}"
        )
        partial = run(flags, count - 1, 1)
        assert not re.search(pattern, partial, re.MULTILINE), (
            f"the {name!r} step's {pattern!r} matches a run with a skip in it"
        )


# --- the code a reader copies off a page ---------------------------------------------------
#
# 72 fenced Python blocks across `docs/`, and one of them did not parse. Most are excerpts
# that deliberately omit their imports, so executing them is not the bar; what is checkable
# without running anything is that they parse, that every anvilate symbol they import exists,
# and that every call they make is one the real signature accepts.

_PYTHON_FENCE = re.compile(r"```python\n(.*?)```", re.S)


def _documented_blocks():
    """Every fenced Python block in the repository's Markdown, as ``(label, source)``."""
    pages = [_REPO / "README.md", *sorted((_REPO / "docs").rglob("*.md"))]
    blocks = []
    for page in pages:
        if not page.exists():  # pragma: no cover - README and docs/ both ship
            continue
        text = page.read_text(encoding="utf-8")
        for index, block in enumerate(_PYTHON_FENCE.findall(text)):
            blocks.append((f"{page.relative_to(_REPO)}#{index}", block))
    assert len(blocks) > 50, f"only {len(blocks)} documented Python blocks were found"
    return blocks


def test_every_documented_python_block_parses():
    """`docs/reinforced-concrete.md` shipped a block a reader could not run at all.

    Its last line elided the arguments as `f(required_moment=..., ...)` — prose punctuation
    inside a call, and a positional argument after a keyword one, which is a `SyntaxError`.
    The figure it claimed was right and gated elsewhere; the code around it was not code.
    """
    broken = []
    for label, block in _documented_blocks():
        try:
            ast.parse(block)
        except SyntaxError as slip:
            broken.append(f"{label}: line {slip.lineno}: {slip.msg}")
    assert not broken, "documented Python that does not parse:\n  " + "\n  ".join(broken)


def _imported_anvilate_names(tree):
    """``{local name: object}`` for every anvilate symbol a block imports."""
    bound = {}
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom) and (node.module or "").startswith("anvilate"):
            module = importlib.import_module(node.module)
            for alias in node.names:
                bound[alias.asname or alias.name] = getattr(module, alias.name, None)
    return bound


def test_every_symbol_a_documented_block_imports_exists():
    """A rename leaves the page importing a name nothing answers to, and the page is where
    a reader starts. Held for the import itself, which is the line they copy first."""
    missing = []
    for label, block in _documented_blocks():
        try:
            tree = ast.parse(block)
        except SyntaxError:  # reported by the gate above
            continue
        for node in ast.walk(tree):
            if not isinstance(node, ast.ImportFrom) or not (node.module or "").startswith(
                "anvilate"
            ):
                continue
            try:
                module = importlib.import_module(node.module)
            except Exception as slip:  # noqa: BLE001 - the failure is the finding
                missing.append(f"{label}: import {node.module} -> {type(slip).__name__}")
                continue
            for alias in node.names:
                if not hasattr(module, alias.name):
                    missing.append(f"{label}: {node.module} has no {alias.name!r}")
    assert not missing, "documented imports that no longer resolve:\n  " + "\n  ".join(missing)


def test_every_documented_call_is_one_the_signature_accepts():
    """`docs/cold-formed-steel.md` told a reader to write `aisi_effective_width(...)`.

    It parses — `...` is a legal expression — and it raises `TypeError: takes 0 positional
    arguments but 1 was given`, because every analysis function here is keyword-only. Two
    pages carried that elision and a third carried the version that does not even parse.

    Only what a block *states* is checked, with `bind_partial`: an omitted required argument
    is how an excerpt is written, but a keyword the function does not take, or a positional
    where none is accepted, is a call that cannot work. Calls that splat (`*args`,
    `**kwargs`) are skipped — there is nothing to bind.
    """
    probed, wrong = 0, []
    for label, block in _documented_blocks():
        try:
            tree = ast.parse(block)
        except SyntaxError:  # reported by the gate above
            continue
        bound = _imported_anvilate_names(tree)
        for node in ast.walk(tree):
            if not isinstance(node, ast.Call) or not isinstance(node.func, ast.Name):
                continue
            target = bound.get(node.func.id)
            if target is None or not callable(target):
                continue
            if any(isinstance(argument, ast.Starred) for argument in node.args):
                continue
            if any(keyword.arg is None for keyword in node.keywords):
                continue
            try:
                signature = inspect.signature(target)
            except (TypeError, ValueError):  # pragma: no cover - every target resolves today
                continue
            probed += 1
            marker = object()
            try:
                signature.bind_partial(
                    *[marker] * len(node.args),
                    **{keyword.arg: marker for keyword in node.keywords},
                )
            except TypeError as slip:
                wrong.append(f"{label}: {node.func.id}(...) at line {node.lineno}: {slip}")

    assert probed > 40, (
        f"only {probed} documented calls were checked against a signature; this gate covers "
        "the pages or it covers nothing"
    )
    assert not wrong, "documented calls the function would refuse:\n  " + "\n  ".join(wrong)


# --- the cross-references the library makes about itself ------------------------------------

_REST_REFERENCE = re.compile(r":(?:func|meth|class|mod|attr|data|exc):`~?(anvilate[\w.]*)`")


def _resolve_dotted(target: str):
    """``target`` as an object, or a string saying which step of it does not exist."""
    parts = target.split(".")
    module, rest = None, []
    for cut in range(len(parts), 0, -1):
        try:
            module = importlib.import_module(".".join(parts[:cut]))
        except ImportError:
            continue
        rest = parts[cut:]
        break
    if module is None:
        return f"no module in {target!r} imports"
    current = module
    for step in rest:
        # A pydantic field is not an attribute of its class — v2 strips them off — so a
        # reference to one has to be resolved through `model_fields` or every model
        # attribute in the package reads as missing. The first version of this walk said
        # `CrossSection.shear_form_factor` was gone; it is a field, and it is there.
        fields = getattr(current, "model_fields", None)
        if isinstance(fields, dict) and step in fields:
            current = fields[step]
            continue
        current = getattr(current, step, None)
        if current is None:
            return f"{target!r}: {step!r} does not exist"
    return None


def test_every_cross_reference_the_docstrings_make_resolves():
    """A `:func:` pointing at a symbol that moved is rot no manifest gate can see.

    `analysis/lifting_device.py` pointed at `anvilate.packs.screen_lifting_lug` from the
    paragraph explaining the one thing a generic lug check gets wrong — the sentence most
    worth following — and `screen_lifting_lug` lives in `anvilate.packs.structural`, which
    `anvilate.packs` does not re-export.

    Only the 799 module-qualified references are resolvable; the 1,424 bare ones
    (`` :func:`some_name` ``) name no module and Sphinx resolves them by context, so they
    are outside what this can hold.
    """
    broken, checked = [], 0
    for path in sorted((_REPO / "src" / "anvilate").rglob("*.py")):
        tree = parsed_source(path)
        for node in ast.walk(tree):
            if not isinstance(
                node, (ast.Module, ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)
            ):
                continue
            docstring = ast.get_docstring(node)
            if not docstring:
                continue
            for target in _REST_REFERENCE.findall(docstring):
                checked += 1
                problem = _resolve_dotted(target)
                if problem is not None:
                    broken.append(f"{path.relative_to(_REPO)}: {problem}")

    assert checked > 700, (
        f"only {checked} qualified cross-references were resolved; this gate covers the "
        "docstrings or it covers nothing"
    )
    assert not broken, "docstring cross-references that no longer resolve:\n  " + "\n  ".join(
        broken
    )


def test_the_cross_reference_gate_sees_a_field_as_well_as_an_attribute():
    """The gate's own blind spot, closed and kept closed.

    `model_fields` is the only way to reach a pydantic field from its class, and a walk that
    used `getattr` alone reported every documented model attribute as missing — a false
    positive that would have been "fixed" by deleting a correct reference.
    """
    assert _resolve_dotted("anvilate.analysis.CrossSection.shear_form_factor") is None
    assert getattr(analysis_pkg.CrossSection, "shear_form_factor", None) is None, (
        "pydantic now exposes fields as class attributes; the model_fields branch above is "
        "no longer the only thing holding this and should say so"
    )
    assert _resolve_dotted("anvilate.analysis.CrossSection.no_such_field") is not None
    assert _resolve_dotted("anvilate.packs.screen_lifting_lug") is not None
    assert _resolve_dotted("anvilate.packs.structural.screen_lifting_lug") is None


def test_a_warning_is_an_error_and_nothing_is_excused_from_that():
    """A warning printed by a test run is a check nobody reads.

    Pydantic and pint both announce a removal one minor version before they make it, and a
    suite that prints those and goes green finds out on the upgrade. `filterwarnings =
    ["error"]` turns each into a failure — the whole suite passed under it once a single
    leaked socket in `test_air_gapped.py` was closed, so it costs nothing today.

    What this holds is the *absence of ignores*. An `ignore::DeprecationWarning` added to
    quiet one noisy dependency silences every other library's notice with it, which is the
    state this started from, reached by a shorter route.
    """
    import tomllib

    with (_REPO / "pyproject.toml").open("rb") as handle:
        configured = tomllib.load(handle)["tool"]["pytest"]["ini_options"].get("filterwarnings")
    assert configured, "pytest no longer turns warnings into errors"
    assert configured[0] == "error", f"the first filter is {configured[0]!r}, not 'error'"
    excused = [rule for rule in configured[1:] if rule.split(":", 1)[0] in {"ignore", "default"}]
    assert not excused, (
        f"warnings excused from the error filter: {excused}. An exemption belongs beside the "
        "reason it exists and the version that will remove it, not in a standing list"
    )


def test_every_rolled_up_verdict_survives_serialisation():
    """A `status` returning a `CheckStatus` is a verdict, and a verdict has to serialise.

    A plain `@property` is invisible to `model_dump`, and the dump is the document: the
    attested `scorecard.json`, the `scorecard` and `verification` blocks inside a signed
    predicate, `anvilate check --format json`, a rendered report's JSON. Every one of those
    went out as the checks with no verdict on them, leaving the reader to rebuild a roll-up
    that is **not** a maximum — an empty scorecard is NOT_EVALUATED, and the obvious
    reimplementation reports a pass over no checks.

    Keyed on the annotation, not on the name. `ExportAuthorization.status` is also a
    property called `status`, and it is a label -- `"VALIDATED"` off a boolean already in the
    document -- so a rule that swept it in on its name would be asking for a field nobody
    needs. It returns `str`, and that is what keeps it out.
    """
    import pkgutil

    from pydantic import BaseModel

    from anvilate.scorecard import CheckStatus

    plain, checked = [], 0
    seen: set[type] = set()
    for info in pkgutil.walk_packages(anvilate_pkg.__path__, "anvilate."):
        try:
            module = importlib.import_module(info.name)
        except Exception:  # pragma: no cover - an optional dependency is absent
            continue
        for value in vars(module).values():
            if not (isinstance(value, type) and issubclass(value, BaseModel)):
                continue
            if not value.__module__.startswith("anvilate") or value in seen:
                continue
            seen.add(value)
            prop = vars(value).get("status")
            if not isinstance(prop, property):
                continue
            if inspect.signature(prop.fget).return_annotation != CheckStatus.__name__:
                continue
            checked += 1
            if "status" not in (value.model_computed_fields or {}):
                plain.append(f"{value.__module__}.{value.__name__}")

    assert checked >= 8, (
        f"only {checked} rolled-up verdicts were found; this gate covers them or it covers nothing"
    )
    assert not plain, (
        "these roll up a verdict with a plain property, so every document they are dumped "
        "into carries the checks and not the conclusion:\n  " + "\n  ".join(sorted(plain))
    )


def test_a_serialised_verdict_cannot_be_asserted_into_a_document():
    """The other direction, and the reason `computed_field` is the right tool rather than a
    stored field. A document claiming a verdict its own checks contradict must lose."""
    from anvilate.scorecard import CheckStatus, Scorecard, ScorecardEntry

    card = Scorecard(entries=(ScorecardEntry.from_safety_factor("b", computed=1.0, required=2.0),))
    dumped = card.model_dump(mode="json")
    assert dumped["status"] == "fail"
    assert Scorecard.model_validate({**dumped, "status": "pass"}).status is CheckStatus.FAIL


def test_the_repository_root_holds_only_files_that_belong_there():
    """The root is where regenerable output lands, because an example writes to its own
    working directory and a reader runs it from the checkout.

    Three artifacts had been committed that way. `position_callout.dxf` was rewritten by
    every run of the suite — its diff is a timestamp and two GUIDs — so it attached itself
    to whatever commit came next, in this repository's history four times running. Two more,
    `bundle.txt` and `docranges.json`, were a CLI redirect and an audit scratch file that
    nothing read.

    An allowlist rather than a pattern, because the failure is not "a DXF at the root": the
    two scratch files were a `.txt` and a `.json`, extensions no gate can ban. What the root
    of a repository holds is a short, deliberate list, and adding to it should be a diff.
    """
    import subprocess

    allowed = {
        ".gitignore",
        "AGENTS.md",
        "CLAUDE.md",
        # The two files GitHub surfaces on its own — a contributor meets CONTRIBUTING.md in
        # the pull-request form and SECURITY.md in the advisory flow, and neither works from
        # anywhere but the root. Their contents are held by
        # `test_the_root_community_files_point_at_pages_that_exist`.
        "CONTRIBUTING.md",
        "SECURITY.md",
        "LICENSE",
        "README.md",
        # The file `pre-commit` reads out of a repository it is pointed at. It only works
        # from the root — that is where the tool looks — and it is what makes
        # docs/parts-as-code.md's three-line config work for somebody else's repository.
        ".pre-commit-hooks.yaml",
        # The standard manifest consumed by the official MCP Registry publisher.
        "server.json",
        "package-lock.json",
        "package.json",
        "pyproject.toml",
    }
    tracked = subprocess.run(
        ["git", "ls-files", "-z", "--", ":(top)*"],
        cwd=_REPO,
        capture_output=True,
        text=True,
        check=True,
    ).stdout.split("\0")
    root_files = {name for name in tracked if name and "/" not in name}
    assert root_files, "git ls-files listed nothing; the gate is looking at an empty set"
    assert "pyproject.toml" in root_files, "the gate is not looking at this repository"
    assert root_files <= allowed, (
        "these are tracked at the repository root and are not on the list of files that "
        f"belong there: {sorted(root_files - allowed)}. If one is example output, add it to "
        ".gitignore and `git rm --cached` it; if it belongs, add it to the list above"
    )


# Field names that carry provenance: a citation, the source a number was read from, the
# licence it ships under, the identifier a record is looked up by. Two of them are exempt,
# and both default to `""` because for those a blank *is* the modelled absence.
_PROVENANCE_FIELDS = frozenset(
    {
        "citation",
        "source",
        "reference",
        "ref",
        "attribution",
        "license",
        "provenance",
        "standard",
        "edition",
        "identifier",
        "clause",
        "origin_detail",
        "spdx",
    }
)
_BLANK_MEANS_ABSENT = {
    ("Citation", "clause"): "a standard cited without a clause; the renderer drops it",
    ("ReviewItem", "origin_detail"): "no detail recorded about where the decision came from",
}


def _provenance_fields():
    """Every provenance-named string field on a model in the package, with its guard."""
    import importlib
    import inspect
    import pkgutil
    import types
    import typing

    from pydantic import BaseModel

    import anvilate

    def is_string(annotation) -> bool:
        if annotation is str:
            return True
        if typing.get_origin(annotation) in (types.UnionType, typing.Union):
            return set(typing.get_args(annotation)) == {str, type(None)}
        return False

    found, seen = [], set()
    for info in pkgutil.walk_packages(anvilate.__path__, "anvilate."):
        try:
            module = importlib.import_module(info.name)
        except Exception:  # pragma: no cover - an optional dependency, not a model
            continue
        for _, model in inspect.getmembers(module, inspect.isclass):
            if not issubclass(model, BaseModel) or model is BaseModel or model in seen:
                continue
            seen.add(model)
            for name, field in model.model_fields.items():
                if name not in _PROVENANCE_FIELDS or not is_string(field.annotation):
                    continue
                guarded = any(
                    getattr(getattr(meta, "func", None), "__anvilate_provenance__", False)
                    for meta in field.metadata
                )
                found.append((model, name, field, guarded))
    return found


def test_every_provenance_field_refuses_to_be_present_and_blank():
    """A citation that is the empty string is worse than a missing one.

    It reads as filled in every rendering and serialises as a citation nobody can follow:
    `Citation(standard="", edition="", clause="")` rendered as `"-"`, and a
    `LoadCombination(name="", factors={}, citation="")` printed as `": "`.

    Seven models already refused it — each with its own after-validator and its own sentence
    worth keeping — and thirty-two comparable fields had nothing at all, which is what a rule
    implemented seven times looks like from the outside. It is one rule now
    (`anvilate._models.cited`), the sentence stays per field, and this is the census that
    keeps a thirty-third from landing unguarded.

    A field whose absence is meaningful states that in its type — `cited(...) | None` — or
    is exempt below with the reason a blank is its own answer.
    """
    fields = _provenance_fields()
    # Thirty-eight today. The floor is here so a broken census reports "nothing to
    # check" as a failure rather than as a pass.
    assert len(fields) >= 35, f"the census found only {len(fields)} provenance fields"

    unguarded = sorted(
        f"{model.__module__}.{model.__name__}.{name}"
        for model, name, _field, guarded in fields
        if not guarded and (model.__name__, name) not in _BLANK_MEANS_ABSENT
    )
    assert not unguarded, (
        "these carry provenance and accept a blank string:\n  "
        + "\n  ".join(unguarded)
        + "\nDeclare them with anvilate._models.cited(...), or add them to "
        "_BLANK_MEANS_ABSENT with the reason a blank is their answer."
    )

    for model, name, field, guarded in fields:
        if (model.__name__, name) not in _BLANK_MEANS_ABSENT:
            continue
        assert not guarded, f"{model.__name__}.{name} is guarded; drop its exemption"
        assert field.default == "", (
            f"{model.__name__}.{name} is exempt as 'blank means absent' and does not "
            f"default to blank; it defaults to {field.default!r}"
        )
    stale = sorted(
        f"{cls}.{name}"
        for cls, name in _BLANK_MEANS_ABSENT
        if not any(model.__name__ == cls and field == name for model, field, _f, _g in fields)
    )
    assert not stale, f"exempted fields that no longer exist: {stale}"


@pytest.mark.parametrize(
    ("factory", "blank"),
    [(lambda: __import__("anvilate.loads", fromlist=["x"]).LoadCombination, "  ")],
)
def test_the_provenance_guard_actually_refuses(factory, blank):
    """The census above checks a marker; this checks that the marker means something.

    A gate that asserts an annotation and never constructs anything is satisfied by a
    decoration that does nothing.
    """
    import pydantic

    model = factory()
    with pytest.raises(pydantic.ValidationError, match="must state"):
        model(name="LRFD 1", factors={"D": 1.4}, citation=blank)
    assert model(name="LRFD 1", factors={"D": 1.4}, citation="ASCE 7-22 §2.3.1").citation


def test_a_citation_has_an_upper_bound_and_it_is_clear_of_every_real_one():
    """`cited` refused one end of the range and left the other open.

    A field that is present and blank is refused because it reads as filled in every
    rendering and follows nowhere. A field of a hundred thousand characters reads as filled
    too — and it is the subject `parse_citation` scans, on a scorecard that arrives from the
    subject store and out of an attestation envelope, neither of which this library wrote.

    The bound rides on `cited`, so the census above is what proves every provenance field has
    it; this checks the boundary in both directions and then ratchets the bound against the
    citations the library actually builds. A bound that drifts down onto real data would
    start refusing real standards, so it is reported at *half*, before the first one is lost.
    """
    import pydantic

    import conftest
    from anvilate._models import _LONGEST_CITED
    from anvilate.loads import LoadCombination

    at_the_bound = "A" * (_LONGEST_CITED - 1) + "1"
    assert LoadCombination(name="LRFD 1", factors={"D": 1.4}, citation=at_the_bound).citation
    with pytest.raises(pydantic.ValidationError, match="nothing longer than"):
        LoadCombination(name="LRFD 1", factors={"D": 1.4}, citation=at_the_bound + "1")

    # Act first, then observe, as the effectivity ratchet does: how much of the suite has
    # already run is not knowable, so the probe builds its own citations and adds whatever
    # the session collector happens to hold.
    citations = _evidence_references() | conftest._observed_citations()
    assert len(citations) >= 10, f"the corpus is only {len(citations)} citations"
    longest = max(citations, key=len)
    assert len(longest) * 2 <= _LONGEST_CITED, (
        f"the longest citation this library builds is {len(longest)} characters against a "
        f"bound of {_LONGEST_CITED}, so the bound is no longer comfortably clear of the "
        f"data:\n  {longest!r}"
    )


def test_every_change_delta_names_a_requirement_the_archive_can_merge():
    """A change that cannot be archived is a change that fails when the work is done.

    `openspec validate --strict` passes a delta whose `## MODIFIED Requirements` names a
    requirement the capability has never had; the mismatch surfaces only at `openspec
    archive`, which refuses with "not found" and changes nothing. That is exactly what
    happened to `declare-the-spec-element-type`: its element requirement was written as
    MODIFIED, `spec-ir` had never carried one, and the refusal came months later when
    somebody tried to file the finished work.

    So the check is the archive's own rule, run early: a MODIFIED, REMOVED or RENAMED header
    must name a requirement the capability has, and an ADDED one must not.
    """
    import re

    problems = []
    for delta in sorted((_REPO / "openspec" / "changes").glob("*/specs/*/spec.md")):
        if "archive" in delta.parts:
            continue
        capability = delta.parent.name
        target = _REPO / "openspec" / "specs" / capability / "spec.md"
        existing = (
            set(re.findall(r"^### Requirement: (.+)$", target.read_text(), re.M))
            if target.exists()
            else set()
        )
        change = delta.parent.parent.parent.name
        section = None
        for line in delta.read_text().splitlines():
            header = re.match(r"^## (ADDED|MODIFIED|REMOVED|RENAMED) Requirements", line)
            if header:
                section = header.group(1)
                continue
            named = re.match(r"^### Requirement: (.+)$", line)
            if not named or section is None:
                continue
            requirement = named.group(1).strip()
            if section != "ADDED" and requirement not in existing:
                problems.append(
                    f"{change}: {section} '{requirement}' is not in specs/{capability}; "
                    "the archive would refuse it"
                )
            if section == "ADDED" and requirement in existing:
                problems.append(
                    f"{change}: ADDED '{requirement}' already exists in specs/{capability}"
                )
    assert not problems, "change deltas the archive would refuse:\n  " + "\n  ".join(problems)


def test_the_delta_gate_is_looking_at_real_deltas():
    """The gate above passes trivially if it finds no deltas — which is how a path typo in a
    glob reads from the outside."""
    deltas = [
        path
        for path in (_REPO / "openspec" / "changes").glob("*/specs/*/spec.md")
        if "archive" not in path.parts
    ]
    assert len(deltas) >= 5, f"only {len(deltas)} change deltas found; the glob has moved"


def test_every_name_field_refuses_a_blank():
    """A blank name is a blank citation seen from the other side.

    The field reads as filled and every rendering downstream prints an entry, a record or a
    check with nothing where its name goes: `[FAIL]    : safety factor 0.8` is a scorecard
    line a reader cannot act on, and `governing()` names it as the check to look at. Four
    models refused it and thirty-nine did not, which is the same split the provenance census
    found one field-name over.

    Held by the marker `anvilate._models.cited` attaches, so a model that writes its own
    validator instead is listed as an exemption with the reason rather than silently passing.
    """
    import importlib
    import inspect
    import pkgutil

    from pydantic import BaseModel

    import anvilate

    own_validator = {
        "Component": "a BOM component names its own rule about the subject line",
        "Subject": "an attestation subject names its own rule about the subject line",
        "Parameter": "an explore parameter says what a blank sweep axis would mean",
        "FatigueRecord": "a fatigue record refuses several blanks in one message",
    }
    unguarded, seen = [], set()
    for info in pkgutil.walk_packages(anvilate.__path__, "anvilate."):
        try:
            module = importlib.import_module(info.name)
        except Exception:  # pragma: no cover - an optional dependency, not a model
            continue
        for _, model in inspect.getmembers(module, inspect.isclass):
            if not issubclass(model, BaseModel) or model is BaseModel or model in seen:
                continue
            seen.add(model)
            field = model.model_fields.get("name")
            if field is None or field.annotation is not str:
                continue
            guarded = any(
                getattr(getattr(meta, "func", None), "__anvilate_provenance__", False)
                for meta in field.metadata
            )
            if not guarded and model.__name__ not in own_validator:
                unguarded.append(f"{model.__module__}.{model.__name__}")
    assert len(seen) > 100, f"the census walked only {len(seen)} models"
    assert not unguarded, (
        "these accept a blank name, which renders as an unnamed one:\n  "
        + "\n  ".join(sorted(unguarded))
        + "\nDeclare it as anvilate._models.Named, or add the model to the exemptions above "
        "with the reason its own validator is better."
    )


def test_every_capability_spec_is_one_openspec_would_accept():
    """`openspec validate --specs --strict` is not in CI, and CI is where a broken spec would
    be caught.

    The tool needs node; this needs nothing, and it holds the rule whose breakage is
    realistic: a requirement added with no scenario. That is what an archive merge carries
    into the spec when a change delta is written in a hurry, and it is exactly what strict
    mode refuses — confirmed by making the edit against a copy of this tree and watching the
    tool fail on it.
    """
    import re

    specs = sorted((_REPO / "openspec" / "specs").glob("*/spec.md"))
    assert len(specs) >= 25, f"only {len(specs)} capability specs found; the glob has moved"

    problems = []
    for spec in specs:
        capability = spec.parent.name
        text = spec.read_text()
        blocks = re.split(r"^### Requirement: ", text, flags=re.MULTILINE)[1:]
        if not blocks:
            problems.append(f"{capability}: no requirements")
            continue
        names = [block.splitlines()[0].strip() for block in blocks]
        duplicates = sorted({name for name in names if names.count(name) > 1})
        if duplicates:
            problems.append(f"{capability}: two requirements share a name: {duplicates}")
        for name, block in zip(names, blocks, strict=True):
            scenarios = re.split(r"^#### Scenario: ", block, flags=re.MULTILINE)[1:]
            if not scenarios:
                problems.append(f"{capability}: requirement {name!r} demonstrates nothing")
                continue
            for scenario in scenarios:
                title = scenario.splitlines()[0].strip()
                body = scenario[: scenario.find("\n###")] if "\n###" in scenario else scenario
                if "**WHEN**" not in body or "**THEN**" not in body:
                    problems.append(
                        f"{capability}: scenario {title!r} under {name!r} has no WHEN/THEN"
                    )
    assert not problems, "capability specs openspec would refuse:\n  " + "\n  ".join(problems)


def test_every_relative_link_in_the_docs_resolves():
    """A 404 is the way a reader meets a file that moved.

    The docs index has a gate holding its entries against the pages that ship, and every
    other link in the tree — a page pointing at an example, a module, an openspec change,
    another page — had none. There are hundreds of them and they are exactly the kind of
    thing a rename breaks silently.
    """
    import re

    pages = [
        *sorted((_REPO / "docs").rglob("*.md")),
        _REPO / "README.md",
        _REPO / "AGENTS.md",
        _REPO / "examples" / "README.md",
    ]
    checked, broken = 0, []
    for page in pages:
        if not page.exists():  # pragma: no cover - all three ship
            continue
        for target in re.findall(r"\]\(([^)#]+?)(?:#[^)]*)?\)", page.read_text(encoding="utf-8")):
            if target.startswith(("http://", "https://", "mailto:")):
                continue
            checked += 1
            if not (page.parent / target).resolve().exists():
                broken.append(f"{page.relative_to(_REPO)} -> {target}")
    assert checked >= 100, f"only {checked} relative links found; the pattern has moved"
    assert not broken, "links to files that do not exist:\n  " + "\n  ".join(broken)


def test_every_repository_path_the_source_names_exists():
    """A refusal that points a reader at a file is only useful while the file is there.

    Archiving a completed change moves it under `openspec/changes/archive/<date>-<name>/`,
    which broke two comments the same afternoon the change landed — one of them in the module
    docstring of a module written that hour. The docs have a link gate; the source, whose
    messages a *user* reads out of a refused MCP call, had none.
    """
    import re

    pattern = re.compile(
        r"(openspec/(?:specs|changes)/[a-z0-9/-]+(?:\.md)?|src/anvilate/[a-z_/]+\.py"
        r"|docs/[a-z0-9-]+\.md|examples/[a-z0-9_]+\.py|tests/[a-z0-9_]+\.py)"
    )
    named, missing = 0, []
    for path in sorted((_REPO / "src" / "anvilate").rglob("*.py")):
        for target in sorted(set(pattern.findall(path.read_text(encoding="utf-8")))):
            named += 1
            if not (_REPO / target).exists():
                missing.append(f"{path.relative_to(_REPO)} names {target}")
    assert named >= 10, f"only {named} repository paths found in src/; the pattern has moved"
    assert not missing, "the source names paths that do not exist:\n  " + "\n  ".join(missing)


def test_every_repository_path_the_specs_name_exists():
    """The same rule for `openspec/`, where ninety-odd paths name modules, tests and examples.

    A proposal that argues from `src/anvilate/screening.py` and a spec whose scenario names an
    example are both claims about this tree, and a rename leaves them reading as right as
    ever. The archive is included on purpose: a completed change is the record of why the code
    looks like this, and a record pointing at files that moved is worth less than one that
    does not.
    """
    import re

    pattern = re.compile(
        r"(src/anvilate/[a-z_/]+\.py|tests/[a-z0-9_]+\.py|examples/[a-z0-9_]+\.py"
        r"|docs/[a-z0-9-]+\.md)"
    )
    named, missing = 0, []
    for path in sorted((_REPO / "openspec").rglob("*.md")):
        for target in sorted(set(pattern.findall(path.read_text(encoding="utf-8")))):
            named += 1
            if not (_REPO / target).exists():
                missing.append(f"{path.relative_to(_REPO)} names {target}")
    assert named >= 50, f"only {named} repository paths found in openspec/; the pattern moved"
    assert not missing, "the specs name paths that do not exist:\n  " + "\n  ".join(missing)


# --- the derivation-coverage ratchet ---------------------------------------------------
#
# The gate itself lives in tests/conftest.py, because only a running suite can see which
# checks build a derivation. These hold the gate: that the registry is well formed, that
# each of the four rules fires on the case it exists for, and that the collector is
# actually collecting — a ratchet whose collector silently stopped would report perfect
# agreement with a registry it never looked at.


def _registry():
    import conftest

    return conftest._read_registry()


def test_the_underived_registry_is_well_formed():
    """One section, every line reasoned, no clause filed twice.

    There were two, and the second — `[lookup]` — is gone. It answered "this check has no
    formula" per CITATION, which is wrong for every check but the first whenever a clause
    is cited by more than one; a check with no formula declares it on its own entry now.
    Every clause that section held is answered that way, so it was struck rather than left
    as an empty heading somebody would refill.
    """
    import conftest

    text = conftest._REGISTRY.read_text(encoding="utf-8")
    lines = [
        line.strip()
        for line in text.splitlines()
        if line.strip() and not line.strip().startswith("#")
    ]
    sections = [line for line in lines if line.startswith("[")]
    assert sections == ["[debt]"], sections

    seen: dict[str, str] = {}
    duplicates: list[str] = []
    section = ""
    for line in lines:
        if line.startswith("["):
            section = line[1:-1]
            continue
        clause, separator, reason = line.partition(" :: ")
        assert separator and reason.strip(), f"no stated reason: {line}"
        if clause in seen:
            duplicates.append(f"{clause} (in {seen[clause]} and {section})")
        seen[clause] = section
    assert not duplicates, "clauses filed twice:\n  " + "\n  ".join(duplicates)

    # No floor on [debt]. There was one, at ten, and every debt genuinely paid off walked
    # it closer to a failure that would have meant nothing — a ratchet pointing the wrong
    # way, failing the run for the work it exists to encourage. It is now empty, which is
    # the state the list was built to reach.
    #
    # What that floor was really guarding is "the collector stopped seeing the checks", and
    # that is `test_the_coverage_collector_is_collecting`'s job: it runs a real screen and
    # looks for its clauses in the census. What is asserted here instead is that the
    # SECTION still exists, so a new debt has an obvious place to go and the rule above it
    # is in front of whoever writes the line.
    import conftest

    assert "[debt]" in conftest._REGISTRY.read_text(encoding="utf-8"), (
        "the [debt] section is gone, so a check that ships without a derivation has "
        "nowhere to be recorded and the header's instructions point at nothing"
    )


def test_each_coverage_rule_fires_on_the_case_it_exists_for():
    """The probe table. Every rule is exercised against the shape it is meant to catch,
    and against the neighbouring shape it must not.

    Written as data rather than as a list of clause names, because a gate that is a set of
    names is satisfied by adding a name.
    """
    import conftest

    registry = {"Cited Std §1": ("debt", "the formula is unwritten")}
    # (coverage, how many failures, a fragment of the message)
    #
    # A coverage tuple is (worked, ANSWERED, evaluated, safety-factor-carrying), and the
    # gap between the first two columns is what the per-entry declaration bought: an entry
    # that states why it has no formula is answered without being worked.
    probes = [
        ({"Cited Std §1": (0, 0, 4, 4)}, 0, ""),  # debt, still owed: quiet
        ({"Cited Std §1": (3, 3, 4, 4)}, 0, ""),  # debt, part paid: still quiet
        ({"Cited Std §1": (4, 4, 4, 4)}, 0, ""),  # paid off — but that reads an absence
        ({"Unlisted §9": (0, 0, 3, 3)}, 1, "not in docs/api/underived-checks.txt"),
        ({"Unlisted §9": (3, 3, 3, 3)}, 0, ""),  # fully derived: never needs a line
        # Three of four entries are worked and the fourth states that it has no formula.
        # Nothing is owed, and the clause needs no line even though it is not fully worked.
        ({"Unlisted §9": (3, 4, 4, 0)}, 0, ""),
        # Its neighbour: the fourth entry says nothing at all. Still owed.
        ({"Unlisted §9": (3, 3, 4, 0)}, 1, "nor declare why they have none"),
    ]
    for coverage, expected, fragment in probes:
        failures = conftest._coverage_failures(coverage, registry)
        assert len(failures) == expected, f"{coverage} gave {failures}"
        if fragment:
            assert fragment in failures[0], failures[0]

    # The two rules that read an ABSENCE are held apart, because only a full run may act
    # on them: on a filtered run "no unanswered entry left" and "that test did not run"
    # look exactly alike, and a selection reaching only a clause's answering entries would
    # report a line as strikeable when it is not.
    assert conftest._paid_off_debts({"Cited Std §1": (4, 4, 4, 4)}, registry) == ["Cited Std §1"]
    assert conftest._paid_off_debts({"Cited Std §1": (3, 3, 4, 4)}, registry) == []
    assert conftest._paid_off_debts({"Unlisted §9": (4, 4, 4, 4)}, registry) == []
    # The clause shape the per-entry declaration exists for: half of it worked, the other
    # half declaring that it has nothing to work. Under the old rule it was owed for ever.
    assert conftest._paid_off_debts({"Cited Std §1": (3, 4, 4, 0)}, registry) == ["Cited Std §1"]
    assert conftest._stale_registry_lines({"Other §2": (0, 0, 1, 1)}, registry) == ["Cited Std §1"]
    # Worked, answered, cited — and the two numerators must not be the same number, or
    # only one of them is being read.
    assert conftest._derivation_coverage_ratio(
        {"a": (2, 2, 2, 0), "b": (1, 2, 2, 0), "c": (0, 0, 2, 0)}
    ) == (1, 2, 3)


def test_the_coverage_collector_is_collecting():
    """A live probe: run a real screen, and look for its clause in the census.

    The failure this exists to catch is the quiet one — the collector uninstalled, or the
    library building entries by a route it does not watch — which leaves the registry
    agreeing perfectly with an empty observation.
    """
    import conftest

    entries = _structural_entries()
    assert entries, "the structural pack produced no entries to observe"

    coverage = conftest._observed_coverage()
    cited = {entry.reference for entry in entries if entry.reference}
    # Self-calibrating rather than a threshold: what the pack just cited is what the
    # collector has to have. The count below only keeps the probe itself from going
    # vacuous if the pack stops citing anything.
    assert len(cited) >= 5, f"the structural pack cited only {len(cited)} clauses"
    unseen = sorted(cited - set(coverage))
    assert not unseen, (
        "these clauses were just produced by the structural pack and the collector did "
        "not record them:\n  " + "\n  ".join(unseen)
    )

    # And it is recording the derivation, not just the citation: the structural pack
    # writes worked calculations, so some clause it just cited has to come back covered.
    # (How many clauses are *un*covered depends on which tests ran, so it is not asserted
    # here — the probe table above is what holds the uncovered rules.)
    assert any(coverage[clause][0] == coverage[clause][1] for clause in cited)


def test_the_calculation_report_page_counts_the_registry_it_describes():
    """The four numbers docs/calculation-reports.md quotes, held against the file.

    A count in prose expires silently: the page said which packs declared derivations and
    which did not, and nothing checked it. These are tied to the registry instead — the
    section sizes directly, and the ratio through the identity that every cited clause is
    either fully ANSWERED or has a line.

    The identity moved from *worked* to *answered* when a check gained the ability to state
    that it has no formula. A clause every entry of which has said what its arithmetic is —
    including the ones that say there is none — needs no line here, whether or not a formula
    was rendered. Reading the worked figure would now demand a line for clauses that owe
    nothing.
    """
    registry = _registry()
    page = (_REPO / "docs" / "calculation-reports.md").read_text(encoding="utf-8")

    quoted = re.search(
        r"\*\*(\d+) of (\d+) cited clauses fully worked, (\d+) of (\d+)\s+fully answered\*\*",
        page,
    )
    assert quoted is not None, "the page no longer quotes both coverage figures"
    worked, cited, answered, cited_again = (int(n) for n in quoted.groups())
    assert cited == cited_again, "the page quotes two different totals for one census"
    assert worked <= answered, (
        f"the page claims {worked} clauses worked and only {answered} answered; every "
        f"worked clause is answered, so one of the two figures is stale"
    )
    assert cited - answered == len(registry), (
        f"the page claims {answered} of {cited} clauses answered, which leaves "
        f"{cited - answered} needing a line; the registry has {len(registry)}"
    )

    for section, claimed in re.findall(r"\| `\[(\w+)\]` \|[^|]+\| (\d+) \|", page):
        actual = sum(1 for listed, _ in registry.values() if listed == section)
        assert actual == int(claimed), (
            f"the page says [{section}] has {claimed} lines; it has {actual}"
        )
    assert len(re.findall(r"\| `\[(\w+)\]` \|", page)) == 1, (
        "the section table moved. It listed two rows until `[lookup]` was retired — the "
        "registry answers per clause and a clause cited twice cannot be answered once — "
        "so a second row here means either the page or the file has grown one back"
    )


def test_the_coverage_gate_counts_what_the_report_would_render():
    """A derivation the document refuses to show as worked is not coverage.

    `Derivation.unresolved_symbols` exists because a formula naming a symbol it never
    declares renders with a bare symbol where a number belongs; `ReportSection.is_worked`
    is where the report acts on it and falls back to the inputs table. The coverage gate
    counted the derivation's *presence*, so such a check would have been reported as
    covered while every rendering of it showed a table — the hidden gap, arrived at from
    the other side.
    """
    import conftest
    from anvilate.derivation import Derivation, SymbolValue
    from anvilate.report import ReportSection
    from anvilate.scorecard import CheckStatus, ScorecardEntry
    from anvilate.units import Quantity

    def entry_with(symbolic: str) -> ScorecardEntry:
        return ScorecardEntry(
            name="probe",
            status=CheckStatus.PASS,
            detail="",
            reference="Probe Std §1",
            derivation=Derivation(
                symbolic=symbolic,
                inputs=(
                    SymbolValue(symbol="P", description="declared", value=Quantity.parse("1 kN")),
                ),
                result=SymbolValue(symbol="σ", description="out", value=Quantity.parse("1 MPa")),
                citation="Probe Std §1",
            ),
        )

    complete = entry_with("σ = P")
    incomplete = entry_with("σ = P / A")  # A is never declared

    assert conftest._counts_as_worked(complete)
    assert not conftest._counts_as_worked(incomplete)
    # No derivation at all is the third case, and it is not worked either.
    assert not conftest._counts_as_worked(
        ScorecardEntry(name="probe", status=CheckStatus.PASS, detail="")
    )

    # And the condition is the report's own, not a second opinion about it.
    for entry in (complete, incomplete):
        assert conftest._counts_as_worked(entry) is ReportSection(entry=entry).is_worked


def test_no_yaml_document_can_construct_a_python_object():
    """`yaml.load` without a safe loader executes constructors named in the document.

    This library reads YAML from two places that matter: the bundled datasets, and a spec
    file that arrived from somebody else. `yaml.safe_load` is the whole defence, and it is
    one keystroke away from `yaml.load` — which is why it is swept rather than trusted. The
    count is asserted first, because a sweep that stopped finding call sites would report
    clean on a package that had switched every one of them.

    **`yaml.load` with an explicit `Loader=` is judged on the loader, not on the spelling.**
    This gate was a set of function names, and the one call site that needs a custom loader —
    the duplicate-key refusal — reads exactly as unsafe to a name-matching sweep while being
    `safe_load` plus one refusal. Answering that by exempting the file would have left the
    gate unable to see the next real one. So the loader argument is *resolved and imported*,
    and the call passes only if what it names is a `SafeLoader` subclass. A `yaml.load` with
    no loader, or with `yaml.Loader`, `yaml.UnsafeLoader` or `yaml.FullLoader`, still fails.
    """
    import ast
    import importlib

    import yaml

    src = _REPO / "src" / "anvilate"
    safe = 0
    checked_loaders: list[str] = []
    unsafe: list[str] = []
    for path in sorted(src.rglob("*.py")):
        module = ".".join(path.relative_to(_REPO / "src").with_suffix("").parts)
        tree = parsed_source(path)
        for node in ast.walk(tree):
            if not isinstance(node, ast.Call):
                continue
            name = ast.unparse(node.func)
            where = f"{path.relative_to(_REPO)}:{node.lineno} calls {name}"
            if name in ("yaml.safe_load", "yaml.safe_load_all"):
                safe += 1
            elif name == "parse_yaml":
                # The shared reader that bounds nesting. It counts as a safe read only because
                # its own body is `yaml.safe_load`, which is asserted below rather than assumed.
                safe += 1
            elif name in ("yaml.load", "yaml.load_all", "yaml.unsafe_load", "yaml.full_load"):
                loader = next(
                    (kw.value for kw in node.keywords if kw.arg == "Loader"),
                    None,
                )
                if loader is None:
                    unsafe.append(f"{where} with no Loader")
                    continue
                # Resolved through the module that makes the call, so the name in the source
                # is the class the sweep judges — not a same-named class from somewhere else.
                named = ast.unparse(loader)
                resolved = getattr(importlib.import_module(module), named.split(".")[0], None)
                for part in named.split(".")[1:]:
                    resolved = getattr(resolved, part, None)
                if not (isinstance(resolved, type) and issubclass(resolved, yaml.SafeLoader)):
                    unsafe.append(f"{where} with Loader={named}, which is not a SafeLoader")
                    continue
                checked_loaders.append(f"{path.relative_to(_REPO)} with Loader={named}")

    assert safe >= 15, f"the sweep found only {safe} safe_load calls, so it is looking wrong"
    (reader,) = (
        node
        for node in parsed_source(src / "_models.py").body
        if isinstance(node, ast.FunctionDef) and node.name == "parse_yaml"
    )
    # One load, through the nesting-bounded loader, which the sweep above has already
    # resolved and held to being a SafeLoader subclass.
    loads = [
        ast.unparse(n)
        for n in ast.walk(reader)
        if isinstance(n, ast.Call) and ast.unparse(n.func).startswith("yaml.")
    ]
    assert loads == ["yaml.load(text, Loader=_BoundedLoader)"], (
        f"parse_yaml is counted as a safe read, and it now loads with {loads}"
    )
    assert not unsafe, (
        "these load YAML with a constructing loader, so a document can build arbitrary "
        f"Python objects on the way in: {unsafe}"
    )

    # The exemption is narrow and it is named, so a second one has to be argued for here.
    assert checked_loaders == [
        "src/anvilate/_models.py with Loader=_BoundedLoader",
        "src/anvilate/spec/validate.py with Loader=_StrictSpecLoader",
    ], checked_loaders


def test_the_spec_loader_refuses_a_document_that_names_a_python_constructor():
    """The behaviour the sweep above is a proxy for, asserted directly on the one loader
    that is not `yaml.safe_load`. A sweep over names can only say the call looks right."""
    import yaml

    from anvilate.spec import SpecValidationError, load_spec_yaml

    for document in (
        "!!python/object/apply:os.system ['echo pwned']",
        "name: x\nmaterial: !!python/object/apply:os.system ['echo pwned']\n",
        "!!python/name:os.system",
    ):
        with pytest.raises((SpecValidationError, yaml.YAMLError)) as raised:
            load_spec_yaml(document)
        assert "could not determine a constructor" in str(raised.value), document


# Modules that hand the package a way to run what it reads. `runpy` executes a file as a
# program and `pty` spawns one; `ctypes` reaches native code with no Python in the way.
_FORBIDDEN_IMPORTS = frozenset(
    {
        "pickle",
        "_pickle",
        "cPickle",
        "cloudpickle",
        "jsonpickle",
        "dill",
        "subprocess",
        "shelve",
        "marshal",
        "runpy",
        "pty",
        "ctypes",
    }
)

# Callables that run something. The `os` process family is a prefix rule rather than a list
# of fifteen names: `execv`, `execvp`, `execvpe`, `spawnl`, `spawnvpe`, `posix_spawnp` and
# `forkpty` are the same decision spelled differently, and a list is a thing to be one entry
# short of.
_FORBIDDEN_CALLS = frozenset(
    {"eval", "exec", "compile", "__import__", "os.system", "os.popen", "os.startfile"}
)
_FORBIDDEN_CALL_PREFIXES = ("os.exec", "os.spawn", "os.posix_spawn", "os.fork", "runpy.run", "pty.")

# The task transport launches one fixed module in a new process group. This is executable
# infrastructure, but it is not a route from document content to a command: the operation
# and its arguments stay in a task record consumed by Anvilate code, never in argv.
_ALLOWED_PROCESS_IMPORTS = frozenset(
    {
        ("src/anvilate/_mcp_tasks.py", "subprocess"),
        ("src/anvilate/thirdparty.py", "subprocess"),
        ("src/anvilate/fea.py", "subprocess"),
    }
)


def _RUNS_WHAT_IT_READS(target: str) -> bool:  # noqa: N802 - reads as the predicate it is
    return target in _FORBIDDEN_CALLS or target.startswith(_FORBIDDEN_CALL_PREFIXES)


def _import_bindings(tree: ast.AST) -> dict[str, str]:
    """Every name the module binds by importing, mapped to what it actually names.

    ``from os import system as sh`` binds ``sh`` to ``os.system``; ``import os.path as p``
    binds ``p`` to ``os.path``. Without this a gate reading source text is comparing
    spellings, and the author who writes the second spelling is not evading it — they are
    writing ordinary Python.
    """
    bindings: dict[str, str] = {}
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                bindings[alias.asname or alias.name.split(".")[0]] = alias.name
        elif isinstance(node, ast.ImportFrom) and node.module and node.level == 0:
            for alias in node.names:
                bindings[alias.asname or alias.name] = f"{node.module}.{alias.name}"
    return bindings


def _resolved_call(node: ast.Call, bindings: dict[str, str]) -> str:
    """The dotted name a call resolves to, with the module's own imports applied.

    ``builtins.eval`` is normalised to ``eval``: importing a builtin explicitly is the same
    call, and a gate that distinguishes them is one spelling short again.
    """
    spelled = ast.unparse(node.func)
    head, _, rest = spelled.partition(".")
    target = (
        f"{bindings[head]}.{rest}" if head in bindings and rest else bindings.get(head, spelled)
    )
    prefix = "builtins."
    return target[len(prefix) :] if target.startswith(prefix) else target


def test_the_resolver_reads_a_call_written_the_other_way():
    """The gate below is only as good as `_resolved_call`, so that is the thing to attack.

    Each of these is how the forbidden call is written when it is not written the obvious
    way, and each passed the whole suite before the resolver existed.
    """
    cases = {
        "import os\nos.system(c)": "os.system",
        "from os import system\nsystem(c)": "os.system",
        "from os import system as sh\nsh(c)": "os.system",
        "import os\nos.execvp('sh', a)": "os.execvp",
        "import os\nos.posix_spawn(p, a, e)": "os.posix_spawn",
        "from builtins import eval as ev\nev(s)": "eval",
        "import runpy\nrunpy.run_path(p)": "runpy.run_path",
    }
    for source, expected in cases.items():
        tree = ast.parse(source)
        call = next(n for n in ast.walk(tree) if isinstance(n, ast.Call))
        target = _resolved_call(call, _import_bindings(tree))
        assert target == expected, f"{source!r} resolved to {target}"
        assert _RUNS_WHAT_IT_READS(target), source
    # And the predicate does not say yes to the ordinary calls that look like these.
    for source in ("import re\nre.compile(p)", "import os\nos.fspath(p)", "d.get(k)"):
        tree = ast.parse(source)
        call = next(n for n in ast.walk(tree) if isinstance(n, ast.Call))
        assert not _RUNS_WHAT_IT_READS(_resolved_call(call, _import_bindings(tree))), source


def test_the_library_runs_nothing_it_reads():
    """No route from document content to `eval`, `exec`, `pickle` or a process command.

    Not a style rule. Anvilate is meant to be pointed at documents that arrived from
    somebody else, and every one of these turns "read a file" into "run what it says" if it
    is ever handed something derived from that file. The point of a sweep is that it fails
    at the moment the call is *added*, when the author still has the reason in front of
    them, rather than at the moment somebody finds a way to reach it.

    `subprocess` stays on the list with three narrow exceptions: the MCP task launcher invokes
    its own fixed worker module, the third-party module runner starts its own fixed,
    confined child, and the FEA runner starts the CalculiX executable the user installed. A
    separate test holds all three argvs to fixed values and confirms no fourth process
    boundary appeared.

    **The call is judged on what it resolves to, not on how it is spelled.** This gate
    compared `ast.unparse(node.func)` against a set of dotted names, so it read `os.system(cmd)`
    and did not read `from os import system` followed by `system(cmd)` — nor `os.execvp`,
    `os.posix_spawn`, or `eval` imported under another name. Each of those is an ordinary way
    to write the thing the gate forbids, and all four passed the whole suite. Names are
    resolved through the module's own import bindings first, the way
    `test_no_yaml_document_can_construct_a_python_object` resolves its loader.
    """
    import ast

    src = _REPO / "src" / "anvilate"
    offenders: list[str] = []
    modules = 0
    for path in sorted(src.rglob("*.py")):
        modules += 1
        tree = parsed_source(path)
        bindings = _import_bindings(tree)
        for node in ast.walk(tree):
            if not isinstance(node, ast.Call | ast.Import | ast.ImportFrom):
                continue
            where = f"{path.relative_to(_REPO)}:{node.lineno}"
            if isinstance(node, ast.Call):
                target = _resolved_call(node, bindings)
                if _RUNS_WHAT_IT_READS(target):
                    offenders.append(f"{where} calls {target} ({ast.unparse(node.func)})")
            elif isinstance(node, ast.Import):
                for alias in node.names:
                    allowed = (str(path.relative_to(_REPO)), alias.name) in _ALLOWED_PROCESS_IMPORTS
                    if alias.name.split(".")[0] in _FORBIDDEN_IMPORTS and not allowed:
                        offenders.append(f"{where} imports {alias.name}")
            elif isinstance(node, ast.ImportFrom) and node.module:
                if node.module.split(".")[0] in _FORBIDDEN_IMPORTS:
                    offenders.append(f"{where} imports from {node.module}")

    assert modules > 100, f"the sweep walked only {modules} modules, so it proves little"
    assert not offenders, (
        "these give the package a way to run what it reads. If one of them is deliberate, "
        f"it belongs in a diff with SECURITY.md updated in the same commit: {offenders}"
    )


def test_the_process_boundaries_are_the_three_fixed_ones():
    """Three subprocess boundaries, each fixed, none a command from a document.

    The MCP task launcher runs Anvilate's own worker module. The third-party module runner
    starts its own confined child by file path in isolated mode; the module it loads is named
    only by the user (`--module PATH`), and what that child may do is held by
    `tests/test_thirdparty.py`. The FEA runner starts CalculiX: the executable is the one
    `find_solver` admitted, named by the caller, ANVILATE_CCX, the conda environment or the
    path and never by a deck, and its arguments are fixed — ``-v`` to read the version and
    ``-i job`` to solve the deck written to the run's own folder (`tests/test_fea.py`).
    """
    import ast

    src = _REPO / "src" / "anvilate"
    process_imports: list[str] = []
    for path in sorted(src.rglob("*.py")):
        tree = parsed_source(path)
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    if alias.name == "subprocess":
                        process_imports.append(str(path.relative_to(_REPO)))
    assert process_imports == [
        "src/anvilate/_mcp_tasks.py",
        "src/anvilate/fea.py",
        "src/anvilate/thirdparty.py",
    ]

    def launches(module: str) -> list[ast.Call]:
        tree = parsed_source(src / module)
        bindings = _import_bindings(tree)
        found = [
            node
            for node in ast.walk(tree)
            if isinstance(node, ast.Call)
            and _resolved_call(node, bindings).startswith("subprocess.")
        ]
        for call in found:
            assert not any(keyword.arg == "shell" for keyword in call.keywords)
        return found

    (worker,) = launches("_mcp_tasks.py")
    command = worker.args[0]
    assert isinstance(command, ast.List)
    assert ast.unparse(command.elts[0]) == "sys.executable"
    assert [ast.literal_eval(item) for item in command.elts[1:3]] == [
        "-m",
        "anvilate._mcp_tasks",
    ]

    probe, solve = launches("fea.py")
    for call, argv in ((probe, ["str(executable)", "'-v'"]),
                       (solve, ["str(solver.path)", "'-i'", "_JOB"])):  # fmt: skip
        assert isinstance(call.args[0], ast.List)
        assert [ast.unparse(item) for item in call.args[0].elts] == argv

    (child,) = launches("thirdparty.py")
    command = child.args[0]
    assert isinstance(command, ast.List)
    assert [ast.unparse(item) for item in command.elts] == [
        "sys.executable",
        "'-I'",
        "str(_CHILD)",
    ]


def test_a_dimension_guard_enforces_the_dimension_its_message_names():
    """The refusal and the comparison behind it name the same dimension.

    Sibling of the interval gate in `tests/test_fraction_guards.py`, and the severity is
    different in a way worth stating: a wrong *bound* accepts bad input silently, while a
    wrong dimension *message* still refuses — it just sends the caller to fix the wrong
    thing. In a library whose refusals are a feature ("a refusal names the near misses"),
    `flow_rate must be a [pressure] quantity` over a check enforcing volumetric flow is a
    dead end for the person reading it.

    Two shapes are checked. Where the condition names a dimension it must be the one the
    message names. Where the condition is an `isinstance(x, Quantity)` test whose message
    *previews* the dimension — 178 of them, and a legitimate pattern, because "not a
    Quantity at all" and "a Quantity of the wrong dimension" deserve different sentences —
    the preview is paired with the `has_dimension` check on the same variable in the same
    function, and those must agree too.
    """
    import ast

    # Spacing is not meaning: the library writes `[length] ** 3` in a `has_dimension` call
    # and `[length]**3` in the sentence beside it, and both are the same dimension. The
    # pattern therefore allows the spaces and `flat()` removes them before comparing —
    # without that, every exponent read as a bare `[length]` and this gate reported its own
    # spacing as a library defect.
    dimension = re.compile(
        r"\[[a-z_]+\](?:\s*\*\*\s*\d+)?(?:\s*[/*]\s*\[[a-z_]+\](?:\s*\*\*\s*\d+)?)?"
    )
    src_root = Path(__file__).resolve().parent.parent / "src" / "anvilate"

    def flat(text: str) -> str:
        return re.sub(r"\s+", "", text)

    direct = 0
    paired = 0
    wrong: list[str] = []
    for path in sorted(src_root.rglob("*.py")):
        tree = parsed_source(path)
        where = str(path.relative_to(src_root))
        for function in ast.walk(tree):
            if not isinstance(function, (ast.FunctionDef, ast.AsyncFunctionDef)):
                continue
            nodes = [n for n in ast.walk(function) if isinstance(n, ast.If)]
            for node in nodes:
                raises = [s for s in node.body if isinstance(s, ast.Raise)]
                if not raises:
                    continue
                message = " ".join(source_text(path, raises[0]).split())
                stated = dimension.findall(message)
                if not stated:
                    continue
                condition = " ".join(source_text(path, node.test).split())
                enforced = dimension.findall(condition)
                if enforced:
                    direct += 1
                    if flat(stated[0]) not in {flat(found) for found in enforced}:
                        wrong.append(
                            f"{where}:{raises[0].lineno} says {stated[0]!r} and its condition "
                            f"tests {enforced}"
                        )
                    continue
                guarded = re.search(r"isinstance\(\s*([\w.]+)", condition)
                if guarded is None:
                    continue
                variable = guarded.group(1)
                elsewhere: list[str] = []
                for other in nodes:
                    text = " ".join(source_text(path, other.test).split())
                    if variable in text and ("has_dimension" in text or "dimensionality" in text):
                        elsewhere += dimension.findall(text)
                if not elsewhere:
                    continue
                paired += 1
                if flat(stated[0]) not in {flat(found) for found in elsewhere}:
                    wrong.append(
                        f"{where}:{raises[0].lineno} previews {stated[0]!r} for {variable} and "
                        f"the dimension check on it enforces {elsewhere}"
                    )

    assert not wrong, (
        "these refusals name a dimension their own guard does not enforce, so a caller "
        "reading one is told to fix something else:\n  " + "\n  ".join(wrong)
    )
    assert direct >= 150 and paired >= 150, (
        f"only {direct} direct and {paired} previewed dimension guards were read; the "
        "message wording moved and this gate is checking a fraction of the library"
    )


def test_the_session_hook_survives_a_run_with_plugins_switched_off():
    """`pytest -p no:cacheprovider` is a legal invocation and it crashed the ratchet.

    `tests/conftest.py`'s session hook decides whether a run was *filtered* — a `-k`, a
    `-m`, a `--lf`, or an explicit path — because the second direction of several ratchets
    only means anything over a full run. It read `session.config.option.lf` directly, and
    `--lf` belongs to the `cacheprovider` plugin: switch that off and the hook raised
    `AttributeError: 'Namespace' object has no attribute 'lf'`, reporting a crash over a run
    that had passed.

    Asserted against the source rather than by launching a subprocess, because the failure is
    an attribute access and a nested pytest run costs two minutes.
    """
    conftest = (Path(__file__).resolve().parent / "conftest.py").read_text(encoding="utf-8")
    block = conftest[conftest.index("filtered = bool(") : conftest.index("filtered = bool(") + 400]
    for option in ("keyword", "markexpr", "lf"):
        assert f'"{option}"' in block, (
            f"the filtered check no longer reads {option!r} through getattr, so a run with "
            "the plugin that owns it switched off raises out of the session hook"
        )
    assert "session.config.option.lf" not in conftest, (
        "the hook reads `option.lf` directly again; `pytest -p no:cacheprovider` raises"
    )


# --- The same contract, for the remaining sub-packages --------------------------------
#
# The gates above cover `anvilate.analysis` and the top-level modules. The other eight
# sub-packages had none, and four had drifted: `anvilate.units` published its unit-error
# family and not the rotational-speed and offset-temperature ones — so a caller who wanted
# to tell an ambiguous rpm from any other unit error had to import from a submodule with no
# contract on it at all — `anvilate.standards` withheld the whole weld-detail-category
# vocabulary, `anvilate.spec` withheld the `Interface` union, and two symbols were published
# by a package while the module defining them called them private.

_NAMESPACE_PACKAGES = {"export", "packs"}
"""Sub-packages addressed by submodule (`from anvilate.packs.structural import ...`) rather
than aggregated. 463 example imports come from `anvilate.units` and none from
`anvilate.packs` itself, so this is how they are used, not an oversight. The rule below
holds them to it: a namespace package publishes nothing, so it cannot drift into a
half-aggregating one where some symbols are re-exported and the rest are invisible."""


def _sub_packages() -> list[str]:
    return sorted(m.name for m in pkgutil.iter_modules(anvilate_pkg.__path__) if m.ispkg)


def _package_modules(name: str) -> list[str]:
    package = importlib.import_module(f"anvilate.{name}")
    return sorted(
        m.name
        for m in pkgutil.iter_modules(package.__path__)
        if not m.ispkg and not m.name.startswith("_")
    )


def test_every_shipped_module_declares_its_public_surface():
    for name in _sub_packages():
        for module_name in _package_modules(name):
            module = importlib.import_module(f"anvilate.{name}.{module_name}")
            assert hasattr(module, "__all__"), (
                f"anvilate.{name}.{module_name} has no __all__; every shipped module must "
                "declare its public surface explicitly"
            )


def test_every_exported_name_resolves():
    """`__all__` is checked by nothing at import time: a stale name breaks `import *` only."""
    unresolved = []
    for info in pkgutil.walk_packages(anvilate_pkg.__path__, "anvilate."):
        try:
            module = importlib.import_module(info.name)
        except Exception as failure:  # noqa: BLE001 — an unimportable module is the finding
            unresolved.append(f"{info.name} does not import: {failure!r}")
            continue
        for symbol in getattr(module, "__all__", []) or []:
            if not hasattr(module, symbol):
                unresolved.append(f"{info.name}.__all__ names {symbol!r} and it does not resolve")
    assert not unresolved, "\n  ".join(["", *unresolved])


def test_an_aggregating_package_publishes_every_symbol_its_modules_declare():
    """A symbol public in a module and absent from its package is unreachable in practice.

    Nobody imports `anvilate.units.rotation`; they import `anvilate.units`. Only the
    forward direction is asserted — a package may legitimately re-export something from
    outside its own modules, as `anvilate.report` does with `Derivation` from
    `anvilate.derivation` — and `test_every_exported_name_resolves` covers the other half.
    """
    withheld = []
    for name in _sub_packages():
        package = importlib.import_module(f"anvilate.{name}")
        aggregate = set(getattr(package, "__all__", []) or [])
        if name in _NAMESPACE_PACKAGES:
            assert not aggregate, (
                f"anvilate.{name} is listed as a namespace package but publishes "
                f"{sorted(aggregate)}; either aggregate all of it or none of it"
            )
            continue
        assert aggregate, (
            f"anvilate.{name} publishes nothing. If it is meant to be addressed by "
            "submodule, say so in _NAMESPACE_PACKAGES above"
        )
        for module_name in _package_modules(name):
            module = importlib.import_module(f"anvilate.{name}.{module_name}")
            for symbol in module.__all__:
                if symbol not in aggregate:
                    withheld.append(f"anvilate.{name}.{module_name}.{symbol}")
    assert not withheld, (
        "these are public in a module and not published by their package, so the only way "
        "to reach one is an import path under no contract:\n  " + "\n  ".join(withheld)
    )


def test_every_file_a_caller_names_is_read_inside_a_guard_that_catches_a_bad_encoding():
    """`read_text` decodes, and a decode failure is not an `OSError`.

    Five doors read a path a caller supplied — the spec loader shared by `check`, `diff` and
    `export`, the directory sweep, the `verify` envelope, the subject store and the fetch
    cache's provenance sidecar — and every one of them guarded the open against `OSError` and
    the parse against `ValueError`. `UnicodeDecodeError` happens between the two: it is raised
    by `read_text` itself and descends from `ValueError`, so it fell through both guards and
    reached the top as a traceback. `anvilate check` answered a spec saved as "Unicode" from
    Notepad with a stack trace through `<frozen codecs>` and exit 1, the code that means a
    part failed.

    So this holds every decoding read in the package to a guard that can see it. The bundled
    data files are exempt because they are not caller input: they ship inside the wheel, and
    the packaging tests are what say they arrive intact.

    The floor is here because a gate that finds nothing to check passes: an `ast.walk` that
    stopped matching — a rename of `read_text`, a refactor behind a helper — would report
    every file clean.
    """
    guarded_by = {"UnicodeDecodeError", "ValueError", "Exception", "BareExcept"}
    checked: list[str] = []
    unguarded: list[str] = []

    def receiver_is_bundled(call: ast.Call) -> bool:
        """Is the thing being read an `importlib.resources` traversable, `files(...) / ...`?"""
        node = call.func.value
        while isinstance(node, ast.BinOp) and isinstance(node.op, ast.Div):
            node = node.left
        return (
            isinstance(node, ast.Call)
            and isinstance(node.func, ast.Name)
            and node.func.id == "files"
        )

    def caught_by(handler: ast.ExceptHandler) -> set[str]:
        if handler.type is None:
            return {"BareExcept"}
        raised = handler.type.elts if isinstance(handler.type, ast.Tuple) else [handler.type]
        return {name.id for name in raised if isinstance(name, ast.Name)}

    for path in sorted((_REPO / "src" / "anvilate").rglob("*.py")):
        tree = parsed_source(path)
        # Which calls sit inside which `try`. Keyed on `id`, because two structurally equal
        # calls in one file are different sites.
        cover: dict[int, set[str]] = {}
        for node in ast.walk(tree):
            if not isinstance(node, ast.Try):
                continue
            caught = set().union(*(caught_by(h) for h in node.handlers)) if node.handlers else set()
            for statement in node.body + node.orelse:
                for inner in ast.walk(statement):
                    if isinstance(inner, ast.Call):
                        cover.setdefault(id(inner), set()).update(caught)

        for node in ast.walk(tree):
            if not (isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute)):
                continue
            if node.func.attr != "read_text" or receiver_is_bundled(node):
                continue
            site = f"{path.relative_to(_REPO)}:{node.lineno}"
            checked.append(site)
            if not (cover.get(id(node), set()) & guarded_by):
                unguarded.append(site)

        # `open()` decodes too, and this gate cannot see it. There is none in the package
        # today; if one arrives, the gate above is no longer the whole surface.
        for node in ast.walk(tree):
            if not (isinstance(node, ast.Call) and isinstance(node.func, ast.Name)):
                continue
            if node.func.id == "open":
                unguarded.append(
                    f"{path.relative_to(_REPO)}:{node.lineno} uses open(), which decodes "
                    f"too and which this gate does not read"
                )

    assert len(checked) >= 5, (
        f"the gate found only {len(checked)} decoding reads; it has stopped matching"
    )
    assert not unguarded, (
        "a file a caller names is decoded with nothing catching a bad encoding: "
        + ", ".join(unguarded)
    )


def test_the_rendering_ratchet_fires_in_each_of_its_four_directions():
    """A ratchet nobody has made fire is a list nobody is held to.

    The session rule reads an absence, so it sits below the filtered-run guard and a subset
    in a subprocess cannot reach it. The comparison is a function of three sets for exactly
    that reason, and each of its four complaints is shown here to fire on its own — and to
    stay silent on the state the repository is actually in.
    """
    from conftest import _rendering_debt_failure, _unrendered_manifest

    # Synthetic sets, not the real list's size. The debt list is meant to reach zero, so a
    # floor on *it* would fight the ratchet it is testing — the first cut of this test put
    # one there and failed the moment fifty-seven renderings were paid off in one commit.
    # The floor that belongs here is on what the sweep *declares*, and the rule carries it.
    listed = {f"anvilate.pack.Unrendered{n}" for n in range(20)}
    declared = listed | {f"anvilate.pack.Rendered{n}" for n in range(100)}
    rendered = declared - listed

    # The real list is still held to being well formed, which is the part of it a test can
    # assert without pinning how much debt is left.
    for entry in _unrendered_manifest():
        assert entry.startswith("anvilate.") and entry.count(".") >= 2, entry

    # The state the repository is in: everything declared is either rendered or listed.
    assert _rendering_debt_failure(declared, rendered, listed) is None

    # 1. A rendering nothing calls that is not on the list.
    one = sorted(listed)[0]
    complaint = _rendering_debt_failure(declared, rendered, listed - {one})
    assert complaint is not None and "nothing in the suite ever called it" in complaint
    assert one in complaint

    # 2. A listed name that is rendered anyway — the list has to shrink, not sit there.
    complaint = _rendering_debt_failure(declared, rendered | {one}, listed)
    assert complaint is not None and "now rendered" in complaint and one in complaint

    # 3. A listed name that no longer defines a `__str__` at all.
    ghost = "anvilate.nowhere.NoSuchClass"
    complaint = _rendering_debt_failure(declared, rendered, listed | {ghost})
    assert complaint is not None and "no longer define" in complaint and ghost in complaint

    # 4. And the floor, because a sweep that wrapped nothing passes every check above.
    complaint = _rendering_debt_failure(set(), set(), set())
    assert complaint is not None and "all but empty set" in complaint


def test_every_enum_that_writes_its_own_rendering_says_something_and_says_it_once():
    """Fifty-seven renderings paid off the debt list at once, by property rather than by eye.

    An enum's `__str__` needs no fixture — every member is already constructed — so the only
    thing standing between these and a reader was that nobody had called them. Both
    properties asserted here are the family the audit found: a rendering that says nothing,
    and **two members that render identically**, which is `AngularTolerance` dropping the
    shorter leg and `FieldOutcome` dropping `detail` in enum form. `TimberProperty` is the
    one that would hurt: `F_c` and `F_c_perp` are different NDS allowables and a collision
    there prints a parallel-to-grain value under a perpendicular-to-grain name.

    Discovered the same way `tests/conftest.py` discovers renderings for the ratchet — the
    class writes its own `__str__` rather than inheriting `StrEnum`'s — so rendering them
    here is what strikes them off `docs/api/unrendered-strings.txt`.
    """
    import enum
    import importlib
    import pkgutil
    import sys as _sys

    import anvilate

    for module in pkgutil.walk_packages(anvilate.__path__, "anvilate."):
        try:
            importlib.import_module(module.name)
        except Exception:  # noqa: BLE001 - an optional dependency is not a gate failure
            continue

    found: dict[str, type] = {}
    for name, module in list(_sys.modules.items()):
        if not name.startswith("anvilate"):
            continue
        for obj in list(vars(module).values()):
            if not isinstance(obj, type) or "__str__" not in vars(obj):
                continue
            if not issubclass(obj, enum.Enum):
                continue
            if not getattr(obj, "__module__", "").startswith("anvilate"):
                continue
            found[f"{obj.__module__}.{obj.__qualname__}"] = obj

    assert len(found) >= 50, f"only {len(found)} enums write their own rendering"
    members = 0
    for label, cls in sorted(found.items()):
        rendered: dict[str, str] = {}
        for member in cls:
            text = str(member)
            members += 1
            assert text.strip(), f"{label}.{member.name} renders as blank"
            clash = rendered.get(text)
            assert clash is None, (
                f"{label}.{member.name} and {label}.{clash} both render as {text!r}; two "
                "members a reader cannot tell apart is the defect this whole family is"
            )
            rendered[text] = member.name
    assert members >= 150, f"only {members} enum members were rendered"


# --- A model that IS one collection, and Python's container protocol ------------------
#
# Pydantic gives every model an `__iter__` over its (field, value) pairs. On a model whose
# one field is the items, that is not a missing feature but a wrong answer that does not
# raise: `list(card)` was `[("entries", (entry, entry))]` — one item for a two-check card —
# and `entry in card` was False for a check the card holds, because membership fell
# through to that iterator. `len(card)` and `card[0]` raised `TypeError`.
#
# `ItemCollection` in `anvilate/_models.py` answers the protocol about the items. The gate
# is the census: a model with exactly one field, and that field a collection, has to mix it
# in or be named below with the reason it is not what it looks like.


# `GuardedInputs` was the one entry: its only field was `signed_fields`. That is a class
# attribute now, so the base class has no field and the census no longer names it.
_NOT_A_COLLECTION_OF_ITS_OWN: dict[str, str] = {}


def _single_collection_models() -> dict[str, type]:
    """Every model in the package whose one field is a collection."""
    import sys as _sys

    from pydantic import BaseModel

    for module in pkgutil.walk_packages(anvilate_pkg.__path__, "anvilate."):
        try:
            importlib.import_module(module.name)
        except Exception:  # noqa: BLE001 - an optional dependency is not a gate failure
            continue

    found: dict[str, type] = {}
    for name, module in list(_sys.modules.items()):
        if not name.startswith("anvilate"):
            continue
        for obj in list(vars(module).values()):
            if not isinstance(obj, type) or not issubclass(obj, BaseModel):
                continue
            if not getattr(obj, "__module__", "").startswith("anvilate"):
                continue
            fields = list(obj.model_fields)
            if len(fields) != 1:
                continue
            annotation = str(obj.model_fields[fields[0]].annotation)
            if not (annotation.startswith("tuple[") or annotation.startswith("list[")):
                continue
            found[f"{obj.__module__}.{obj.__qualname__}"] = obj
    return found


def test_a_model_that_is_one_collection_answers_the_container_protocol():
    """The census, so the next one cannot ship iterating over its own field names."""
    from anvilate._models import ItemCollection

    models = _single_collection_models()
    assert len(models) >= 5, f"only {len(models)} single-collection models were found"

    missing = sorted(
        label
        for label, cls in models.items()
        if not issubclass(cls, ItemCollection) and label not in _NOT_A_COLLECTION_OF_ITS_OWN
    )
    assert not missing, (
        "these models are one collection and answer len()/iteration/indexing about their "
        f"FIELD NAMES, which is pydantic's `__iter__` and the wrong answer: {missing}. Mix "
        "in anvilate._models.ItemCollection, or name it in "
        "_NOT_A_COLLECTION_OF_ITS_OWN with the reason"
    )
    stale = sorted(set(_NOT_A_COLLECTION_OF_ITS_OWN) - set(models))
    assert not stale, f"_NOT_A_COLLECTION_OF_ITS_OWN names models the census does not: {stale}"


def _container_fixtures() -> dict[str, object]:
    from anvilate.analysis import strength_scorecard
    from anvilate.callouts import CalloutSet, FreeTextNote
    from anvilate.packs.structural import LiftingLug
    from anvilate.scorecard import Scorecard
    from anvilate.screening import Structure, StructureMember
    from anvilate.tolerance.explicit import SymmetricTolerance
    from anvilate.tolerance.stackup import StackContributor, StackUp
    from anvilate.units import Quantity

    def q(text: str) -> Quantity:
        return Quantity.parse(text)

    lug = LiftingLug(
        name="padeye",
        width=q("80 mm"),
        hole_diameter=q("25 mm"),
        thickness=q("12 mm"),
        load=q("50 kN"),
        material="ASTM-A36",
    )
    return {
        "Scorecard": Scorecard(
            entries=(
                strength_scorecard("a", stress=q("100 MPa"), allowable=q("250 MPa"), required=1.5),
                strength_scorecard("b", stress=q("200 MPa"), allowable=q("250 MPa"), required=1.5),
            )
        ),
        "CalloutSet": CalloutSet(
            callouts=(FreeTextNote(text="deburr"), FreeTextNote(text="break edges", sequence=2))
        ),
        "Structure": Structure(
            members=(StructureMember(element_type="lifting_lug", element_params=lug.model_dump()),)
        ),
        "StackUp": StackUp(
            contributors=(
                StackContributor(
                    name="plate",
                    tolerance=SymmetricTolerance(plus_minus=q("0.1 mm")).resolve(q("10 mm")),
                ),
                StackContributor(
                    name="shim",
                    tolerance=SymmetricTolerance(plus_minus=q("0.05 mm")).resolve(q("2 mm")),
                    direction=-1,
                ),
            )
        ),
    }


@pytest.mark.parametrize("label", sorted(_container_fixtures()))
def test_the_container_protocol_answers_about_the_items_not_the_field_names(label):
    """Read against the field the model carries, not against a fixed count."""
    obj = _container_fixtures()[label]
    (field,) = list(type(obj).model_fields)
    items = tuple(getattr(obj, field))
    assert len(items) >= 1, "the fixture has to hold something for this to say anything"

    assert len(obj) == len(items)
    assert list(obj) == list(items)
    assert obj[0] is items[0]
    assert obj[-1] is items[-1]
    assert list(obj[:1]) == [items[0]]
    # The one that answered False about something the object holds.
    assert items[0] in obj
    # And the shape it used to answer, so the fix cannot be undone quietly.
    assert list(obj) != [(field, items)]
    assert bool(obj) is True


def test_an_empty_collection_is_falsy_and_a_full_one_is_not():
    """`bool()` follows `__len__`, so `if card:` stopped being True over no checks."""
    from anvilate.scorecard import Scorecard

    assert not Scorecard()
    assert len(Scorecard()) == 0
    assert _container_fixtures()["Scorecard"]


def test_the_mixin_refuses_a_model_that_is_not_one_collection():
    """The derived field is the premise; a two-field model says so instead of choosing.

    Nothing can pick, for a model with an `entries` and a `notes`, which one `len()` meant.
    Deriving rather than declaring is what makes this reachable at all — a declared field
    name would simply be wrong and answer anyway.
    """
    from pydantic import BaseModel

    from anvilate._models import ItemCollection

    class TwoFields(ItemCollection, BaseModel):
        entries: tuple[int, ...] = ()
        notes: tuple[str, ...] = ()

    with pytest.raises(TypeError, match="there is no way to choose"):
        len(TwoFields(entries=(1, 2), notes=("x",)))


def test_every_model_a_bounded_front_door_reaches_is_bounded_too():
    """A `StatableModel` is only as bounded as the graph under it.

    The walk in `_models.py` checks a field's strings, collections and nesting and returns
    `None` for a sub-model, on the premise that the sub-model has already run the same rule
    on itself. That premise is a whole gate's worth of assumption: bounding
    `Scorecard` and `ScorecardEntry` and stopping there leaves `Derivation`, `SymbolValue`,
    `MarginUncertainty` and `Sensitivity` open, and a derivation's symbolic line is the
    longest text a card carries. The premise is not visible in any one file — it is a
    property of the annotation graph — so it is asserted over the graph.

    `Quantity` is the one exemption, and it is one because the walk reads it rather than
    trusting it: a quantity states a magnitude and a unit, the walk checks the magnitude
    itself, and a quantity is deliberately allowed to hold an infinity outside a document.
    """
    import typing

    from pydantic import BaseModel

    import anvilate
    from anvilate._models import StatableModel
    from anvilate.units import Quantity

    exempt = {Quantity}

    def models_in(annotation: object) -> list[type]:
        found, stack = [], [annotation]
        while stack:
            node = stack.pop()
            if isinstance(node, type) and issubclass(node, BaseModel):
                found.append(node)
            stack.extend(typing.get_args(node))
        return found

    src = Path(anvilate.__file__).parent
    doors: set[type] = set()
    for path in sorted(src.rglob("*.py")):
        name = ".".join(("anvilate", *path.relative_to(src).with_suffix("").parts))
        for value in vars(importlib.import_module(name.removesuffix(".__init__"))).values():
            if isinstance(value, type) and issubclass(value, StatableModel):
                doors.add(value)
    doors.discard(StatableModel)
    assert len(doors) > 10, f"only {len(doors)} bounded models were found; the walk read little"

    unbounded: set[str] = set()
    seen: set[type] = set()
    stack = sorted(doors, key=lambda m: f"{m.__module__}.{m.__qualname__}")
    while stack:
        model = stack.pop()
        if model in seen or model in exempt:
            continue
        seen.add(model)
        for field in model.model_fields.values():
            for held in models_in(field.annotation):
                if held in exempt or held in seen:
                    continue
                if not issubclass(held, StatableModel):
                    unbounded.add(
                        f"{model.__module__}.{model.__qualname__}.{field.alias or ''}"
                        f" holds {held.__module__}.{held.__qualname__}"
                    )
                stack.append(held)

    assert not unbounded, (
        "these are reached from a model whose bounds a front door relies on, and the walk "
        f"skips them in silence because they are not bounded themselves: {sorted(unbounded)}"
    )


#: The reason the eleven bundled standards tables share.
_BUNDLED_TABLE = (
    "a YAML table shipped inside this package, read from `importlib.resources` and from "
    "nowhere else; the library wrote it, and `test_standards.py` gates its shape directly"
)

#: Why each `model_validate` target in the library is allowed to be unbounded.
#:
#: The bounds in `_models.StatableModel` exist for content this library reads back and did
#: not write. A `model_validate` call is where that reading happens, so every one of them is
#: asked the question, and an answer of "this one does not need it" is written here rather
#: than left as the absence of a base class. Adding a reader without touching this table is
#: what the gate below refuses.
_UNBOUNDED_READERS = {
    "Attestation": (
        "the envelope's `payload` IS the document it signs, base64-encoded, and a bundle "
        "this tool itself produced can be megabytes; bounding it would refuse a valid "
        "attestation. The predicate it decodes to is read into bounded models."
    ),
    "ExportAuthorization": (
        "read back from `copied.model_dump()` — its own object, one line up. Nothing "
        "crosses a boundary, so there is nothing to bound."
    ),
    "Bearing": _BUNDLED_TABLE,
    "SocketHeadCapScrew": _BUNDLED_TABLE,
    "NemaFrame": _BUNDLED_TABLE,
    "IecFrame": _BUNDLED_TABLE,
    "IecFlange": _BUNDLED_TABLE,
    "DowelPin": _BUNDLED_TABLE,
    "ExtrusionProfile": _BUNDLED_TABLE,
    "RolledProfile": _BUNDLED_TABLE,
    "HollowProfile": _BUNDLED_TABLE,
    "EnAngle": _BUNDLED_TABLE,
    "EnUnequalAngle": _BUNDLED_TABLE,
    "EnChannel": _BUNDLED_TABLE,
    "UniversalColumn": _BUNDLED_TABLE,
    "UniversalBeam": _BUNDLED_TABLE,
    "SteelGrade": _BUNDLED_TABLE,
    "StrengthBand": _BUNDLED_TABLE,
    "HexBolt": _BUNDLED_TABLE,
    "HexNut": _BUNDLED_TABLE,
    "Material": _BUNDLED_TABLE,
    "PipeDimensions": _BUNDLED_TABLE,
    "MetricThread": _BUNDLED_TABLE,
    "PlainWasher": _BUNDLED_TABLE,
}


def test_every_model_the_library_reads_back_is_bounded_or_says_why_not():
    """A `model_validate` is where content this library did not write becomes a typed object.

    The four document bounds were written for the spec's front door, then for the
    scorecard's, one door at a time — and each time the next door was found by remembering
    it. This is the census that does the remembering: every `X.model_validate(...)` and
    `X.model_validate_json(...)` in `src/`, resolved to the class it reads into, held to
    :class:`~anvilate._models.StatableModel` unless the table above says why not.

    It found three the memory of the last door had not: `SourceRecord`, whose `sources` came
    out of a *signed predicate* and accepted 500,000 of them (rendering 1.5 MB from
    `__str__`); `CalculationReport`, which `report_from_record` loads from a calc record on
    disk and which turned a 2 MB title into 4 MB of HTML; and `FetchProvenance`, read from a
    `.provenance.json` sidecar in a cache directory that is a plain user-writable folder.

    A call this walk cannot resolve to a class is not skipped — it is a hole in the census
    exactly where a reader could hide — so those are listed and checked by hand below.
    """
    import ast

    import anvilate
    from anvilate._models import StatableModel

    src = Path(anvilate.__file__).parent
    readers: list[tuple[str, str, int]] = []
    for path in sorted(src.rglob("*.py")):
        module = ".".join(("anvilate", *path.relative_to(src).with_suffix("").parts))
        for node in ast.walk(parsed_source(path)):
            if (
                isinstance(node, ast.Call)
                and isinstance(node.func, ast.Attribute)
                and node.func.attr in {"model_validate", "model_validate_json"}
                and isinstance(node.func.value, ast.Name)
            ):
                readers.append((module.removesuffix(".__init__"), node.func.value.id, node.lineno))

    assert len(readers) > 15, f"the walk found {len(readers)} readers; it is reading no source"

    unresolved, unbounded = [], []
    for module, name, line in readers:
        target = getattr(importlib.import_module(module), name, None)
        if not isinstance(target, type):
            unresolved.append(f"{module}.{name}")
        elif not issubclass(target, StatableModel) and name not in _UNBOUNDED_READERS:
            unbounded.append(f"{module}:{line} {name}")

    assert not unbounded, (
        "these read content into a model with no bound on its strings, its collections or "
        f"its nesting, and _UNBOUNDED_READERS does not say why that is right: {unbounded}"
    )
    # Named rather than counted. A call this walk cannot resolve is a hole in the census
    # exactly where a reader could hide, so each one is looked at by hand and written down:
    # `Attestation` and `Scorecard` are read under a module-local import (both bounded or
    # exempt above), and `screening`'s `model` is an element class taken from the registry,
    # every one of which is a spec `_Base`.
    # Not the line numbers: this would then fail on any edit above one of them, which is a
    # gate that cries about the wrong thing and gets deleted.
    assert sorted(set(unresolved)) == [
        "anvilate.cli.Attestation",
        "anvilate.mcp.Scorecard",
        "anvilate.screening.model",
    ], f"a reader the census cannot resolve to a class appeared or moved: {sorted(unresolved)}"


def test_no_public_function_answers_a_wrong_shaped_first_argument_with_pythons_own_error():
    """A document that reads back as a list, a bare string or `null` is an ordinary mistake.

    **The first argument only, and the name says so.** The version of this that said "no
    public function" checked exactly what it checks now: 65 public functions take a mapping
    or a sequence at a *later* position and it never asked one of them. Reading that premise
    against that detector — this repository's highest-yield sweep — found three real defects
    in an afternoon: a loads mapping keyed by the member names reporting a design with no
    load on it, an origins mapping keyed by strings sorting a model-driven check as routine,
    and a distributions mapping answering `'str' object has no attribute 'sample'`. Probing a
    later argument needs a valid earlier one, which is per-function work; the premise is
    narrowed to what is actually checked rather than left overclaiming.

    `json.load` on the wrong file gives a list. A truncated write gives a mapping missing a
    key. Every one of those is a thing a user does, and this library's answer to a thing a
    user does is a sentence — `mcp.handle_request` has said "a JSON-RPC request is an object"
    since it was written, and `load_spec_yaml` has said "spec must be a mapping".

    Five public functions had neither. The sharpest is `parse_spec`: the mapping guard lived
    in `load_spec_yaml` **one line above its call to here**, so the YAML path refused a
    top-level list with a sentence and the entry point a caller reaches with
    `parse_spec(json.load(handle))` answered `'list' object has no attribute 'get'` — and
    `cli` catches `ValueError`, `TypeError` and `KeyError`, not `AttributeError`.

    `AttributeError`, `KeyError` and `IndexError` are what this asks about because they are
    the three Python raises when a function indexes into a shape it did not check. A
    `ValueError` or a `TypeError` is this library refusing; those are read for a sentence
    rather than a traceback.
    """
    import importlib as _importlib
    import inspect

    import anvilate

    src = Path(anvilate.__file__).parent
    junk: dict[str, object] = {
        "a list": [],
        "None": None,
        "a bare string": "x",
        "an empty mapping": {},
        "a mapping of unexpected keys": {"nope": 1},
    }
    raw = (AttributeError, KeyError, IndexError)

    doors, complaints = [], []
    for path in sorted(src.rglob("*.py")):
        module_name = ".".join(("anvilate", *path.relative_to(src).with_suffix("").parts))
        module = _importlib.import_module(module_name.removesuffix(".__init__"))
        for symbol in getattr(module, "__all__", ()):
            function = getattr(module, symbol, None)
            if not inspect.isfunction(function):
                continue
            try:
                parameters = list(inspect.signature(function).parameters.values())
            except (TypeError, ValueError):
                continue
            if not parameters:
                continue
            annotation = str(parameters[0].annotation)
            if not any(
                shape in annotation
                for shape in ("dict", "Mapping", "Sequence", "list[", "tuple[", "Iterable")
            ):
                continue
            doors.append(f"{module.__name__}.{symbol}")
            for label, value in junk.items():
                try:
                    function(value)
                except raw as answered:
                    complaints.append(
                        f"{module.__name__}.{symbol}({label}) -> "
                        f"{type(answered).__name__}: {answered}"
                    )
                except SystemExit:
                    # `cli.run` is the shell's entry point; argparse's usage message and a
                    # non-zero exit ARE its refusal, and it is covered by the exit-code
                    # matrix in tests/test_cli.py rather than here.
                    pass
                except Exception:  # noqa: BLE001 — every other refusal is a sentence
                    pass

    assert len(doors) > 5, f"the walk found {len(doors)} such functions; it is reading nothing"
    assert not complaints, (
        "these answer an ordinary wrong-shaped document with Python's own error rather than "
        f"with a sentence, and a traceback is not a refusal: {complaints}"
    )


def test_no_check_composes_the_same_absence_sentence_at_two_sites():
    """A sentence written by hand at each site is one that drifts at all but one of them.

    `Underived.reason` is the sentence a reviewer reads under a check that shows no worked
    calculation, and it was composed inline. `standards/effectivity.py` wrote the same one at
    **five** sites — every arm of one check, saying the same fact about the same check
    whichever way it comes out — and `screening.py` wrote another at two. This library has
    the answer already: five surfaces composed the same refusal line by hand until
    `_models._refusal_line` became the one place, and the census that holds them to it is the
    more reusable half of that fix.

    The floor is what keeps it from becoming an assertion about nothing: it counts the
    reasons the library actually states, so a rewrite that deletes them all fails here
    instead of passing.
    """
    import ast
    from collections import defaultdict

    import anvilate

    src = Path(anvilate.__file__).parent
    sites: dict[str, list[str]] = defaultdict(list)
    for path in sorted(src.rglob("*.py")):
        for node in ast.walk(parsed_source(path)):
            if not (
                isinstance(node, ast.Call)
                and isinstance(node.func, ast.Name)
                and node.func.id == "Underived"
            ):
                continue
            for keyword in node.keywords:
                if keyword.arg != "reason":
                    continue
                try:
                    stated = ast.literal_eval(keyword.value)
                except ValueError:
                    continue  # an f-string or a name: not a hand-composed literal
                if isinstance(stated, str):
                    sites[stated].append(f"{path.relative_to(src)}:{node.lineno}")

    assert len(sites) >= 15, (
        f"the walk found only {len(sites)} stated reasons; it is reading almost no source"
    )
    repeated = {f"{stated[:60]}…": where for stated, where in sites.items() if len(where) > 1}
    assert not repeated, (
        "these sentences are composed by hand at more than one site; name each one once and "
        f"use the name, the way `_models._refusal_line` is used: {repeated}"
    )


def test_every_surface_that_shows_a_check_s_work_also_shows_its_stated_absence():
    """`worked_lines` returns nothing for a check that has none, and nothing is not a line.

    Four surfaces render a check with its work: `anvilate check --show-work`, both forms of
    the calculation report, and the exported bundle document. Three of them put
    `[fallback_label]` where there is no work; the bundle printed nothing, so a reviewer
    holding **only the bundle** — which is that document's stated reader — saw two checks
    with their arithmetic and a third with a bare verdict and no statement that it has no
    arithmetic to show. `Underived`'s own docstring says it rides on the entry "so it travels
    into the evidence bundle".

    Stated over the source rather than over one document, because the pairing is what keeps
    drifting: `bundle.py`'s two check blocks were three identical lines written twice, and
    that is how one of them came to print the work and neither the absence.
    """
    import ast

    import anvilate

    src = Path(anvilate.__file__).parent
    shows_work, also_shows_absence = [], []
    for path in sorted(src.rglob("*.py")):
        for node in ast.walk(parsed_source(path)):
            if not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                continue
            # Attribute ACCESSES, not the unparsed text. The first version of this read
            # `"fallback_label" in ast.unparse(node)` and passed its own mutation, because
            # the docstring of the function it was asking about names the label. A gate
            # satisfiable by prose is satisfied by prose.
            reached = {inner.attr for inner in ast.walk(node) if isinstance(inner, ast.Attribute)}
            # The definition itself is not a surface: it is what the surfaces call.
            if node.name == "worked_lines" or "worked_lines" not in reached:
                continue
            where = f"{path.relative_to(src)}.{node.name}"
            shows_work.append(where)
            if "fallback_label" in reached:
                also_shows_absence.append(where)

    # Named, not counted. Three call `worked_lines`; the HTML section renders its formulas
    # through `formula_to_mathml` instead and already prints the label, so it is not in this
    # list and is not missing from it either.
    assert sorted(shows_work) == [
        "bundle.py._check_block",
        "cli.py._render",
        "report/document.py._text_blocks",
    ], f"a surface that renders a check's work appeared or moved: {sorted(shows_work)}"
    silent = sorted(set(shows_work) - set(also_shows_absence))
    assert not silent, (
        "these render a check's worked calculation and render nothing at all where the check "
        f"has none, so a declared absence reaches their reader as silence: {silent}"
    )


#: Public sequence parameters that do not go through `_models.each_one`, and why.
#:
#: The analysis surface answers this mistake with its own idiom — `spring_rates must be a
#: sequence, not a str`, naming the parameter, which is the contract its own gates hold it
#: to — so routing it through a second one would be churn, not a fix. Everything outside it
#: either uses the helper or is written here.
_SEQUENCES_NOT_GUARDED_BY_EACH_ONE = {
    "anvilate.agenteval.score_run_set.tasks": (
        "refuses a transcript-less task by name before anything iterates the sequence"
    ),
    "anvilate.agenteval.score_transcript.calls": (
        "builds an `AgentRunOutcome` from them, so a bad item is a pydantic refusal"
    ),
    "anvilate.compilation.score_task_set.tasks": (
        "builds a `CompilationReport` from them, so a bad item is a pydantic refusal"
    ),
    "anvilate.analysis.cold_formed_steel.dsm_scorecard.outside_prequalified": (
        "on the analysis surface, whose own refusal contract covers it"
    ),
}


def test_every_public_sequence_of_models_refuses_a_single_one_of_them():
    """A pydantic model iterates over its own `(field, value)` pairs, and a string over its
    characters.

    Both are the same mistake seen from two sides, and both *answer* rather than raise:
    `unclassified="lateral_thrust"` became fourteen unclassified load cases, one per letter,
    in the line a scorecard prints and a bundle signs. `_models.each_one` is the one answer;
    this is the census that holds the doors to it, so the next such parameter is a failure
    here rather than a defect found by hand a year later.

    The analysis surface is exempt as a body, and not for convenience: it answers with its
    own sentence naming the parameter, which is the contract `test_every_public_analysis_
    function_refuses_a_bare_number_by_name` already holds it to.
    """
    import ast
    import importlib as _importlib
    import inspect
    import typing
    from collections.abc import Sequence

    from pydantic import BaseModel

    import anvilate

    def held_kind(annotation: object) -> type | None:
        for arg in typing.get_args(annotation) or ():
            if isinstance(arg, type) and (issubclass(arg, BaseModel) or arg is str):
                return arg
        return None

    src = Path(anvilate.__file__).parent
    doors, unguarded = 0, []
    for path in sorted(src.rglob("*.py")):
        module_name = ".".join(("anvilate", *path.relative_to(src).with_suffix("").parts))
        module_name = module_name.removesuffix(".__init__")
        if module_name.startswith(("anvilate.analysis", "anvilate.packs")):
            continue
        module = _importlib.import_module(module_name)
        bodies = {
            node.name: ast.unparse(node)
            for node in ast.walk(parsed_source(path))
            if isinstance(node, ast.FunctionDef)
        }
        for symbol in getattr(module, "__all__", ()):
            function = getattr(module, symbol, None)
            if not inspect.isfunction(function) or function.__module__ != module_name:
                continue
            try:
                hints = typing.get_type_hints(function)
            except Exception:  # noqa: BLE001 — an unresolvable hint is not this test's subject
                continue
            for parameter, annotation in hints.items():
                if parameter == "return":
                    continue
                if typing.get_origin(annotation) not in (list, tuple, Sequence):
                    continue
                if held_kind(annotation) is None:
                    continue
                doors += 1
                where = f"{module_name}.{symbol}.{parameter}"
                if "each_one" in bodies.get(symbol, "") or where in (
                    _SEQUENCES_NOT_GUARDED_BY_EACH_ONE
                ):
                    continue
                unguarded.append(where)

    assert doors >= 6, f"the walk found {doors} such parameters; it is reading almost no source"
    assert not unguarded, (
        "these take a sequence of models or strings and neither guard it nor are recorded as "
        f"refusing it another way, so a single one of them is read as its parts: {unguarded}"
    )


def test_every_json_and_yaml_read_goes_through_a_reader_that_bounds_nesting():
    """`json.loads` on a document nested a hundred thousand deep raises RecursionError, which
    no handler written for bad JSON catches. `_models.parse_json` turns it into the ValueError
    a malformed document is, and this holds every read in the package to it. The floor keeps
    it from passing by finding nothing, and the planted call proves the detector reads calls."""
    import ast

    from conftest import library_sources

    direct, routed = [], 0
    for path, tree in library_sources():
        for node in ast.walk(tree):
            if not isinstance(node, ast.Call):
                continue
            func = node.func
            name = getattr(func, "attr", None) or getattr(func, "id", None)
            if name == "parse_json":
                routed += 1
            if name == "parse_yaml":
                routed += 1
            is_direct = isinstance(func, ast.Attribute) and (
                (func.attr in ("loads", "load") and getattr(func.value, "id", None) == "json")
                or (
                    func.attr in ("safe_load", "load") and getattr(func.value, "id", None) == "yaml"
                )
            )
            # The spec loader runs its own strict YAML loader and catches every exception from
            # it, nesting included (tests/test_spec.py holds that door separately).
            if (
                is_direct
                and path.name != "_models.py"
                and path.parts[-2:] != ("spec", "validate.py")
                # The sandbox child cannot import this package (it runs by path, isolated),
                # and reads only the parent's own serialization of a bounded document.
                and path.name != "_sandbox_child.py"
            ):
                direct.append(f"{path.name}:{node.lineno}")
    assert routed >= 30, f"only {routed} calls go through parse_json or parse_yaml"
    assert not direct, f"these read JSON without the nesting bound: {direct}"
    planted = ast.parse("import json\njson.loads(text)\n")
    assert any(
        isinstance(n, ast.Call) and getattr(n.func, "attr", None) == "loads"
        for n in ast.walk(planted)
    )


def test_a_key_error_carrying_a_sentence_is_read_without_its_repr_quotes():
    """`str()` of a KeyError is the repr of its argument. `_reason` unwraps a sentence and
    keeps a bare key's quotes, which are what mark it as a key."""
    from anvilate._models import _reason

    assert _reason(KeyError("unknown material 'X'; did you mean Y?")) == (
        "unknown material 'X'; did you mean Y?"
    )
    assert _reason(KeyError("scorecard")) == "'scorecard'"
    assert _reason(ValueError("plain")) == "plain"
    assert _reason(KeyError(1, 2)) == "(1, 2)"


@pytest.mark.parametrize(
    "wrap", [lambda n: "[" * n + "]" * n, lambda n: '{"a":' * n + "1" + "}" * n]
)
def test_the_json_nesting_limit_is_the_same_on_every_interpreter(wrap):
    """Up to 3.13 the standard reader's recursion refused a document near 1,000 levels; 3.14's
    does not recurse and parsed 100,000. The limit depended on the interpreter, so it is
    stated: `MAX_JSON_DEPTH` levels read, one more is refused, whatever Python runs this."""
    from anvilate._models import MAX_JSON_DEPTH, NestingError, parse_json

    assert parse_json(wrap(MAX_JSON_DEPTH)) is not None
    for deeper in (MAX_JSON_DEPTH + 1, 100_000):
        with pytest.raises(NestingError, match="nests deeper"):
            parse_json(wrap(deeper))


@pytest.mark.parametrize(
    "wrap",
    [
        lambda n: "[" * n + "]" * n,
        lambda n: "".join("  " * i + "a:\n" for i in range(n - 1)) + "  " * (n - 1) + "b: 1\n",
    ],
)
def test_the_yaml_nesting_limit_is_stated_and_does_not_depend_on_the_caller(wrap):
    """The YAML refusal was `RecursionError`, so its limit was whatever recursion was left:
    a 300-deep document read at the top of the stack and was refused 400 frames down. It is
    `MAX_YAML_DEPTH` containers, in flow and block style alike, from any depth of caller."""
    from anvilate._models import MAX_YAML_DEPTH, NestingError, parse_yaml

    def from_below(frames, text):  # type: ignore[no-untyped-def]
        return parse_yaml(text) if frames == 0 else from_below(frames - 1, text)

    for frames in (0, 400):
        assert from_below(frames, wrap(MAX_YAML_DEPTH)) is not None
        # Not 100,000 here: block style indents every level, so that document is ~10 GB.
        for deeper in (MAX_YAML_DEPTH + 1, 4 * MAX_YAML_DEPTH):
            with pytest.raises(NestingError, match="nests deeper"):
                from_below(frames, wrap(deeper))


#: Enum-keyed maps that are subscripted somewhere and are deliberately NOT total, with the
#: reason. Empty, and meant to stay that way: `scorecard._STATUS_RANK` states the house rule
#: on itself — a map that has to decide should raise `KeyError` on a member nobody has
#: thought about, rather than answer with whatever the gaps fall through to.
_PARTIAL_ON_PURPOSE: dict[str, str] = {}


def _unguarded_subscripts(tree: ast.AST) -> set[str]:
    """Names this module reads with ``name[...]`` and never membership-tests.

    Two refinements, both found by pointing the first draft of this census at the package and
    reading what it accused rather than believing it:

    Membership (``x in name``) and iteration are not subscripts. A map read only to ask
    whether something is in it is a set of names, and such a set is partial by its nature —
    that is the whole point of `_CARRIES_MATERIAL_CONDITION` and its neighbours.

    And a map that is *both* membership-tested and subscripted is this repo's ordinary idiom
    for a partial dispatch: a validator refuses the members the map does not cover, and the
    subscript downstream is then safe. `packs.structural._MOMENT_CHECKS` is exactly that —
    `support not in _MOMENT_CHECKS` refuses at construction, so the later
    `_MOMENT_CHECKS[member.support]` cannot raise. Flagging those was the first draft's
    mistake, and it accused six maps that are correct.

    The third refinement is the same mistake in another shape. A partial map is also safe
    behind an explicit branch on the member it lacks: `packs.structural` dispatches
    `member.support is Support.OVERHANG` to its own pair of functions before any of the four
    `Support`-keyed maps is read, and `export.fcf` sends `FrameModifier.DIAMETER` and
    `.STATISTICAL` down their own arms and subscripts only for the rest. So a member the
    module compares against by identity has been thought about, which is what the house rule
    actually asks for.

    That refinement was checked against the bug this census was written for before being
    believed: `margin_of_safety` compares no `CheckStatus` member by identity anywhere, so
    `_STATUS_ORDER`'s three gaps stay uncovered and the census still accuses it. A relaxation
    that also hid the one true positive would have left a gate that passes and proves
    nothing.

    Returns the ungated names and the ``Enum.MEMBER`` spellings the module branches on.
    """
    subscripted: set[str] = set()
    tested: set[str] = set()
    handled: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Subscript) and isinstance(node.value, ast.Name):
            subscripted.add(node.value.id)
        elif isinstance(node, ast.Compare):
            for op, comparator in zip(node.ops, node.comparators, strict=True):
                if isinstance(op, (ast.In, ast.NotIn)) and isinstance(comparator, ast.Name):
                    tested.add(comparator.id)
                elif isinstance(op, (ast.Is, ast.IsNot, ast.Eq, ast.NotEq)) and isinstance(
                    comparator, ast.Attribute
                ):
                    if isinstance(comparator.value, ast.Name):
                        handled.add(f"{comparator.value.id}.{comparator.attr}")
    return subscripted - tested, handled


def test_every_subscripted_enum_keyed_map_is_total_over_its_enum():
    """A map that has to decide answers for every member of the enum it is keyed on.

    `scorecard._STATUS_RANK` carries the reasoning in full: it replaced an if-chain whose
    bare `return 0` gave `OVER_MARGIN` the passing rung, so an over-engineered check lost
    every tie-break and the card named the wrong governing check. The repair was to make the
    map total and let a new member be a loud `KeyError` at the one place that has to choose.

    Three modules now carry a comment saying their map is total for that reason, which is a
    convention held by comments. This holds it by a gate. `margin_of_safety._STATUS_ORDER`
    is what the gate was written for: three of six statuses, subscripted once, and compared
    only against zero — a two-answer question answered by a partial ranking, with `KeyError`
    waiting for the first row that carried any of the other three.
    """
    import enum
    import importlib
    import pkgutil

    import anvilate
    from conftest import library_sources

    subscripted: dict[str, tuple[set[str], set[str]]] = {}
    for path, tree in library_sources():
        module = "anvilate." + str(path.with_suffix("")).split("src/anvilate/")[1].replace("/", ".")
        subscripted[module.removesuffix(".__init__")] = _unguarded_subscripts(tree)

    modules = [anvilate]
    for found in pkgutil.walk_packages(anvilate.__path__, "anvilate."):
        try:
            modules.append(importlib.import_module(found.name))
        except Exception:  # pragma: no cover - a module that cannot import is another test
            continue

    checked, offenders = 0, []
    for module in modules:
        reads, handled = subscripted.get(module.__name__, (set(), set()))
        for name, value in vars(module).items():
            if name.startswith("__") or not isinstance(value, dict) or not value:
                continue
            kinds = {type(key) for key in value}
            if len(kinds) != 1:
                continue
            kind = kinds.pop()
            if not (isinstance(kind, type) and issubclass(kind, enum.Enum)):
                continue
            if name not in reads:
                continue  # membership only, which is a set of names and may be partial
            checked += 1
            missing = sorted(
                member.name
                for member in kind
                if member not in value and f"{kind.__name__}.{member.name}" not in handled
            )
            if missing and name not in _PARTIAL_ON_PURPOSE:
                offenders.append(f"{module.__name__}.{name} keyed on {kind.__name__} is "
                                 f"missing {missing}")  # fmt: skip

    assert checked >= 8, (
        f"the census found only {checked} ungated enum-keyed maps; it has stopped looking"
    )
    assert not offenders, (
        "these maps have to produce a value for any member of their enum and do not cover "
        "it, so a member nobody thought about is a KeyError in production rather than at "
        "review: " + "; ".join(offenders)
    )


def test_the_purpose_list_is_about_maps_that_are_still_partial():
    """The other direction, so an excuse cannot outlive the map it excuses."""
    import enum
    import importlib

    for qualified, reason in _PARTIAL_ON_PURPOSE.items():
        module_name, _, name = qualified.rpartition(".")
        module = importlib.import_module(module_name)
        value = getattr(module, name, None)
        assert isinstance(value, dict) and value, f"{qualified} is excused and is not a map"
        kind = type(next(iter(value)))
        assert issubclass(kind, enum.Enum), qualified
        assert [m for m in kind if m not in value], (
            f"{qualified} is excused from being total and now is total"
        )
        assert len(reason) > 80, f"{qualified}'s reason is too short to be one"


def test_the_detector_tells_the_four_shapes_apart():
    """`_unguarded_subscripts` on each shape it has to distinguish.

    The census above is only as good as this function, and it went through three drafts —
    each one accusing correct code until the guard it could not see was added. Those three
    refinements are what this pins, because each is invisible in the census's own result: a
    detector that quietly stopped recognising the membership guard would make the census
    fail on six correct maps, and one that over-generalised the identity guard would make it
    pass on the bug it exists for.
    """
    ungated, _ = _unguarded_subscripts(ast.parse("M = {}\nx = M[k]\n"))
    assert ungated == {"M"}, "a bare subscript is the shape the census is looking for"

    ungated, _ = _unguarded_subscripts(ast.parse("M = {}\nif k in M:\n    x = M[k]\n"))
    assert ungated == set(), "a membership guard makes a partial map safe"

    ungated, _ = _unguarded_subscripts(ast.parse("M = {}\nif k not in M:\n    raise E\nx = M[k]"))
    assert ungated == set(), "a refusing membership guard is the repo's usual idiom"

    _, handled = _unguarded_subscripts(
        ast.parse("if m is Support.OVERHANG:\n    f()\nelse:\n    x = M[m]\n")
    )
    assert handled == {"Support.OVERHANG"}, "a branch on the member counts as thinking of it"

    # Equality and negation are the same thought, and both appear in the package.
    _, handled = _unguarded_subscripts(ast.parse("if m != Frame.DIAMETER:\n    pass\n"))
    assert handled == {"Frame.DIAMETER"}

    # A comparison against something that is not Enum.MEMBER must not excuse anything: this
    # is the over-generalisation that would have hidden the bug the census was written for.
    _, handled = _unguarded_subscripts(ast.parse("if a.b.c is d.e.f:\n    pass\n"))
    assert handled == set(), "only a plain Enum.MEMBER spelling is a guard"
    _, handled = _unguarded_subscripts(ast.parse("if x is None:\n    pass\n"))
    assert handled == set()


def test_a_handler_that_admits_bad_bytes_also_admits_bad_yaml():
    """`parse_yaml` wraps `RecursionError` and nothing else, so every YAML error escapes it.

    Two doors forgot that, and each failed in its own way. `anvilate study` on a spec saved
    as UTF-16 printed `internal error: ReaderError` and exited 5 -- the code reserved for the
    library breaking -- when a caller's malformed file is a bad request, exit 3, as it is at
    the seven sibling doors. `load_product` let a `yaml.reader.ReaderError` out of a
    referenced sub-product file, past the refusal its own docstring promises: "a file that is
    missing or will not read is refused naming the path and the definition that references
    it". The reader here is an agent, and exit 5 tells it to retry or report a bug while
    exit 3 tells it to fix its input.

    The rule this gate draws is the one the sibling doors already followed: **a handler that
    catches `UnicodeDecodeError` has admitted that the file comes from outside and may be
    malformed, so it must also catch `yaml.YAMLError`.** Bad bytes and bad syntax are the
    same event -- a caller's file is not what it claims -- and a handler that answers one and
    not the other answers whichever arrives first.

    `ValueError` does not satisfy it. `NestingError` is deliberately
    `(ValueError, yaml.YAMLError)` so a loose catch still gets a too-deep document, which is
    exactly what made this hole hard to see: the nesting case was handled and the reader case
    was not, through the same `except ValueError`.
    """
    import ast

    offenders: list[str] = []
    population = 0
    for file, tree in library_sources():
        for node in ast.walk(tree):
            if not isinstance(node, ast.Try):
                continue
            parses_yaml = any(
                isinstance(inner, ast.Call)
                and getattr(inner.func, "id", getattr(inner.func, "attr", "")) == "parse_yaml"
                for statement in node.body
                for inner in ast.walk(statement)
            )
            if not parses_yaml:
                continue
            caught: set[str] = set()
            for handler in node.handlers:
                if handler.type is None:
                    caught.add("Exception")
                    continue
                for named in ast.walk(handler.type):
                    if isinstance(named, ast.Name):
                        caught.add(named.id)
                    elif isinstance(named, ast.Attribute):
                        caught.add(named.attr)
            if "UnicodeDecodeError" not in caught:
                continue  # not a door onto a caller's file
            population += 1
            if not ({"YAMLError", "Exception", "BaseException"} & caught):
                offenders.append(f"{file.name}:{node.lineno} catches {sorted(caught)}")

    # Four doors read a file a caller named: `combine`, `study`, one export path, and
    # `load_product`. Two of the four were the defects above. The other `parse_yaml` call
    # sites parse text already in hand, where no `UnicodeDecodeError` can arise, which is
    # why that is the right key for "this is a door onto someone else's file".
    assert population >= 4, (
        f"only {population} handlers read a caller's YAML; this gate's population has moved "
        "and it is no longer checking what it was written for"
    )
    assert not offenders, (
        "these handlers admit a caller's bad bytes but let a YAML error escape, so a "
        f"malformed file arrives as an internal error instead of a refusal: {offenders}"
    )


def test_a_study_on_an_unreadable_spec_is_a_bad_request_and_not_an_internal_error(tmp_path):
    """Exit 5 says the library broke. A file saved as UTF-16 is the caller's to fix.

    `anvilate study` printed `internal error: ReaderError: unacceptable character #x0000` and
    exited 5, because `yaml.ReaderError` descends from `YAMLError` and not from `ValueError`,
    so it missed the handler and reached the top-level `except Exception`. Every sibling door
    returns 3 for the same file. The reader of these codes is an agent: 5 tells it to retry
    or report a bug, 3 tells it to fix its input, and only one of those gets the file fixed.
    """
    from anvilate.cli import EXIT_BAD_REQUEST, EXIT_INTERNAL_ERROR
    from cli_output import run_cli

    spec = Path(__file__).resolve().parent.parent / "examples" / "base_plate.spec.yaml"
    study = tmp_path / "study.yaml"
    # Bare UTF-16: ASCII interleaved with NUL, which decodes as valid UTF-8 and then fails
    # in the YAML reader rather than in the decode.
    study.write_bytes(spec.read_text(encoding="utf-8").encode("utf-16-le"))

    code, _, err = run_cli("study", str(study))
    assert code != EXIT_INTERNAL_ERROR, f"a caller's file reported as a library fault: {err}"
    assert code == EXIT_BAD_REQUEST, f"exit {code}: {err}"
    assert "internal error" not in err, err
    assert str(study) in err, f"the refusal does not name the file: {err}"


def test_a_product_file_that_will_not_read_is_refused_as_its_docstring_promises(tmp_path):
    """`load_product`'s own docstring is the specification this gate holds it to.

    It promises "a file that is missing or will not read is refused naming the path and the
    definition that references it". A referenced sub-product saved as UTF-16 came back as a
    raw `yaml.reader.ReaderError` instead — past the refusal, carrying neither the path nor
    the definition, and as an exception type no caller of this function handles.
    """
    import yaml

    from anvilate.product import ProductError, load_product

    root = Path(__file__).resolve().parent.parent
    document = yaml.safe_load(
        (root / "examples" / "products" / "enclosure.product.yaml").read_text(encoding="utf-8")
    )
    sub = {"name": "a sub product", "definitions": document["definitions"][:1]}
    (tmp_path / "sub.product.yaml").write_bytes(yaml.safe_dump(sub).encode("utf-16-le"))
    document["definitions"] = [
        {
            "id": "child",
            "identity": {"description": "a child", "source": "make"},
            "product": {"file": "sub.product.yaml"},
        }
    ]
    top = tmp_path / "top.product.yaml"
    top.write_text(yaml.safe_dump(document), encoding="utf-8")

    with pytest.raises(ProductError) as refused:
        load_product(top)
    assert "child" in str(refused.value), f"the definition is not named: {refused.value}"
    assert "sub.product.yaml" in str(refused.value), f"the file is not named: {refused.value}"

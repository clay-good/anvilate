"""The MCP tool contracts, and an attack on the gate that guards them.

A catalog check that only ever runs against the catalog it ships with is a check nobody
has seen fail. So half of this file is the adversary: a stale schema reference, a
permissive schema, a required field that does not exist, an operation added or dropped —
each mutated deliberately, each asserted to produce a complaint naming it.
"""

from __future__ import annotations

import importlib
import io
import json
import pathlib
import re

import pytest
from pydantic import ValidationError

from anvilate.contracts import (
    JSON_SCHEMA_DIALECT,
    scorecard_json_schema,
    spec_json_schema,
)
from anvilate.mcp import (
    CATALOG_OPERATIONS,
    COMBINATION_OPERATIONS,
    CONTEXT_OPERATIONS,
    METHOD_NOT_FOUND,
    PROTOCOL_REVISION,
    REQUIRED_OPERATIONS,
    STUDY_OPERATIONS,
    Cost,
    Dispatch,
    Gate,
    ToolDefinition,
    _schema_issues,
    catalog_issues,
    handle_request,
    serve_stdio,
    stateless_gaps,
    tool_catalog,
    wire_definitions,
)
from anvilate.screening import element_registry
from anvilate.spec import ValidationTier, parse_spec
from anvilate.store import SUBJECT_PATTERN


def test_the_catalog_is_clean():
    assert catalog_issues() == []


def test_the_catalog_covers_exactly_the_specified_operations():
    # Named, and counted. A gate that iterates an accidentally-empty collection passes
    # while checking nothing; asserting the number means an emptied catalog fails here.
    names = [tool.name for tool in tool_catalog()]
    assert len(names) == 12
    # Seven pipeline operations, the one lookup of what ships, the two that read the
    # user's own files, the one that places several parts together, and the one that
    # searches a screened spec.
    assert len(REQUIRED_OPERATIONS) == 7 and set(CATALOG_OPERATIONS) == {"describe_part"}
    assert set(CONTEXT_OPERATIONS) == {"list_context", "read_cad_file"}
    assert set(COMBINATION_OPERATIONS) == {"build_combination"}
    assert set(names) == (
        REQUIRED_OPERATIONS
        | CATALOG_OPERATIONS
        | CONTEXT_OPERATIONS
        | COMBINATION_OPERATIONS
        | STUDY_OPERATIONS
    )
    assert len(set(names)) == len(names)


# The tools whose result is an image. They publish no output schema and return no structured
# content, because Claude Code and Codex forward only the structured content to the model
# when a result carries both, and the picture then never arrives.
_IMAGE_TOOLS = {"render_viewport"}


def test_every_tool_returns_typed_output():
    # "structuredContent, never prose-only" is the requirement, with one exception: a tool
    # that returns an image. A tool with an empty output schema satisfies the letter of "has
    # an outputSchema" and none of the point.
    untyped = set()
    for tool in tool_catalog():
        if tool.output_schema is None:
            untyped.add(tool.name)
            continue
        assert tool.output_schema["properties"], f"{tool.name} returns nothing typed"
    assert untyped == _IMAGE_TOOLS


def test_the_published_contracts_are_referenced_rather_than_paraphrased():
    refs = set()
    for tool in tool_catalog():
        for schema in (tool.input_schema, tool.output_schema or {"properties": {}}):
            for subschema in schema["properties"].values():
                if "$ref" in subschema:
                    refs.add(subschema["$ref"])
    assert spec_json_schema()["$id"] in refs
    assert scorecard_json_schema()["$id"] in refs


def test_a_moved_schema_version_fails_the_gate(monkeypatch):
    """The whole reason the references are written out as literals.

    Bumping a published contract's version has to break the tool surface, because a tool
    schema pointing at a version that no longer exists promises a client a document it
    will not receive.
    """
    import anvilate.mcp as mcp

    moved = dict(spec_json_schema())
    moved["$id"] = "urn:anvilate:schema:design-spec:9.9.9"
    monkeypatch.setattr(mcp, "spec_json_schema", lambda: moved)
    issues = mcp.catalog_issues()
    assert any("9.9.9" in issue for issue in issues), issues


def test_a_dropped_operation_fails_the_gate(monkeypatch):
    import anvilate.mcp as mcp

    kept = tuple(t for t in tool_catalog() if t.name != "run_fea_validation")
    monkeypatch.setattr(mcp, "_catalog", lambda: kept)
    assert any("run_fea_validation" in issue for issue in mcp.catalog_issues())


def test_an_unspecified_operation_fails_the_gate(monkeypatch):
    """A surface can grow silently as easily as it can shrink. An operation nobody wrote
    down is one no spec, no gate, and no doc page covers."""
    import anvilate.mcp as mcp

    extra = ToolDefinition(
        name="delete_everything",
        title="x",
        description="x",
        input_schema={
            "$schema": JSON_SCHEMA_DIALECT,
            "type": "object",
            "properties": {"a": {"type": "string"}},
            "required": [],
            "additionalProperties": False,
        },
        output_schema={
            "$schema": JSON_SCHEMA_DIALECT,
            "type": "object",
            "properties": {"a": {"type": "string"}},
            "required": [],
            "additionalProperties": False,
        },
        cost=Cost.BOUNDED,
    )
    grown = (*tool_catalog(), extra)
    monkeypatch.setattr(mcp, "_catalog", lambda: grown)
    assert any("delete_everything" in issue for issue in mcp.catalog_issues())


def _tool(**overrides) -> ToolDefinition:
    base = {
        "name": "probe",
        "title": "probe",
        "description": "probe",
        "input_schema": {
            "$schema": JSON_SCHEMA_DIALECT,
            "type": "object",
            "properties": {"a": {"type": "string"}},
            "required": ["a"],
            "additionalProperties": False,
        },
        "output_schema": {
            "$schema": JSON_SCHEMA_DIALECT,
            "type": "object",
            "properties": {"b": {"type": "string"}},
            "required": ["b"],
            "additionalProperties": False,
        },
        "cost": Cost.BOUNDED,
    }
    base.update(overrides)
    return ToolDefinition(**base)


@pytest.mark.parametrize(
    ("mutation", "expected"),
    [
        ({"$schema": "https://json-schema.org/draft-07/schema#"}, "dialect"),
        ({"type": "array"}, "not an object schema"),
        ({"additionalProperties": True}, "additional properties"),
        ({"required": ["nonexistent"]}, "which it does not define"),
        ({"properties": {"a": {"$ref": "https://example.invalid/other.json"}}}, "not a published"),
    ],
)
def test_each_schema_defect_is_caught(mutation, expected):
    tool = _tool()
    broken = {**tool.input_schema, **mutation}
    issues = _schema_issues(tool, "input_schema", broken)
    assert any(expected in issue for issue in issues), (mutation, issues)


def test_a_clean_schema_produces_no_complaint():
    # The other half of the mutation test: a check that complains about everything is as
    # useless as one that complains about nothing.
    tool = _tool()
    assert _schema_issues(tool, "input_schema", tool.input_schema) == []


def test_an_fea_tier_cannot_claim_bounded_cost():
    with pytest.raises(ValidationError, match="convergence tolerance"):
        _tool(tiers=(ValidationTier.T3_FEA,), cost=Cost.BOUNDED)


def test_caller_code_cannot_claim_bounded_cost():
    with pytest.raises(ValidationError, match="code this library did not write"):
        _tool(executes_caller_code=True, cost=Cost.BOUNDED)


def test_a_tier_listed_twice_is_refused():
    with pytest.raises(ValidationError, match="twice"):
        _tool(tiers=(ValidationTier.T1_ANALYTICAL, ValidationTier.T1_ANALYTICAL))


def test_the_dispatch_split_is_the_one_the_spec_states():
    """T0-T2 synchronous, FEA-class through the Tasks extension."""
    by_name = {tool.name: tool for tool in tool_catalog()}
    assert by_name["run_validation"].dispatch is Dispatch.SYNCHRONOUS
    assert by_name["run_validation"].tiers == (
        ValidationTier.T0_GEOMETRY,
        ValidationTier.T1_ANALYTICAL,
        ValidationTier.T2_DFM,
    )
    assert by_name["run_fea_validation"].dispatch is Dispatch.TASK
    assert by_name["run_fea_validation"].tiers == (ValidationTier.T3_FEA,)
    # And the rule holds across the catalog, not only for the two validation tools.
    for tool in tool_catalog():
        expected = Dispatch.TASK if tool.cost is Cost.UNBOUNDED else Dispatch.SYNCHRONOUS
        assert tool.dispatch is expected
        if ValidationTier.T3_FEA in tool.tiers:
            assert tool.dispatch is Dispatch.TASK, tool.name


def test_the_synchronous_tools_are_the_ones_that_finish():
    # The failure this guards is an agent polling for a result that was ready before the
    # first poll, and its mirror: a client timing out on the one call that matters.
    synchronous = {t.name for t in tool_catalog() if t.dispatch is Dispatch.SYNCHRONOUS}
    assert synchronous == {
        "build_part",
        "render_viewport",
        "measure_geometry",
        "run_validation",
        "read_scorecard",
        "export_artifact",
        "describe_part",
        "list_context",
        "read_cad_file",
        "build_combination",
        "run_study",
    }


def test_the_gates_the_surface_inherits_are_declared_on_the_tools_that_need_them():
    by_name = {tool.name: tool for tool in tool_catalog()}
    assert Gate.SANDBOX not in by_name["build_part"].gates
    assert by_name["build_part"].executes_caller_code is False
    assert by_name["export_artifact"].gates == frozenset({Gate.VALIDATION, Gate.WATERMARK})
    # The two artifact gates are carried today. Sandbox remains a declared contract for a
    # future caller-code tool, while the audited primitive builder deliberately needs none.
    carried = set().union(*(tool.gates for tool in tool_catalog()))
    assert carried == {Gate.VALIDATION, Gate.WATERMARK}


def test_a_definition_cannot_be_edited_after_it_is_approved():
    tool = tool_catalog()[0]
    with pytest.raises(ValidationError, match="For further information visit https"):
        tool.name = "something_else"


def test_every_backing_symbol_resolves_on_the_live_surface():
    """The claim that an operation is built, held against the code.

    A dotted path in a table is a comment until something imports it. All twelve
    operations are backed today, and each claim names a symbol that exists.
    """
    backed = {tool.name: tool.backing for tool in tool_catalog() if tool.backing}
    assert len(backed) == 12, backed
    for name, path in backed.items():
        module_name, _, attribute = path.partition(":")
        module = importlib.import_module(module_name)
        assert hasattr(module, attribute), f"{name} names {path}, which does not exist"


def test_the_wire_format_is_what_a_client_receives():
    definitions = wire_definitions()
    assert len(definitions) == len(tool_catalog())
    for definition in definitions:
        image = definition["name"] in _IMAGE_TOOLS
        assert set(definition) == {
            "name",
            "title",
            "description",
            "inputSchema",
            "_meta",
            "annotations",
        } | (set() if image else {"outputSchema"})
        assert definition["inputSchema"]["$schema"] == JSON_SCHEMA_DIALECT
        assert image or definition["outputSchema"]["$schema"] == JSON_SCHEMA_DIALECT
        # Namespaced, so nothing here can collide with a protocol key of the same name.
        assert all(key.startswith("dev.anvilate/") for key in definition["_meta"])


def test_the_wire_payload_is_the_clients_own_copy():
    """What `frozen` does not cover, covered.

    Pydantic's frozen reaches the fields, not inside them: a schema dictionary handed
    straight to a client is one a client can write to, and the next reader of that
    definition would get the edit. Two things stop it — a deep copy here, and a catalog
    rebuilt on every call, so nothing a caller mutates survives to reach the gate.
    """
    definition = wire_definitions()[0]
    definition["inputSchema"]["additionalProperties"] = True
    assert tool_catalog()[0].input_schema["additionalProperties"] is False
    assert catalog_issues() == []


def test_both_schemas_of_every_tool_are_the_clients_own_copy():
    """The exemption above is only as good as the mechanism it names, and half of it was
    unheld.

    `ToolDefinition` is the one frozen model excused from the frozen-mapping census in
    `tests/test_revalidated_copy.py`, and the excuse is that this module holds its schemas a
    different way: a deep copy on the way out, and a catalog rebuilt on every call. Removing
    the deep copy from **`outputSchema`** broke nothing — the test above mutates `inputSchema`
    on the first tool only, so the other schema and the other tools were carried by nothing.

    Every tool, both schemas, and the mutation is one the catalog gate names, so a payload
    that wrote through would be reported rather than merely different.
    """
    catalog = tool_catalog()
    assert [tool["name"] for tool in wire_definitions()] == [tool.name for tool in catalog]
    keys = (("inputSchema", "input_schema"), ("outputSchema", "output_schema"))
    for tool in catalog:
        for wire_key, field in keys:
            if getattr(tool, field) is None:
                continue
            payload = tool.to_wire()
            payload[wire_key]["additionalProperties"] = True
            payload[wire_key].pop("$schema", None)
            # The definition the caller is still holding, not a freshly read one. Re-reading
            # the catalog hands back a new object whose schemas were never aliased, so it
            # says nothing about the copy and passes with the copy removed — which is the
            # mistake the first version of this test made.
            assert getattr(tool, field)["additionalProperties"] is False, (
                f"{tool.name}.{wire_key} is handed out by reference; a client editing the "
                "payload it was given is editing the definition it still holds"
            )
            assert "$schema" in getattr(tool, field), f"{tool.name}.{wire_key}"
    assert catalog_issues() == []


def test_a_definition_a_caller_wrote_through_does_not_reach_the_next_catalog():
    """The other half of the same excuse, and it was carried by nothing at all.

    `frozen` does not reach inside a `dict` field, so the schema on a live definition can be
    written to directly — not the wire copy, the model's own. What stops that mattering is
    that `tool_catalog()` builds fresh definitions on every call, so the edit cannot outlive
    the caller that made it. Caching the catalog broke no test; with it cached, one caller's
    edit reaches every later reader *and* `catalog_issues()`, which is the gate.
    """
    poisoned = tool_catalog()
    for tool in poisoned:
        tool.input_schema["additionalProperties"] = True
        if tool.output_schema is not None:
            tool.output_schema.pop("$schema", None)
    # The mutation is a real defect and not merely a difference: fed to the catalog's own
    # checker, the poisoned schemas are reported. `catalog_issues()` cannot see them, and
    # that is the property under test — it rebuilds, so it never reads the poisoned objects.
    assert _schema_issues(poisoned[0], "inputSchema", poisoned[0].input_schema)
    assert _schema_issues(poisoned[0], "outputSchema", poisoned[0].output_schema)

    for tool in tool_catalog():
        assert tool.input_schema["additionalProperties"] is False, (
            f"{tool.name}: a definition handed to one caller is the same object the next "
            "caller gets, so an edit to it outlives the caller and reaches the gate"
        )
        assert tool.output_schema is None or "$schema" in tool.output_schema, tool.name
    assert catalog_issues() == []
    assert tool_catalog()[0] is not poisoned[0]


@pytest.mark.parametrize(
    "nesting",
    [
        {"items": {"$ref": "https://example.invalid/other.json"}},
        {"oneOf": [{"type": "null"}, {"$ref": "https://example.invalid/other.json"}]},
        {"properties": {"inner": {"$ref": "https://example.invalid/other.json"}}},
    ],
)
def test_a_reference_below_the_top_level_is_still_checked(nesting):
    """The gate's own blind spot, closed.

    Walking only the top-level properties agrees with the catalog it shipped with, because
    that is where every reference in it happens to sit. A reference one level down — inside
    an items, a oneOf, a nested object — is the ordinary way a tool schema grows.
    """
    tool = _tool()
    broken = {**tool.input_schema, "properties": {"a": {"type": "object", **nesting}}}
    issues = _schema_issues(tool, "input_schema", broken)
    assert any("example.invalid" in issue for issue in issues), issues


# --- The stateless request handler ----------------------------------------------------
#
# What is being pinned is mostly what the handler *refuses*. Two of its refusals are
# structural rather than "not built yet", and those are the ones that matter: an unbounded
# tool cannot be called synchronously at all, and four of the eight published tools name
# nothing in their input to act on, so a server with no memory between calls cannot serve
# them however complete its implementation is.


def _call(name: str, arguments: dict | None = None, request_id: int = 1) -> dict:
    return handle_request(
        {
            "jsonrpc": "2.0",
            "id": request_id,
            "method": "tools/call",
            "params": {"name": name, "arguments": arguments if arguments is not None else {}},
        }
    )


def _task_call(name: str, arguments: dict | None = None, request_id: int = 1) -> dict:
    return handle_request(
        {
            "jsonrpc": "2.0",
            "id": request_id,
            "method": "tools/call",
            "params": {
                "name": name,
                "arguments": arguments if arguments is not None else {},
                "_meta": {
                    "io.modelcontextprotocol/clientCapabilities": {
                        "extensions": {"io.modelcontextprotocol/tasks": {}}
                    }
                },
            },
        }
    )


def test_initialize_reports_the_revision_the_contracts_were_written_to():
    result = handle_request({"jsonrpc": "2.0", "id": 1, "method": "initialize"})["result"]
    assert result["protocolVersion"] == PROTOCOL_REVISION
    assert result["capabilities"]["tools"]["listChanged"] is False, (
        "a stateless surface cannot notify a client that its tool list moved"
    )
    assert "io.modelcontextprotocol/tasks" in result["capabilities"]["extensions"]


def test_tools_list_serves_the_published_catalog_and_nothing_else():
    tools = handle_request({"jsonrpc": "2.0", "id": 1, "method": "tools/list"})["result"]["tools"]
    assert [t["name"] for t in tools] == [t.name for t in tool_catalog()]
    assert tools == wire_definitions()


def test_a_notification_gets_no_response_at_all():
    """Including no error response — the protocol says a request without an id takes none,
    and an error is still a response."""
    assert handle_request({"jsonrpc": "2.0", "method": "tools/list"}) is None
    assert handle_request({"jsonrpc": "2.0", "method": "nonsense"}) is None


def test_an_unknown_method_or_tool_is_a_method_not_found():
    assert (
        handle_request({"jsonrpc": "2.0", "id": 1, "method": "tools/run"})["error"]["code"]
        == -32601
    )
    assert _call("polish_the_part")["error"]["code"] == -32601


def test_tool_call_params_are_an_object_with_a_string_name():
    for params, expected in (({"name": 7}, "name"), ({}, "name")):
        error = handle_request(
            {"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": params}
        )["error"]
        assert error["code"] == -32602
        assert expected in error["message"]


def test_arguments_are_checked_against_the_published_input_schema():
    assert _call("run_validation", {})["error"]["code"] == -32602
    assert "requires 'spec'" in _call("run_validation", {})["error"]["message"]
    assert (
        "takes no argument" in _call("run_validation", {"spec": {}, "extra": 1})["error"]["message"]
    )
    assert "JSON object" in _call("run_validation", {"spec": "a string"})["error"]["message"]
    # A well-formed call gets past the schema check and is dispatched — an empty document
    # is a document, and the parser's refusal names the document's paths, not the argument.
    dispatched = _call("run_validation", {"spec": {}})["error"]
    assert dispatched["code"] == -32602
    assert dispatched["data"]["issues"][0].startswith("spec.name: Field required")


def test_an_overflowing_number_is_a_bad_document_and_not_an_internal_error():
    """`1e400` is ordinary JSON and `json.loads` reads it as infinity.

    So a conformant client could put an infinite width in a document, and it compiled: the
    finite rule saw top-level fields only and `element_params` is a free-form mapping. What
    the client got back was `-32603 Internal error — compile_spec raised ValueError`, from
    the canonical-JSON writer at the far end of the call, naming no field. Every other bad
    document on this surface is refused as a bad argument with the offending path in it, and
    this one is no different in kind.
    """
    import json

    document = json.loads(
        json.dumps(
            {
                "name": "padeye",
                "description": "A lifting padeye.",
                "units": {"value": "SI", "origin": "user_stated"},
                "material": {"ref": "ASTM-A36"},
                "manufacturing": {"process": "sheet_metal"},
                "acceptance": {"tiers": ["T1_analytical"]},
                "element_type": "lifting_lug",
                "element_params": {
                    "name": "padeye",
                    "material": "ASTM-A36",
                    "width": {"magnitude": 1.0, "unit": "mm"},
                    "hole_diameter": {"magnitude": 1.0, "unit": "mm"},
                    "thickness": {"magnitude": 1.0, "unit": "mm"},
                    "load": {"magnitude": 1.0, "unit": "kN"},
                },
            }
        ).replace('"magnitude": 1.0, "unit": "mm"', '"magnitude": 1e400, "unit": "mm"', 1)
    )
    assert document["element_params"]["width"]["magnitude"] == float("inf")

    for tool in ("run_validation", "build_part"):
        error = _call(tool, {"spec": document})["error"]
        assert error["code"] == -32602, (tool, error)
        issues = error["data"]["issues"]
        assert any("element_params.width is inf" in problem for problem in issues), issues


def test_run_validation_refuses_with_the_remedies_the_cli_refusal_reads(tmp_path):
    """Surface parity for interaction-quality 2.1: the CLI's JSON refusal carries a
    structured `remedy`, and the MCP refusal carries the same list as `remedies`, so an
    agent does not have to parse a fix back out of an error line. compile_spec carried it
    until that tool was removed; run_validation's refusal carries it now."""
    import json
    from pathlib import Path

    import yaml

    from anvilate.cli import run

    root = Path(__file__).resolve().parent.parent
    text = re.sub(
        r"^constraints: .*\n",
        "",
        (root / "examples" / "base_plate.spec.yaml").read_text(),
        flags=re.M,
    )
    text += "constraints: {min_safety_factor: 1.5}\n"
    error = _call("run_validation", {"spec": yaml.safe_load(text)})["error"]
    assert error["code"] == -32602
    content = error["data"]
    assert content["remedies"] == [
        "write `constraints.min_safety_factor` as `{value: 1.5, origin: user_stated}` if you "
        "chose it, or give the origin it came from"
    ]
    spec = tmp_path / "part.yaml"
    spec.write_text(text)
    out = io.StringIO()
    run(["check", str(spec), "--format", "json"], stdout=out, stderr=io.StringIO())
    cli_remedy = json.loads(out.getvalue())["remedy"]
    assert cli_remedy == " ".join(r[:1].upper() + r[1:] + "." for r in content["remedies"])
    # A document that parses is screened rather than refused, and carries no remedies key.
    fixed = text.replace(
        "{min_safety_factor: 1.5}", "{min_safety_factor: {value: 1.5, origin: user_stated}}"
    )
    screened = _call("run_validation", {"spec": yaml.safe_load(fixed)})
    assert "error" not in screened, screened
    assert "remedies" not in screened["result"]["structuredContent"]


def _card_entry(document: dict, name: str) -> dict:
    """The one scorecard entry called ``name`` that run_validation returns for ``document``."""
    reply = _call("run_validation", {"spec": document})
    assert "error" not in reply, reply
    entries = reply["result"]["structuredContent"]["scorecard"]["entries"]
    (entry,) = [entry for entry in entries if entry["name"] == name]
    return entry


@pytest.mark.parametrize(
    ("field", "unit", "remedy"),
    [
        ("concrete_strength", "N/mm2", "write `concrete_strength.unit` as `N/mm**2`"),
        # Certain spelling, wrong dimension: the spelling is still named.
        ("width", "mm2", "write `width.unit` as `mm**2`"),
        ("concrete_strength", "MPa√m", None),  # not certain what was meant: no instruction
    ],
)
def test_a_unit_whose_meaning_is_certain_gets_its_spelling_on_the_card(field, unit, remedy):
    """compile_spec returned these as a structured `remedies` list until it was removed.
    run_validation's card says the same thing in the T1 entry that could not build the
    element, and names no spelling where it is not certain what was meant."""
    from pathlib import Path

    import yaml

    root = Path(__file__).resolve().parent.parent
    document = yaml.safe_load((root / "examples" / "base_plate.spec.yaml").read_text())
    document["element_params"][field] = {"magnitude": 25.0, "unit": unit}
    entry = _card_entry(document, "T1 analytical")
    assert entry["status"] == "not_evaluated", entry
    assert f"— {field}: " in entry["detail"], entry["detail"]
    if remedy is None:
        assert ".unit` as" not in entry["detail"], entry["detail"]
    else:
        assert remedy in entry["detail"], entry["detail"]


@pytest.mark.parametrize(
    ("field", "written", "nearest"),
    [
        ("material", "ASTM A36", "ASTM-A36"),
        ("component", "ISO 4762 M8", "ISO4762-M8"),
        ("component", "NEMA 23", "NEMA23"),
        ("component", "ISO4762-M8-12.9", "ISO4762-M8"),
    ],
)
def test_an_unknown_record_fails_its_resolution_entry_and_offers_the_nearest(
    field, written, nearest
):
    """compile_spec turned a name that was certainly shorthand for one record into a
    structured remedy, and withheld one otherwise; that rule went with the tool. The card
    fails the resolution entry by the name written and offers the nearest records first."""
    from pathlib import Path

    import yaml

    root = Path(__file__).resolve().parent.parent
    document = yaml.safe_load((root / "examples" / "base_plate.spec.yaml").read_text())
    if field == "material":
        document["material"] = {"ref": written}
        entry = _card_entry(document, "material resolution")
        said = f"unknown material '{written}' — did you mean {nearest}"
    else:
        document["interfaces"] = [{"tag": "mount", "type": "standard_component", "ref": written}]
        entry = _card_entry(document, "interface resolution: mount")
        said = f"unknown standard component '{written}' — did you mean {nearest}"
    assert entry["status"] == "fail", entry
    assert entry["detail"].startswith(said), entry["detail"]


@pytest.mark.parametrize(
    ("change", "entry_name", "status", "said"),
    [
        (
            lambda d: d.update(material={"ref": "A36"}),
            "material resolution",
            "fail",
            "unknown material 'A36' — did you mean ASTM-A36?",
        ),
        (
            lambda d: d.update(element_type="base-plate"),
            "T1 analytical",
            "not_evaluated",
            "did you mean 'base_plate'?",
        ),
        (
            lambda d: d["element_params"].update(hole_dia=5),
            "T1 analytical",
            "not_evaluated",
            "remove `hole_dia`, which a BasePlate does not have",
        ),
        (
            lambda d: d["element_params"].update(plate_material="A36"),
            "T1 analytical",
            "not_evaluated",
            "unknown material 'A36'; did you mean ASTM-A36?",
        ),
    ],
)
def test_the_card_says_what_the_screen_refused(change, entry_name, status, said):
    """compile_spec once compiled an unknown material, an unknown element type and element
    parameters that do not build with `errors: []`. Each is a document run_validation
    accepts and screens, so what it refused has to be said on the card, by entry."""
    from pathlib import Path

    import yaml

    root = Path(__file__).resolve().parent.parent
    document = yaml.safe_load((root / "examples" / "base_plate.spec.yaml").read_text())
    change(document)
    entry = _card_entry(document, entry_name)
    assert entry["status"] == status, entry
    assert said in entry["detail"], entry["detail"]


def test_a_boolean_is_not_a_number():
    """`isinstance(True, int)` is True in Python and a boolean is not a number in JSON, so
    a bare isinstance check would accept `width_px: true` as a pixel count."""
    message = _call("render_viewport", {"view": "iso", "width_px": True})["error"]["message"]
    assert "must be a JSON integer" in message and "boolean" in message
    # The argument check runs before the stateless refusal, so a bad argument is reported
    # as a bad argument even on a tool the server could not serve anyway.
    assert _call("render_viewport", {"view": "iso", "width_px": True})["error"]["code"] == -32602


def test_tool_refusals_carry_structured_issues_and_remedies():
    """An agent can repair a rejected call without parsing its prose message."""
    unknown = _call("render_viewpor", {})["error"]
    assert unknown["data"]["remedies"] == [
        "choose params.name from the tool names returned by tools/list"
    ]

    malformed = _call("render_viewport", {"view": "sideways"})["error"]
    assert malformed["data"]["issues"] == [
        "render_viewport requires 'subject'",
        "render_viewport.view must be one of ['front', 'iso', 'overview', 'right', 'top']; "
        "got 'sideways'",
    ]
    assert malformed["data"]["remedies"] == [
        "correct the named render_viewport argument using its inputSchema from tools/list, "
        "then call render_viewport again"
    ]

    document = _spec_document()
    document.pop("name")
    nested = _call("run_validation", {"spec": document})["error"]
    assert nested["data"]["issues"][0].startswith("spec.name:")
    assert any("name" in remedy for remedy in nested["data"]["remedies"])

    # Without the Tasks extension the FEA tool parses the spec itself, so a bad one is
    # refused the way run_validation refuses it, issues and remedies included.
    fea = _call("run_fea_validation", {"spec": {}})["error"]
    assert fea["code"] == -32602
    assert fea["data"]["issues"] and fea["data"]["remedies"]


def test_raised_argument_refusals_keep_typed_remedies_behind_the_same_wire_text():
    """The wire compatibility adapter must not turn the new record back into loose prose."""
    from anvilate.mcp import _run_validation
    from anvilate.refusal import RefusalError, Remedy

    document = _spec_document()
    document.pop("name")
    with pytest.raises(RefusalError) as caught:
        _run_validation({"spec": document})

    remedies = caught.value.remedies
    assert remedies and all(isinstance(remedy, Remedy) for remedy in remedies)
    assert all(remedy.action and remedy.subject and remedy.source for remedy in remedies)
    expected = ["add `name` to the document, for example `name: bracket-01`"]
    assert [str(remedy) for remedy in remedies] == expected
    assert "`name`" in remedies[0].subject
    assert _call("run_validation", {"spec": document})["error"]["data"]["remedies"] == expected


def test_a_generic_raised_argument_refusal_also_has_a_concrete_typed_remedy():
    """No direct handler path may recreate the old empty-remedies raised refusal."""
    from anvilate.mcp import _read_scorecard
    from anvilate.refusal import RefusalError

    with pytest.raises(RefusalError, match="is not in the subject store") as caught:
        _read_scorecard({"subject": "sha256:" + "0" * 64})

    assert [str(remedy) for remedy in caught.value.remedies] == [
        "correct the named read_scorecard argument using its inputSchema from tools/list, "
        "then call read_scorecard again"
    ]
    remedy = caught.value.remedies[0]
    assert remedy.action == "correct"
    assert remedy.subject == "the named read_scorecard argument"
    assert remedy.source == "the read_scorecard inputSchema returned by tools/list"


def test_the_unbounded_tool_answers_a_client_without_tasks_in_the_reply():
    """Claude Code declares no Tasks extension, and refusing it (-32021) left the most
    common client with no T3 tier (measured 2026-10-09). It gets the task handler's own
    result synchronously: the same card a task would have completed with."""
    from anvilate.mcp import _run_fea_validation_task

    document = _spec_document()
    reply = _call("run_fea_validation", {"spec": document})
    assert "error" not in reply, reply
    result = reply["result"]
    assert result.get("resultType") != "task"
    assert result["isError"] is False
    card = result["structuredContent"]["scorecard"]
    assert card == _run_fea_validation_task({"spec": document})["scorecard"]
    (t3,) = [entry for entry in card["entries"] if entry["name"] == "T3 FEA"]
    assert t3["status"] == "not_evaluated"
    assert "declares no supports" in t3["detail"]
    # The synchronous path follows the declared dispatch, not a list of names.
    unbounded = {t.name for t in tool_catalog() if t.dispatch is Dispatch.TASK}
    assert unbounded == {"run_fea_validation"}


def test_the_tasks_extension_serves_only_the_current_polling_methods():
    served = {"initialize", "tools/list", "tools/call", "tasks/get", "tasks/update", "tasks/cancel"}
    for method in ("tasks/create", "tasks/result", "tasks/list"):
        response = handle_request({"jsonrpc": "2.0", "id": 1, "method": method, "params": {}})
        assert response["error"]["code"] == METHOD_NOT_FOUND, method
    assert served == {
        "initialize",
        "tools/list",
        "tools/call",
        "tasks/get",
        "tasks/update",
        "tasks/cancel",
    }


def test_every_tool_names_what_it_acts_on():
    """The finding this handler existed to surface, and the answer that closed it.

    Four published tools named nothing in their input to act on — `read_scorecard` took no
    arguments at all — which is a contradiction between the contracts and the stateless
    skeleton the spec describes. `openspec/changes/resolve-mcp-tool-subjects` resolved it
    with content-addressed handles: a tool returns a handle to what it produced and a later
    tool takes that handle as its subject, so the server keeps no memory between calls and
    the payload stays off the wire.

    `stateless_gaps()` is derived from the declarations, so it emptied itself as the subjects
    landed. It is asserted empty here *and* the derivation is asserted, because an empty tuple
    is also what a broken derivation returns.
    """
    assert stateless_gaps() == ()
    # One tool names no subject, and says why: it reads only the shipped element catalog,
    # which no earlier call can have changed.
    without = [t for t in tool_catalog() if t.subject is None]
    assert [t.name for t in without] == ["describe_part"]
    assert all(t.reads_shipped_catalog and t.is_stateless for t in without)
    for tool in tool_catalog():
        if tool.subject is None:
            continue
        assert tool.subject in tool.input_schema["properties"], tool.name
        assert tool.subject in tool.input_schema["required"], tool.name


def test_a_subject_the_store_does_not_hold_is_refused_by_name():
    """The property a handle buys over a session: a name that resolves in one place or in
    none, never to whatever the server happened to do last."""
    reply = _call("read_scorecard", {"subject": "sha256:" + "0" * 64})
    assert reply["error"]["code"] == -32602
    assert "not in the subject store" in reply["error"]["message"]

    malformed = _call("read_scorecard", {"subject": "the last one"})
    assert malformed["error"]["code"] == -32602
    # Refused by the published pattern, before the store is asked anything.
    assert "must match" in malformed["error"]["message"]


def test_a_scorecard_read_back_by_handle_is_the_one_that_was_screened():
    """The loop the requirement's own scenario describes, with no session under it."""
    validated = _call("run_validation", {"spec": _spec_document()})["result"]["structuredContent"]
    handle = validated["subject"]
    read = _call("read_scorecard", {"subject": handle})["result"]["structuredContent"]
    assert read["scorecard"] == validated["scorecard"]
    # Content addressing, not a counter: screening the same document again names it the same.
    again = _call("run_validation", {"spec": _spec_document()})["result"]["structuredContent"]
    assert again["subject"] == handle


def _minimum_arguments(name: str) -> dict:
    """The required arguments of a tool, filled with values its own schema accepts.

    Enum-aware on purpose: a filler of "x" for an enum'd string is refused by the argument
    check before the call can reach the refusal this helper exists to provoke, and the
    test would then be asserting the wrong error.
    """
    tool = {t.name: t for t in tool_catalog()}[name]
    properties = tool.input_schema["properties"]

    def value(key: str) -> object:
        schema = properties[key]
        if schema.get("enum"):
            return schema["enum"][0]
        pattern = schema.get("pattern")
        if pattern is not None:
            # A filler that ignores `pattern` is refused by the argument checker, which is
            # the right behaviour and the wrong answer for a helper whose job is to get past
            # it. The one pattern the surface publishes is the subject handle; a second one
            # should fail here rather than be filled with something that happens to pass.
            assert pattern == SUBJECT_PATTERN, f"{key} declares an unhandled pattern {pattern}"
            return "sha256:" + "a" * 64
        filler = {
            "object": {},
            "array": [],
            "string": "x",
            "number": 1.0,
            "integer": schema.get("minimum", 1),
            "boolean": True,
        }
        return filler[schema.get("type", "object")]

    return {key: value(key) for key in tool.input_schema.get("required", [])}


def test_a_declared_subject_must_be_a_required_input():
    """The cross-check that stops the declaration drifting from the contract: a subject the
    caller cannot send, or can omit, is server-side state under another name."""
    base = {t.name: t for t in tool_catalog()}["run_validation"]
    with pytest.raises(ValidationError, match="no such property"):
        ToolDefinition(
            **{**base.model_dump(), "subject": "blueprint"},
        )
    optional = {
        "$schema": base.input_schema["$schema"],
        "type": "object",
        "properties": {"spec": {"type": "object"}},
        "required": [],
        "additionalProperties": False,
    }
    with pytest.raises(ValidationError, match="does not require it"):
        ToolDefinition(**{**base.model_dump(), "input_schema": optional})


def test_every_servable_tool_is_dispatched_or_says_what_it_waits_on():
    """Every servable tool is wired, with a two-way census retained for future gaps.

    Until they carried subjects they were refused for naming nothing to act on, which hid the
    real reason behind a contract problem. With handles the contract is sound and what
    remains is held honestly, the way the CLI names what an unbuilt command waits on. This
    holds the two lists against each other: a tool that is neither
    dispatched nor named in `_UNBUILT` fails here, and a reason left behind for a tool that
    has since been wired fails too.

    `export_artifact` was the third until `export-over-mcp` was decided. It is dispatched
    now, so its reason had to *leave* `_UNBUILT` — and that direction is the one this test
    is really for: a stale "waiting on a decision" behind a tool that answers is a refusal a
    client would believe.
    """
    from anvilate import mcp

    servable = [
        tool
        for tool in tool_catalog()
        if tool.dispatch is mcp.Dispatch.SYNCHRONOUS and tool.is_stateless
    ]
    assert servable, "the catalog has no servable tool at all"
    undispatched = {tool.name for tool in servable if tool.name not in mcp._DISPATCH}
    assert undispatched == set(mcp._UNBUILT), (
        f"undispatched {sorted(undispatched)}; reasons written for {sorted(mcp._UNBUILT)}"
    )
    assert undispatched == set()

    for name in sorted(undispatched):
        error = _call(name, _minimum_arguments(name))["error"]
        assert error["code"] == -32000
        assert mcp._UNBUILT[name].split(",")[0] in error["message"], name

    # And the branch stays a net for a tool that becomes servable without a handler: patching
    # the map rather than the catalog keeps the published contract untouched, which is the
    # state a half-shipped operation would actually be in.
    original = dict(mcp._DISPATCH)
    try:
        del mcp._DISPATCH["run_validation"]
        error = _call("run_validation", {"spec": _spec_document()})["error"]
    finally:
        mcp._DISPATCH.clear()
        mcp._DISPATCH.update(original)
    assert error["code"] == -32000
    assert "not dispatched yet" in error["message"]


def test_a_request_that_is_not_json_rpc_2_is_refused():
    assert handle_request({"id": 1, "method": "tools/list"})["error"]["code"] == -32600
    assert (
        handle_request({"jsonrpc": "1.0", "id": 1, "method": "tools/list"})["error"]["code"]
        == -32600
    )


# --- The first operation an agent can actually call -------------------------------------


def _spec_document() -> dict:
    from anvilate.spec import (
        AcceptanceCriteria,
        DesignSpec,
        Manufacturing,
        ManufacturingProcess,
        MaterialRef,
        Provenanced,
        ValidationTier,
    )
    from anvilate.units import UnitSystem

    return DesignSpec(
        name="deck_plate",
        description="A mezzanine deck plate.",
        units=Provenanced.stated(UnitSystem.SI),
        material=MaterialRef(ref="ASTM-A36"),
        manufacturing=Manufacturing(process=ManufacturingProcess.SHEET_METAL),
        acceptance=AcceptanceCriteria(tiers=[ValidationTier.T1_ANALYTICAL]),
    ).model_dump(mode="json")


def _base_plate_document() -> dict:
    document = _spec_document()
    document.update(
        {
            "name": "bp1",
            "element_type": "base_plate",
            "element_params": {
                "name": "bp1",
                "width": {"magnitude": 300.0, "unit": "mm"},
                "depth": {"magnitude": 240.0, "unit": "mm"},
                "plate_thickness": {"magnitude": 25.0, "unit": "mm"},
                "cantilever": {"magnitude": 50.0, "unit": "mm"},
                "plate_material": "ASTM-A36",
                "axial_load": {"magnitude": 200.0, "unit": "kN"},
                "concrete_strength": {"magnitude": 25.0, "unit": "MPa"},
            },
        }
    )
    return document


def _cover_plate_document() -> dict:
    document = _spec_document()
    document.update(
        {
            "name": "access-cover",
            "element_type": "cover_plate",
            "element_params": {
                "name": "access-cover",
                "pressure": {"magnitude": 15.0, "unit": "kPa"},
                "thickness": {"magnitude": 8.0, "unit": "mm"},
                "material": "ASTM-A36",
                "diameter": {"magnitude": 300.0, "unit": "mm"},
                "hole_diameter": {"magnitude": 80.0, "unit": "mm"},
            },
        }
    )
    return document


def _transmission_shaft_document() -> dict:
    document = _spec_document()
    document.update(
        {
            "name": "drive-shaft",
            "manufacturing": {"process": "cnc_turning"},
            "element_type": "transmission_shaft",
            "element_params": {
                "diameter": {"magnitude": 55.0, "unit": "mm"},
                "length": {"magnitude": 600.0, "unit": "mm"},
                "bending_moment": {"magnitude": 250.0, "unit": "N*m"},
                "torque": {"magnitude": 400.0, "unit": "N*m"},
                "yield_strength": {"magnitude": 370.0, "unit": "MPa"},
                "shear_modulus": {"magnitude": 79.3, "unit": "GPa"},
                "allowable_twist": {"magnitude": 0.5, "unit": "degree"},
                "endurance_limit": {"magnitude": 200.0, "unit": "MPa"},
                "ultimate_strength": {"magnitude": 690.0, "unit": "MPa"},
            },
        }
    )
    return document


def test_build_part_returns_a_valid_semantically_tagged_geometry_summary():
    pytest.importorskip("build123d")

    result = _call("build_part", {"spec": _base_plate_document()})["result"]
    geometry = result["structuredContent"]["geometry"]

    assert result["isError"] is False
    assert geometry["valid"] is True
    assert geometry["pattern"] == "base_plate/1"
    assert geometry["volumeMm3"] == pytest.approx(1_800_000)
    assert geometry["faceTags"] == ["bottom", "east", "north", "south", "top", "west"]
    assert result["structuredContent"]["subject"].startswith("sha256:")


def test_cover_plate_build_render_and_measure_flow_uses_one_built_subject():
    pytest.importorskip("build123d")
    built = _call("build_part", {"spec": _cover_plate_document()})["result"]
    document = built["structuredContent"]
    handle = document["subject"]

    rendered = _call("render_viewport", {"subject": handle, "view": "top", "width_px": 640})[
        "result"
    ]
    measured = _call("measure_geometry", {"subject": handle, "query": "hole_diameter"})["result"]

    assert document["geometry"]["pattern"] == "cover_plate/1"
    assert document["geometry"]["faceTags"] == ["bore", "bottom", "perimeter", "top"]
    assert rendered["content"][1]["mimeType"] == "image/png"
    assert measured["structuredContent"]["measurement"]["value"] == pytest.approx(80)


def test_transmission_shaft_build_render_and_measure_flow_uses_one_built_subject():
    pytest.importorskip("build123d")
    built = _call("build_part", {"spec": _transmission_shaft_document()})["result"]
    document = built["structuredContent"]
    handle = document["subject"]

    rendered = _call("render_viewport", {"subject": handle, "view": "iso", "width_px": 640})[
        "result"
    ]
    measured = _call("measure_geometry", {"subject": handle, "query": "length"})["result"]

    assert document["geometry"]["pattern"] == "transmission_shaft/1"
    assert document["geometry"]["faceTags"] == [
        "drive_end",
        "driven_end",
        "outside_surface",
    ]
    assert rendered["content"][1]["mimeType"] == "image/png"
    assert measured["structuredContent"]["measurement"] == {
        "query": "length",
        "value": 600,
        "unit": "mm",
        "feature": "drive-to-driven extent",
    }


def test_render_viewport_returns_the_same_svg_as_structured_data_and_an_image_attachment():
    import base64

    pytest.importorskip("build123d")
    built = _call("build_part", {"spec": _base_plate_document()})["result"]
    handle = built["structuredContent"]["subject"]

    result = _call(
        "render_viewport", {"subject": handle, "view": "iso", "width_px": 640, "format": "svg"}
    )["result"]
    summary, attachment = result["content"]

    assert result["isError"] is False
    assert "structuredContent" not in result, "an image result carries nothing structured"
    assert summary["type"] == "text" and "iso view, 640x480 px, image/svg+xml" in summary["text"]
    assert attachment["mimeType"] == "image/svg+xml"
    assert base64.b64decode(attachment["data"]).startswith(b'<?xml version="1.0"')


def test_render_viewport_returns_a_png_the_model_can_see_and_writes_it(tmp_path, monkeypatch):
    """Model image input is PNG, JPEG, GIF or WebP, and both target clients pass only the
    structured content to the model when a result has it beside an image. So the result is a
    sentence and the PNG, nothing structured, and the same bytes are written to the output
    folder for the engineer to open."""
    import base64
    import hashlib
    import struct

    pytest.importorskip("build123d")
    out = tmp_path / "out"
    monkeypatch.setenv("ANVILATE_OUT", str(out))
    built = _call("build_part", {"spec": _base_plate_document()})["result"]
    handle = built["structuredContent"]["subject"]

    result = _call("render_viewport", {"subject": handle, "view": "iso", "width_px": 640})["result"]
    assert set(result) == {"content", "isError"}
    summary, attachment = result["content"]
    png = base64.b64decode(attachment["data"])

    assert attachment["type"] == "image" and attachment["mimeType"] == "image/png"
    assert png.startswith(b"\x89PNG\r\n\x1a\n")
    assert struct.unpack(">II", png[16:24]) == (640, 480)
    written = out / "bp1-iso.png"
    assert written.read_bytes() == png
    digest = hashlib.sha256(png).hexdigest()
    assert f"sha256 {digest}" in summary["text"] and str(written.resolve()) in summary["text"]
    # Deterministic, so the digest still names the drawing, and a rebuild replaces the file.
    again = _call("render_viewport", {"subject": handle, "view": "iso", "width_px": 640})
    assert again["result"]["content"][1]["data"] == attachment["data"]
    assert sorted(path.name for path in out.iterdir()) == ["bp1-iso.png"]


def test_no_tool_pairs_an_image_with_structured_content():
    """The gate behind the test above: a tool that can return an image publishes no output
    schema, so it has nothing structured to return beside it."""
    from anvilate.mcp import _DISPATCH

    assert {tool.name for tool in tool_catalog() if tool.output_schema is None} == _IMAGE_TOOLS
    assert _IMAGE_TOOLS <= set(_DISPATCH)
    for definition in wire_definitions():
        assert ("outputSchema" in definition) != (definition["name"] in _IMAGE_TOOLS)


def test_render_viewport_refuses_a_screening_handle_instead_of_rendering_the_wrong_subject():
    screening = _call("run_validation", {"spec": _spec_document()})["result"]
    handle = screening["structuredContent"]["subject"]

    error = _call("render_viewport", {"subject": handle, "view": "iso"})["error"]

    assert error["code"] == -32602
    assert "screening" in error["message"] and "built-geometry" in error["message"]


@pytest.mark.parametrize(
    ("query", "value", "unit", "feature"),
    (
        ("volume", 1_800_000, "mm^3", "solid"),
        ("plate_thickness", 25, "mm", "bottom-top extent"),
        ("area:top", 72_000, "mm^2", "top"),
    ),
)
def test_measure_geometry_reads_the_built_subject(query, value, unit, feature):
    pytest.importorskip("build123d")
    built = _call("build_part", {"spec": _base_plate_document()})["result"]
    handle = built["structuredContent"]["subject"]

    result = _call("measure_geometry", {"subject": handle, "query": query})["result"]
    measured = result["structuredContent"]["measurement"]

    assert result["isError"] is False
    assert measured == {"query": query, "value": value, "unit": unit, "feature": feature}


def test_measure_geometry_refuses_an_unsupported_query_with_the_supported_grammar():
    built = _call("build_part", {"spec": _base_plate_document()})["result"]
    handle = built["structuredContent"]["subject"]

    error = _call("measure_geometry", {"subject": handle, "query": "mass"})["error"]

    assert error["code"] == -32602
    assert "area:<semantic-face>" in error["message"]


def test_build_part_refuses_a_spec_without_an_audited_pattern():
    error = _call("build_part", {"spec": _spec_document()})["error"]

    assert error["code"] == -32000
    assert "declares no element_type" in error["message"]
    assert "<undeclared>" not in error["message"], "an absence read as a type named <undeclared>"
    assert "supported: angle_bracket, base_plate" in error["message"]


@pytest.mark.parametrize("element_type", [None, *sorted(element_registry())])
def test_the_supported_list_is_exactly_what_build_spec_draws(element_type):
    """Both directions, over every element the library screens. The list a refusal names is
    written once; `build_spec` dispatches by its own chain. A placeholder param fails the
    pattern's validation before the kernel is needed, so a drawn type refuses its params
    and any other refuses the type, read without the geometry extra installed.
    """
    from anvilate.geometry import (
        GeometryError,
        GeometryUnavailable,
        UnsupportedGeometry,
        build_spec,
    )
    from anvilate.patterns import patterns
    from anvilate.spec import DesignSpec

    spec = DesignSpec.model_validate(
        {
            **_spec_document(),
            "element_type": element_type,
            "element_params": {"probe": 1.0} if element_type else {},
        }
    )
    with pytest.raises(GeometryError) as refused:
        build_spec(spec)

    assert not isinstance(refused.value, GeometryUnavailable)
    drawn = not isinstance(refused.value, UnsupportedGeometry)
    assert drawn == (element_type in patterns()), str(refused.value)


def test_every_geometry_pattern_has_a_publishable_summary():
    """`timber_beam/1` shipped without joining the summary's pattern type, so MCP
    `build_part` raised an internal error on every timber beam and `anvilate build
    --format json` printed output its own published schema refused. The pattern type is
    now any name the registry holds, so a registered pattern is publishable by construction,
    and a name the registry does not hold is refused."""
    from pydantic import ValidationError

    from anvilate import geometry
    from anvilate._cli_output import BuildArtifact
    from anvilate.patterns import patterns

    names = {pattern.name for pattern in patterns().values()}
    constants = {
        value
        for name, value in vars(geometry).items()
        if name.endswith("_PATTERN") and isinstance(value, str)
    }
    assert constants and constants <= names
    assert "pattern" in BuildArtifact.model_fields

    def summary(pattern: str):
        return geometry.GeometrySummary(
            name="probe",
            pattern=pattern,
            valid=True,
            volumeMm3=1.0,
            dimensionsMm={"x": 1.0},
            faceTags=("top",),
        )

    for pattern in sorted(names):
        assert summary(pattern).pattern == pattern
    with pytest.raises(ValidationError, match="not a registered geometry pattern"):
        summary("freeform/1")


def test_build_part_without_the_geometry_extra_says_install_not_correct_the_spec(monkeypatch):
    """A missing optional dependency is the server's fact, not a defect in the spec.

    `build_spec` caught ValueError to word a bad `element_params`, and the "install
    anvilate[geometry]" refusal is a ValueError too, so it arrived as -32602 with a remedy
    telling the agent to correct a spec that was already right.
    """
    from anvilate import geometry

    def missing_kernel():
        raise geometry.GeometryUnavailable(
            "3D geometry needs the optional dependency; install anvilate[geometry]",
            subject="the geometry runtime for audited solid construction",
        )

    monkeypatch.setattr(geometry, "_kernel", missing_kernel)
    with pytest.raises(geometry.GeometryUnavailable):
        geometry.build_spec(parse_spec(_base_plate_document()))

    error = _call("build_part", {"spec": _base_plate_document()})["error"]
    assert error["code"] == -32000
    assert "install anvilate[geometry]" in error["message"]
    assert "element_params" not in error["message"]


def test_a_handle_this_install_cannot_regenerate_says_install_not_rebuild(monkeypatch):
    pytest.importorskip("build123d")
    from anvilate import geometry

    handle = _call("build_part", {"spec": _base_plate_document()})["result"]["structuredContent"][
        "subject"
    ]

    def missing_kernel():
        raise geometry.GeometryUnavailable(
            "3D geometry needs the optional dependency; install anvilate[geometry]",
            subject="the geometry runtime for audited solid construction",
        )

    monkeypatch.setattr(geometry, "_kernel", missing_kernel)
    for name, arguments in (
        ("render_viewport", {"subject": handle, "view": "iso"}),
        ("measure_geometry", {"subject": handle, "query": "hole_diameter"}),
    ):
        error = _call(name, arguments)["error"]
        assert error["code"] == -32000, (name, error)
        assert "install anvilate[geometry]" in error["message"]
        assert "build_part again" not in error["message"]


def test_run_validation_round_trips_a_real_document():
    result = _call("run_validation", {"spec": _spec_document()})["result"]
    assert result["isError"] is False
    structured = result["structuredContent"]
    assert set(structured) >= {"scorecard", "subject", "next", "journey"}
    # The text content and the structured content are the same answer, not two answers.
    assert json.loads(result["content"][0]["text"]) == structured


def test_a_document_that_does_not_validate_is_refused_with_the_paths_it_failed():
    """compile_spec answered a bad document with a result and an `errors` list. Without it,
    the tools that take a spec refuse one as a bad argument, and the refusal still crosses
    as paths the caller can act on, each under the argument it arrived in."""
    for tool in ("run_validation", "build_part"):
        error = _call(tool, {"spec": {"name": "nameless"}})["error"]
        assert error["code"] == -32602, (tool, error)
        issues = error["data"]["issues"]
        assert issues and all(issue.startswith("spec.") for issue in issues), issues
        assert error["data"]["remedies"], error


def test_a_document_the_parser_cannot_even_attempt_is_still_a_bad_argument():
    """`parse_spec` raises SpecValidationError for a schema failure; anything else would
    otherwise escape into the transport loop as an internal error, or take it down."""
    error = _call("run_validation", {"spec": {"anvilate_spec": "0.0.0"}})["error"]
    assert error["code"] == -32602, error
    assert "schema 0.0.0" in error["data"]["issues"][0], error


def test_every_bound_a_document_has_is_a_refusal_at_this_door_and_not_an_error():
    """The four bounds a document carries, driven through the server a client actually talks to.

    This is the probe that found the last one. A 400-deep document was accepted at the front
    door and came back as `-32603 Internal error: Circular reference detected`; the lesson was
    that a rule added to the models has to be *checked at the door*, because the door is where
    a client sees it. So each bound is exercised here, and each has to come back as the bad
    argument it is (`-32602`, naming the bound) — a `-32603` or a traceback would be the
    failure.

    The control matters as much as the probes: a rule that refuses everything would pass every
    one of the four assertions below and nothing else.
    """
    base = _spec_document()
    load_case = {
        "name": "c",
        "kind": "static",
        "applied_to": "edge",
        "force": {"magnitude": 1.0, "unit": "kN"},
    }
    padeye = {
        "name": "p",
        "material": "ASTM-A36",
        "width": {"magnitude": 120.0, "unit": "mm"},
        "hole_diameter": {"magnitude": 40.0, "unit": "mm"},
        "thickness": {"magnitude": 20.0, "unit": "mm"},
    }
    probes = {
        "a string past the length bound": ({**base, "description": "A" * 5_000}, "characters"),
        "a citation past its bound": ({**base, "name": "A" * 5_000}, "characters"),
        "a list past the item bound": (
            {**base, "load_cases": [{**load_case, "name": f"c{i}"} for i in range(1_100)]},
            "items",
        ),
        "a mapping past the item bound": (
            {
                **base,
                "element_type": "padeye",
                "element_params": {**padeye, **{f"k{i}": 1 for i in range(1_100)}},
            },
            "items",
        ),
        "a number that is not one": (
            {**base, "element_type": "padeye", "element_params": {**padeye, "width": 1e400}},
            "not a number a document can state",
        ),
    }
    for label, (document, expected) in probes.items():
        error = _call("run_validation", {"spec": document})["error"]
        assert error["code"] == -32602, f"{label} was not refused as a bad argument: {error}"
        issues = error["data"]["issues"]
        assert any(expected in message for message in issues), (label, issues)

    # The control, and it has to sit close to each bound rather than far inside it: a bound
    # dropped low enough to refuse real documents passes a control built from a tiny one.
    # It is screened, not only parsed: 1,024 unclassified cases once crashed the screen.
    inside = {
        **base,
        "description": "A" * 4_096,
        "name": "A" * 1_024,
        "load_cases": [{**load_case, "name": f"c{i}"} for i in range(1_024)],
    }
    answer = _call("run_validation", {"spec": inside})
    assert "error" not in answer, answer.get("error")
    entries = answer["result"]["structuredContent"]["scorecard"]["entries"]
    assert any(e["name"] == "load classification" for e in entries)


def test_a_name_past_its_bound_is_refused_as_a_name_and_not_as_a_citation():
    """`cited` states the rule for a citation and for a name, and the refusal has to say which.

    Its blank-refusal message has carried the field's own sentence from the start — "this
    field must state what it is called" — and the length refusal added beside it hard-coded
    "a citation longer than 1,024". So a spec whose `name` was too long was told its name was
    a citation, which is the wrong noun for the one field a reader is most likely to have got
    wrong by pasting.
    """
    response = _call("run_validation", {"spec": {**_spec_document(), "name": "A" * 5_000}})
    issues = response["error"]["data"]["issues"]
    named = [message for message in issues if message.startswith("spec.name:")]
    assert named, issues
    assert "citation" not in named[0], named[0]
    assert "what it is called" in named[0], named[0]


# --- The transport ----------------------------------------------------------------------


def _serve(*messages: str) -> list[dict]:
    out = io.StringIO()
    serve_stdio(io.StringIO("\n".join(messages) + "\n"), out)
    return [json.loads(line) for line in out.getvalue().splitlines()]


def test_the_stdio_loop_answers_one_line_per_request_and_none_per_notification():
    responses = _serve(
        json.dumps({"jsonrpc": "2.0", "id": 1, "method": "initialize"}),
        json.dumps({"jsonrpc": "2.0", "method": "notifications/initialized"}),
        json.dumps({"jsonrpc": "2.0", "id": 2, "method": "tools/list"}),
    )
    assert [r["id"] for r in responses] == [1, 2], (
        "a client waiting for one response per request stalls if a notification produces one"
    )


def test_a_line_that_is_not_json_does_not_take_the_stream_down():
    """A stream is not a session: one client sending rubbish must not stop the server
    answering the message after it."""
    responses = _serve(
        "{not json at all",
        json.dumps({"jsonrpc": "2.0", "id": 7, "method": "tools/list"}),
    )
    assert responses[0]["error"]["code"] == -32700
    assert responses[0]["id"] is None
    assert responses[1]["id"] == 7 and "result" in responses[1]


def test_a_json_value_that_is_not_an_object_is_an_invalid_request():
    responses = _serve("[1, 2, 3]", "42")
    assert [r["error"]["code"] for r in responses] == [-32600, -32600]


def test_blank_lines_are_skipped_rather_than_answered():
    responses = _serve("", "   ", json.dumps({"jsonrpc": "2.0", "id": 1, "method": "tools/list"}))
    assert len(responses) == 1


def test_the_transport_carries_a_real_screening_end_to_end():
    """The milestone: one operation an agent can call over the wire and get an answer to."""
    responses = _serve(
        json.dumps(
            {
                "jsonrpc": "2.0",
                "id": 1,
                "method": "tools/call",
                "params": {"name": "run_validation", "arguments": {"spec": _spec_document()}},
            }
        )
    )
    structured = responses[0]["result"]["structuredContent"]
    assert structured["subject"].startswith("sha256:") and structured["scorecard"]["entries"]


# --- Found auditing the handler an hour after writing it ---------------------------------


def test_only_valid_notification_objects_are_silent():
    for message in (
        {"jsonrpc": "2.0", "method": "notifications/initialized"},
        {"jsonrpc": "2.0", "method": "tools/call", "params": {}},
        {"jsonrpc": "2.0", "method": "tools/call", "params": {"name": 5}},
    ):
        assert handle_request(message) is None
    for message in (
        {"jsonrpc": "1.0", "method": "notifications/initialized"},
        {"method": "notifications/initialized"},
        {},
    ):
        response = handle_request(message)
        assert response["error"]["code"] == -32600
        assert response["id"] is None


def test_a_value_outside_its_declared_enum_or_bounds_is_refused():
    """``render_viewport``'s schema names four views and a width between 64 and 4096, and
    the first draft of the argument check enforced none of it — a `view` of "sideways"
    and a `width_px` of 1 both got as far as the stateless refusal, which reports the
    wrong problem."""
    handle = "sha256:" + "a" * 64
    enum_error = _call("render_viewport", {"subject": handle, "view": "sideways"})["error"]
    assert enum_error["code"] == -32602
    assert "must be one of" in enum_error["message"]

    for width, wording in ((1, "at least 64"), (9999, "at most 4096")):
        error = _call("render_viewport", {"subject": handle, "view": "iso", "width_px": width})[
            "error"
        ]
        assert error["code"] == -32602
        assert wording in error["message"]

    # A subject that is not a handle is refused by its published pattern, before the store is
    # asked anything — the same kind of check as the enum, on the property that says *what*.
    shape = _call("render_viewport", {"subject": "the last one", "view": "iso"})["error"]
    assert shape["code"] == -32602 and "must match" in shape["message"]

    # In range, argument validation reaches subject resolution.
    valid = _call("render_viewport", {"subject": handle, "view": "iso", "width_px": 800})
    assert valid["error"]["code"] == -32602
    assert "subject" in valid["error"]["message"]


def test_an_exclusive_bound_is_exclusive():
    """``convergence_tol`` declares ``exclusiveMinimum: 0``: a tolerance of exactly zero is
    a solver that never converges, and ``>=`` would have accepted it."""
    error = _call("run_fea_validation", {"spec": {}, "convergence_tol": 0})["error"]
    assert error["code"] == -32602
    assert "above 0" in error["message"]
    # Above it, argument validation passes and the handler parses the (empty) spec.
    above = _call("run_fea_validation", {"spec": {}, "convergence_tol": 1e-6})["error"]
    assert above["code"] == -32602
    assert "above 0" not in above["message"]


@pytest.mark.parametrize("bad", [float("inf"), float("-inf"), float("nan")])
def test_a_numeric_argument_that_is_not_finite_is_refused(bad: float) -> None:
    """Python's JSON reader takes `NaN` and `Infinity`, and overflows `1e999` to infinity.
    Infinity is "above 0", so `convergence_tol` accepted it: an FEA run every iterate
    converges on. A JSON number is finite, so the argument is malformed."""
    error = _call("run_fea_validation", {"spec": {}, "convergence_tol": bad})["error"]
    assert error["code"] == -32602
    assert "convergence_tol must be a finite JSON number" in error["message"]
    error = _call("render_viewport", {"subject": "x", "view": "iso", "width_px": bad})["error"]
    assert error["code"] == -32602


# Every keyword the published schemas use, paired with a value it accepts and every value
# it must refuse. Naming a keyword in a set is not evidence anything enforces it — `pattern` and
# `items` both sat in the old known-set unenforced, and the mutation that deleted each
# check killed no test. A keyword with no probe here fails the gate below.
_CONSTRAINT_PROBES: dict[str, tuple[dict, object, tuple]] = {
    "type": ({"type": "string"}, "text", (7, True, [])),
    "enum": ({"type": "string", "enum": ["iso", "front"]}, "iso", ("sideways",)),
    "minimum": ({"type": "integer", "minimum": 64}, 64, (63,)),
    "maximum": ({"type": "integer", "maximum": 4096}, 4096, (4097,)),
    "exclusiveMinimum": ({"type": "number", "exclusiveMinimum": 0}, 1e-9, (0,)),
    "exclusiveMaximum": ({"type": "number", "exclusiveMaximum": 1}, 0.5, (1,)),
    "minLength": ({"type": "string", "minLength": 1}, "x", ("",)),
    "minItems": ({"type": "array", "minItems": 1}, ["x"], ([],)),
    "pattern": ({"type": "string", "pattern": "^[0-9a-f]{64}$"}, "a" * 64, ("deadbeef",)),
    # The element's *type*, with no enum on it. A first draft gave the element an enum and
    # refused `[7]`, which the enum catches on its own — so swapping the element check for
    # a constraints-only one, the mutation that lets `tiers: [7]` through, killed no test.
    # The enum-inside-items half is held against the published schema below instead.
    "items": ({"type": "array", "items": {"type": "string"}}, ["a"], ([7], [None])),
}

# Keywords that constrain nothing this check could enforce, each with the reason. `$ref` is
# the deliberate boundary the docstrings describe: resolving it is the operation's job.
_NOT_CONSTRAINTS = {"description", "$ref"}


def _declared_keywords(schema, seen: set[str]) -> set[str]:
    """Every keyword used anywhere in a schema document, nested schemas included."""
    if isinstance(schema, dict):
        for key, value in schema.items():
            if key in ("properties",):
                for nested in value.values():
                    _declared_keywords(nested, seen)
                continue
            seen.add(key)
            if key == "items":
                _declared_keywords(value, seen)
    return seen


@pytest.mark.parametrize(("keyword", "probe"), sorted(_CONSTRAINT_PROBES.items()))
def test_each_constraint_the_check_claims_to_know_is_one_it_enforces(keyword, probe):
    """The half a set of keyword names cannot give you: proof each one says no.

    Twice now a keyword has been added to the known-set while nothing enforced it, and both
    times the coverage test went on passing. So every keyword is probed with a value its
    schema accepts and one it forbids, and the refusal has to name the label.
    """
    from anvilate.mcp import _typed_issues

    schema, accepted, refusals = probe
    assert _typed_issues("probe", accepted, schema) == [], keyword
    for refused in refusals:
        complaints = _typed_issues("probe", refused, schema)
        assert complaints and all("probe" in complaint for complaint in complaints), (
            f"{keyword} accepted {refused!r}, which its own schema forbids"
        )


def test_every_constraint_the_published_schemas_declare_is_one_the_check_knows():
    """Both directions of the surface, at every depth.

    The first version walked only a schema's top-level ``properties`` — which is where every
    constraint in today's catalog happens to sit, so it agreed with the catalog it was
    written against and would have gone on reporting clean the moment one moved inside an
    ``items``.
    """
    known = (
        set(_CONSTRAINT_PROBES) | _NOT_CONSTRAINTS | {"$schema", "required", "additionalProperties"}
    )
    seen: set[str] = set()
    for tool in tool_catalog():
        for schema in (tool.input_schema, tool.output_schema):
            _declared_keywords(schema, seen)
    unhandled = sorted(seen - known)
    assert not unhandled, (
        f"the tool schemas declare {unhandled}, which the argument and result checks do not "
        "enforce. Either enforce it or narrow the docstrings' claim"
    )
    assert {"enum", "pattern", "items"} <= seen, (
        "the gate is comparing against a set with nothing interesting in it"
    )


# --- The result half of the contract -----------------------------------------------
#
# A published `outputSchema` is a promise about what comes back. Until `result_issues`
# existed the server made that promise and checked nothing, so these tests are written
# from the client's side: what a client pinned to the artifact would do with the payload.


def _released(name: str) -> dict:
    path = pathlib.Path(__file__).resolve().parents[1] / "docs/api/schemas/released" / name
    return json.loads(path.read_text())


def _released_registry():
    """The published artifacts, addressable by the ``$id`` the tool schemas ``$ref``.

    Deliberately the **released files**, not `spec_json_schema()`. A client resolves the
    versioned URL, which is what those files are; validating against the live model instead
    would check the result against the same code that produced it and agree by construction.
    """
    from referencing import Registry, Resource

    from anvilate.contracts import (
        BUNDLE_SCHEMA_VERSION,
        CAD_FACTS_SCHEMA_VERSION,
        COMBINATION_SUMMARY_SCHEMA_VERSION,
        CONTEXT_INVENTORY_SCHEMA_VERSION,
        GEOMETRY_SCHEMA_VERSION,
        JOURNEY_STATE_SCHEMA_VERSION,
        MEASUREMENT_SCHEMA_VERSION,
        NEXT_STEPS_SCHEMA_VERSION,
        NODE_CARD_SCHEMA_VERSION,
        PART_CATALOG_SCHEMA_VERSION,
        PRODUCT_SUMMARY_SCHEMA_VERSION,
        PROFILE_LISTING_SCHEMA_VERSION,
        SCORECARD_SCHEMA_VERSION,
        SPEC_SCHEMA_VERSION,
        STUDY_SUMMARY_SCHEMA_VERSION,
        VIEWPORT_SCHEMA_VERSION,
    )

    # The filenames are derived from the version constants rather than typed. They were
    # typed, and a scorecard version bump left this resolving the *previous* contract —
    # a released-schema check that had stopped checking the released schema.
    return Registry().with_resources(
        [
            (document["$id"], Resource.from_contents(document))
            for document in (
                _released(f"design-spec-{SPEC_SCHEMA_VERSION}.json"),
                _released(f"scorecard-{SCORECARD_SCHEMA_VERSION}.json"),
                _released(f"evidence-bundle-{BUNDLE_SCHEMA_VERSION}.json"),
                _released(f"geometry-summary-{GEOMETRY_SCHEMA_VERSION}.json"),
                _released(f"part-catalog-{PART_CATALOG_SCHEMA_VERSION}.json"),
                _released(f"context-inventory-{CONTEXT_INVENTORY_SCHEMA_VERSION}.json"),
                _released(f"cad-file-facts-{CAD_FACTS_SCHEMA_VERSION}.json"),
                _released(f"combination-summary-{COMBINATION_SUMMARY_SCHEMA_VERSION}.json"),
                _released(f"product-summary-{PRODUCT_SUMMARY_SCHEMA_VERSION}.json"),
                _released(f"node-card-{NODE_CARD_SCHEMA_VERSION}.json"),
                _released(f"next-steps-{NEXT_STEPS_SCHEMA_VERSION}.json"),
                _released(f"journey-state-{JOURNEY_STATE_SCHEMA_VERSION}.json"),
                _released(f"profile-listing-{PROFILE_LISTING_SCHEMA_VERSION}.json"),
                _released(f"study-summary-{STUDY_SUMMARY_SCHEMA_VERSION}.json"),
                _released(f"viewport-image-{VIEWPORT_SCHEMA_VERSION}.json"),
                _released(f"geometry-measurement-{MEASUREMENT_SCHEMA_VERSION}.json"),
            )
        ]
    )


def _dispatched_tool_names() -> list[str]:
    """The tools with a handler, read from the dispatch table at collection time."""
    import anvilate.mcp as mcp

    return sorted(mcp._DISPATCH)


def _dispatched_arguments(tool_name: str) -> dict:
    """Real arguments for one dispatched tool, including the ones that need a live handle.

    The two handle-taking tools were left out of the check below while its own docstring —
    and `result_issues`, which points at it as the half it deliberately is not — claimed
    every dispatched tool. `read_scorecard` is the tool that most needed it: its whole
    result is one `$ref` to the published scorecard schema, so the envelope check the
    runtime does see verifies nothing about it at all.
    """
    document = _spec_document()
    if tool_name == "build_part":
        return {"spec": _base_plate_document()}
    if tool_name == "describe_part":
        return {"element_type": "mounting_plate"}
    if tool_name == "build_combination":
        import yaml

        worked = pathlib.Path(__file__).resolve().parents[1] / "examples" / "combinations"
        text = (worked / "collar_on_shaft.combination.yaml").read_text(encoding="utf-8")
        return {"combination": yaml.safe_load(text)}
    if tool_name in ("list_context", "read_cad_file"):
        # A context folder holding one mesh, named the way the server is told at launch.
        # The fixture that isolates every test clears it again.
        import struct
        import tempfile

        from anvilate import context

        folder = pathlib.Path(tempfile.mkdtemp(prefix="anvilate-context-"))
        corners = ((0.0, 0.0, 0.0), (1.0, 0.0, 0.0), (0.0, 1.0, 0.0))
        triangle = struct.pack("<12fH", 0, 0, 0, *(v for corner in corners for v in corner), 0)
        (folder / "tab.stl").write_bytes(b"\0" * 80 + struct.pack("<I", 1) + triangle)
        context.set_context_roots([folder])
        return {"folder": "."} if tool_name == "list_context" else {"source": "tab.stl"}
    if tool_name == "render_viewport":
        built = _call("build_part", {"spec": _base_plate_document()})["result"]
        return {"subject": built["structuredContent"]["subject"], "view": "iso"}
    if tool_name == "measure_geometry":
        built = _call("build_part", {"spec": _base_plate_document()})["result"]
        return {"subject": built["structuredContent"]["subject"], "query": "volume"}
    if tool_name == "run_validation":
        return {"spec": document}
    handle = _call("run_validation", {"spec": document})["result"]["structuredContent"]["subject"]
    if tool_name == "read_scorecard":
        return {"subject": handle}
    if tool_name == "export_artifact":
        return {"subject": handle, "format": "evidence_bundle"}
    if tool_name == "run_study":
        import yaml

        root = pathlib.Path(__file__).resolve().parents[1]
        lug = yaml.safe_load((root / "examples" / "padeye.spec.yaml").read_text())
        screened = _call("run_validation", {"spec": lug})["result"]["structuredContent"]
        return {
            "subject": screened["subject"],
            "study": {
                "name": "thinner lug",
                "objective": "element_params.thickness",
                "evaluations": 8,
                "population": 4,
                "variables": [{"name": "element_params.thickness", "low": 10, "high": 25}],
            },
        }
    raise AssertionError(
        f"{tool_name} is dispatched and this helper does not know how to call it; the check "
        f"below is documented to cover every dispatched tool"
    )


@pytest.mark.parametrize("tool_name", sorted(_dispatched_tool_names()))
def test_a_dispatched_result_validates_against_the_released_schemas(tool_name):
    """The full check the runtime gate deliberately is not: ``$ref``s resolved.

    :func:`result_issues` stops at the envelope, so a scorecard that had drifted from the
    published document would cross an in-process check untouched and be rejected by the
    first client that validated it. Here the references are resolved against the released
    artifacts and a real result of every dispatched tool is validated whole.

    **Parametrized off `_DISPATCH`, not off a list of two.** It was a list of two, and it
    named `compile_spec` and `run_validation` while the two handle-taking tools went
    unchecked — so a tool could be dispatched without ever reaching the only check that
    follows its `$ref`s. A new one now fails `_dispatched_arguments` by name rather than
    quietly not being covered.
    """
    jsonschema = pytest.importorskip("jsonschema")
    result = _call(tool_name, _dispatched_arguments(tool_name))["result"]
    tool = {tool.name: tool for tool in tool_catalog()}[tool_name]
    if tool_name in _IMAGE_TOOLS:
        # An image result publishes no schema to hold it to; what it must be is checked in
        # `test_render_viewport_returns_a_png_the_model_can_see_and_writes_it`.
        assert "structuredContent" not in result and tool.output_schema is None
        return
    registry = _released_registry()
    validator = jsonschema.Draft202012Validator(tool.output_schema, registry=registry)
    errors = [
        f"{list(error.absolute_path)}: {error.message}"
        for error in validator.iter_errors(result["structuredContent"])
    ]
    assert not errors, errors
    # The reference has to actually be followed, or this passes on an envelope check — for the
    # tools that publish one. Which ones do is held as a ratchet rather than assumed, because
    # "no `$ref`" is the difference between a validated result and an envelope check, and it
    # must not be a thing a reader has to notice. `export_artifact` declares its `bundle` as a
    # bare object: the evidence bundle has no published schema to point at, so for that tool
    # this test checks the envelope and nothing more. Publish one and tighten this.
    assert "$ref" in json.dumps(tool.output_schema), (
        f"{tool_name} publishes no reference, so this check verifies the envelope and nothing "
        f"more. Every dispatched tool's result is a document with a published contract"
    )


def test_the_result_gate_refuses_what_the_published_output_schema_rejects(monkeypatch):
    """Three shapes a handler could return, each one the published schema forbids.

    The mutations are the point: `result_issues` was written while both handlers already
    conformed, so without an adversary it would be a function nobody has seen say no.
    """
    from anvilate import mcp

    document = _spec_document()
    envelope = {"scorecard": {}, "subject": "sha256:" + "a" * 64, "next": {}, "journey": {}}
    for returned, expected in (
        ({**envelope, "surprise": 1}, "takes no result property 'surprise'"),
        ({key: value for key, value in envelope.items() if key != "subject"}, "requires 'subject'"),
        ({**envelope, "subject": ["not a string"]}, "must be a JSON string"),
    ):
        monkeypatch.setitem(mcp._DISPATCH, "run_validation", lambda _arguments, out=returned: out)
        error = _call("run_validation", {"spec": document})["error"]
        assert error["code"] == mcp.INTERNAL_ERROR
        assert "its own published outputSchema rejects" in error["message"]
        assert expected in error["message"], error["message"]


def test_the_result_gate_passes_what_the_handlers_really_return():
    """The other half of the mutation test: the gate is not refusing everything."""
    from anvilate.mcp import result_issues

    tools = {tool.name: tool for tool in tool_catalog()}
    document = _spec_document()
    for name, arguments in (
        ("run_validation", {"spec": document}),
        ("run_validation", {"spec": _base_plate_document()}),
        ("describe_part", {"element_type": "mounting_plate"}),
    ):
        structured = _call(name, arguments)["result"]["structuredContent"]
        assert result_issues(tools[name], structured) == []


@pytest.mark.parametrize(
    ("tool_name", "arguments", "module_name", "attribute"),
    [
        ("build_part", "spec", "anvilate.geometry", "build_spec"),
        ("run_validation", "spec", "anvilate.screening", "screen_spec"),
    ],
)
def test_a_dispatched_tool_calls_the_symbol_it_names(
    monkeypatch, tool_name, arguments, module_name, attribute
):
    """``backing`` resolving is not evidence the handler goes anywhere near it.

    `run_validation` named `anvilate.bundle:assemble_evidence_bundle` for as long as
    nothing was dispatched, and went on resolving after the handler was wired to
    `anvilate.screening:screen_spec` — the import check cannot see the difference. So the
    named symbol is replaced with one that raises, and the call has to come back carrying it.

    **Read off the response rather than the exception**, because an exception no longer
    escapes: `handle_request` turns anything a handler did not anticipate into an
    INTERNAL_ERROR, since the alternative was that it ended `serve_stdio`'s read loop and took
    the server down for every message queued behind it. The guard names the exception type
    precisely so an unexpected failure stays diagnosable, and that is what this reads. The
    signal is the same one — the sentinel ran, so the named symbol was called — and it now
    travels the path a client actually sees.
    """

    class _Reached(Exception):
        pass

    def _raise(*_args, **_kwargs):
        raise _Reached

    tool = {tool.name: tool for tool in tool_catalog()}[tool_name]
    assert tool.backing == f"{module_name}:{attribute}"
    monkeypatch.setattr(importlib.import_module(module_name), attribute, _raise)
    reply = _call(tool_name, {arguments: _spec_document()})
    assert "result" not in reply, "a handler that raised must not report a result"
    assert reply["error"]["code"] == -32603, reply["error"]
    assert "_Reached" in reply["error"]["message"], reply["error"]["message"]


def test_the_result_gate_enforces_the_digest_pattern_on_the_real_schema():
    """The keyword-coverage test above is a claim about a *set*, and that is not enough.

    Adding `"pattern"` to the known set satisfied it while `_value_issues` still ignored
    every pattern — the mutation that deleted the check killed nothing. The probe table now
    holds each keyword to a synthetic schema; this holds `pattern` to the *published* one,
    since a probe agreeing with itself is not evidence the catalog's own digest is checked.
    `export_artifact` publishes the only digest on the surface, so its schema is exercised
    directly: a digest of the wrong length, the wrong alphabet, or the right shape buried in
    a longer string.
    """
    from anvilate.mcp import result_issues

    tool = {tool.name: tool for tool in tool_catalog()}["export_artifact"]
    good = "a" * 64

    def result(digest: str) -> dict:
        return {"format": "evidence_bundle", "bundle": {}, "sha256": digest}

    assert result_issues(tool, result(good)) == []
    for bad in ("deadbeef", "A" * 64, "g" * 64, f"sha256:{good}"):
        issues = result_issues(tool, result(bad))
        assert any("must match" in issue for issue in issues), (bad, issues)


def test_the_tiers_argument_is_held_to_the_enum_its_own_schema_declares():
    """`run_validation.tiers` is the one place the surface puts a constraint inside `items`.

    Until the element check existed a bad tier reached the spec parser, which reported it as
    `spec.acceptance.tiers.0` — sending a client to look at its *document* for a problem in
    a different argument. And `T3_fea` was accepted outright: the schema names three tiers
    because the fourth is task-dispatched, which is the split the whole module is built on.
    """
    document = _spec_document()
    for tiers, expected in (
        (["not_a_tier"], "run_validation.tiers[0] must be one of"),
        (["T3_fea"], "run_validation.tiers[0] must be one of"),
        ([7], "run_validation.tiers[0] must be a JSON string"),
    ):
        error = _call("run_validation", {"spec": document, "tiers": tiers})["error"]
        assert error["code"] == -32602
        assert expected in error["message"], error["message"]
    accepted = _call("run_validation", {"spec": document, "tiers": ["T1_analytical"]})
    assert "error" not in accepted


# --- The check that lived in one transport ----------------------------------------------


@pytest.mark.parametrize(
    "not_an_object",
    [1.0, None, [], ["jsonrpc", "2.0"], "tools/list", True],
)
def test_a_request_that_is_not_an_object_is_answered_rather_than_dropped(not_an_object):
    """`handle_request` is documented as the one place every transport drives, and the
    "is this an object" check lived in the stdio loop instead — so the guarantee held for
    exactly the caller that had written it out.

    The two failures were different and both silent from the client's side. A list or a
    string reached `"id" not in request`, which is a membership test that happens to be
    True for both, so the message returned `None` and a client waiting on it waited
    forever. A number or `None` raised `TypeError` out of the handler.

    JSON-RPC 2.0 §5: an Invalid Request is `-32600` with `"id": null`. There is no `id`
    to recover from these values, so the response cannot carry a request identifier.
    """
    response = handle_request(not_an_object)
    assert response is not None, "a message that is not a request object was dropped"
    assert response["error"]["code"] == -32600
    assert response["id"] is None
    assert response["jsonrpc"] == "2.0"


def test_the_stdio_loop_and_the_handler_agree_on_a_non_object():
    """The parity the move was for, asserted rather than assumed.

    Before it, the loop answered `-32600` and a direct call did not — two transports, two
    behaviours, one documented contract. This fails if the check moves back into a caller.
    """
    responses = _serve(
        json.dumps([1, 2, 3]),
        json.dumps({"jsonrpc": "2.0", "id": 9, "method": "tools/list"}),
    )
    assert responses[0] == handle_request([1, 2, 3])
    assert responses[0]["error"]["code"] == -32600
    # And the loop still serves the message after it, which is the reason it catches at all.
    assert responses[1]["id"] == 9


_MALFORMED_MESSAGES = {
    "a message that is not an object": [1, 2, 3],
    "a message with no method": {"jsonrpc": "2.0", "id": 1},
    "a method that is not a string": {"jsonrpc": "2.0", "id": 1, "method": 7},
    "params that are not an object": {
        "jsonrpc": "2.0",
        "id": 1,
        "method": "tools/call",
        "params": [],
    },
    "a call naming no tool": {"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": {}},
    "arguments that are not an object": {
        "jsonrpc": "2.0",
        "id": 1,
        "method": "tools/call",
        "params": {"name": "run_validation", "arguments": 5},
    },
    "a spec that is a string": {
        "jsonrpc": "2.0",
        "id": 1,
        "method": "tools/call",
        "params": {"name": "run_validation", "arguments": {"spec": "text"}},
    },
    "a spec that is null": {
        "jsonrpc": "2.0",
        "id": 1,
        "method": "tools/call",
        "params": {"name": "run_validation", "arguments": {"spec": None}},
    },
}


@pytest.mark.parametrize("label", sorted(_MALFORMED_MESSAGES))
def test_a_malformed_message_is_answered_with_an_error_not_an_exception(label):
    """The MCP surface is the one other software drives, so a crash here takes a server down
    rather than printing a traceback somebody reads.

    Six of these eight were already clean JSON-RPC errors. The two that were not are the two
    where a declared `$ref` property arrived as something other than an object: the checker
    treats a `$ref` as "resolved by the operation", and the operation resolved it by calling
    `dict()` on it — so `{"spec": "text"}` answered with `dict()`'s own message raised out of
    the server, and `{"spec": null}` with a TypeError.
    """
    reply = handle_request(_MALFORMED_MESSAGES[label])
    assert reply is not None, f"{label}: no reply at all"
    assert "error" in reply, f"{label}: {reply}"
    assert reply["error"]["code"] in (-32600, -32601, -32602), reply["error"]


def test_a_ref_property_must_be_an_object():
    """The general half: every `$ref` in this surface names a published schema, and every
    published schema describes an object. The message says so rather than leaking the
    resolver's own failure."""
    reply = handle_request(
        {
            "jsonrpc": "2.0",
            "id": 1,
            "method": "tools/call",
            "params": {"name": "run_validation", "arguments": {"spec": 7}},
        }
    )
    assert reply["error"]["code"] == -32602
    assert "must be a JSON object" in json.dumps(reply["error"])


def test_every_tool_argument_states_its_type_inline():
    """A model writes a call from the schema it can read, and a URN `$ref` is not one.

    Measured 2026-10-09 through Claude Code 2.1: `spec`, declared as a bare `$ref`, was sent
    as a JSON string in all 16 runs and refused every time, while `compile_spec.document`,
    `"type": "object"` inline, arrived as an object every time. No agent completed a task.
    """
    untyped = [
        f"{tool['name']}.{name}"
        for tool in (definition.to_wire() for definition in tool_catalog())
        for name, schema in tool["inputSchema"]["properties"].items()
        if "type" not in schema
    ]
    assert untyped == []


@pytest.mark.parametrize("operation", ["build_part", "run_validation", "run_fea_validation"])
def test_an_object_sent_as_its_json_string_is_told_so(operation):
    """The refusal names the mistake an agent actually made, not just the type it got."""
    encoded = json.dumps({"name": "padeye"})
    reply = handle_request(
        {
            "jsonrpc": "2.0",
            "id": 1,
            "method": "tools/call",
            "params": {"name": operation, "arguments": {"spec": encoded}},
        }
    )
    assert reply["error"]["code"] == -32602
    message = reply["error"]["message"]
    assert f"{operation}.spec must be a JSON object; got a string holding one" in message
    assert "not its JSON encoding" in message
    # A string that is not JSON at all keeps the plain answer, rather than a hint that is
    # false about it.
    plain = handle_request(
        {
            "jsonrpc": "2.0",
            "id": 1,
            "method": "tools/call",
            "params": {"name": operation, "arguments": {"spec": "padeye"}},
        }
    )
    assert plain["error"]["message"] == f"{operation}.spec must be a JSON object; got str"


def test_a_handle_survives_the_server_that_made_it(tmp_path):
    """The scenario the requirement states, and the whole justification for handles: a client
    that reconnects — to a *different* instance — loses nothing.

    Two separate `python -m anvilate.mcp` subprocesses, sharing only the store directory. The
    first screens a document and answers with a handle; the second, which has never seen that
    document, reads the card back. Nothing is remembered between them; the handle names the
    bytes.
    """
    import json
    import subprocess
    import sys
    from pathlib import Path

    source = Path(__file__).resolve().parent.parent / "src"
    environment = {
        "PYTHONPATH": str(source),
        "PATH": "/usr/bin:/bin",
        "ANVILATE_SUBJECT_STORE": str(tmp_path / "subjects"),
    }

    def serve(request: dict) -> dict:
        completed = subprocess.run(  # noqa: S603 - our own module, fixed argv, no shell
            [sys.executable, "-m", "anvilate.mcp"],
            input=json.dumps(request) + "\n",
            capture_output=True,
            text=True,
            env=environment,
            timeout=120,
            check=True,
        )
        return json.loads(completed.stdout.splitlines()[0])

    screened = serve(
        {
            "jsonrpc": "2.0",
            "id": 1,
            "method": "tools/call",
            "params": {"name": "run_validation", "arguments": {"spec": _spec_document()}},
        }
    )["result"]["structuredContent"]

    read = serve(
        {
            "jsonrpc": "2.0",
            "id": 2,
            "method": "tools/call",
            "params": {
                "name": "read_scorecard",
                "arguments": {"subject": screened["subject"]},
            },
        }
    )["result"]["structuredContent"]

    assert read["scorecard"] == screened["scorecard"]

    # And an instance pointed at a *different* store refuses it rather than answering with
    # something else — a handle resolves in one place or in none.
    environment["ANVILATE_SUBJECT_STORE"] = str(tmp_path / "elsewhere")
    elsewhere = serve(
        {
            "jsonrpc": "2.0",
            "id": 3,
            "method": "tools/call",
            "params": {
                "name": "read_scorecard",
                "arguments": {"subject": screened["subject"]},
            },
        }
    )
    assert elsewhere["error"]["code"] == -32602
    assert "not in the subject store" in elsewhere["error"]["message"]


def _scorecard_handle() -> str:
    """A scorecard published by the server, named the way a client would name it."""
    return _call("run_validation", {"spec": _spec_document()})["result"]["structuredContent"][
        "subject"
    ]


def test_export_artifact_returns_the_bundle_and_names_no_path(tmp_path):
    """The ruling `export-over-mcp` made, checked as behaviour rather than as a schema.

    Three claims, and the third is the one worth a test: the tool answers with a bundle, the
    digest names that bundle's own bytes, and **nothing is written**. The last is checked by
    handing the call a directory that was empty and asserting it still is — a handler that
    grew a `destination` back, or that helpfully saved a copy somewhere, fails here even if
    the published schema still says it does not.
    """
    from anvilate.attestation import canonical_json, sha256_hex

    # Snapshotted *after* the handle exists, so the store's own entry — which `anvilate.store`
    # declares and this tool does not add to — is not counted as a write by the export.
    handle = _scorecard_handle()
    before = sorted(tmp_path.rglob("*"))
    structured = _call("export_artifact", {"subject": handle, "format": "evidence_bundle"})[
        "result"
    ]["structuredContent"]

    assert structured["format"] == "evidence_bundle"
    assert structured["bundle"]["disclaimer"], "the screening label is what the watermark is"
    assert structured["sha256"] == sha256_hex(canonical_json(structured["bundle"]).encode("utf-8"))
    assert sorted(tmp_path.rglob("*")) == before


def test_the_export_digest_is_stable_across_calls():
    """Content addressing means two calls for the same card agree, and this says so.

    Cheap, and it would have caught the plausible mistake: digesting `json.dumps` of the
    document rather than its canonical form, which is stable within a process and not
    across one whose dict ordering differs.
    """
    handle = _scorecard_handle()
    first = _call("export_artifact", {"subject": handle, "format": "evidence_bundle"})["result"]
    second = _call("export_artifact", {"subject": handle, "format": "evidence_bundle"})["result"]
    assert first["structuredContent"] == second["structuredContent"]


def test_export_artifact_refuses_a_handle_to_the_wrong_kind_of_document():
    """A geometry handle is not a scorecard handle, and the store says so by name.

    `build_part` and `run_validation` both hand back a handle and they are not
    interchangeable (`compile_spec`'s design-spec handle was the first case of this). Without
    the `kind` check this would resolve a built part, hand it to `Scorecard.model_validate`,
    and report a pydantic failure three layers down about fields the caller never mentioned.
    """
    pytest.importorskip("build123d")
    built_handle = _call("build_part", {"spec": _base_plate_document()})["result"][
        "structuredContent"
    ]["subject"]
    error = _call("export_artifact", {"subject": built_handle, "format": "evidence_bundle"})[
        "error"
    ]
    assert error["code"] == -32602
    assert "names a 'built-geometry'" in error["message"]
    assert "'screening' was asked for" in error["message"]


@pytest.mark.parametrize(
    ("operation", "arguments", "producer", "held"),
    [
        ("read_scorecard", {}, "run_validation", "built-geometry"),
        ("export_artifact", {"format": "evidence_bundle"}, "run_validation", "built-geometry"),
        ("render_viewport", {"view": "iso"}, "build_part", "screening"),
        ("measure_geometry", {"query": "volume"}, "build_part", "screening"),
    ],
)
def test_a_handle_of_the_wrong_kind_names_the_operation_that_publishes_the_right_one(
    operation, arguments, producer, held
):
    """The two kind names alone were where agents stopped (measured 2026-10-09): holding
    compile_spec's handle, nothing in the refusal said which call returns the one wanted.
    That tool is gone; each operation is now handed the other producer's handle."""
    if held == "built-geometry":
        pytest.importorskip("build123d")
        handle = _call("build_part", {"spec": _base_plate_document()})["result"][
            "structuredContent"
        ]["subject"]
    else:
        handle = _scorecard_handle()
    error = _call(operation, {"subject": handle, **arguments})["error"]
    assert f"names a '{held}'" in error["message"]
    assert f"is the `subject` that {producer} returns" in error["message"]


def test_export_artifact_goes_through_the_symbol_it_names(monkeypatch):
    """`backing` resolving is not evidence the handler goes anywhere near it.

    The same trap `run_validation` fell into: it named `anvilate.bundle` while it was
    unwired and went on resolving after being dispatched somewhere else. This tool names
    `BundleSections` and the call has to raise through it. It is a separate test from the
    parametrized one above because that helper sends a single argument and this tool takes
    a handle it cannot invent.

    Read off the response, for the reason the parametrized version says: nothing escapes
    `handle_request` any more, because an escaping exception ended the stdio read loop.
    """

    class _Reached(Exception):
        pass

    def _raise(*_args, **_kwargs):
        raise _Reached

    import anvilate.bundle

    tool = {tool.name: tool for tool in tool_catalog()}["export_artifact"]
    assert tool.backing == "anvilate.bundle:BundleSections"
    handle = _scorecard_handle()
    monkeypatch.setattr(anvilate.bundle, "BundleSections", _raise)
    reply = _call("export_artifact", {"subject": handle, "format": "evidence_bundle"})
    assert "result" not in reply
    assert reply["error"]["code"] == -32603, reply["error"]
    # Not the record-unreadable refusal this handler raises for a record it cannot parse:
    # that one is INVALID_PARAMS, and confusing the two would let this pass on the wrong path.
    assert "_Reached" in reply["error"]["message"], reply["error"]["message"]


def test_the_handle_run_validation_publishes_names_the_spec_and_the_card_together():
    """The shape of the record, and why it is a pair rather than a card.

    `artifact-export` asks the evidence bundle to carry the spec beside the scorecard, for a
    reviewer holding only the bundle. At the shell the spec is in hand; over MCP the only
    thing `export_artifact` receives is a handle, so the handle has to name both.

    The alternative — an optional second `spec` subject on the export call — was rejected
    because it makes a bundle reproducible or not depending on how a client happened to be
    written, and a bundle that is *sometimes* reproducible is one a reviewer cannot rely on.
    This asserts the property that choice buys: there is no call sequence that produces the
    lesser bundle, because the screen that computed the verdicts published the document they
    were computed from.
    """
    from anvilate.store import subject_store

    handle = _scorecard_handle()
    record = subject_store().resolve(handle, kind="screening")
    assert set(record) == {"spec", "scorecard"}
    # Every field the caller sent survives into the record with its value. Written this way
    # rather than as one equality because the stored spec is the *parsed* document and
    # carries defaults the caller never sent — comparing the whole thing would assert the
    # defaults rather than the fidelity, and would move every time one of them changed.
    sent = _spec_document()
    assert sent, "the fixture sends nothing, so this compares two empty things"
    for field, value in sent.items():
        assert record["spec"][field] == value, (
            f"{field} was sent as {value!r} and stored as {record['spec'][field]!r}"
        )

    bundle = _call("export_artifact", {"subject": handle, "format": "evidence_bundle"})["result"][
        "structuredContent"
    ]["bundle"]
    assert bundle["spec"] == record["spec"]
    assert bundle["scorecard"] == record["scorecard"]


def test_a_handle_of_the_older_shape_is_refused_with_what_changed():
    """A handle published before the record became a pair, and what its holder is told.

    Nothing in the store evicts anything, so a handle written by an earlier build is still
    on disk and still resolves — as a `scorecard`, which is no longer what either tool that
    reads a screening result asks for. The store's own message says the kinds disagree and
    says nothing about why, and that message is the *only* thing that client receives.

    So the reason is added, and it is added in one place: both tools go through `_screening`,
    so neither can grow its own account of what happened.
    """
    from anvilate.store import subject_store

    stale = subject_store().publish("scorecard", {"entries": [], "status": "pass"})
    for tool, arguments in (
        ("read_scorecard", {"subject": stale}),
        ("export_artifact", {"subject": stale, "format": "evidence_bundle"}),
    ):
        error = _call(tool, arguments)["error"]
        assert error["code"] == -32602, tool
        assert "names a 'scorecard', and a 'screening' was asked for" in error["message"], tool
        assert "run_validation again" in error["message"], tool


def test_the_page_names_the_store_location_a_reader_is_told_to_delete():
    """`docs/mcp-tool-contracts.md` tells a reader to delete the subject store to clear the
    designs it holds. That is only an instruction if the page says where it is.

    The three-way resolution is `store.subject_store_root`, and the page's table is held
    against it here — a default that moves and a page that does not is a reader deleting
    somebody else's directory, or nothing at all.
    """
    import os
    import pathlib
    import re

    from anvilate.store import subject_store_root

    docs = pathlib.Path(__file__).resolve().parents[1] / "docs"
    page = (docs / "mcp-tool-contracts.md").read_text(encoding="utf-8")
    quoted = re.search(r"\| else \| `([^`]+)` \|", page)
    assert quoted is not None, "the store-location table on the page has moved"

    environment = dict(os.environ)
    for name in ("ANVILATE_SUBJECT_STORE", "ANVILATE_DATA_HOME"):
        os.environ.pop(name, None)
    try:
        default = subject_store_root()
        assert quoted.group(1) == "~/.cache/anvilate/datasets/subjects", quoted.group(1)
        assert default == pathlib.Path.home() / ".cache/anvilate/datasets/subjects", default
        # And each override the table names actually overrides.
        os.environ["ANVILATE_DATA_HOME"] = "/tmp/anvilate-probe"
        assert subject_store_root() == pathlib.Path("/tmp/anvilate-probe/subjects")
        os.environ["ANVILATE_SUBJECT_STORE"] = "/tmp/anvilate-probe-direct"
        assert subject_store_root() == pathlib.Path("/tmp/anvilate-probe-direct")
    finally:
        os.environ.clear()
        os.environ.update(environment)

    assert "$ANVILATE_SUBJECT_STORE" in page and "$ANVILATE_DATA_HOME" in page
    assert "subject_store_root" in page, (
        "the page no longer offers the one-liner that asks, so a reader with a customised "
        "cache has to reconstruct the path from the table"
    )


def test_a_record_this_build_cannot_read_is_refused_and_the_server_stays_up(monkeypatch, tmp_path):
    """A store entry that resolves and does not validate took the whole server down.

    `store.resolve` guards the read and the JSON parse, and `_export_artifact` then rebuilt
    the models from what came back — outside any guard. Pydantic's `ValidationError` is not
    `_InvalidArguments` and the dispatch caught nothing else, so it left `handle_request`
    entirely, ended `serve_stdio`'s `for line in source`, and **stopped the server**: the
    request that raised got no reply, and every message queued behind it was lost, so a client
    reading one response per request waits forever.

    Reachable without anything hostile. `run_validation` writes these records, and the store
    is a directory on disk that outlives a release — an entry an older version published, or
    one something outside this library wrote, is the shape that arrives.
    """
    import json as _json

    monkeypatch.setenv("ANVILATE_DATA_HOME", str(tmp_path))
    from anvilate.store import SubjectStore, subject_store_root

    store = SubjectStore(subject_store_root())
    handle = store.publish("screening", {"scorecard": {"entries": [{"name": "x"}]}, "spec": {}})

    call = {
        "jsonrpc": "2.0",
        "id": 1,
        "method": "tools/call",
        "params": {
            "name": "export_artifact",
            "arguments": {"subject": handle, "format": "evidence_bundle"},
        },
    }
    # Both tools that read a screening record, because the check is in `_screening` — the one
    # reader they share so they cannot come to differ about what a handle is allowed to be.
    # `read_scorecard` was the worse of the two: it returned the stored document verbatim, so
    # instead of crashing it served a *successful* result, `isError` false, carrying three
    # violations of the versioned scorecard contract its own outputSchema `$ref`s. A client
    # that validates against the published schema rejects that payload without knowing whether
    # the server or its own pin is wrong.
    for arguments in (
        {"subject": handle},
        {"subject": handle, "format": "evidence_bundle"},
    ):
        tool = "read_scorecard" if "format" not in arguments else "export_artifact"
        answer = handle_request(
            {
                "jsonrpc": "2.0",
                "id": 1,
                "method": "tools/call",
                "params": {"name": tool, "arguments": arguments},
            }
        )
        assert "result" not in answer, f"{tool} answered with a result for a record it cannot read"
        # INVALID_PARAMS, not INTERNAL_ERROR: the handle is the thing that is wrong, and the
        # last-resort guard reporting a defect in anvilate would send the client to the wrong
        # place. The remedy has to be actionable, so it names what to do about it.
        assert answer["error"]["code"] == -32602, answer["error"]
        assert "cannot read" in answer["error"]["message"], answer["error"]["message"]
        assert "run_validation again" in answer["error"]["message"], answer["error"]["message"]

    # And the loop keeps reading: the request behind it is answered.
    stream = io.StringIO(
        _json.dumps(call)
        + "\n"
        + _json.dumps({"jsonrpc": "2.0", "id": 2, "method": "tools/list"})
        + "\n"
    )
    sink = io.StringIO()
    serve_stdio(stream, sink)
    answered = [_json.loads(line) for line in sink.getvalue().strip().splitlines()]
    assert [reply.get("id") for reply in answered] == [1, 2], (
        "the queued request got no answer; an exception ended the read loop"
    )
    assert "tools" in answered[1]["result"]


def test_nothing_a_handler_raises_can_end_the_read_loop(monkeypatch):
    """The structural half, independent of any one handler's bug.

    `serve_stdio`'s docstring rules this out already — "a stream is not a session: one client
    sending rubbish must not take the server down for the message after it" — and the
    reasoning was written about the JSON parse error, which was the only failure it covered.
    An exception out of a handler is strictly worse than rubbish JSON: rubbish gets an answer
    and the loop continues, while this got no answer and the loop stopped.

    The guard is in `handle_request` rather than in the loop, for the reason the
    is-this-an-object check is: that function is documented as the one place every transport
    drives, so a guard in one caller is one the next transport does not get.
    """
    import json as _json

    import anvilate.mcp as mcp

    class _Unforeseen(Exception):
        pass

    def _explode(_arguments):
        raise _Unforeseen("something nobody wrote a branch for")

    monkeypatch.setitem(mcp._DISPATCH, "run_validation", _explode)

    call = {
        "jsonrpc": "2.0",
        "id": 1,
        "method": "tools/call",
        "params": {"name": "run_validation", "arguments": {"spec": _spec_document()}},
    }
    reply = handle_request(call)
    assert "result" not in reply, "a handler that raised must never report a result"
    assert reply["error"]["code"] == -32603, reply["error"]
    message = reply["error"]["message"]
    # Diagnosable: a guard that hid which exception fired would trade a dead server for an
    # undebuggable one, and every firing of it is a defect in this package.
    assert "_Unforeseen" in message and "something nobody wrote a branch for" in message
    assert "defect in anvilate" in message
    assert "did not complete" in message, "it must not read as though the call succeeded"

    stream = io.StringIO(
        _json.dumps(call)
        + "\n"
        + _json.dumps({"jsonrpc": "2.0", "id": 2, "method": "tools/list"})
        + "\n"
    )
    sink = io.StringIO()
    serve_stdio(stream, sink)
    answered = [_json.loads(line) for line in sink.getvalue().strip().splitlines()]
    assert [reply.get("id") for reply in answered] == [1, 2]


def test_no_dispatched_tool_can_serve_a_payload_its_published_contract_rejects(
    monkeypatch, tmp_path
):
    """The claim the `$ref` makes, held against a store this build did not write.

    `read_scorecard` publishes its result as one `$ref` to the versioned scorecard contract,
    and returned `record["scorecard"]` verbatim — so a card an older release stored crossed as
    a successful result with three violations of that document. `result_issues` cannot catch it
    by design: it stops at the envelope, which is a deliberate, documented boundary. The
    happy-path test above resolves the references, but only over records this build just wrote,
    and those conform by construction.

    So the adversarial record goes through the same resolved-reference validator. Either the
    tool refuses it or the payload conforms; serving a non-conforming payload under a published
    contract is the third option, and it is the one that was happening.
    """
    jsonschema = pytest.importorskip("jsonschema")
    monkeypatch.setenv("ANVILATE_DATA_HOME", str(tmp_path))
    from anvilate.store import SubjectStore, subject_store_root

    store = SubjectStore(subject_store_root())
    stale = store.publish("screening", {"scorecard": {"entries": [{"name": "x"}]}, "spec": {}})

    registry = _released_registry()
    for tool_name in _dispatched_tool_names():
        tool = {tool.name: tool for tool in tool_catalog()}[tool_name]
        if tool.subject is None:
            continue
        arguments = {"subject": stale}
        if tool_name == "export_artifact":
            arguments["format"] = "evidence_bundle"
        answer = _call(tool_name, arguments)
        if "error" in answer:
            continue  # refused, which is the other acceptable answer
        validator = jsonschema.Draft202012Validator(tool.output_schema, registry=registry)
        errors = [
            f"{list(error.absolute_path)}: {error.message}"
            for error in validator.iter_errors(answer["result"]["structuredContent"])
        ]
        assert not errors, (
            f"{tool_name} served a result its own published outputSchema rejects: {errors}"
        )


def test_a_result_that_is_not_an_object_is_a_complaint_and_not_a_traceback():
    """`result_issues` exists to say what is wrong with a document, and crashed on one.

    Handed a string it answered `'str' object has no attribute 'items'` from inside its own
    loop — Python's sentence about this module's internals, from the function whose entire
    product is a list of complaints. "It is not an object" is the first thing that can be
    wrong with a document, and it is the one thing this could not say.

    Both directions, because `_object_issues` is shared: the argument check on the way in and
    the result check on the way out are the same function, and a constraint taught to one has
    always been understood by the other.
    """
    from anvilate.mcp import _argument_issues, result_issues, tool_catalog

    tool = {tool.name: tool for tool in tool_catalog()}["run_validation"]
    for shape in ("a string", [], 3, None):
        assert result_issues(tool, shape) == [
            f"{tool.name} is a JSON object; got {type(shape).__name__}"
        ], shape
        assert _argument_issues(tool, shape) == [
            f"{tool.name} is a JSON object; got {type(shape).__name__}"
        ], shape

    # The control: a real object is still held to its schema rather than waved through.
    assert f"{tool.name} requires 'scorecard'" in result_issues(tool, {})
    envelope = {"scorecard": {}, "subject": "sha256:" + "a" * 64, "next": {}, "journey": {}}
    assert result_issues(tool, envelope) == []


def test_a_line_nested_past_the_parser_is_a_parse_error_and_the_loop_goes_on():
    """One line of `[[[[...` a hundred thousand deep raised RecursionError out of the parse,
    ahead of any handler, so the guard around `handle_request` never saw it: the server died
    and the request queued behind it got nothing."""
    import json as _json

    stream = io.StringIO(
        "[" * 100_000
        + "]" * 100_000
        + "\n"
        + _json.dumps({"jsonrpc": "2.0", "id": 2, "method": "tools/list"})
        + "\n"
    )
    sink = io.StringIO()
    serve_stdio(stream, sink)
    first, second = (_json.loads(line) for line in sink.getvalue().strip().splitlines())
    assert first["error"]["code"] == -32700 and "nests deeper" in first["error"]["message"]
    assert second["id"] == 2 and "tools" in second["result"]


def test_a_document_declaring_a_key_twice_is_refused_over_mcp_as_at_the_shell():
    """`json.loads` keeps the last of two equal names, so `compile_spec` screened a document
    declaring `constraints` twice against the second copy while `anvilate check` refused
    the same file naming both lines. The reader refuses it before any tool sees it."""
    import json as _json

    document = _json.dumps({"name": "x", "constraints": {}})
    twice = document.replace('"constraints"', '"constraints": {"a": 1}, "constraints"', 1)
    request = (
        '{"jsonrpc": "2.0", "id": 3, "method": "tools/call", "params": '
        '{"name": "run_validation", "arguments": {"spec": ' + twice + "}}}"
    )
    stream = io.StringIO(
        request + "\n" + _json.dumps({"jsonrpc": "2.0", "id": 4, "method": "tools/list"}) + "\n"
    )
    sink = io.StringIO()
    serve_stdio(stream, sink)
    first, second = (_json.loads(line) for line in sink.getvalue().strip().splitlines())
    assert first["error"]["code"] == -32700
    assert "'constraints' is declared twice" in first["error"]["message"]
    assert second["id"] == 4 and "tools" in second["result"]


@pytest.mark.parametrize("method", [None, 1, True, [], {}, ["tools/list"]])
def test_invalid_method_types_are_invalid_requests_and_do_not_stop_stdio(method):
    message = {"jsonrpc": "2.0", "id": 41, "method": method}
    response = handle_request(message)
    assert response["error"]["code"] == -32600
    assert response["id"] is None
    replies = _serve(
        json.dumps(message),
        json.dumps({"jsonrpc": "2.0", "method": "notifications/initialized"}),
        json.dumps({"jsonrpc": "2.0", "id": 42, "method": "tools/list"}),
    )
    assert len(replies) == 2
    assert replies[0] == response
    assert replies[1]["id"] == 42 and "result" in replies[1]


@pytest.mark.parametrize(
    "request_id", [True, False, [], {}, None, 1.0, 1.5, float("nan"), float("inf")]
)
def test_invalid_request_ids_are_not_echoed(request_id):
    response = handle_request({"jsonrpc": "2.0", "id": request_id, "method": "tools/list"})
    assert response["error"]["code"] == -32600
    assert response["id"] is None
    json.dumps(response, allow_nan=False)


@pytest.mark.parametrize("request_id", ["", "client-42", 0, 42])
def test_mcp_request_ids_round_trip_without_coercion(request_id):
    response = handle_request({"jsonrpc": "2.0", "id": request_id, "method": "tools/list"})
    assert response["id"] == request_id
    assert type(response["id"]) is type(request_id)
    assert "result" in response


@pytest.mark.parametrize("params", [None, True, 7, "invalid", []])
def test_non_object_params_are_invalid_mcp_request_objects(params):
    for identified in (True, False):
        message = {"jsonrpc": "2.0", "method": "tools/list", "params": params}
        if identified:
            message["id"] = 1
        response = handle_request(message)
        assert response["error"]["code"] == -32600
        assert response["id"] is None


def test_json_rpc_invalid_request_example_is_answered_without_an_id():
    # JSON-RPC 2.0 section 7: malformed objects are not notifications.
    response = handle_request({"jsonrpc": "2.0", "method": 1, "params": "bar"})
    assert response["error"]["code"] == -32600
    assert response["id"] is None


@pytest.mark.parametrize("method", ["initialize", "tools/list"])
def test_successful_protocol_responses_declare_their_result_type(method):
    response = handle_request({"jsonrpc": "2.0", "id": 1, "method": method})
    assert response["result"]["resultType"] == "complete"


def test_a_client_that_stops_reading_ends_the_server_quietly(tmp_path):
    """A client that closes the server's stdout has gone, like one that closes stdin. The
    server printed a BrokenPipeError traceback into the client's log and exited 120; it now
    ends the way end of input does. The read end is closed before the server starts, so its
    first response meets a closed pipe rather than racing a reader."""
    import os
    import subprocess
    import sys
    from pathlib import Path

    request = {
        "jsonrpc": "2.0",
        "id": 1,
        "method": "initialize",
        "params": {
            "protocolVersion": "2025-06-18",
            "capabilities": {},
            "clientInfo": {"name": "early-exit", "version": "0"},
        },
    }
    read_end, write_end = os.pipe()
    os.close(read_end)
    try:
        completed = subprocess.run(  # noqa: S603 - our own module, fixed argv, no shell
            [sys.executable, "-m", "anvilate.mcp"],
            input=(json.dumps(request) + "\n").encode(),
            stdout=write_end,
            stderr=subprocess.PIPE,
            env={
                "PYTHONPATH": str(Path(__file__).resolve().parent.parent / "src"),
                "PATH": "/usr/bin:/bin",
                "ANVILATE_SUBJECT_STORE": str(tmp_path / "subjects"),
            },
            timeout=120,
            check=False,
        )
    finally:
        os.close(write_end)
    assert completed.returncode == 0, completed.stderr.decode()
    assert completed.stderr == b""


def test_initialize_names_the_server_version_and_ping_is_answered():
    """Found by the official conformance suite (v0.1.16, over a loopback HTTP shim, since it
    cannot drive stdio yet): `serverInfo` had no `version`, which an Implementation
    requires, so the handshake failed before any other check ran; and `ping`, which a
    receiver MUST answer with an empty result, was "unknown method"."""
    from importlib.metadata import version

    from anvilate.mcp import handle_request

    init = handle_request(
        {
            "jsonrpc": "2.0",
            "id": 1,
            "method": "initialize",
            "params": {
                "protocolVersion": "2026-07-28",
                "capabilities": {},
                "clientInfo": {"name": "t", "version": "1"},
            },
        }
    )
    assert init["result"]["serverInfo"]["version"] == version("anvilate")
    pong = handle_request({"jsonrpc": "2.0", "id": "p", "method": "ping"})
    assert pong == {"jsonrpc": "2.0", "id": "p", "result": {"resultType": "complete"}}


def test_the_server_answers_in_the_revision_the_client_asked_for():
    """Claude Code 2.1 asks for 2025-11-25 and refused to connect, "Server's protocol version
    is not supported: 2026-07-28", while the server answered with its own revision whatever
    the client named. The README's own setup line did not work."""
    import io

    from anvilate.mcp import PROTOCOL_REVISION, SUPPORTED_PROTOCOL_REVISIONS, serve_stdio

    def session(revision):
        lines = [
            {
                "jsonrpc": "2.0",
                "id": 0,
                "method": "initialize",
                "params": {
                    "protocolVersion": revision,
                    "capabilities": {},
                    "clientInfo": {"name": "claude-code", "version": "2.1.250"},
                },
            },
            {"jsonrpc": "2.0", "method": "notifications/initialized"},
            {"jsonrpc": "2.0", "id": 1, "method": "ping"},
            {"jsonrpc": "2.0", "id": 2, "method": "tools/list"},
        ]
        out = io.StringIO()
        serve_stdio(io.StringIO("".join(json.dumps(m) + "\n" for m in lines)), out)
        return [json.loads(line) for line in out.getvalue().splitlines()]

    for revision in SUPPORTED_PROTOCOL_REVISIONS:
        init, pong, listed = session(revision)
        assert init["result"]["protocolVersion"] == revision
        newest = revision == PROTOCOL_REVISION
        for reply in (init, pong, listed):
            assert ("resultType" in reply["result"]) is newest, (revision, reply["id"])
        assert listed["result"]["tools"] and init["result"]["instructions"]
    # A revision the server does not know is answered with the newest it does.
    init, *_ = session("1999-01-01")
    assert init["result"]["protocolVersion"] == PROTOCOL_REVISION


def test_every_tool_schema_compiles_offline_from_its_own_definition():
    """headless-automation: the MCP server is local software. Every `$ref` in a tool's
    input or output schema resolves to a schema embedded in that definition; they used to
    point at https://anvilate.dev/..., a domain that does not exist, and no validating
    client (the official conformance suite's included) could compile one."""
    referencing = pytest.importorskip("referencing")
    from referencing.jsonschema import DRAFT202012

    from anvilate.mcp import wire_definitions

    def refs(node):  # type: ignore[no-untyped-def]
        if isinstance(node, dict):
            if isinstance(node.get("$ref"), str):
                yield node["$ref"]
            for value in node.values():
                yield from refs(value)
        elif isinstance(node, list):
            for value in node:
                yield from refs(value)

    for tool in wire_definitions():
        for label in ("inputSchema", "outputSchema"):
            if label not in tool:
                assert tool["name"] in _IMAGE_TOOLS
                continue
            schema = tool[label]
            # A registry holding nothing but this definition, its embedded `$id`s crawled.
            registry = (
                referencing.Registry()
                .with_resource("urn:test:tool", DRAFT202012.create_resource(schema))
                .crawl()
            )
            resolver = registry.resolver(base_uri="urn:test:tool")
            for ref in sorted(set(refs(schema))):
                assert not ref.startswith("http"), (tool["name"], label, ref)
                if ref.startswith("#"):
                    continue
                resolver.lookup(ref)  # raises Unresolvable for a reference nothing embeds


def _recursive_defs(schema: dict) -> list[str]:
    """The ``$defs`` entries of ``schema`` that reach themselves through ``#/$defs/`` refs."""
    import json
    import re

    defs = schema.get("$defs", {})
    edges = {
        name: set(re.findall(r'"\$ref": "#/\$defs/([^"]+)"', json.dumps(body)))
        for name, body in defs.items()
    }

    def reaches(start: str, goal: str, seen: set[str]) -> bool:
        for nxt in edges.get(start, ()):
            if nxt == goal or (nxt not in seen and reaches(nxt, goal, seen | {nxt})):
                return True
        return False

    return sorted(name for name in edges if reaches(name, name, {name}))


def test_no_embedded_schema_roots_on_a_recursive_def():
    """The node card's ``children`` referred to ``#/$defs/NodeCard`` from inside that same
    definition. Valid 2020-12 — and Ajv, which the TypeScript MCP SDK compiles every
    ``outputSchema`` with during ``tools/list``, overflowed its stack on it once embedded
    under its ``$id``: listing tools threw for every such client, and the weekly conformance
    job went red (``Maximum call stack size exceeded``). Recursion goes through ``#``, the
    model at the root (`contracts._root_inlined`)."""
    from anvilate.mcp import wire_definitions

    def resources(node):  # type: ignore[no-untyped-def]
        if isinstance(node, dict):
            if "$defs" in node:
                yield node
            for value in node.values():
                yield from resources(value)
        elif isinstance(node, list):
            for value in node:
                yield from resources(value)

    for tool in wire_definitions():
        for label in ("inputSchema", "outputSchema"):
            for resource in resources(tool.get(label, {})):
                # Recursion between `$defs` entries is fine (the design spec's budgets
                # compile); a root that is only a `$ref` into a recursive entry is not.
                root = str(resource.get("$ref", "")).removeprefix("#/$defs/")
                assert root not in _recursive_defs(resource), (
                    tool["name"],
                    label,
                    resource.get("$id"),
                    root,
                )


def test_the_recursion_detector_sees_the_shape_that_broke_tools_list():
    """The gate above against the released node card it was written for."""
    broken = _released("node-card-1.2.0.json")
    assert broken["$ref"] == "#/$defs/NodeCard"
    assert _recursive_defs(broken) == ["NodeCard"]
    fixed = _released("node-card-1.2.1.json")
    assert "$ref" not in fixed and _recursive_defs(fixed) == []
    assert fixed["properties"]["children"]["items"] == {"$ref": "#"}


def test_no_published_identifier_is_a_location():
    """Every schema `$id` is a URN, and so is every `$ref` between published schemas."""
    import json
    from pathlib import Path

    root = Path(__file__).resolve().parents[1] / "docs" / "api" / "schemas"
    current = [p for p in root.rglob("*.json") if "released" not in p.parts]
    assert len(current) >= 40, len(current)
    for path in current:
        text = path.read_text(encoding="utf-8")
        assert json.loads(text)["$id"].startswith("urn:anvilate:schema:"), path
        assert "anvilate.dev" not in text, path


def test_initialize_hands_the_agent_its_rules_and_the_live_catalogue():
    """The agent is Anvilate's language model. A real model given only the schema wrote a
    stated minimum safety factor into max_safety_factor, spelled ASTM-A36 "ASTM A36" and named
    no element; the instructions say what a request means and list identifiers that exist."""
    from anvilate.mcp import agent_instructions, handle_request
    from anvilate.screening import element_registry
    from anvilate.standards import default_standards_resolver

    init = handle_request(
        {"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {"capabilities": {}}}
    )
    text = init["result"]["instructions"]
    assert text == agent_instructions()
    assert "constraints.min_safety_factor" in text
    assert "max_safety_factor is an upper limit only" in text
    resolver = default_standards_resolver()
    for material in resolver.known_materials():
        assert material in text
    for tag, (model, _screen) in element_registry().items():
        required = [n for n, f in model.model_fields.items() if f.is_required()]
        assert f"- {tag}: " in text and all(f"{n}*" in text for n in required), tag


def test_what_a_client_keeps_of_the_instructions_is_enough_to_write_a_spec():
    """Claude Code keeps the first 2,048 characters of a server's instructions. The rules,
    every element type and every material id have to be inside them; the element lines after
    them were the part no agent saw. When this fails, shorten the rules or the head, rather
    than raise the limit: the limit is the client's, not this library's."""
    from anvilate.mcp import _AGENT_RULES, CLIENT_INSTRUCTIONS_LIMIT, agent_instructions
    from anvilate.screening import element_registry
    from anvilate.standards import default_standards_resolver

    kept = agent_instructions()[:CLIENT_INSTRUCTIONS_LIMIT]
    assert CLIENT_INSTRUCTIONS_LIMIT == 2048
    assert _AGENT_RULES in kept
    (elements,) = [line for line in kept.splitlines() if line.startswith("Parts: ")]
    assert elements.partition(": ")[2].split(", ") == sorted(element_registry())
    # Which of them draw, and what each takes, is one call away, and the kept part says so.
    # The names used to carry a star each where build_part draws them; twenty-six stars
    # left the material ids one character from the limit.
    said = " ".join(kept.split())
    assert "describe_part gives a part's fields and an example spec" in said
    needed = agent_instructions().index("\n\nDetail (")
    assert needed <= CLIENT_INSTRUCTIONS_LIMIT - 20, "no room left for the next element"
    (materials,) = [line for line in kept.splitlines() if line.startswith("Materials: ")]
    assert materials.removeprefix("Materials: ").split(", ") == list(
        default_standards_resolver().known_materials()
    )


def test_the_catalogue_names_every_rolled_section_a_member_may_reference():
    """`section: IPE 200` resolves to the published profile; an agent not told so computes
    the properties itself, which are the numbers easiest to get wrong from memory."""
    from anvilate.mcp import agent_instructions
    from anvilate.standards.profiles import default_profile_table

    (line,) = [x for x in agent_instructions().splitlines() if x.startswith("Rolled sections")]
    named = default_profile_table().designations()
    assert len(named) >= 40 and all(f" {name}," in line or f" {name};" in line for name in named)
    assert "anvilate fetch aisc-shapes --consent" in line


def test_the_catalogue_spells_out_every_closed_set_an_element_field_accepts():
    """`support*` alone leaves the agent to guess `simply_supported` against `simple`.

    The expected spellings come from the published element schemas, not from the
    annotation walk that writes the catalogue, so the two have to agree.
    """
    from anvilate.contracts import element_json_schemas
    from anvilate.mcp import agent_instructions

    lines = {
        line[2:].split(":", 1)[0]: line
        for line in agent_instructions().splitlines()
        if line.startswith("- ")
    }

    def enums(node, defs):
        if "$ref" in node:
            return enums(defs[node["$ref"].rsplit("/", 1)[1]], defs)
        if "enum" in node:
            return [str(v) for v in node["enum"]]
        if "const" in node:
            return [str(node["const"])]
        return [
            v for sub in node.get("anyOf", []) + node.get("allOf", []) for v in enums(sub, defs)
        ]

    found = 0
    for tag, schema in element_json_schemas().items():
        required = set(schema.get("required", ()))
        for name, node in schema["properties"].items():
            values = enums(node, schema.get("$defs", {}))
            if not values:
                continue
            found += 1
            star = "*" if name in required else ""
            assert f" {name}{star}={'|'.join(values)}" in lines[tag], (tag, name)
    assert found >= 6, found

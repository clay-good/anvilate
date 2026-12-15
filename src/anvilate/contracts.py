"""The Spec IR and the scorecard as standalone, versioned JSON Schema artifacts.

Anvilate's two load-bearing data contracts are the input — a
:class:`~anvilate.spec.DesignSpec` — and the output — a
:class:`~anvilate.scorecard.Scorecard`. Today they are Python classes, which means anything
outside Python has to trust a description of them. Published as JSON Schema 2020-12 they
become something a CAD add-in, a CI job, or an MCP client can validate against without
importing anvilate at all, and something a tool definition can point at rather than
paraphrase.

The schemas are **generated from the models**, never written by hand, because a hand-written
copy of a live model is a document that is wrong the first time somebody adds a field. The
generated artifacts are checked into ``docs/api/schemas/`` and held against the models by a
gate, in the same shape as this repository's other manifests: a model change that does not
regenerate them fails the build.

The gate has a second half, and it is the one that matters. A contract that changed without
its version moving is the failure this task exists to prevent — a client pinned to
``1.1.0`` would fetch a different document under the same name and have no way to know. So
the check is not "the artifact matches the model" but "the artifact matches the model **or**
the version moved", and the message says which.

``$id`` carries the version. Two schemas with different content and one ``$id`` is the
problem stated; two with the same content and different ``$id`` is merely a wasted release.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Literal

from ._cli_output import CLI_OUTPUT_SCHEMA_VERSION
from .geometry import (
    ConfirmedCylindricalMate,
    ConfirmedPlanarContact,
    ConfirmedPlanarGap,
    ConfirmedStepInterface,
    CylindricalMateEngagementCheck,
    CylindricalMateFitCheck,
    GeometryMeasurement,
    GeometrySummary,
    PlanarContactAreaCheck,
    PlanarGapClearanceCheck,
    StepInterfaceCandidates,
    ViewportImage,
)
from .refusal import RefusalError, Remedy
from .scorecard import Scorecard
from .spec import SCHEMA_VERSION, DesignSpec

__all__ = [
    "JSON_SCHEMA_DIALECT",
    "RELEASED_DIRECTORY",
    "freeze_release",
    "released_path",
    "ELEMENT_SCHEMA_INITIAL_VERSION",
    "ELEMENT_SCHEMA_VERSIONS",
    "element_schema_version",
    "SCORECARD_SCHEMA_VERSION",
    "BUNDLE_SCHEMA_VERSION",
    "GEOMETRY_SCHEMA_VERSION",
    "CONFIRMED_INTERFACE_SCHEMA_VERSION",
    "CONFIRMED_CONTACT_SCHEMA_VERSION",
    "CONFIRMED_CYLINDRICAL_MATE_SCHEMA_VERSION",
    "CONFIRMED_PLANAR_GAP_SCHEMA_VERSION",
    "PLANAR_CONTACT_AREA_CHECK_SCHEMA_VERSION",
    "PLANAR_GAP_CLEARANCE_CHECK_SCHEMA_VERSION",
    "CYLINDRICAL_MATE_ENGAGEMENT_CHECK_SCHEMA_VERSION",
    "CYLINDRICAL_MATE_FIT_CHECK_SCHEMA_VERSION",
    "INTERFACE_CANDIDATES_SCHEMA_VERSION",
    "MEASUREMENT_SCHEMA_VERSION",
    "PART_CATALOG_SCHEMA_VERSION",
    "CONTEXT_INVENTORY_SCHEMA_VERSION",
    "CAD_FACTS_SCHEMA_VERSION",
    "COMBINATION_SUMMARY_SCHEMA_VERSION",
    "PRODUCT_SUMMARY_SCHEMA_VERSION",
    "PRODUCT_DOCUMENT_SCHEMA_VERSION",
    "NODE_CARD_SCHEMA_VERSION",
    "INDUSTRY_PROFILE_SCHEMA_VERSION",
    "NEXT_STEPS_SCHEMA_VERSION",
    "JOURNEY_STATE_SCHEMA_VERSION",
    "PROFILE_LISTING_SCHEMA_VERSION",
    "STUDY_SUMMARY_SCHEMA_VERSION",
    "VIEWPORT_SCHEMA_VERSION",
    "bundle_json_schema",
    "geometry_json_schema",
    "confirmed_interface_json_schema",
    "confirmed_contact_json_schema",
    "confirmed_cylindrical_mate_json_schema",
    "confirmed_planar_gap_json_schema",
    "planar_contact_area_check_json_schema",
    "planar_gap_clearance_check_json_schema",
    "cylindrical_mate_engagement_check_json_schema",
    "cylindrical_mate_fit_check_json_schema",
    "interface_candidates_json_schema",
    "measurement_json_schema",
    "part_catalog_json_schema",
    "context_inventory_json_schema",
    "cad_facts_json_schema",
    "combination_summary_json_schema",
    "product_summary_json_schema",
    "product_document_json_schema",
    "node_card_json_schema",
    "industry_profile_json_schema",
    "next_steps_json_schema",
    "journey_state_json_schema",
    "profile_listing_json_schema",
    "study_summary_json_schema",
    "viewport_json_schema",
    "element_json_schemas",
    "SPEC_SCHEMA_VERSION",
    "MODULE_CONTRACT_VERSION",
    "module_contract_digest",
    "schema_artifacts",
    "schema_issues",
    "scorecard_json_schema",
    "spec_json_schema",
    "write_schemas",
]

# The dialect the MCP 2026-07-28 protocol expects for tool input and output schemas, which
# is the reason these artifacts exist in this form rather than as an ad-hoc dump.
JSON_SCHEMA_DIALECT = "https://json-schema.org/draft/2020-12/schema"

# A URN, not a URL. There is no domain behind these names and there will not be one:
# Anvilate is a local tool downloaded from its repository. An `https://` identifier invites
# a client to fetch it, and whoever registered that domain would answer; a URN names the
# document without saying where to get it, and every consumer here has it embedded.
_BASE_ID = "urn:anvilate:schema"

# Where a version's content is frozen once and never regenerated. See `freeze_release`.
RELEASED_DIRECTORY = "released"

# Every schema moved one minor version on 2026-10-08 when identifiers stopped being
# `https://anvilate.dev/...` URLs, a domain that never existed, and became URNs. A frozen
# version's content never changes, and the `$id` is content.

# The Spec IR carries its own version already — it is the number a spec file states in its
# `anvilate_spec` field — so the published artifact uses it rather than inventing a second
# one that could disagree.
SPEC_SCHEMA_VERSION = SCHEMA_VERSION

# The scorecard had no versioned contract before it had a published one. Bump this when the
# generated schema changes; the gate in tests/test_contracts.py refuses a changed schema
# under an unchanged version and says so by name.
SCORECARD_SCHEMA_VERSION = "1.17.0"

# The evidence bundle, which the `export_artifact` MCP tool serves and `anvilate export`
# prints. It had no contract at all: the tool published its entire output as
# `{"type": "object"}`, so the one thing it exists to hand a client was the one thing its
# schema said nothing about. Same rule as the two above — bump on a change to the generated
# document, and the gate refuses a changed schema under an unchanged version.
BUNDLE_SCHEMA_VERSION = "1.40.0"

# The kernel-independent geometry summary shared by CLI and MCP build results.
GEOMETRY_SCHEMA_VERSION = "1.6.0"

# Planar faces and through-hole patterns measured from imported mating STEP solids.
INTERFACE_CANDIDATES_SCHEMA_VERSION = "1.19.0"

# One measured candidate accepted by a named person as an InterfaceContract.
CONFIRMED_INTERFACE_SCHEMA_VERSION = "1.5.0"

# One measured planar contact accepted by a named person without an invented hole pattern.
CONFIRMED_CONTACT_SCHEMA_VERSION = "1.1.0"

# One measured cylindrical mate accepted by a named person without a fit verdict.
CONFIRMED_CYLINDRICAL_MATE_SCHEMA_VERSION = "1.1.0"

# One measured planar gap accepted by a named person without an allowable clearance.
CONFIRMED_PLANAR_GAP_SCHEMA_VERSION = "1.1.0"

# One confirmed planar gap checked against a caller-supplied cited band.
PLANAR_GAP_CLEARANCE_CHECK_SCHEMA_VERSION = "1.1.0"

# One confirmed planar contact checked against a caller-supplied cited minimum area.
PLANAR_CONTACT_AREA_CHECK_SCHEMA_VERSION = "1.1.0"

# One confirmed cylindrical mate checked against an explicit ISO 286 fit.
CYLINDRICAL_MATE_FIT_CHECK_SCHEMA_VERSION = "1.1.0"

# One confirmed cylindrical mate checked against a caller-supplied cited minimum engagement.
CYLINDRICAL_MATE_ENGAGEMENT_CHECK_SCHEMA_VERSION = "1.1.0"

# The self-contained SVG image document returned by ``render_viewport``.
VIEWPORT_SCHEMA_VERSION = "1.3.0"

# A scalar read directly from a built B-Rep by ``measure_geometry``.
MEASUREMENT_SCHEMA_VERSION = "1.2.0"

# What ``describe_part`` returns: every element in a line, or one with its fields and an
# example spec.
PART_CATALOG_SCHEMA_VERSION = "1.0.0"

# What ``list_context`` and ``read_cad_file`` return: a folder's engineering files and whose
# each is to read, and the measured facts of one CAD file.
CONTEXT_INVENTORY_SCHEMA_VERSION = "1.0.0"
# 1.1.0 adds what a call naming a material gets back: the material, its density and each
# solid's mass, and the name of a file's one solid. All optional, so 1.0.0 documents hold.
# 1.2.0 adds a STEP assembly's components: each one's name, parent and placement.
CAD_FACTS_SCHEMA_VERSION = "1.2.0"

# What ``build_combination`` returns beside the scorecard: where each part landed, and the
# parts list.
COMBINATION_SUMMARY_SCHEMA_VERSION = "1.0.0"

# What ``build_combination`` returns for a product document: the bounded summary tree, and
# one node's full card when the call names a node.
PRODUCT_SUMMARY_SCHEMA_VERSION = "1.2.0"
# The product document itself: its version is the one ``anvilate_product`` states.
PRODUCT_DOCUMENT_SCHEMA_VERSION = "1.25.0"
NODE_CARD_SCHEMA_VERSION = "1.5.0"
INDUSTRY_PROFILE_SCHEMA_VERSION = "1.1.0"
NEXT_STEPS_SCHEMA_VERSION = "1.1.0"
JOURNEY_STATE_SCHEMA_VERSION = "1.0.0"
PROFILE_LISTING_SCHEMA_VERSION = "1.0.0"
STUDY_SUMMARY_SCHEMA_VERSION = "1.4.0"

# The four surfaces this library publishes that are not a document schema: the tool
# catalog an agent reads before it calls anything, the `doctor` report a shell reads to
# learn what is installed, the command table `docs/headless-cli.md` states, and the
# third-party discipline-module contract a module from outside this repository is written
# against. Each of the first three was carried by a version that moves for other reasons —
# the catalog's inside the tool-contract references, the doctor result's inside the shared
# CLI-output version that nineteen other commands also move — so a client could not tell
# whether the surface it depends on had changed. The module contract was carried by no
# version at all. Each now has its own, and a digest beside it in
# `tests/surface_versions.json` that fails the suite when the surface moves and the version
# does not. The versions start at 1.0.0: the surfaces they describe are the ones shipping
# today, and a first declaration is not a change to them.
TOOL_CATALOG_VERSION = "2.1.0"
DOCTOR_RESULT_VERSION = "1.0.0"
COMMAND_TABLE_VERSION = "1.0.0"
MODULE_CONTRACT_VERSION = "1.0.0"


def _digest(payload: Any) -> str:
    """One surface's canonical bytes, as a sha256 over sorted JSON."""
    from hashlib import sha256

    return sha256(
        json.dumps(payload, sort_keys=True, ensure_ascii=True, default=str).encode("utf-8")
    ).hexdigest()


def tool_catalog_digest() -> str:
    """Everything a client reads about the tools, as one digest.

    Taken from each definition rather than from the `tools/list` bytes, which embed the
    published document schemas: a scorecard version bump would otherwise move the catalog's
    digest through an embedding, while the catalog itself said the same thing. What is in it
    is what a client reads and could act on — the name, the title, the description, the
    input and output schemas as written, whether the tool writes, and the namespaced
    metadata — so a reworded description moves the catalog version, as it should.
    """
    from .mcp import tool_catalog

    return _digest(
        [
            {
                "name": tool.name,
                "title": tool.title,
                "description": tool.description,
                "input_schema": tool.input_schema,
                "output_schema": tool.output_schema,
                "writes": tool.writes,
                "dispatch": tool.dispatch.value,
                "cost": tool.cost.value,
                "tiers": [tier.value for tier in tool.tiers],
                "gates": sorted(gate.value for gate in tool.gates),
                "backing": tool.backing,
                "subject": tool.subject,
            }
            for tool in tool_catalog()
        ]
    )


def doctor_result_digest() -> str:
    """The shape of the `doctor` result, not one machine's answer.

    What `doctor` reports depends on what is installed, so the digest is over the wire
    model's own schema: the keys, their types and the status vocabulary. A check whose
    detail differs between two laptops does not move it; a new key, a new status or a
    renamed field does.

    The envelope's own two identity fields are dropped, and leaving them in was a mistake
    this gate caught on its first use: they carry the CLI output contract's version, which
    nineteen other commands move, so the digest moved when a *study* field was added and
    said the doctor report had changed. That is the exact coupling this surface was given
    its own version to escape.
    """
    from ._cli_output import DoctorOutput

    schema = DoctorOutput.model_json_schema(mode="serialization")
    properties = {
        name: value
        for name, value in schema.get("properties", {}).items()
        if name not in {"schema", "schema_version"}
    }
    required = [name for name in schema.get("required", []) if name in properties]
    return _digest({**schema, "properties": properties, "required": required})


def module_contract_digest() -> str:
    """The whole third-party `--module` crossing, as one digest.

    An author outside this repository writes a module against four things, and until this
    version existed none of them carried a number to pin: the `MANIFEST` the module
    declares, the request its screen is handed, what it may answer, and the budget the call
    has to finish inside. Each is read here from the code that enforces it — the manifest
    model, :func:`~anvilate.thirdparty.module_screen_request`,
    :data:`~anvilate.thirdparty.REPLY_KEYS`, :data:`~anvilate.thirdparty.ENTRY_FIELDS`, the
    status enum and the confinement limits — because a published description assembled from
    second copies is a description that can disagree with what actually crosses.

    The manifest goes in as its *validation* schema, not its serialization schema: a
    `MANIFEST` is a document the module author writes, so its reader is someone checking
    their own declaration, which is the same reason a pack element's `element_params` is
    published that way.

    The confinement limits are in it deliberately. They are not a shape, and no other
    surface's digest carries a resource budget — but a module that finished inside 30 s and
    would not inside 10 is broken by a change to them, and a version whose whole purpose is
    to answer "what can break me?" cannot leave out the answer that is a number.

    One rule is **not** in it, and saying so is cheaper than implying otherwise: a screen
    has to be named `screen_<element_type>`, and that prefix is enforced by a validator on
    the manifest rather than described by its schema. It is held by the manifest refusal and
    by `tests/test_modules.py`, not by this version.
    """
    from . import thirdparty
    from .modules import ModuleManifest
    from .scorecard import CheckStatus

    # The limits are read off the module rather than restated, which is also how
    # `tests/test_thirdparty.py` reaches the timeout when it shortens it for a test.
    return _digest(
        {
            "manifest": ModuleManifest.model_json_schema(mode="validation"),
            # The keys that cross to the module's side of the boundary, which is the thing
            # `test_a_screen_is_given_its_declared_params_and_nothing_else` pins. Values are
            # left out: `tag` and `params` are the document's, and differ per call.
            "screen_request": sorted(thirdparty.module_screen_request("element_type", {}, None)),
            "reply_keys": sorted(thirdparty.REPLY_KEYS),
            "entry_fields": sorted(thirdparty.ENTRY_FIELDS),
            "statuses": sorted(status.value for status in CheckStatus),
            "limits": {
                "cpu_seconds": thirdparty._CPU_SECONDS,
                "memory_mb": thirdparty._MEMORY_MB,
                "timeout_seconds": thirdparty._TIMEOUT_SECONDS,
            },
        }
    )


def command_table_digest() -> str:
    """The commands and their flags, as the table on the headless-CLI page lists them.

    Read from the parser the shell actually builds, so the page cannot drift from it: the
    command's name, the first line of its help — which is what the table prints — and its
    long options. `--help` is left out because argparse adds it to every command.
    """
    import argparse

    from .cli import _build_parser

    commands = next(
        action
        for action in _build_parser()._actions
        if isinstance(action, argparse._SubParsersAction)
    )
    helps = {choice.dest: choice.help for choice in commands._choices_actions}
    return _digest(
        [
            {
                "command": name,
                "help": helps[name],
                "flags": sorted(
                    option
                    for action in commands.choices[name]._actions
                    for option in action.option_strings
                    if option.startswith("--") and option != "--help"
                ),
            }
            for name in sorted(commands.choices)
        ]
    )


def _artifact(
    model: type,
    *,
    name: str,
    version: str,
    description: str,
    mode: Literal["serialization", "validation"] = "serialization",
) -> dict[str, Any]:
    """One model as a self-describing JSON Schema 2020-12 document.

    ``mode="serialization"`` by default because most published contracts are what Anvilate
    *writes*: a validation schema built from the input side would describe the coercions
    pydantic accepts rather than the document a consumer will actually receive. A document
    a *user* writes — a pack element's `element_params` — is published in validation mode,
    because its reader is someone checking their own input against it.
    """
    schema = _root_inlined(model.model_json_schema(mode=mode, ref_template="#/$defs/{model}"))
    return {
        "$schema": JSON_SCHEMA_DIALECT,
        "$id": f"{_BASE_ID}:{name.replace('/', ':')}:{version}",
        "title": schema.pop("title", name),
        # Both are popped, not just the title. `**schema` re-introduced whatever pydantic
        # put there, so the curated sentence was dead code and consumers received the
        # class's raw docstring — unrendered reST markup, and without the two things the
        # curated text exists to say: the plain-language tri-state warning and the line
        # naming which model generated the document.
        "description": description,
        "x-anvilate-version": version,
        **{key: value for key, value in schema.items() if key != "description"},
    }


def _root_inlined(schema: dict[str, Any]) -> dict[str, Any]:
    """A recursive model's schema with the model at the root, referring to itself as ``#``.

    pydantic writes a self-referencing model as ``{"$ref": "#/$defs/NodeCard"}`` with the
    recursion inside ``$defs``. Valid 2020-12, and Ajv — the validator the TypeScript MCP SDK
    compiles every ``outputSchema`` with — overflows its stack on it once the schema is
    embedded in a tool definition under its ``$id``, so ``tools/list`` itself threw for every
    such client. The same model at the root, recursing through ``#``, validates the same
    instances and compiles.
    """
    ref = schema.get("$ref")
    if not isinstance(ref, str) or not ref.startswith("#/$defs/") or len(schema) != 2:
        return schema
    defs = dict(schema["$defs"])
    root = defs.pop(ref.removeprefix("#/$defs/"))

    def pointed(node: Any) -> Any:
        if isinstance(node, dict):
            return {k: "#" if k == "$ref" and v == ref else pointed(v) for k, v in node.items()}
        if isinstance(node, list):
            return [pointed(value) for value in node]
        return node

    return pointed({**root, **({"$defs": defs} if defs else {})})


def spec_json_schema() -> dict[str, Any]:
    """The Design Spec IR as a JSON Schema 2020-12 document."""
    return _artifact(
        DesignSpec,
        name="design-spec",
        version=SPEC_SCHEMA_VERSION,
        description=(
            "Anvilate Design Spec IR: the typed, versioned description of a part that the "
            "screening pipeline consumes. Generated from anvilate.spec.DesignSpec."
        ),
    )


def geometry_json_schema() -> dict[str, Any]:
    """The serializable identity and kernel checks for one built solid."""
    return _artifact(
        GeometrySummary,
        name="geometry-summary",
        version=GEOMETRY_SCHEMA_VERSION,
        description=(
            "Anvilate geometry summary: the audited pattern, declared dimensions, semantic "
            "face tags, and kernel-checked volume for one valid solid. Generated from "
            "anvilate.geometry.GeometrySummary."
        ),
    )


def viewport_json_schema() -> dict[str, Any]:
    """The deterministic viewport image and its integrity metadata."""
    return _artifact(
        ViewportImage,
        name="viewport-image",
        version=VIEWPORT_SCHEMA_VERSION,
        description=(
            "Anvilate viewport image: one deterministic SVG rendering with its view, pixel "
            "dimensions, exact media type, SHA-256 digest, and base64 payload. Generated "
            "from anvilate.geometry.ViewportImage."
        ),
    )


def interface_candidates_json_schema() -> dict[str, Any]:
    """The measured, unconfirmed interface candidates from one mating STEP."""
    return _artifact(
        StepInterfaceCandidates,
        name="step-interface-candidates",
        version=INTERFACE_CANDIDATES_SCHEMA_VERSION,
        description=(
            "Anvilate STEP interface candidates: planar mating faces and regular "
            "equal-diameter through-hole patterns and concentric locating features measured "
            "from imported solids, with measured solid summaries, exact coplanar contacts, "
            "projected planar gaps, coaxial cylindrical mating candidates, and a scored "
            "positive-volume solid-interference check on multi-solid inputs. "
            "Candidates require user confirmation before becoming interface contracts. "
            "Generated from anvilate.geometry.StepInterfaceCandidates."
        ),
    )


def confirmed_interface_json_schema() -> dict[str, Any]:
    """One confirmed STEP candidate and the InterfaceContract created from it."""
    return _artifact(
        ConfirmedStepInterface,
        name="confirmed-step-interface",
        version=CONFIRMED_INTERFACE_SCHEMA_VERSION,
        description=(
            "Anvilate confirmed STEP interface: the source digest and exact measured "
            "candidate IDs, the named person who accepted them, and the InterfaceContract "
            "created for downstream design. Generated from "
            "anvilate.geometry.ConfirmedStepInterface."
        ),
    )


def confirmed_contact_json_schema() -> dict[str, Any]:
    """One exact planar contact accepted by a named person."""
    return _artifact(
        ConfirmedPlanarContact,
        name="confirmed-planar-contact",
        version=CONFIRMED_CONTACT_SCHEMA_VERSION,
        description=(
            "Anvilate confirmed planar contact: one exact kernel-measured contact candidate, "
            "its source digest and solid/face endpoints, a semantic name, overlap area, and "
            "the named person who accepted it. Generated from "
            "anvilate.geometry.ConfirmedPlanarContact."
        ),
    )


def confirmed_cylindrical_mate_json_schema() -> dict[str, Any]:
    """One exact cylindrical mate accepted by a named person."""
    return _artifact(
        ConfirmedCylindricalMate,
        name="confirmed-cylindrical-mate",
        version=CONFIRMED_CYLINDRICAL_MATE_SCHEMA_VERSION,
        description=(
            "Anvilate confirmed cylindrical mate: one exact measured bore/shaft candidate, "
            "its source digest, endpoints, signed clearance, axial engagement, semantic name, "
            "and the named person who accepted it without a fit verdict. Generated from "
            "anvilate.geometry.ConfirmedCylindricalMate."
        ),
    )


def confirmed_planar_gap_json_schema() -> dict[str, Any]:
    """One exact planar gap accepted by a named person."""
    return _artifact(
        ConfirmedPlanarGap,
        name="confirmed-planar-gap",
        version=CONFIRMED_PLANAR_GAP_SCHEMA_VERSION,
        description=(
            "Anvilate confirmed planar gap: one exact projected-overlap candidate, its "
            "source digest, solid/face endpoints, separation, overlap, direction, semantic "
            "name, and named confirmer without an allowable-clearance verdict. Generated "
            "from anvilate.geometry.ConfirmedPlanarGap."
        ),
    )


def planar_gap_clearance_check_json_schema() -> dict[str, Any]:
    """One confirmed planar gap checked against a cited clearance band."""
    return _artifact(
        PlanarGapClearanceCheck,
        name="planar-gap-clearance-check",
        version=PLANAR_GAP_CLEARANCE_CHECK_SCHEMA_VERSION,
        description=(
            "Anvilate planar gap clearance check: one confirmed gap checked against "
            "caller-supplied minimum and maximum separations, with margins, pass/fail "
            "status, and the requirement citation. Generated from "
            "anvilate.geometry.PlanarGapClearanceCheck."
        ),
    )


def planar_contact_area_check_json_schema() -> dict[str, Any]:
    """One confirmed planar contact checked against a cited minimum overlap area."""
    return _artifact(
        PlanarContactAreaCheck,
        name="planar-contact-area-check",
        version=PLANAR_CONTACT_AREA_CHECK_SCHEMA_VERSION,
        description=(
            "Anvilate planar contact area check: one confirmed contact checked against a "
            "caller-supplied minimum overlap area, with margin, pass/fail status, and the "
            "requirement citation. Generated from "
            "anvilate.geometry.PlanarContactAreaCheck."
        ),
    )


def cylindrical_mate_fit_check_json_schema() -> dict[str, Any]:
    """One confirmed cylindrical mate checked against an explicit ISO 286 fit."""
    return _artifact(
        CylindricalMateFitCheck,
        name="cylindrical-mate-fit-check",
        version=CYLINDRICAL_MATE_FIT_CHECK_SCHEMA_VERSION,
        description=(
            "Anvilate cylindrical mate fit check: a confirmed measured bore/shaft pair "
            "checked against caller-supplied ISO 286 basic size and designations, with "
            "feature limits, per-feature verdicts, clearance range, and citation. Generated "
            "from anvilate.geometry.CylindricalMateFitCheck."
        ),
    )


def cylindrical_mate_engagement_check_json_schema() -> dict[str, Any]:
    """One confirmed cylindrical mate checked against a cited minimum engagement."""
    return _artifact(
        CylindricalMateEngagementCheck,
        name="cylindrical-mate-engagement-check",
        version=CYLINDRICAL_MATE_ENGAGEMENT_CHECK_SCHEMA_VERSION,
        description=(
            "Anvilate cylindrical mate engagement check: a confirmed measured bore/shaft "
            "pair checked against a caller-supplied minimum axial engagement, with margin, "
            "pass/fail status, and the requirement citation. Generated from "
            "anvilate.geometry.CylindricalMateEngagementCheck."
        ),
    )


def measurement_json_schema() -> dict[str, Any]:
    """A typed scalar inspection of built geometry."""
    return _artifact(
        GeometryMeasurement,
        name="geometry-measurement",
        version=MEASUREMENT_SCHEMA_VERSION,
        description=(
            "Anvilate geometry measurement: one query answered from the regenerated B-Rep, "
            "with its value, unit, and semantic feature. Generated from "
            "anvilate.geometry.GeometryMeasurement."
        ),
    )


def part_catalog_json_schema() -> dict[str, Any]:
    """The part catalog: what a spec can declare, and what each element takes."""
    from .patterns import PartCatalog

    return _artifact(
        PartCatalog,
        name="part-catalog",
        version=PART_CATALOG_SCHEMA_VERSION,
        description=(
            "Anvilate part catalog: the elements a Design Spec can declare, each with "
            "whether it is drawn and whether a screen checks it, and for one element its "
            "fields and an example spec. Generated from anvilate.patterns.PartCatalog."
        ),
    )


def context_inventory_json_schema() -> dict[str, Any]:
    """A context folder's engineering files, and whose each is to read."""
    from .context import ContextInventory

    return _artifact(
        ContextInventory,
        name="context-inventory",
        version=CONTEXT_INVENTORY_SCHEMA_VERSION,
        description=(
            "Anvilate context inventory: the engineering files in a folder the user named, "
            "each with its format, its size, and whether Anvilate measures it, the agent "
            "reads it, or it needs exporting first. Generated from "
            "anvilate.context.ContextInventory."
        ),
    )


def cad_facts_json_schema() -> dict[str, Any]:
    """One CAD file, measured: never its contents."""
    from .context import CadFacts

    return _artifact(
        CadFacts,
        name="cad-file-facts",
        version=CAD_FACTS_SCHEMA_VERSION,
        description=(
            "Anvilate CAD file facts: what one STEP, DXF, STL or 3MF file holds, measured, "
            "in millimetres, with the unit the file was written in and its SHA-256. Solids "
            "with their holes and hole patterns, drawing profiles with their holes and "
            "dimensions, or a mesh's size and volume. Generated from anvilate.context.CadFacts."
        ),
    )


def combination_summary_json_schema() -> dict[str, Any]:
    """A built combination: each part's place, and the parts list."""
    from .combination import CombinationSummary

    return _artifact(
        CombinationSummary,
        name="combination-summary",
        version=COMBINATION_SUMMARY_SCHEMA_VERSION,
        description=(
            "Anvilate combination summary: several catalog parts placed by the features "
            "they share, each with where its mates put it, and the parts list counting "
            "every part and fastener envelope. Generated from "
            "anvilate.combination.CombinationSummary."
        ),
    )


def product_summary_json_schema() -> dict[str, Any]:
    """A placed product's bounded summary tree."""
    from .product import ProductSummary

    return _artifact(
        ProductSummary,
        name="product-summary",
        version=PRODUCT_SUMMARY_SCHEMA_VERSION,
        description=(
            "Anvilate product summary: a product placed through its mates, one line per "
            "node of its tree with the node's path, part number, verdict, finding count and "
            "governing finding, the nodes left out to keep it bounded, and how to ask for "
            "one node's full card. Generated from anvilate.product.ProductSummary."
        ),
    )


def product_document_json_schema() -> dict[str, Any]:
    """The product document: items, instances and patterns, mates, layout and variants."""
    from .product import Product

    return _artifact(
        Product,
        name="product-document",
        version=PRODUCT_DOCUMENT_SCHEMA_VERSION,
        description=(
            "Anvilate product document: items defined once (a catalog part's Design Spec, a "
            "sub-product or a placeholder) with their identity, placed as instances singly "
            "or in patterns, located by mates onto the ground and the layout's datums, with "
            "the layout's driving parameters and named variants. Generated from "
            "anvilate.product.Product."
        ),
    )


def node_card_json_schema() -> dict[str, Any]:
    """One node of a placed product, with the cards of every node below it."""
    from .product import NodeCard

    return _artifact(
        NodeCard,
        name="node-card",
        version=NODE_CARD_SCHEMA_VERSION,
        description=(
            "Anvilate node card: one node of a placed product, the checks it owns and its "
            "children's cards, with its status the worst of them; not evaluated is never a "
            "pass. Generated from anvilate.product.NodeCard."
        ),
    )


def industry_profile_json_schema() -> dict[str, Any]:
    """An industry profile, as the person writing one validates it."""
    from .industry import IndustryProfile

    return _artifact(
        IndustryProfile,
        name="industry-profile",
        version=INDUSTRY_PROFILE_SCHEMA_VERSION,
        mode="validation",
        description=(
            "Anvilate industry profile: a URN-identified, versioned bundle of screening "
            "rules (a factor set, named factors, required checks by item class, required "
            "artifacts, a drawing standard), each citing its source or labeled a "
            "practice-based default, optionally extending another profile. A screening "
            "configuration, never a compliance claim. Generated from "
            "anvilate.industry.IndustryProfile."
        ),
    )


def next_steps_json_schema() -> dict[str, Any]:
    """The ordered next steps a workflow result names."""
    from .journey import NextSteps

    return _artifact(
        NextSteps,
        name="next-steps",
        version=NEXT_STEPS_SCHEMA_VERSION,
        description=(
            "Anvilate next steps: the ordered steps a workflow result calls for, each naming "
            "the tool to call, what to pass it beside the subject, and why, derived from the "
            "result alone by a fixed precedence (a refusal's remedies, failed checks with a "
            "solved repair, other failures, tiers demanded and not run, missing "
            "declarations, then export). Generated from anvilate.journey.NextSteps."
        ),
    )


def journey_state_json_schema() -> dict[str, Any]:
    """How far a design has come, and what holds back each later stage."""
    from .journey import JourneyState

    return _artifact(
        JourneyState,
        name="journey-state",
        version=JOURNEY_STATE_SCHEMA_VERSION,
        description=(
            "Anvilate journey state: the furthest stage a design has reached (described, "
            "screened, simulated, optimized, review_ready) and, for each stage, whether it "
            "is reached, not reached with the gaps that hold it back by name, or not "
            "applicable to this document. Generated from anvilate.journey.JourneyState."
        ),
    )


def profile_listing_json_schema() -> dict[str, Any]:
    """What an industry profile did to one card."""
    from .industry import ProfileListing

    return _artifact(
        ProfileListing,
        name="profile-listing",
        version=PROFILE_LISTING_SCHEMA_VERSION,
        description=(
            "Anvilate profile listing: the industry profile a card was screened under, its "
            "header with the statement that a profile is not a certification, every rule it "
            "changed relative to the general profile (each naming its rule and basis, "
            "relaxations included), and the required checks it added or that this "
            "installation cannot run. Generated from anvilate.industry.ProfileListing."
        ),
    )


def study_summary_json_schema() -> dict[str, Any]:
    """A design search's result, bounded for a tool result."""
    from .search import StudySummary

    return _artifact(
        StudySummary,
        name="study-summary",
        version=STUDY_SUMMARY_SCHEMA_VERSION,
        description=(
            "Anvilate study summary: a design search's best design found under its stated "
            "budget (never called optimal), its objective and governing check, whether its "
            "neighborhood confirmed it, the table rows it cites, and the edit it proposes to "
            "the spec, path by path, with the digest of the full record. Generated from "
            "anvilate.search.StudySummary."
        ),
    )


def scorecard_json_schema() -> dict[str, Any]:
    """The scorecard as a JSON Schema 2020-12 document.

    The tri-state is in the enumeration, where a consumer can see it: ``not_evaluated`` is a
    value of ``CheckStatus`` alongside ``pass`` and ``fail``, so a client reading this
    contract cannot model the result as a boolean without noticing what it is dropping.
    """
    return _artifact(
        Scorecard,
        name="scorecard",
        version=SCORECARD_SCHEMA_VERSION,
        description=(
            "Anvilate scorecard: one typed result per validation check, with a rolled-up "
            "status. A check that could not run reports not_evaluated, which is not a pass. "
            "Generated from anvilate.scorecard.Scorecard."
        ),
    )


def bundle_json_schema() -> dict[str, Any]:
    """The exported evidence bundle as a JSON Schema 2020-12 document.

    Generated from :class:`anvilate.bundle.BundleDocument`, which describes the document
    :meth:`anvilate.bundle.BundleSections.to_document_dict` emits. That model does not build
    the document — its own docstring says why — so the thing that makes this schema true of
    the real bundle is the gate that validates every document the library builds against it,
    rather than a shared code path.
    """
    from .bundle import BundleDocument

    return _artifact(
        BundleDocument,
        name="evidence-bundle",
        version=BUNDLE_SCHEMA_VERSION,
        description=(
            "Anvilate evidence bundle: every screening layer's contribution for one part, "
            "with one rolled-up status, the scorecard, and the spec the verdicts were "
            "computed from. A layer that never ran is an absent key, not a null one — the "
            "two are different facts and the bundle refuses to collapse them. Carries the "
            "screening disclaimer unconditionally. Generated from anvilate.bundle."
            "BundleDocument."
        ),
    )


# Where the pack elements' own schemas are published, relative to the schema directory.
ELEMENTS_DIRECTORY = "elements"

# The element schemas move with the packs rather than with the Spec IR, which is the whole
# point of the tag: a new pack element must not bump `SPEC_SCHEMA_VERSION`. And they move
# **one at a time**. A single shared number would have meant that changing one element's
# fields re-issued all twenty-odd `$id`s, so a client pinned to `bolted_connection/1.0.0`
# would be told its contract had moved because a pump duty gained a field.
#
# The version an element publishes at the day it first ships. A pack ships an element by
# existing -- the registry is derived from the packs -- so a new element must not require an
# edit here to be publishable, and this is what it gets until somebody bumps it.
ELEMENT_SCHEMA_INITIAL_VERSION = "1.1.0"

# Elements whose schema has moved since, keyed by the same tag a document writes. Add an
# entry to bump one element; every other element's `$id` is untouched by that edit. An entry
# naming a tag no pack registers is refused by the gate in tests/test_contracts.py -- a
# renamed element must not leave a live version pin behind pointing at nothing.
ELEMENT_SCHEMA_VERSIONS: dict[str, str] = {
    # All twenty-four moved together at 1.1.0, and for one reason: the element models now
    # forbid unknown fields, so each published schema closes `additionalProperties`. That is a
    # real change to what the contract accepts and it is *stricter*, which is the direction a
    # version has to move for — a client sending a property this library was quietly dropping
    # is refused by the schema now instead of screened without it.
    #
    # What it fixes is a silent green in the document front door. `element_params` is an
    # untyped map, so a misspelled OPTIONAL parameter reached the pack model and was ignored:
    # a beam declaring `deflection_limt` was screened with no deflection limit at all, the
    # deflection check vanished from the card, and the card still said PASS. A check that was
    # asked for and did not run, reported as a pass.
    #
    # A single shared number would have re-issued every element on any one element's change,
    # which is what this map exists to avoid. They share a version here because they share a
    # cause; the next bump will be one line.
    #
    # 1.2.0 for the three members that take a section: `section` also accepts the designation
    # of a rolled profile the library carries ("IPE 200"). Element schemas are now published
    # as what a document may write; for every other element that is the same schema.
    #
    # And every guarded element moved one minor version on 2026-09-25, for the reason 1.1.0
    # did: a property left the contract, so the schema is stricter. `signed_fields` was a
    # model field, published in each schema as something a document could write, and a
    # document that wrote it was accepted and then ignored — the guard read the class's
    # own value. It is a class attribute now, and a document naming it is refused.
    # 1.2.0 adds the load on the upright, its height and the two allowables it is screened on.
    "angle_bracket": "1.2.0",
    "base_plate": "1.3.0",
    # 1.5.0, with beam_member and column_member: a section may record the tube or box it
    # is of (`outside`, `wall_thickness`), which a hollow beam's wall is screened on.
    # 1.6.0: and a rolled box's outside `corner_radius`.
    # 1.7.0: and an open section's `shear_centre_offset`, which a channel beam's `twist`
    # entry reports and which makes a channel column refuse.
    # 1.8.0: and `minor_principal_second_moment` with `principal_axis_tangent`, the axes an
    # angle's legs are not — the first governs its buckling, the second refuses its flexure.
    # beam_member 1.9.0 adds `twist_restraint`, which answers an open section's `twist`
    # entry; the compression members have no twist entry, so they stay at 1.8.0.
    # All three members move one minor version for the section's `inner_corner_radius` — a
    # rolled box's inside corner, which an EN 10210 hollow section is computed on and which a
    # document may now write: beam_member to 1.10.0, the two compression members to 1.9.0.
    "beam_column_member": "1.9.0",
    "beam_member": "1.10.0",
    "bolted_connection": "1.3.0",
    # 1.2.0 adds the pin load and the four allowables its pin and ears are screened against.
    "clevis": "1.2.0",
    "column_member": "1.9.0",
    "concrete_bearing": "1.3.0",
    "cover_plate": "1.3.0",
    "driven_pile": "1.3.0",
    # 1.2.0: `wall_holes`, holes through the side walls, each bore's round face named after
    # its hole, so a housing can carry a bearing load (add-local-fea 3.4).
    "enclosure": "1.2.0",
    # 1.2.0: the beam takes a `grade` (its f_y read from EN 1993-1-1 Table 3.1 at the flange
    # thickness) as an alternative to a raw `yield_strength`, and `shear_area` is optional,
    # derived from the profile when a document leaves it out.
    "eurocode_beam": "1.2.0",
    # 1.2.0: a column takes an optional major-axis moment (with the critical moment and the
    # C_my/C_mLT factors), which turns it into a §6.3.3 beam-column.
    # 1.3.0: and an optional minor-axis moment (with C_mz), screening it biaxially — the M_z
    # term enters both of §6.3.3's inequalities (k_yz·M_z and k_zz·M_z).
    "eurocode_column": "1.3.0",
    "feeder": "1.3.0",
    # 1.4.0 adds the optional outline a gusset, a shear plate and a tension member draw from.
    "gusset_plate": "1.4.0",
    "helical_compression_spring": "1.2.0",
    "infinite_slope": "1.3.0",
    "lifting_lug": "1.4.0",
    "lighting_installation": "1.3.0",
    "masonry_wall": "1.3.0",
    # 1.4.0 adds the optional designation the drawing is made from.
    "pipe_run": "1.4.0",
    "pump_duty": "1.3.0",
    "retaining_wall": "1.3.0",
    "rolling_bearing": "1.3.0",
    "shaft_key": "1.2.0",
    "shallow_footing": "1.3.0",
    # 1.2.0 adds the optional keyseat along the bore.
    "shaft_collar": "1.2.0",
    "shear_plate": "1.4.0",
    # 1.2.0 for one sentence, and the sentence is the reason the rule exists: 1.1.0's
    # published description of `gap` said TR12 carries it "through every mode" and that a
    # quarter-inch gap "loses about a tenth of its capacity". Both are wrong. The gap is in
    # every HINGE mode and no bearing mode, so a connection governed by Im or Is loses
    # nothing to one at all, and where it does cost the figure runs 10% to 19%. A schema
    # is read by people as well as validators, and a released one carrying a false
    # statement about what a field means is corrected under a new number, not in place.
    "timber_connection": "1.2.0",
    # 1.2.0 adds the bend-radius check's optional reduction of area and its source.
    "sheet_metal_bracket": "1.2.0",
    "spur_gear_mesh": "1.2.0",
    # 1.2.0 adds the torque, the shoulder's stress-concentration factor and the allowable;
    # 1.3.0 the bending moment, its factor and its allowable.
    "stepped_shaft": "1.3.0",
    "structure": "1.2.0",
    "tension_member": "1.4.0",
    # 1.1.0 adds the support bearing check's optional fields.
    "timber_beam": "1.2.0",
    # 1.2.0 adds the optional `axis` a tube's length runs along, so a rail can lie down.
    "tube": "1.2.0",
    "transmission_shaft": "1.2.0",
    "ventilation_zone": "1.3.0",
    "welded_connection": "1.3.0",
    "worker_noise_exposure": "1.3.0",
}


def element_schema_version(tag: str) -> str:
    """The published schema version for one element tag."""
    return ELEMENT_SCHEMA_VERSIONS.get(tag, ELEMENT_SCHEMA_INITIAL_VERSION)


def element_json_schemas() -> dict[str, dict[str, Any]]:
    """Each pack element a spec can name, as a JSON Schema document keyed by its tag.

    `DesignSpec.element_params` is an untyped map on purpose -- it is what keeps `spec-ir`
    from depending on twenty-odd packs -- and what that trades away is a published contract
    that describes a complete document. These are the other half of that trade: the element's
    own fields, published beside the spec schema and addressed by the same tag a document
    writes, so a client can still validate what it is about to send without the Spec IR
    having to know what a lifting lug is.

    Generated from the same registry the screen resolves through, so an element that ships
    is an element that is published.
    """
    from .screening import element_registry

    return {
        tag: _artifact(
            model,
            name=f"{ELEMENTS_DIRECTORY}/{tag}",
            version=element_schema_version(tag),
            description=(
                f"Anvilate pack element {tag!r}: the fields a Design Spec puts in "
                f"`element_params` when it declares `element_type: {tag}`. Generated from "
                f"{model.__module__}.{model.__name__}."
            ),
            # What a document may write, not what the screen resolves it to: a member names
            # its section as "IPE 200", which the model resolves into a cross-section.
            mode="validation",
        )
        for tag, (model, _screen) in sorted(element_registry().items())
    }


def schema_artifacts() -> dict[str, dict[str, Any]]:
    """Every published schema, keyed by the file name it is written under."""
    return {
        "design-spec.schema.json": spec_json_schema(),
        "scorecard.schema.json": scorecard_json_schema(),
        "evidence-bundle.schema.json": bundle_json_schema(),
        "geometry-summary.schema.json": geometry_json_schema(),
        "step-interface-candidates.schema.json": interface_candidates_json_schema(),
        "confirmed-step-interface.schema.json": confirmed_interface_json_schema(),
        "confirmed-planar-contact.schema.json": confirmed_contact_json_schema(),
        "confirmed-cylindrical-mate.schema.json": confirmed_cylindrical_mate_json_schema(),
        "confirmed-planar-gap.schema.json": confirmed_planar_gap_json_schema(),
        "planar-contact-area-check.schema.json": planar_contact_area_check_json_schema(),
        "planar-gap-clearance-check.schema.json": planar_gap_clearance_check_json_schema(),
        "cylindrical-mate-engagement-check.schema.json": (
            cylindrical_mate_engagement_check_json_schema()
        ),
        "cylindrical-mate-fit-check.schema.json": cylindrical_mate_fit_check_json_schema(),
        "viewport-image.schema.json": viewport_json_schema(),
        "geometry-measurement.schema.json": measurement_json_schema(),
        "part-catalog.schema.json": part_catalog_json_schema(),
        "context-inventory.schema.json": context_inventory_json_schema(),
        "cad-file-facts.schema.json": cad_facts_json_schema(),
        "combination-summary.schema.json": combination_summary_json_schema(),
        "product-summary.schema.json": product_summary_json_schema(),
        "product-document.schema.json": product_document_json_schema(),
        "node-card.schema.json": node_card_json_schema(),
        "industry-profile.schema.json": industry_profile_json_schema(),
        "next-steps.schema.json": next_steps_json_schema(),
        "journey-state.schema.json": journey_state_json_schema(),
        "profile-listing.schema.json": profile_listing_json_schema(),
        "study-summary.schema.json": study_summary_json_schema(),
        "cli-output.schema.json": cli_output_json_schema(),
        **{
            f"{ELEMENTS_DIRECTORY}/{tag}.schema.json": schema
            for tag, schema in element_json_schemas().items()
        },
    }


def cli_output_json_schema() -> dict[str, Any]:
    """Every completed ``anvilate <command> --format json`` result as one union contract."""
    from ._cli_output import CLI_OUTPUT_SCHEMA_ID
    from ._cli_output import cli_output_json_schema as generated

    schema = generated()
    return {
        "$schema": JSON_SCHEMA_DIALECT,
        "$id": CLI_OUTPUT_SCHEMA_ID,
        "title": "Anvilate CLI output",
        "description": (
            "Every completed machine-readable Anvilate CLI result. Generated from "
            "anvilate._cli_output.CliOutput."
        ),
        "x-anvilate-version": CLI_OUTPUT_SCHEMA_VERSION,
        **{key: value for key, value in schema.items() if key not in {"title"}},
    }


def _serialize(schema: dict[str, Any]) -> str:
    """A schema as the bytes that get checked in.

    Sorted keys and a trailing newline, so regenerating an unchanged model produces a
    byte-identical file and the gate compares content rather than dictionary order.
    """
    return json.dumps(schema, indent=2, sort_keys=True, ensure_ascii=False) + "\n"


def write_schemas(directory: Path) -> list[Path]:
    """Write every published schema into ``directory``, returning the paths written."""
    directory.mkdir(parents=True, exist_ok=True)
    written = []
    for name, schema in schema_artifacts().items():
        path = directory / name
        # The element schemas live in a subdirectory, so the parent is made rather than
        # assumed: a writer that assumed it would fail on a fresh checkout only.
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(_serialize(schema), encoding="utf-8")
        written.append(path)
    return written


def released_path(directory: Path, name: str, version: str) -> Path:
    """Where the frozen copy of one version of one schema lives.

    ``name`` may carry a subdirectory — the pack elements publish under ``elements/`` — and
    the frozen tree mirrors it rather than flattening, so two elements could not collide on
    a shared basename.
    """
    return directory / RELEASED_DIRECTORY / f"{name.removesuffix('.schema.json')}-{version}.json"


class _FrozenSchemaChanged(RefusalError, ValueError):
    """A released schema version whose frozen content would change."""


def freeze_release(directory: Path) -> list[Path]:
    """Freeze each schema's current version, and refuse to change a version already frozen.

    This is the half that makes the version gate mean anything. Comparing the checked-in
    artifact against a freshly generated one cannot detect a version that should have moved:
    that comparison is *already* the drift check, and the moment an author does what the
    drift failure tells them to do — regenerate — both halves go green with the version
    untouched. A breaking change then ships under the old number.

    So a released version's content is frozen once, in its own file, and never regenerated.
    Changing what a version means requires deleting a frozen file, which is a deliberate act
    visible in a diff rather than the natural consequence of following an error message.
    """
    written = []
    for name, schema in schema_artifacts().items():
        version = str(schema["x-anvilate-version"])
        path = released_path(directory, name, version)
        path.parent.mkdir(parents=True, exist_ok=True)
        serialized = _serialize(schema)
        if path.exists():
            try:
                frozen: str | None = path.read_text(encoding="utf-8")
            except UnicodeDecodeError:
                # A frozen artifact that will not decode is a frozen artifact whose content
                # cannot be confirmed to be this one, which is the same refusal — and this is
                # the one place the answer to it must not be a traceback out of a function
                # documented to raise `ValueError`.
                frozen = None
            if frozen != serialized:
                raise _FrozenSchemaChanged(
                    f"{name} version {version} is already frozen with different content. "
                    "Bump the schema version instead — a released version whose meaning "
                    "changes is a breaking change no client can see",
                    remedies=(
                        Remedy(
                            action="bump",
                            subject=f"{name} schema version {version}",
                            source="the schema's version constant, raised for the changed meaning",
                        ),
                    ),
                )
            continue
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(serialized, encoding="utf-8")
        written.append(path)
    return written


def _collect_refs(node: Any, found: list[str]) -> None:
    if isinstance(node, dict):
        ref = node.get("$ref")
        if isinstance(ref, str):
            found.append(ref)
        for value in node.values():
            _collect_refs(value, found)
    elif isinstance(node, list):
        for value in node:
            _collect_refs(value, found)


def schema_issues(schema: dict[str, Any]) -> list[str]:
    """Structural problems in a generated schema, as a list of complaints.

    The checks that need no validator library: the dialect and identifier are declared, the
    identifier carries the version the document states, and every internal ``$ref`` resolves
    to a definition that is present. A dangling ``$ref`` is the failure mode of a schema
    assembled from models — a type referenced but not inlined — and it produces a document
    that looks complete and validates nothing.

    An empty list means the document is self-consistent, not that it is a valid 2020-12
    schema; that needs the meta-schema and a validator, which the opt-in test supplies.
    """
    if not isinstance(schema, dict):
        # A schema is read back from `docs/api/schemas/` to be checked, so the argument comes
        # from a file. `'list' object has no attribute 'get'` is not a complaint about a
        # schema, which is what this function returns.
        return [f"a schema is a mapping; got {type(schema).__name__}"]
    issues: list[str] = []
    if schema.get("$schema") != JSON_SCHEMA_DIALECT:
        issues.append(f"the schema declares dialect {schema.get('$schema')!r}")
    identifier = schema.get("$id")
    version = schema.get("x-anvilate-version")
    if not isinstance(identifier, str) or not identifier.startswith(_BASE_ID):
        issues.append(f"the schema has no anvilate $id; got {identifier!r}")
    elif not isinstance(version, str) or not identifier.endswith(f":{version}"):
        issues.append(f"$id {identifier!r} does not carry the stated version {version!r}")

    definitions = set(schema.get("$defs", {}))
    refs: list[str] = []
    _collect_refs(schema, refs)
    for ref in sorted(set(refs)):
        if ref == "#":
            continue  # the document itself: a recursive model at the root (`_root_inlined`)
        if not ref.startswith("#/$defs/"):
            issues.append(f"the schema references {ref!r}, which is not an internal $def")
        elif ref.removeprefix("#/$defs/") not in definitions:
            issues.append(f"the schema references {ref!r}, which it does not define")
    return issues

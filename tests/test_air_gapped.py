"""The pipeline under a closed socket layer, and the two doors that can open.

`sandbox-security` asks for this in as many words: in air-gapped mode the whole pipeline
completes with **zero network calls**, and the property is held by an automated test that
fails on any attempted access rather than by anybody's recollection of what the code does.
Until `anvilate.fetch` shipped there was nothing in the package that could open a socket,
which made the claim easy and unwatched. The fetch transport is now the one narrow path
that can, so the claim is worth stating and attacking.

Three things are asserted here, and the second is the one that gives the first any value.

* **The golden path runs with the socket layer closed.** Spec bytes to scorecard to DXF to
  evidence bundle to a signed attestation and back through verification, plus a rendered
  calculation report and a compile over the MCP request handler — all under a block that
  raises on any outbound attempt.
* **The block is real.** A deliberate connection, a `urlopen`, and a bare DNS lookup are
  each made under it and each must raise. A canary that cannot catch a network call
  passes every run and means nothing, and this shape of test is the easiest one in the
  repository to write wrong: patch a name nothing calls, and the golden path goes green
  because it was never going to make a call anyway.
* **The one door stays shut unless a caller opens it.** `fetch_dataset` refuses without
  consent *before* it reaches the transport, and nothing else in the package can open a
  connection: Anvilate calls no model. That is the difference between a library that does
  not phone home and a library nobody has checked.

The last three tests are the ratchet, and they are three because naming clients is not a
job that finishes. `fetch` is the only module that imports a network
client; the package's third-party imports are exactly its declared dependencies, so a client
nobody thought to blocklist fails anyway; and no import is smuggled past both as a string.
"""

from __future__ import annotations

import ast
import os
import pathlib
import re
import runpy
import socket
import subprocess
import sys
import tomllib
from collections.abc import Iterator
from contextlib import contextmanager

import pytest

from anvilate.fetch import ConsentRequired, DatasetRecipe, fetch_dataset
from conftest import parsed_source

_REPO = pathlib.Path(__file__).resolve().parents[1]
# A distribution's name on PyPI is not the name it is imported by.
_IMPORT_NAME = {
    "cadquery-ocp-novtk": "OCP",
    "pyyaml": "yaml",
    "pdfminer.six": "pdfminer",
    "netgen-mesher": "netgen",
}


class NetworkAttempted(AssertionError):
    """Raised in place of any outbound call while the socket layer is closed."""


@contextmanager
def _no_network(monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    """Close every way out of the process, at the layer they all pass through.

    The patch is on `socket.socket` itself rather than on a module's imported alias,
    because a module that did `from socket import create_connection` at import time holds
    its own reference and a patch of the module attribute would miss it. Name resolution
    for `connect` goes through the class on every call, so a socket already constructed is
    caught too. `getaddrinfo` is included because a DNS lookup is an outbound call in its
    own right — a resolver query leaves the machine whether or not a connection follows.
    """

    def _refuse(*args: object, **kwargs: object) -> object:
        raise NetworkAttempted("the air-gapped pipeline attempted a network call")

    monkeypatch.setattr(socket.socket, "connect", _refuse)
    monkeypatch.setattr(socket.socket, "connect_ex", _refuse)
    monkeypatch.setattr(socket, "create_connection", _refuse)
    monkeypatch.setattr(socket, "getaddrinfo", _refuse)
    yield


def test_the_block_catches_a_call_that_is_really_made(monkeypatch: pytest.MonkeyPatch) -> None:
    """Every way out is tried, under the block, and every one of them raises.

    This is the test that makes the rest of the file mean something. A canary written
    against a name the runtime does not call is indistinguishable from a clean run: the
    golden path would pass because it makes no calls, not because the block works. So the
    calls are made here on purpose, at all three layers a caller might reach for — the raw
    socket, the convenience constructor, and the URL opener the fetch transport uses.
    """
    from urllib.request import urlopen

    with _no_network(monkeypatch):
        with pytest.raises(NetworkAttempted):
            socket.create_connection(("example.invalid", 80), timeout=0.1)
        with pytest.raises(NetworkAttempted):
            # Closed on the way out even though `connect` raises: an un-context-managed
            # socket here leaked one per run, and the `ResourceWarning` it raised was the
            # only thing standing between this suite and warnings-as-errors.
            with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as raw:
                raw.connect(("127.0.0.1", 9))
        with pytest.raises(NetworkAttempted):
            socket.getaddrinfo("example.invalid", 80)
        with pytest.raises(NetworkAttempted):
            urlopen("https://example.invalid/dataset.json")  # noqa: S310 - refused, not fetched


def test_the_golden_path_completes_with_the_socket_layer_closed(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Spec bytes to a verified, attested evidence bundle, with no way out of the process.

    The worked lug is the longest path the package has today: a scorecard, a DXF artifact,
    an evidence bundle, an in-toto attestation over both subjects, and a verification pass
    over the result. Audited plate STEP generation is covered separately because this lug
    has no registered B-Rep pattern; see `docs/export-targets.md`.
    """
    # By path, as every other test reaches an example: `examples` is not a package on
    # sys.path under a bare `pytest`, so the import passed locally and failed in CI.
    attest_the_lug = runpy.run_path(
        str(
            pathlib.Path(__file__).resolve().parents[1] / "examples" / "attested_evidence_bundle.py"
        )
    )["attest_the_lug"]

    from anvilate.scorecard import CheckStatus

    with _no_network(monkeypatch):
        bundle, rebuilt, bumped, verified, tampered, _unkeyed, _unread = attest_the_lug()

    # Asserted rather than merely run: an offline pipeline that produced nothing, or that
    # silently degraded to an unverified seal, would satisfy "made no network call".
    assert bundle.digest == rebuilt.digest, "the same inputs did not rebuild the same bundle"
    assert bundle.digest != bumped.digest, "a materials-database bump left the digest alone"
    assert verified.status is CheckStatus.PASS
    assert tampered.status is CheckStatus.FAIL


def test_a_report_renders_and_a_spec_is_screened_offline(monkeypatch: pytest.MonkeyPatch) -> None:
    """The two surfaces most likely to reach for the network, and neither does.

    A rendered document is where a stylesheet or a web font would be fetched — this one
    inlines everything, which is why it stays one air-gapped file. The MCP handler is
    where a server would resolve a schema `$ref` over https; it validates against what it
    ships instead. Both claims are made in the README, and neither had a gate at the
    package's edge.
    """
    from anvilate.mcp import handle_request
    from test_mcp import _spec_document  # the suite's own valid Design Spec document
    from test_report import _report  # the suite's own worked calculation report

    with _no_network(monkeypatch):
        html = _report().to_html()
        response = handle_request(
            {
                "jsonrpc": "2.0",
                "id": 1,
                "method": "tools/call",
                "params": {"name": "run_validation", "arguments": {"spec": _spec_document()}},
            }
        )

    assert "<html" in html.lower()
    assert response is not None
    assert response["result"]["isError"] is False, response
    assert response["result"]["structuredContent"]["scorecard"]["entries"]


def test_the_one_network_capable_path_refuses_before_it_reaches_the_transport(
    monkeypatch: pytest.MonkeyPatch, tmp_path: pathlib.Path
) -> None:
    """`fetch_dataset` without consent never touches the socket layer.

    The ordering is the whole point. If consent were checked after the download — or
    logged and then ignored — the refusal would still be raised and this test would still
    see a `ConsentRequired`, so the block is what separates the two: an implementation
    that fetched first would raise `NetworkAttempted` here instead.
    """
    recipe = DatasetRecipe(
        name="offline-probe.json",
        url="https://example.invalid/offline-probe.json",
        sha256="0" * 64,
        license="CC-BY-4.0",
        source="a recipe that exists to not be fetched",
    )

    with _no_network(monkeypatch), pytest.raises(ConsentRequired):
        fetch_dataset(recipe, retrieved="2026-08-28", consent=False, cache_dir=tmp_path)


def test_consent_opens_the_door_and_the_block_is_what_shuts_it(
    monkeypatch: pytest.MonkeyPatch, tmp_path: pathlib.Path
) -> None:
    """With consent the default transport really does go out, and nothing else does.

    Stated as a positive, because "no network calls" is only interesting alongside proof
    that a call would have been observed. The same recipe that raised `ConsentRequired`
    above reaches the socket layer the moment a caller says yes.
    """
    recipe = DatasetRecipe(
        name="consented-probe.json",
        url="https://example.invalid/consented-probe.json",
        sha256="0" * 64,
        license="CC-BY-4.0",
        source="a recipe that exists to be refused at the socket",
    )

    with _no_network(monkeypatch), pytest.raises(NetworkAttempted):
        fetch_dataset(recipe, retrieved="2026-08-28", consent=True, cache_dir=tmp_path)

    # And nothing was cached, because nothing arrived.
    assert not (tmp_path / "consented-probe.json").exists()


def test_only_explicit_transports_import_a_network_client() -> None:
    """Derived from the source, so a second door fails here rather than being noticed.

    The tests above run the paths that exist today; this one is about the paths that do
    not. A new module importing `urllib`, `http.client`, `socket` or a third-party client
    is how a local-first tool acquires a phone-home line without anyone deciding to — the
    import is the decision, and it should be visible at the moment it is made.
    """
    clients = {
        # stdlib: everything that can open a socket, not only the ones this package would
        # plausibly reach for. `ssl` and `asyncio` are here because `asyncio.open_connection`
        # is a socket and `ssl` is only ever wrapped around one.
        "socket",
        "urllib",
        "http",
        "ftplib",
        "smtplib",
        "telnetlib",
        "poplib",
        "imaplib",
        "nntplib",
        "xmlrpc",
        "ssl",
        "asyncio",
        "webbrowser",  # not a socket in this process, and it still opens the URL
        # third party. The docstring above said "or a third-party client" while this set
        # named two of them, so `import aiohttp` in any module passed the whole suite.
        "requests",
        "httpx",
        "aiohttp",
        "urllib3",
        "websockets",
        "grpc",
        "paramiko",
        "boto3",
        "botocore",
        "pycurl",
    }
    offenders: dict[str, set[str]] = {}
    package = pathlib.Path(__file__).resolve().parents[1] / "src" / "anvilate"
    for path in sorted(package.rglob("*.py")):
        tree = parsed_source(path)
        found: set[str] = set()
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                found |= {a.name.split(".")[0] for a in node.names} & clients
            elif isinstance(node, ast.ImportFrom) and node.module:
                found |= {node.module.split(".")[0]} & clients
        if found:
            offenders[str(path.relative_to(package))] = found

    # `anvilate view` hands the user's browser the sheet it just wrote, and only that: the
    # file:// URI of a local path (test_view_opens_the_sheet_only_for_a_person_at_a_terminal
    # holds the exact URI). It reaches no host, but it is the one other module that can open
    # a URL, so it is named here rather than left off the list.
    assert offenders == {"fetch.py": {"urllib"}, "cli.py": {"webbrowser"}}, (
        f"the package's network surface has moved: {offenders}. Only the consented dataset "
        "fetch may import a network client, and the CLI the browser that opens a local part "
        "sheet; Anvilate calls no model and serves nothing."
    )

    # SECURITY.md argues from the size of this set, and a number in prose has nothing
    # holding it. The word is the claim a reader acts on, so it is the thing to check.
    spelled = {"twenty-one": 21, "twenty-two": 22, "twenty-three": 23, "twenty-four": 24}
    claim = re.search(
        r"importing any of ([a-z-]+) stdlib or third-party clients fails the build",
        (_REPO / "SECURITY.md").read_text(encoding="utf-8"),
    )
    assert claim is not None, "the network-client row in SECURITY.md has moved"
    assert spelled[claim.group(1)] == len(clients)


def test_the_packages_third_party_imports_are_exactly_its_declared_dependencies() -> None:
    """The allowlist half, and the reason the blocklist above stops being load-bearing.

    A blocklist of client names is a list somebody has to keep up with a world that keeps
    publishing HTTP libraries, and the cost of missing one is silent: `import aiohttp` in
    any module passed all 5,126 tests. This asks the other question — what does the package
    import that Python did not ship? — and the answer has to be the dependencies declared in
    `pyproject.toml`. A network client cannot be added without either being declared, which
    is a diff somebody reads, or failing here.
    """
    project = tomllib.loads((_REPO / "pyproject.toml").read_text(encoding="utf-8"))["project"]
    requirements = [
        *project["dependencies"],
        *(entry for group in project["optional-dependencies"].values() for entry in group),
    ]
    distributions = {
        re.split(r"[<>=!~\[; ]", entry, maxsplit=1)[0].lower() for entry in requirements
    }
    # A distribution's name is not its import name. Only the runtime ones matter — a dev
    # dependency imported by the package would itself be the finding.
    declared = {_IMPORT_NAME.get(name, name) for name in distributions}
    assert "yaml" in declared, "the pyyaml -> yaml mapping stopped resolving"

    standard = set(sys.stdlib_module_names)
    imported: dict[str, set[str]] = {}
    for path in sorted((_REPO / "src" / "anvilate").rglob("*.py")):
        for node in ast.walk(parsed_source(path)):
            if isinstance(node, ast.Import):
                names = {alias.name.split(".")[0] for alias in node.names}
            elif isinstance(node, ast.ImportFrom) and node.module and node.level == 0:
                names = {node.module.split(".")[0]}
            else:
                continue
            for name in names - standard - {"anvilate"}:
                imported.setdefault(name, set()).add(path.name)

    # Attack the gate: a scan that found no third-party imports would pass in silence.
    assert len(imported) >= 4, f"the scan found only {sorted(imported)}"
    assert set(imported) <= declared, (
        "the package imports a distribution pyproject.toml does not declare: "
        + ", ".join(
            f"{name} in {sorted(imported[name])}" for name in sorted(set(imported) - declared)
        )
    )


def test_no_module_is_imported_by_a_name_assembled_at_run_time() -> None:
    """Both sweeps above read `import` statements, and a string is not one.

    `importlib.import_module("urllib.request").urlopen(...)` imports a network client
    without an import node anywhere in the file, and passed both. The one legitimate
    dynamic import in the package walks `anvilate.packs` with a name it computes, so the
    rule is about *literals*: a constant string handed to `import_module` names a module
    somebody chose, and it belongs in an `import` statement where the sweeps can see it.
    """
    literals: list[str] = []
    for path in sorted((_REPO / "src" / "anvilate").rglob("*.py")):
        for node in ast.walk(parsed_source(path)):
            if not isinstance(node, ast.Call):
                continue
            function = node.func
            name = (
                function.attr
                if isinstance(function, ast.Attribute)
                else getattr(function, "id", "")
            )
            if name not in {"import_module", "__import__"}:
                continue
            for argument in node.args[:1]:
                if isinstance(argument, ast.Constant) and isinstance(argument.value, str):
                    literals.append(f"{path.name}: {name}({argument.value!r})")
    assert literals == [], (
        f"a module is imported by a literal string rather than an import statement: "
        f"{literals}. Every import sweep in this suite reads import nodes."
    )


def test_every_test_runs_offline_unless_the_scheduled_job_says_otherwise() -> None:
    """The conftest guard is real: a URL, an address and a host name are each refused.

    The golden-path block above holds one path; this holds the suite, after a test of
    `anvilate fetch` downloaded a real workbook. Loopback stays open, since the MCP and
    task tests talk to local processes.
    """
    import os
    import urllib.request

    if os.environ.get("ANVILATE_ALLOW_NETWORK"):
        pytest.skip("the scheduled network job lifts the guard on purpose")
    for attempt in (
        lambda: urllib.request.urlopen("https://example.com", timeout=1),
        lambda: socket.create_connection(("93.184.215.14", 443), timeout=1),
        lambda: socket.getaddrinfo("example.com", 443),
    ):
        with pytest.raises(AssertionError, match="tests run offline"):
            attempt()
    with socket.socket() as server:
        server.bind(("127.0.0.1", 0))
        server.listen(1)
        with socket.create_connection(server.getsockname(), timeout=1):
            pass


def test_no_declared_dependency_is_a_direct_reference_to_a_checkout():
    """Every requirement names a distribution and a version range, never a URL.

    A direct reference (`name @ git+https://...`) installs whatever that ref points at
    today. For a library whose answer is a screening verdict that is a worse problem than a
    missing feature: two installs of the same version can hold different code, and nothing
    in the wheel says which. It is also the shape the topology-seed evaluation of 2026-12-09
    declined -- the two libraries that task named are git-only, which is most of why no
    extra was added (`docs/research/2026-12-09-topology-seed-libraries.md`).

    PyPI rejects a direct reference in uploaded metadata, so this is not only a policy: a
    requirement written that way would make the project unpublishable, and the gate that
    builds the wheel offline would not notice, because building it is fine.
    """
    project = tomllib.loads((_REPO / "pyproject.toml").read_text(encoding="utf-8"))["project"]
    groups = {"dependencies": project["dependencies"], **project["optional-dependencies"]}
    for group, requirements in groups.items():
        for entry in requirements:
            assert "@" not in entry, (group, entry)
            assert "://" not in entry, (group, entry)
            # And a requirement is a name with a specifier, not a path or an archive.
            assert not entry.startswith((".", "/", "file:")), (group, entry)
            assert not entry.endswith((".whl", ".tar.gz", ".zip")), (group, entry)
    # The evaluation's own conclusion, pinned where a future extra would have to meet it.
    assert "topology" not in project["optional-dependencies"], (
        "a topology extra exists; docs/research/2026-12-09-topology-seed-libraries.md says "
        "why there was none, and either it is now wrong or this is the wrong way in"
    )


def test_importing_the_package_root_pulls_in_nothing() -> None:
    """`import anvilate` costs what a bare interpreter costs, and that is load-bearing.

    `src/anvilate/__init__.py` is 220 lines of module map, `from __future__ import
    annotations`, and `__version__`. It imports nothing, so `import anvilate` is 14 ms here
    against 14 ms for `python -c pass`, while `import anvilate.cli` is 471 ms: the model
    graph and pint are most of that, and they are paid only by a caller that needs them.

    One convenience re-export in `__init__.py` -- `from .spec import DesignSpec`, the kind
    of thing that looks like a courtesy -- would move that 400 ms onto every consumer,
    including anything that imports the package only to read `__version__`, and would pull
    pint and pydantic into their process whether they touch a quantity or not.

    Asserted as "which modules are in `sys.modules`" rather than as a duration, because a
    timing assertion measures the machine it runs on. A subprocess is required: by the time
    this file runs, the suite has imported nearly everything.
    """
    probe = (
        "import sys; before = set(sys.modules);"
        "import anvilate;"
        "mine = sorted(m for m in sys.modules if m.startswith('anvilate.'));"
        "heavy = sorted({m.split('.')[0] for m in sys.modules} - before - {'anvilate'});"
        "print(repr((mine, heavy)))"
    )
    done = subprocess.run(
        [sys.executable, "-c", probe],
        capture_output=True,
        text=True,
        check=True,
        cwd=str(_REPO),
        env=os.environ | {"PYTHONPATH": "src"},
    )
    submodules, newly_imported = ast.literal_eval(done.stdout.strip().splitlines()[-1])

    # Named few-and-counted rather than listed: one `from .spec import DesignSpec` in
    # `__init__.py` pulls in about 290 modules, and a traceback holding all of them buries
    # the one fact the reader needs.
    assert submodules == [], (
        f"importing the package root now pulls in {len(submodules)} submodules, so every "
        f"consumer pays for them: {submodules[:8]}" + (" ..." if len(submodules) > 8 else "")
    )
    # `__future__` is free and is what the module itself imports. Anything else arriving
    # here came in behind it.
    assert set(newly_imported) <= {"__future__"}, (
        f"importing the package root now pulls in third-party or stdlib modules: "
        f"{sorted(set(newly_imported) - {'__future__'})}"
    )

    # The property is only interesting while the root still has something to offer: a
    # version a caller can read without paying for the model graph.
    import anvilate

    assert anvilate.__version__, "the root exports no version, so there is nothing to import it for"

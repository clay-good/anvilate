"""Optional capabilities: one install command per platform and channel, one sentence everywhere."""

from __future__ import annotations

import ast
from pathlib import Path

import pytest

from anvilate.capabilities import CAPABILITIES, capability, install_command, install_remedy
from anvilate.refusal import RefusalError
from conftest import parsed_source

_SRC = Path(__file__).parents[1] / "src" / "anvilate"


@pytest.mark.parametrize(("platform", "prefix", "expected"), [
    ("darwin", "/Users/a/.venv", "pip install 'anvilate[geometry]'"),
    ("win32", "C:\\\\Users\\\\a\\\\venv", 'pip install "anvilate[geometry]"'),
    ("linux", "/home/a/.local/share/uv/tools/anvilate",
     "uv tool install --force 'anvilate[geometry]'"),
    ("linux", "/home/a/.local/pipx/venvs/anvilate", "pipx install --force 'anvilate[geometry]'"),
])  # fmt: skip
def test_the_install_command_follows_the_platform_and_the_channel(platform, prefix, expected):
    assert install_command("geometry", platform=platform, prefix=prefix) == expected


def test_every_capability_is_an_extra_the_package_declares():
    import tomllib

    extras = tomllib.loads((_SRC.parents[1] / "pyproject.toml").read_text())["project"][
        "optional-dependencies"
    ]
    assert {c.extra for c in CAPABILITIES} <= set(extras)
    with pytest.raises(RefusalError, match="no optional capability"):
        capability("teleport")


def test_no_install_instruction_is_written_out_beside_the_shared_one():
    """Every message that tells a user to install an extra comes from `install_remedy`, so
    `doctor` and the tool that needs the capability say the same thing."""
    written = []
    for path in sorted(_SRC.rglob("*.py")):
        if path.name == "capabilities.py":
            continue
        for node in ast.walk(parsed_source(path)):
            if isinstance(node, ast.Constant) and isinstance(node.value, str):
                if "pip install" in node.value and "anvilate[" in node.value:
                    written.append(f"{path.relative_to(_SRC)}:{node.lineno}")
    assert not written, written
    assert install_remedy("pdf").startswith("PDF reader is an optional capability, not installed")


#: The words that name a direction in a capability's own name, and what each one claims the
#: capability only does.
_DIRECTIONS = {"writer": "writing", "reader": "reading"}


def test_no_capability_is_named_for_one_direction_it_serves_two_of():
    """`install_remedy` renders the NAME, so a half-true name is a half-true refusal.

    The export extra was `name="DXF writer"` beside `purpose="writing and reading DXF
    drawings"` -- its own record saying both while its name said one. `anvilate read` on a
    DXF without the extra answered "DXF writer is an optional capability", telling someone
    who was reading that a writer was missing. The name is what a reader is given; the
    purpose is only reached by `anvilate doctor`.
    """
    from anvilate.capabilities import CAPABILITIES

    misnamed = []
    for found in CAPABILITIES:
        words = found.name.lower().split()
        named = {role for role in _DIRECTIONS if role in words}
        if len(named) != 1:
            continue  # neutral ("geometry kernel"), or already naming both
        role = named.pop()
        others = {verb for verb in _DIRECTIONS.values() if verb != _DIRECTIONS[role]}
        if any(verb in found.purpose.lower() for verb in others):
            misnamed.append(f"{found.name!r} (extra {found.extra}) does {found.purpose!r}")
    assert not misnamed, (
        "a capability is named for one direction and its purpose states another, so the "
        "refusal on the unnamed side names the wrong thing: " + "; ".join(misnamed)
    )


def test_the_direction_gate_can_see_a_half_true_name():
    """The meta-test. Without it the rule above passes on a record that names neither."""
    from anvilate.capabilities import Capability

    def misnamed(record):
        words = record.name.lower().split()
        named = {role for role in _DIRECTIONS if role in words}
        if len(named) != 1:
            return False
        role = named.pop()
        others = {verb for verb in _DIRECTIONS.values() if verb != _DIRECTIONS[role]}
        return any(verb in record.purpose.lower() for verb in others)

    both = Capability(
        name="DXF writer", extra="export", module="ezdxf",
        purpose="writing and reading DXF drawings",
    )  # fmt: skip
    one_way = Capability(
        name="IFC writer", extra="ifc", module="ifcopenshell",
        purpose="exporting structural parts as IFC",
    )  # fmt: skip
    neutral = Capability(
        name="geometry kernel", extra="geometry", module="build123d",
        purpose="building solids and reading STEP",
    )  # fmt: skip
    assert misnamed(both), "the shape this gate exists for is not detected"
    assert not misnamed(one_way)
    assert not misnamed(neutral), "a name that claims no direction is not a violation"


def test_the_name_a_refusal_renders_is_the_capability_name():
    """The premise: the gate above is about `name` because that is what reaches the user."""
    from anvilate.capabilities import capability, install_remedy

    assert capability("export").name in install_remedy("export")
    assert capability("export").purpose not in install_remedy("export")

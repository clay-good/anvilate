"""`anvilate verify` has three answers, and it used to give the wrong one for a broken file.

A verdict and a refusal are different things. `FAIL  STEP integrity` says a part was read and
its geometry disagrees with the properties it declares; a refusal says no part was read. The
command folded every `GeometryError` into `"status": "fail"` and exit 1, so a truncated
export -- a half-finished write, an interrupted download -- reported a failed integrity
check, and a pipeline reading that exit code sent someone to inspect geometry the tool never
managed to parse.

`anvilate read` and `anvilate interfaces` answer 3 for the same file, and `verify` itself
answers 3 for a malformed attestation envelope, so the odd answer was this one. Nothing in
the suite pinned it.

The three answers are asserted together on purpose. Narrowing a verdict is easy to overdo:
the counter-test here is a file that reads perfectly well and whose declared volume has been
edited, which must still be a FAIL at exit 1. Without it, a change that refused everything
would pass.
"""

from __future__ import annotations

import json
import os
import pathlib
import subprocess
import sys

import pytest

from anvilate.cli import EXIT_BAD_REQUEST, EXIT_FAILED, EXIT_OK
from anvilate.export.gate import authorize_export
from anvilate.geometry import build_base_plate, write_step
from anvilate.packs.structural import BasePlate
from anvilate.units import Quantity

_REPO = pathlib.Path(__file__).resolve().parents[1]

#: Shapes a real broken export has: stopped mid-header, never written, or not STEP at all.
_UNREADABLE = {
    "truncated.step": "ISO-10303-21;\nHEADER;\n",
    "empty.step": "",
    "not-step.step": "this is not a STEP file at all\n",
}

#: The declared volume of the plate below, and a value it is not.
_DECLARED = "1.8E+06"
_TAMPERED = "1.7E+06"


def _run(*argv: str) -> tuple[int, str, str]:
    done = subprocess.run(
        [sys.executable, "-c", "import sys; from anvilate.cli import main; main()", *argv],
        capture_output=True,
        text=True,
        timeout=300,
        check=False,
        env={**os.environ, "PYTHONPATH": str(_REPO / "src")},
    )
    return done.returncode, done.stdout, done.stderr


@pytest.fixture(scope="module")
def sound_step(tmp_path_factory) -> pathlib.Path:
    """A STEP file this library wrote, which verifies against its own properties."""
    plate = BasePlate(
        name="bp1",
        width=Quantity.parse("300 mm"),
        depth=Quantity.parse("240 mm"),
        plate_thickness=Quantity.parse("25 mm"),
        plate_material="ASTM-A36",
        cantilever=Quantity.parse("50 mm"),
        axial_load=Quantity.parse("200 kN"),
        concrete_strength=Quantity.parse("25 MPa"),
    )
    folder = tmp_path_factory.mktemp("verify")
    return write_step(
        build_base_plate(plate),
        folder / "base.step",
        authorization=authorize_export(None, override=True),
    )


def test_a_sound_file_passes(sound_step):
    """The floor. Without it the other two could pass on a command that never works."""
    code, out, _err = _run("verify", str(sound_step))
    assert code == EXIT_OK
    assert out.splitlines()[0].startswith("PASS")


def test_a_readable_file_whose_declared_volume_is_wrong_is_still_a_failure(sound_step, tmp_path):
    """The counter-test: this is what a verdict of `fail` is for, and it must survive.

    The file parses, one solid transfers, and the volume it claims is not the volume it has.
    That is a statement about the part, so it stays `fail` and exit 1.
    """
    tampered = tmp_path / "tampered.step"
    text = sound_step.read_text(encoding="utf-8")
    assert text.count(_DECLARED) >= 1, "the plate no longer declares the volume this edits"
    tampered.write_text(text.replace(_DECLARED, _TAMPERED, 1), encoding="utf-8")

    code, out, err = _run("verify", str(tampered))
    assert code == EXIT_FAILED, f"a tampered property must still fail; stderr: {err[:200]}"
    assert out.splitlines()[0].startswith("FAIL")
    assert "volume differs" in out


@pytest.mark.parametrize("name", sorted(_UNREADABLE))
def test_a_file_the_kernel_cannot_parse_is_refused_not_failed(name, tmp_path):
    path = tmp_path / name
    path.write_text(_UNREADABLE[name], encoding="utf-8")
    code, out, err = _run("verify", str(path))
    assert code == EXIT_BAD_REQUEST, f"{name}: answered {code}, stdout {out[:120]!r}"
    assert "anvilate verify:" in err
    # No verdict was reached, so none is printed: a reader must not see FAIL or PASS.
    assert "FAIL" not in out and "PASS" not in out, f"{name} printed a verdict: {out[:120]!r}"


@pytest.mark.parametrize("name", sorted(_UNREADABLE))
def test_the_json_document_claims_no_verdict_for_a_file_it_could_not_read(name, tmp_path):
    """`"status": "fail"` in a document a pipeline parses is the same wrong answer."""
    path = tmp_path / name
    path.write_text(_UNREADABLE[name], encoding="utf-8")
    code, out, _err = _run("verify", str(path), "--format", "json")
    assert code == EXIT_BAD_REQUEST
    if out.strip():
        document = json.loads(out)
        assert document.get("status") != "fail", f"{name}: {out[:160]}"


def test_the_two_meanings_have_different_exception_types():
    """What the CLI branches on, asserted at the source rather than through the message."""
    from anvilate.geometry import UnreadableExchangeFile, _ExchangeGeometryError

    assert issubclass(UnreadableExchangeFile, _ExchangeGeometryError)
    # The narrow one must be narrow: catching the parent still catches it, but not the other
    # way round, which is what lets `verify` separate them.
    assert not issubclass(_ExchangeGeometryError, UnreadableExchangeFile)

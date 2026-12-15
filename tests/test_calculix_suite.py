"""CalculiX's own test suite, on the solver this library runs.

The CalculiX author ships each release's verification decks with the reference ``.dat`` and
``.frd`` the author's own build wrote (``ccx_2.24.test.tar.bz2`` from dhondt.de, 13,614,733 bytes,
SHA-256 788bfafb...6631531d, read 2026-12-15). They are GPL-licensed and not redistributed
here: point ``ANVILATE_CCX_SUITE`` at the unpacked ``CalculiX/ccx_2.24/test`` folder and
these tests run; without it they skip.

Nine decks are pinned, chosen for the keywords this library writes: ten-node tetrahedra
under static load, a frequency step with density, a tie, steady heat transfer and a
temperature field read into a static step. The suite's other ten-node decks are left out:
they refine their own mesh (``*REFINE MESH``), which this library never asks for (Netgen
meshes the part), and the refined mesh differs between builds: two of them land 0.8% and
2.3% off their reference on the conda-forge 2.24 build, warning of nodes not projected.
Every file is pinned by its SHA-256, so a different release's suite is refused by name
rather than compared against the wrong reference: re-pinning it is the version change
``SOLVER_VERSIONS`` gates.

Each deck runs through :func:`anvilate.fea.run_deck`, the same invocation, exit-code and
``*ERROR`` checks a T3 run gets, and is held to the suite's own rule (``datcheck.pl`` and
``frdcheck.pl``): the same number of ``.dat`` lines, no NaN, and every value within 0.1%
of the largest reference value in its block. The comparison here reads the fixed columns
itself, independent of this library's reader. That reader is then held to the author's
reference ``.frd`` files, a second writer's: it reads the same numbers from each reference
as from this run.
"""

from __future__ import annotations

import hashlib
import os
import re
import shutil
from pathlib import Path

import numpy as np
import pytest

from anvilate.cae import AnalysisDeck
from anvilate.fea import SolverError, _frd_blocks, find_solver, run_deck

_SUITE = os.environ.get("ANVILATE_CCX_SUITE")

#: Each deck: what it exercises, and the SHA-256 of its .inp, .dat.ref and .frd.ref (None
#: where the suite has no reference of that kind, or an empty one).
_PINNED = {
    "beam10p": (
        "C3D10 static, printed displacements and stresses",
        "a5d21bd2aa8970c0bfc042355e7c49e8d0ee91cb0187685a6a2c6762151673b4",
        "56baf8023edc48a09ef27fcadfa05495b32e10f4d485983905c2aebfca3c49bf",
        None,
    ),
    "segmentunsmooth": (
        "C3D10 static stress",
        "e83af5ae10039c74ca10d24b322578c5ac1c39780154ecb734522563ef6ec75e",
        None,
        "be52846a1c86e6a449e2d818a8d2d4698012151648eab02aa985b92764ba5d1b",
    ),
    "cubef2f3": (
        "C3D10 tied to C3D20 (*TIE), static stress",
        "fe341c1527633b61bdb44cfc9f0c4afba3d208c5529a55dffaeabb66e9272ccd",
        None,
        "969833c3f7fbd047f8fbf8ff4cb85dd8ccb7ad113407f9375605421a87af6f6d",
    ),
    "beamf": (
        "*FREQUENCY with *DENSITY: the eigenvalue table and mode shapes",
        "6981f48b9b6610a15786f467c01d980aae3363da934b67a675cdb8066c917a96",
        "f3242a2abef087e166472432e61327c33893ffa699b1e35fd058740397176f7a",
        "d50e84cb9817f2ed7ef4d781242c31d860cd4b5acf6eb6e4c66d065e0e19be62",
    ),
    "beamfsms": (
        "*FREQUENCY, mode shapes",
        "fb922a7c685d1df1e64154ebc9892c1453676c2ec1e7955c5e697e8dcbcacbd3",
        "dc7408d1cffaeb8ade90c84915490b870dc61b533d06b6d8220715a0773b1e24",
        "ab223cf7090a72f53e71323fda67c86c5747dac47b58480ba69314c32ae37ef5",
    ),
    "beamptied1": (
        "*TIE between two meshes, static",
        "2a56ef7bbd26dcaa126869bff95d51d63c5f4ff111ea9bab3cf33521eee04a0b",
        "b6bc95d9903caf57dac39e5e83fa8d31f8985a829431f497f30d65ac1afc057d",
        None,
    ),
    "beamhtbf": (
        "*HEAT TRANSFER, STEADY STATE with a face flux (*DFLUX)",
        "a32c5ea844545fce5164421f9d6023c45f3bdab02d204d121705b12785d2be4e",
        "dcf090c4df9f4b663a2c918ddff84c63adaf6ba8098b997ad7ffcfb053e42daa",
        None,
    ),
    "beamhtbo": (
        "*HEAT TRANSFER, STEADY STATE",
        "ffb0232d62b97aecd969aa8828a522e0409e1673b3c429aa93d495a8dcfdb39f",
        "96033fbf9f4569020195349e4a9b5c7c0902f11627c7555e2114446d01ddd701",
        None,
    ),
    "beamt": (
        "thermal stress: *EXPANSION, *INITIAL CONDITIONS and *TEMPERATURE",
        "489dcb981ee0a1054489d440e1a89f54493126dbb5dc5d2410aa9e757793dba1",
        "a8809ae25171f5f0a910dd0d360e3acef3cd758ec25696a675bdee53523ebde3",
        "84fdd3d0a6829693412d60a0b8eaca8bb519b2861ce947473edc5cc474a37edb",
    ),
}

# The suite's tolerance: 0.1% of the largest reference value in the block.
_TOLERANCE = 1e-3


def _suite() -> Path:
    if not _SUITE:
        pytest.skip("ANVILATE_CCX_SUITE names no unpacked CalculiX test suite")
    try:
        find_solver()
    except SolverError as missing:
        pytest.skip(f"no admitted CalculiX here: {missing}")
    return Path(_SUITE)


def _digest(path: Path) -> str | None:
    if not path.exists() or not path.stat().st_size:
        return None
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _blocks(lines: list[str], starts: str, ends: str | None) -> list[list[str]]:
    """The suite's blocks: .dat blocks split at blank lines, .frd ones from -5 to -3."""
    found: list[list[str]] = []
    inside = ends is None
    for line in lines:
        if ends is None:
            if not line.strip():
                found.append([])
            elif found:
                found[-1].append(line)
            else:
                found.append([line])
            continue
        if line.startswith(starts):
            found.append([])
            inside = True
        elif line.startswith(ends):
            inside = False
        elif inside and line.startswith(" -1"):
            found[-1].append(line)
    return found


def _dat_values(line: str) -> list[float | None]:
    values: list[float | None] = []
    for token in line.split()[1:]:
        values.append(float(token) if re.fullmatch(r"[-+]?\d*\.\d*(E[-+]?\d+)?", token, re.I)
                      else None)  # fmt: skip
    return values


def _frd_values(line: str) -> list[float]:
    # (1X,I2,I10,6E12.5): the values in twelve-wide columns after the node number.
    return [float(line[13 + 12 * k : 25 + 12 * k]) for k in range((len(line) - 13) // 12)]


def _worst(run: list[list[str]], reference: list[list[str]], values) -> float:
    """The largest difference over the largest reference value in its block."""
    worst = 0.0
    assert len(run) == len(reference)
    for got, want in zip(run, reference, strict=True):
        if any("time" in line or "P A R T" in line for line in want):
            continue
        rows = [values(line) for line in want]
        top = max((abs(v) for row in rows for v in row if v is not None), default=0.0)
        if top <= 1e-10:
            continue
        for row, line in zip(rows, got, strict=True):
            for v, w in zip(values(line), row, strict=True):
                if w is not None and abs(w) >= 1e-10:
                    worst = max(worst, abs(v - w) / top)
    return worst


def test_the_pinned_files_are_the_ones_the_tests_were_checked_against():
    suite = _suite()
    for name, (_what, *pins) in _PINNED.items():
        found = [_digest(suite / f"{name}{s}") for s in (".inp", ".dat.ref", ".frd.ref")]
        assert found == pins, (f"{name}: the suite at {suite} is not the CalculiX 2.24 "
                               "suite these decks were pinned from; re-pin it with the "
                               "version")  # fmt: skip


@pytest.mark.parametrize("name", sorted(_PINNED))
def test_a_suite_deck_reproduces_its_reference(name, tmp_path):
    suite = _suite()
    text = (suite / f"{name}.inp").read_bytes().decode("ascii", errors="replace")
    deck = AnalysisDeck(format="inp", text=text, nodes=1, elements=1, cases=(),
                        digest=hashlib.sha256(text.encode()).hexdigest())  # fmt: skip
    run = run_deck(deck, solver=find_solver(), folder=tmp_path / "run")
    _what, _inp, dat_pin, frd_pin = _PINNED[name]
    if dat_pin is not None:
        got = run.dat.read_bytes().decode("ascii", errors="replace").splitlines()
        want = (suite / f"{name}.dat.ref").read_bytes().decode("ascii", errors="replace")
        want_lines = want.splitlines()
        assert len(got) == len(want_lines) and not any("NaN" in line for line in got)
        worst = _worst(_blocks(got, "", None), _blocks(want_lines, "", None), _dat_values)
        assert worst <= _TOLERANCE, f"{name}.dat is {worst:.2%} off its reference"
    if frd_pin is not None:
        got = run.frd.read_bytes().decode("ascii", errors="replace").splitlines()
        reference = suite / f"{name}.frd.ref"
        want = reference.read_bytes().decode("ascii", errors="replace").splitlines()
        worst = _worst(_blocks(got, " -5", " -3"), _blocks(want, " -5", " -3"), _frd_values)
        assert worst <= _TOLERANCE, f"{name}.frd is {worst:.2%} off its reference"
        # This library's reader, on the author's file and on this run's.
        copy = tmp_path / "reference.frd"
        shutil.copy(reference, copy)
        version, theirs, _span = _frd_blocks(copy)
        _v, ours, _s = _frd_blocks(run.frd)
        assert version == "2.24" and len(theirs) == len(ours) > 0
        for (s1, k1, _a, d1, a1), (s2, k2, _b, d2, a2) in zip(theirs, ours, strict=True):
            assert (s1, k1, d1) == (s2, k2, d2)
            assert np.allclose(a1, a2, rtol=0, atol=_TOLERANCE * max(np.abs(a1).max(), 1e-10))


def test_the_comparison_finds_a_value_moved_by_a_tenth_of_a_percent():
    """The rule is only a gate if it can fail: a stress block whose largest value is 400
    and one value moved by 0.5 (0.125% of 400) is over the tolerance; moved by 0.3, under."""
    line = " -1{node:10d}{a:12.5E}{b:12.5E}"
    reference = [[line.format(node=1, a=400.0, b=10.0), line.format(node=2, a=-50.0, b=2.0)]]
    for moved, over in ((0.5, True), (0.3, False), (0.0, False)):
        run = [[line.format(node=1, a=400.0, b=10.0),
                line.format(node=2, a=-50.0 + moved, b=2.0)]]  # fmt: skip
        assert (_worst(run, reference, _frd_values) > _TOLERANCE) is over
    printed = [["       1  1.000000E+02  5.000000E+00"]]
    assert _worst([["       1  1.002000E+02  5.000000E+00"]], printed, _dat_values) == \
        pytest.approx(0.002)  # fmt: skip

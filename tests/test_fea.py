"""CalculiX found, run in a box, and read back.

Three layers, so most of this runs where no solver is installed (CI has none):

- the reader, on ``tests/calculix/job.frd`` and ``job.dat``: real ccx 2.24 output for the
  base plate meshed at 60 mm, fixed on ``west``, pulled 10 kN on ``east`` ("pull") and
  pressed 0.01 MPa on ``top`` ("press"). :func:`test_the_fixture_is_what_ccx_writes_today`
  regenerates it where a solver is installed, so it cannot drift from the program;
- discovery and the box, against small shell scripts standing in for ccx;
- the solver itself, against closed form, where one is installed.
"""

from __future__ import annotations

import copy
import dataclasses
import hashlib
import math
import os
import re
import shutil
import stat
import threading
import time
from pathlib import Path

import pytest

np = pytest.importorskip("numpy")

from anvilate.fea import (  # noqa: E402
    SOLVER_VERSIONS,
    Solver,
    SolverError,
    SolverRun,
    _SolverMissing,
    find_solver,
    read_results,
    run_deck,
)
from anvilate.refusal import CapabilityUnavailable, RefusalError  # noqa: E402

_FIXTURE = Path(__file__).parent / "calculix"
_POSIX = pytest.mark.skipif(os.name != "posix", reason="the stand-in solvers are sh scripts")


def _fixture_run(folder: Path = _FIXTURE, cases=("pull", "press")) -> SolverRun:
    solver = Solver(path=Path("ccx"), version="2.24", sha256="0" * 64, found_by="a test")
    return SolverRun(solver=solver, folder=folder, cases=tuple(cases), deck_digest="0" * 64)


def _copy_with(tmp_path: Path, old: str, new: str, *, count: int = 1) -> SolverRun:
    folder = tmp_path / "run"
    folder.mkdir()
    shutil.copy(_FIXTURE / "job.dat", folder / "job.dat")
    text = (_FIXTURE / "job.frd").read_text(encoding="ascii")
    assert old in text
    (folder / "job.frd").write_text(text.replace(old, new, count), encoding="ascii")
    return _fixture_run(folder)


def test_the_reader_takes_every_case_back_with_its_reactions():
    results = read_results(_fixture_run())
    assert results.version == "2.24"
    assert [c.name for c in results.cases] == ["pull", "press"]
    pull, press = results.case("pull"), results.case("press")
    assert pull.displacement_mm.shape == (364, 3) and pull.stress_mpa.shape == (364, 6)
    assert not np.isnan(pull.stress_mpa).any()
    # The supports hold exactly what was applied (the deck's fixed set prints upper case).
    assert pull.reactions_n["WEST"][0] == pytest.approx(-10_000.0, rel=1e-6)
    assert abs(pull.reactions_n["WEST"][1]) < 1e-6 and abs(pull.reactions_n["WEST"][2]) < 1e-6
    # 720 N of pressure, less the share applied on WEST's own nodes, which the solver's
    # total leaves out (it goes straight into the support).
    assert 700 < press.reactions_n["WEST"][2] < 720
    # The pull moves the plate along +x and stretches it; nothing moves at the clamp.
    assert pull.displacement_mm[:, 0].max() > 0.002
    assert (pull.von_mises_mpa >= 0).all()


def test_von_mises_is_the_textbook_formula():
    case = read_results(_fixture_run()).case("pull")
    s = case.stress_mpa[7]
    expected = np.sqrt(0.5 * ((s[0] - s[1]) ** 2 + (s[1] - s[2]) ** 2 + (s[2] - s[0]) ** 2)
                       + 3 * (s[3] ** 2 + s[4] ** 2 + s[5] ** 2))  # fmt: skip
    assert case.von_mises_mpa[7] == pytest.approx(expected)
    uniaxial = dataclasses.replace(case, stress_mpa=np.array([[100.0, 0, 0, 0, 0, 0]]))
    assert uniaxial.von_mises_mpa[0] == pytest.approx(100.0)
    shear = dataclasses.replace(case, stress_mpa=np.array([[0, 0, 0, 50.0, 0, 0]]))
    assert shear.von_mises_mpa[0] == pytest.approx(50.0 * np.sqrt(3))


@pytest.mark.parametrize(
    ("old", "new", "match"),
    [
        ("Version 2.24", "Version 2.19", r"written by CalculiX 2\.19; this reader was checked"),
        ("    1UVERSION", "    1UVERSIOX", "names no version before its results"),
        (
            "     364                                     1",
            "     364                                     2",
            "binary format 2; only the ASCII",
        ),  # fmt: skip
        (" -5  SXX ", " -5  SQQ ", r"STRESS holds \['SQQ'"),
        ("1ALL\n -1         1 ", "1ALL\n -1      9999 ", "node 9999 is not one of the 364"),
    ],
)
def test_a_file_the_reader_was_not_checked_against_is_refused(tmp_path, old, new, match):
    run = _copy_with(tmp_path, old, new)
    with pytest.raises(SolverError, match=match):
        read_results(run)


def test_a_displacement_larger_than_the_part_is_refused(tmp_path):
    """A body the supports do not hold (rollers along one axis, a load along another) is
    singular, and CalculiX 2.24 still finishes, writing displacements of 1e9 mm and
    reactions that do not balance the load. One node of the fixture moved 1e9 mm stands
    for it: no linear result moves more than the 300 mm plate itself."""
    run = _copy_with(tmp_path, " -1         1 0.00000E+00 0.00000E+00 0.00000E+00",
                     " -1         1 1.00000E+09 0.00000E+00 0.00000E+00")  # fmt: skip
    with pytest.raises(
        SolverError,
        match=r"case 'pull' moved 1e\+09 mm, more than the "
        r"part's own 300 mm: the supports do not hold",
    ):
        read_results(run)


def test_a_part_held_on_one_axis_alone_is_refused_not_read(tmp_path):
    """The run that slipped through: rollers along x only, so the plate is free to move in
    y and z and to rotate. CalculiX exits 0, finished, with no *ERROR."""
    from anvilate.cae import SolidMaterial, solid_deck
    from anvilate.units import Quantity

    solver = _ccx()
    mesh, cases, _deck = _plate_cases(60.0)
    steel = SolidMaterial(name="steel", source="x", youngs_modulus=Quantity.parse("200 GPa"),
                          poissons_ratio=0.3)  # fmt: skip
    deck = solid_deck(mesh, material=steel, fixed=[], rollers={"west": "x"}, cases=cases)
    run = run_deck(deck, solver=solver, folder=tmp_path / "run")
    with pytest.raises(SolverError, match="the supports do not hold the part"):
        read_results(run)


def test_a_truncated_or_mispaired_file_is_refused(tmp_path):
    folder = tmp_path / "cut"
    folder.mkdir()
    text = (_FIXTURE / "job.frd").read_text(encoding="ascii")
    (folder / "job.frd").write_text(text[: len(text) // 2], encoding="ascii")
    shutil.copy(_FIXTURE / "job.dat", folder / "job.dat")
    with pytest.raises(SolverError, match="ends inside a block"):
        read_results(_fixture_run(folder))
    with pytest.raises(SolverError, match=r"holds 2 step\(s\) and the deck 3 case"):
        read_results(_fixture_run(cases=("a", "b", "c")))
    dat = tmp_path / "dat"
    dat.mkdir()
    shutil.copy(_FIXTURE / "job.frd", dat / "job.frd")
    lines = (_FIXTURE / "job.dat").read_text(encoding="ascii").splitlines()
    (dat / "job.dat").write_text("\n".join(lines[:10]) + "\n", encoding="ascii")
    with pytest.raises(SolverError, match=r"job\.dat holds 1 step\(s\) and the results 2"):
        read_results(_fixture_run(dat))
    with pytest.raises(SolverError, match="no case named 'lift'"):
        read_results(_fixture_run()).case("lift")
    with pytest.raises(SolverError, match="run is a SolverRun"):
        read_results(str(_FIXTURE))


# --- discovery and the box, against stand-ins ----------------------------------------------


def _script(folder: Path, body: str) -> Path:
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / "ccx"
    path.write_text("#!/bin/sh\n" + body, encoding="utf-8")
    path.chmod(path.stat().st_mode | stat.S_IXUSR)
    return path


def _no_solver_anywhere(monkeypatch):
    monkeypatch.delenv("ANVILATE_CCX", raising=False)
    monkeypatch.delenv("CONDA_PREFIX", raising=False)
    monkeypatch.setenv("PATH", "")


def test_no_solver_is_a_missing_capability_naming_the_install_command(monkeypatch):
    _no_solver_anywhere(monkeypatch)
    with pytest.raises(_SolverMissing, match=r"conda install -c conda-forge calculix=2\.24") as e:
        find_solver()
    assert isinstance(e.value, CapabilityUnavailable)


@_POSIX
def test_discovery_order_and_the_version_gate(tmp_path, monkeypatch):
    _no_solver_anywhere(monkeypatch)
    good = _script(tmp_path / "good", 'echo; echo " This is Version 2.24"; echo; exit 201\n')
    old = _script(tmp_path / "old", 'echo " This is Version 2.19"\n')
    mute = _script(tmp_path / "mute", "echo hello\n")
    found = find_solver(good)
    assert (found.version, found.found_by) == ("2.24", "named by the caller")
    assert found.sha256 == hashlib.sha256(good.read_bytes()).hexdigest()
    assert str(found) == (f"CalculiX 2.24 at {good.resolve()} (named by the caller; sha256 "
                          f"{found.sha256[:12]})")  # fmt: skip
    monkeypatch.setenv("PATH", str(old.parent))
    with pytest.raises(SolverError, match=r"is CalculiX 2\.19; this release reads the files of"):
        find_solver()
    monkeypatch.setenv("CONDA_PREFIX", str(tmp_path / "env"))
    _script(tmp_path / "env" / "bin", 'echo "This is Version 2.24"\n')
    assert find_solver().found_by == "the active conda environment"
    monkeypatch.setenv("ANVILATE_CCX", str(mute))
    with pytest.raises(SolverError, match="did not say it is CalculiX"):
        find_solver()
    with pytest.raises(SolverError, match="is not an executable file"):
        find_solver(tmp_path / "nothing-here")
    with pytest.raises(SolverError, match="path is the path of a ccx executable"):
        find_solver(42)


def _deck():
    from anvilate.cae import AnalysisDeck

    text = "*HEADING\nstand-in\n"
    return AnalysisDeck(format="inp", text=text, nodes=1, elements=1, cases=("only",),
                        digest=hashlib.sha256(text.encode()).hexdigest())  # fmt: skip


def _stand_in(tmp_path: Path, body: str) -> Solver:
    path = _script(tmp_path / "bin", body)
    return Solver(path=path, version="2.24", sha256="0" * 64, found_by="a test")


def _gone(pid: int) -> bool:
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return True
    return False


def _wait_for(path: Path) -> int:
    for _ in range(200):
        if path.exists() and path.read_text().strip():
            return int(path.read_text())
        time.sleep(0.01)
    raise AssertionError(f"{path} was never written")


@_POSIX
@pytest.mark.parametrize("how", ["time", "cancel"])
def test_a_stopped_run_leaves_no_process_behind(tmp_path, how):
    """The stand-in starts a grandchild and sleeps. Stopping it kills the whole group."""
    pids = tmp_path / "grandchild.pid"
    solver = _stand_in(tmp_path, f"sleep 60 &\necho $! > {pids}\nwait\n")
    cancel = threading.Event()
    if how == "cancel":
        threading.Timer(0.5, cancel.set).start()
    start = time.monotonic()
    with pytest.raises(SolverError, match="cancelled" if how == "cancel" else "time limit"):
        run_deck(_deck(), solver=solver, folder=tmp_path / "run", cancel=cancel,
                 time_s=0.5 if how == "time" else 30.0)  # fmt: skip
    assert time.monotonic() - start < 10
    grandchild = _wait_for(pids)
    for _ in range(100):
        if _gone(grandchild):
            break
        time.sleep(0.01)
    assert _gone(grandchild), "the solver's child outlived the run"


@_POSIX
def test_the_solvers_own_word_is_not_taken_for_success(tmp_path):
    cases = {
        "error": (
            'echo " *ERROR in readinput: cannot open file job.inp"; exit 201\n',
            r"\*ERROR in readinput: cannot open file",
        ),
        "status": ("echo Job finished; touch job.frd; exit 3\n", "exit status 3"),
        "silent": ("touch job.frd; exit 0\n", "did not report 'Job finished'"),
        "nofile": ("echo Job finished; exit 0\n", "did not report|did not finish"),
    }
    for name, (body, match) in cases.items():
        solver = _stand_in(tmp_path / name, body)
        with pytest.raises(SolverError, match=match):
            run_deck(_deck(), solver=solver, folder=tmp_path / name / "run")
    solver = _stand_in(tmp_path / "ok", "echo Job finished; touch job.frd; env > env.txt\n")
    run = run_deck(_deck(), solver=solver, folder=tmp_path / "ok" / "run", threads=2)
    assert run.cases == ("only",) and (run.folder / "job.inp").read_text() == _deck().text
    assert str(run) == f"1 case(s) solved by CalculiX 2.24; files in {run.folder}"
    env = dict(line.split("=", 1) for line in (run.folder / "env.txt").read_text().splitlines()
               if "=" in line)  # fmt: skip
    assert env["HOME"] == str(run.folder) and env["OMP_NUM_THREADS"] == "2"
    assert "PYTHONPATH" not in env and "VIRTUAL_ENV" not in env


@_POSIX
def test_a_repeated_run_is_read_from_the_cache_and_starts_no_solver(tmp_path):
    """The spec's scenario "A repeated run costs nothing": the same deck on the same solver
    build is answered from the cache, labeled cached, with no process started. A different
    deck, solver build or thread count is a miss, and so is a stored file that no longer
    matches its digest: a damaged entry is solved again and replaced, never read."""
    count = tmp_path / "started"
    body = (f"echo run >> {count}; echo Job finished; echo frd-$$ > job.frd; "
            "echo dat > job.dat\n")  # fmt: skip
    solver = _stand_in(tmp_path, body)
    cache = tmp_path / "cache"

    def run(name, deck=None, solver=solver, threads=1):
        return run_deck(deck or _deck(), solver=solver, folder=tmp_path / name, cache=cache,
                        threads=threads)  # fmt: skip

    def started():
        return len(count.read_text().splitlines()) if count.exists() else 0

    first = run("a")
    assert not first.cached and started() == 1
    again = run("b")
    assert again.cached and started() == 1, "a hit started the solver"
    assert again.frd.read_bytes() == first.frd.read_bytes()
    assert again.dat.read_bytes() == first.dat.read_bytes()
    assert (again.folder / "job.inp").read_text() == _deck().text
    assert str(again).startswith("1 case(s) solved by CalculiX 2.24, read from the result cache")

    other = _deck().model_copy(update={"text": "*HEADING\nother\n",
                                       "digest": hashlib.sha256(b"*HEADING\nother\n")
                                       .hexdigest()})  # fmt: skip
    assert not run("c", deck=other).cached and started() == 2
    rebuilt = Solver(path=solver.path, version="2.24", sha256="1" * 64, found_by="a test")
    assert not run("d", solver=rebuilt).cached and started() == 3
    assert not run("e", threads=2).cached and started() == 4

    (entry,) = [p for p in cache.iterdir() if (p / "job.dat").read_text() == "dat\n"
                and (p / "job.frd").read_bytes() == first.frd.read_bytes()]  # fmt: skip
    (entry / "job.frd").write_text("damaged\n")
    healed = run("f")
    assert not healed.cached and started() == 5
    assert healed.frd.read_text() != "damaged\n"
    assert run("g").cached and started() == 5, "the re-solve did not replace the damaged entry"
    assert not [p for p in cache.iterdir() if p.name.startswith(".store-")]
    with pytest.raises(SolverError, match="cache is the path of a folder"):
        run_deck(_deck(), solver=solver, folder=tmp_path / "h", cache="")


@_POSIX
def test_a_run_refuses_what_it_cannot_run(tmp_path):
    solver = _stand_in(tmp_path, "exit 0\n")
    taken = tmp_path / "taken"
    taken.mkdir()
    (taken / "old.frd").write_text("x")
    with pytest.raises(SolverError, match="not a new or empty folder"):
        run_deck(_deck(), solver=solver, folder=taken)
    bdf = _deck().model_copy(update={"format": "bdf"})
    with pytest.raises(SolverError, match="reads the keyword deck"):
        run_deck(bdf, solver=solver, folder=tmp_path / "a")
    with pytest.raises(SolverError, match="deck is an AnalysisDeck"):
        run_deck("*HEADING", solver=solver, folder=tmp_path / "b")
    with pytest.raises(SolverError, match="solver is a Solver"):
        run_deck(_deck(), solver="ccx", folder=tmp_path / "c")
    for kwargs, match in (({"time_s": 0}, "time_s is a positive"),
                          ({"time_s": float("nan")}, "time_s is a positive"),
                          ({"threads": 1.5}, "threads is a whole number"),
                          ({"memory_mb": True}, "memory_mb is a positive"),
                          ({"cancel": True}, "cancel is a threading.Event")):  # fmt: skip
        with pytest.raises(SolverError, match=match):
            run_deck(_deck(), solver=solver, folder=tmp_path / "d", **kwargs)
    assert not (tmp_path / "d").exists(), "a refused run created its folder"


# --- the solver itself ---------------------------------------------------------------------


def _ccx() -> Solver:
    try:
        return find_solver()
    except SolverError as missing:
        pytest.skip(f"no admitted CalculiX here: {missing}")


def _plate_cases(size: float):
    pytest.importorskip("netgen")
    pytest.importorskip("build123d")
    from test_solid_mesh import _plate_solid  # noqa: I001

    from anvilate.cae import FaceLoad, SolidCase, SolidMaterial, solid_deck
    from anvilate.mesh import mesh_solid
    from anvilate.units import Quantity

    q = Quantity.parse
    mesh = mesh_solid(_plate_solid(), max_size_mm=size)
    steel = SolidMaterial(name="steel", source="x", youngs_modulus=q("200 GPa"),
                          poissons_ratio=0.3)  # fmt: skip
    cases = [SolidCase(name="pull", loads=(FaceLoad(tag="east", force=(
                 q("10000 N"), q("0 N"), q("0 N"))),)),
             SolidCase(name="press", loads=(
                 FaceLoad(tag="top", pressure=q("0.01 MPa")),))]  # fmt: skip
    return mesh, cases, solid_deck(mesh, material=steel, fixed=["west"], cases=cases)


def test_the_fixture_is_what_ccx_writes_today(tmp_path):
    solver = _ccx()
    _mesh, _cases, deck = _plate_cases(60.0)
    run = run_deck(deck, solver=solver, folder=tmp_path / "run")

    def body(path: Path) -> list[str]:
        return [x for x in path.read_text(encoding="ascii").splitlines()
                if not x.startswith(("    1UDATE", "    1UTIME", "    1UCOMPILETIME"))]  # fmt: skip

    assert body(run.frd) == body(_FIXTURE / "job.frd")
    assert body(run.dat) == body(_FIXTURE / "job.dat")


def test_a_pulled_plate_against_closed_form(tmp_path):
    """300 x 240 x 25 mm steel, fixed on one end, pulled 10 kN on the other.

    F L / (E A) = 10,000 x 300 / (200,000 x 6,000) = 0.0025 mm. The clamp also holds the
    Poisson contraction, which stiffens the plate slightly, so the solver reads 1.3% less;
    2% is the band. The supports carry exactly what was applied, and the mid-span stress
    is F / A = 1.667 MPa within 5% at every node on that plane.
    """
    solver = _ccx()
    mesh, _cases, deck = _plate_cases(20.0)
    results = read_results(run_deck(deck, solver=solver, folder=tmp_path / "run"))
    pull = results.case("pull")
    east = np.unique(mesh.faces["east"])
    assert pull.displacement_mm[east, 0].mean() == pytest.approx(0.0025, rel=0.02)
    assert pull.reactions_n["WEST"][0] == pytest.approx(-10_000.0, rel=1e-6)
    mid = np.abs(mesh.nodes_mm[:, 0]) < 1e-9
    assert mid.any()
    assert np.allclose(pull.stress_mpa[mid, 0], 10_000 / 6_000, rtol=0.05)


def test_the_reaction_total_leaves_out_the_load_on_the_supports_own_nodes(tmp_path):
    """The press case: 720 N on top, of which the nodes top shares with west take a part
    straight into the support. The solver's total is the rest, to the deck's precision."""
    from anvilate.cae import _case_forces

    solver = _ccx()
    mesh, cases, deck = _plate_cases(20.0)
    press = read_results(run_deck(deck, solver=solver, folder=tmp_path / "run")).case("press")
    forces = _case_forces(mesh, cases[1])
    on_support = forces[np.unique(mesh.faces["west"])].sum(axis=0)
    assert forces.sum(axis=0)[2] == pytest.approx(-720.0)
    assert -press.reactions_n["WEST"][2] == pytest.approx(forces.sum(axis=0)[2] - on_support[2],
                                                          rel=1e-5)  # fmt: skip
    assert on_support[2] < -1.0, "the case no longer loads the support's nodes; pick another"


def test_the_solver_decision_names_the_version_the_gate_admits():
    """D8 tells a user which CalculiX to install. A version added to SOLVER_VERSIONS, or one
    dropped from it, has to move the decision with it, or the page sends them to a solver
    `find_solver` refuses."""
    from anvilate.fea import SOLVER_VERSIONS

    page = (Path(__file__).resolve().parents[1] / "docs" / "design-decisions.md").read_text()
    decision = page[page.index("## D8.") :]
    stated = set(re.findall(r"CalculiX (\d+\.\d+)", decision))
    assert stated == set(SOLVER_VERSIONS), (stated, SOLVER_VERSIONS)
    assert "ANVILATE_CCX" in decision and "Nothing GPL ships with Anvilate" in decision


def test_the_versions_admitted_are_the_ones_read_here():
    assert SOLVER_VERSIONS == ("2.24",)
    assert "Version 2.24" in (_FIXTURE / "job.frd").read_text(encoding="ascii")


# --- the convergence gate ------------------------------------------------------------------


@pytest.mark.parametrize(
    ("values", "cells", "r21", "r32", "p", "extrapolated", "e_a21", "e_ext21", "gci"),
    [
        ((6.063, 5.972, 5.863), (18000, 8000, 4500), 1.5, 1.333, 1.53, 6.1685, 1.5, 1.7, 2.2),
        # The paper prints e_ext21 = 0.9% here, but its own printed extrapolated value gives
        # (10.8801 - 10.7880) / 10.8801 = 0.846%, and so does every order from 0.745 to
        # 0.755. The table disagrees with itself in that one cell; the rest of the column
        # holds, so the value derived from its own extrapolation is the one pinned.
        ((10.7880, 10.7250, 10.6050), (18000, 4500, 980), 2.0, 2.143, 0.75, 10.8801, 0.6, 0.8, 1.1),
        ((6.0042, 5.9624, 6.0909), (18000, 4500, 980), 2.0, 2.143, 1.51, 6.0269, 0.7, 0.4, 0.5),
    ],
)  # fmt: skip
def test_the_gci_procedure_reproduces_table_1_of_celik_and_others(values, cells, r21, r32, p,
                                                                   extrapolated, e_a21, e_ext21,
                                                                   gci):  # fmt: skip
    """J. Fluids Eng. 130(7) 078001 (2008), Table 1: a backward-facing step on 2-D grids,
    so the grid size goes as the square root of the cell count. Every printed cell."""
    from anvilate.fea import grid_convergence

    found = grid_convergence(values, cells, dimension=2)
    assert round(found.r21, 3) == r21 and round(found.r32, 3) == r32
    assert round(found.p, 2) == p
    assert round(found.extrapolated, 4) == extrapolated
    assert round(found.e_a21 * 100, 1) == e_a21
    assert round(found.e_ext21 * 100, 1) == e_ext21
    assert round(found.gci_fine * 100, 1) == gci
    assert found.oscillatory == (values[2] > values[1])  # only the third column turns back


def test_the_gate_names_a_singularity_and_never_passes_a_moving_value():
    from anvilate.fea import grid_convergence

    cells = (8000, 2000, 500)
    steady = grid_convergence((101.0, 100.0, 98.0), cells)
    assert steady.status == "converged" and steady.p is not None
    # The spec's own scenario: a peak that rises 18% then 21% under refinement.
    rising = grid_convergence((100 * 1.18 * 1.21, 100 * 1.18, 100.0), cells)
    assert rising.status == "diverging"
    swinging = grid_convergence((110.0, 100.0, 108.0), cells)
    assert swinging.status == "not converged" and swinging.oscillatory
    slowing = grid_convergence((112.0, 106.0, 90.0), cells)  # still 5.4% at the last step
    assert slowing.status == "not converged"
    flat = grid_convergence((5.0, 5.0, 5.0), cells)
    assert flat.status == "converged" and flat.p is None and flat.gci_fine is None
    assert str(rising).startswith("diverging: 100 -> 118 -> 142.78 on 500, 2000, 8000 cells")


@pytest.mark.parametrize(
    ("kwargs", "match"),
    [
        ({"values": (1.0, 2.0), "cells": (3, 2, 1)}, "values holds three entries"),
        ({"values": "abc", "cells": (3, 2, 1)}, "values holds three entries"),
        ({"values": (1.0, float("nan"), 2.0), "cells": (3, 2, 1)}, "finite numbers"),
        ({"values": (1.0, 2.0, 3.0), "cells": (1, 2, 3)}, "not finest first"),
        ({"values": (1.0, 2.0, 3.0), "cells": (3, 2, 0)}, "positive whole numbers"),
        ({"values": (0.0, 2.0, 3.0), "cells": (3, 2, 1)}, "a value of zero"),
        ({"values": (1.0, 2.0, 3.0), "cells": (3, 2, 1), "dimension": 4}, "dimension is 1"),
        ({"values": (1.0, 2.0, 3.0), "cells": (3, 2, 1), "gate": 1.5}, "gate is a fraction"),
    ],
)
def test_the_gate_refuses_what_it_cannot_judge(kwargs, match):
    from anvilate.fea import grid_convergence

    with pytest.raises(SolverError, match=match):
        grid_convergence(**kwargs)


def test_a_clamped_plate_converges_in_displacement_and_not_at_its_corner(tmp_path):
    """Three meshes of the pulled plate. Its end displacement settles; its peak stress
    sits where the clamp meets a free edge, a corner the theory gives no finite stress, and
    rises at every refinement: reported as diverging, at the clamp, never as a stress."""
    from anvilate.fea import convergence_study

    solver = _ccx()
    _mesh, cases, _deck = _plate_cases(60.0)
    from anvilate.cae import SolidMaterial
    from anvilate.units import Quantity
    from test_solid_mesh import _plate_solid

    steel = SolidMaterial(name="steel", source="x", youngs_modulus=Quantity.parse("200 GPa"),
                          poissons_ratio=0.3)  # fmt: skip
    study = convergence_study(_plate_solid(), sizes_mm=(24.0, 16.0, 10.7), material=steel,
                              fixed=["west"], cases=cases, solver=solver,
                              folder=tmp_path / "study")  # fmt: skip
    pull = study.peaks["pull"]
    assert pull["displacement"].status == "converged"
    assert pull["displacement"].values[0] == pytest.approx(0.0025, rel=0.02)
    assert pull["von Mises stress"].status == "diverging"
    assert study.at_mm["pull"]["von Mises stress"][0] == pytest.approx(-150.0)  # at the clamp
    assert study.cells[0] > study.cells[1] > study.cells[2]
    assert "pull, von Mises stress at (-150" in str(study)
    with pytest.raises(SolverError, match="not a new or empty folder"):
        convergence_study(_plate_solid(), sizes_mm=(24.0, 16.0, 10.7), material=steel,
                          fixed=["west"], cases=cases, solver=solver,
                          folder=tmp_path / "study")  # fmt: skip
    with pytest.raises(SolverError, match="fixed is a sequence of tags"):
        convergence_study(
            _plate_solid(),
            sizes_mm=(24.0, 16.0, 10.7),
            material=steel,
            fixed="west",
            cases=cases,
            solver=solver,
            folder=tmp_path / "x",
        )
    with pytest.raises(SolverError, match="coarsest first"):
        convergence_study(_plate_solid(), sizes_mm=(10.0, 16.0, 24.0), material=steel,
                          fixed=["west"], cases=cases, solver=solver,
                          folder=tmp_path / "other")  # fmt: skip


def test_the_solver_goes_into_a_bundles_bill_of_materials_by_its_digest():
    """add-local-fea 1.1: a bundle carrying T3 results lists the CalculiX that computed them,
    its version and the SHA-256 of the executable as CycloneDX `hashes`. Two builds of 2.24
    are told apart by the digest alone, and a BOM with no solver keeps its old bytes."""
    import json

    from anvilate.attestation import Component, EnvironmentBOM

    one = Solver(path=Path("ccx"), version="2.24", sha256="a" * 64, found_by="a test")
    other = Solver(path=Path("ccx"), version="2.24", sha256="b" * 64, found_by="a test")
    plain = EnvironmentBOM.of_this_environment()
    with_one = EnvironmentBOM.of_this_environment(extra=[one.component()])
    listed = {c["name"]: c for c in with_one.to_cyclonedx()["components"]}
    assert listed["CalculiX"] == {
        "type": "application",
        "name": "CalculiX",
        "version": "2.24",
        "hashes": [{"alg": "SHA-256", "content": "a" * 64}],
    }
    with_other = EnvironmentBOM.of_this_environment(extra=[other.component()])
    assert with_one.model_dump_json() != with_other.model_dump_json()
    assert "sha256" not in json.dumps(plain.model_dump(mode="json"))
    assert all("hashes" not in c for c in plain.to_cyclonedx()["components"])
    with pytest.raises(ValueError, match="64 lowercase hex"):
        Component(name="CalculiX", version="2.24", sha256="ABC")


def test_a_study_reads_each_case_at_its_place():
    from anvilate.fea import ConvergenceStudy, grid_convergence

    judged = grid_convergence((2.939, 2.528, 2.223), (10421, 2171, 853))
    solver = Solver(path=Path("ccx"), version="2.24", sha256="0" * 64, found_by="a test")
    study = ConvergenceStudy(sizes_mm=(24.0, 16.0, 10.7), cells=(10421, 2171, 853),
                             solver=solver, peaks={"pull": {"von Mises stress": judged}},
                             at_mm={"pull": {"von Mises stress": (-150.0, 120.0,
                                                                  25.0)}})  # fmt: skip
    assert str(study) == (
        "Three meshes of 853, 2171 and 10421 tetrahedra, solved by CalculiX 2.24:\n"
        f"  pull, von Mises stress at (-150, 120, 25) mm: {judged}"
    )
    cached = ConvergenceStudy(**{**study.__dict__, "cached": (True, True, False)})
    assert str(cached).startswith(
        "Three meshes of 853, 2171 and 10421 tetrahedra, solved by "
        "CalculiX 2.24, 2 of the three read from the result cache:"
    )
    assert cached.provenance.endswith(", 2 of the three read from the result cache")
    # add-local-fea 1.1: the result names the build of each program behind it.
    assert study.provenance == ("three meshes of 853, 2171 and 10421 tetrahedra, CalculiX "
                                "2.24 (sha256 000000000000)")  # fmt: skip
    meshed = ConvergenceStudy(**{**study.__dict__, "mesher": "netgen-mesher 6.2.2608"})
    assert meshed.provenance == (
        "three meshes of 853, 2171 and 10421 tetrahedra by "
        "netgen-mesher 6.2.2608, CalculiX 2.24 (sha256 000000000000)"
    )
    assert str(judged).startswith("diverging: 2.223 -> 2.528 -> 2.939 on 853, 2171, 10421 "
                                  "cells (changes 12.1% then 14.0%, gate 5%;")  # fmt: skip


def _thick_tube(inner: float, outer: float, length: float):
    """A thick tube standing on z = 0, its bore, outside, top and bottom tagged apart."""
    pytest.importorskip("build123d")
    from build123d import Align, Cylinder, GeomType

    from anvilate.geometry import BuiltGeometry

    low = (Align.CENTER, Align.CENTER, Align.MIN)
    shape = Cylinder(outer / 2, length, align=low) - Cylinder(inner / 2, length, align=low)
    faces: dict[str, tuple] = {}
    for face in shape.faces():
        if face.geom_type == GeomType.CYLINDER:
            tag = "bore" if face.bounding_box().size.X < (inner + outer) / 2 else "outside"
        else:
            tag = "top" if face.center().Z > length / 2 else "bottom"
        faces[tag] = (*faces.get(tag, ()), face)
    return BuiltGeometry(name="tube", pattern="test tube", shape=shape, faces=faces,
                         dimensions_mm={})  # fmt: skip


def test_a_thick_tube_under_bore_pressure_against_lame(tmp_path):
    """Lame's thick cylinder, open ends: bore 100 mm, outside 200 mm, 10 MPa inside.

    Hoop stress p (b^2 + a^2) / (b^2 - a^2) = 16.667 MPa at the bore and 2 p a^2 / (b^2 -
    a^2) = 6.667 MPa outside; the bore grows a p / E ((b^2 + a^2) / (b^2 - a^2) + nu) =
    0.004917 mm. The tube is held on its bottom, which spoils the answer near that end, so
    it is read 300 mm up a 400 mm tube, where the free top end is Lame's own condition. Each
    lands within 1% (they read 0.1% here). The radial stress at the bore, -p, reads 3.6%
    light: a nodal stress at a surface is extrapolated, so it is held to 5%.
    """
    solver = _ccx()
    pytest.importorskip("netgen")
    from anvilate.cae import FaceLoad, SolidCase, SolidMaterial, solid_deck
    from anvilate.mesh import mesh_solid
    from anvilate.units import Quantity

    a, b, p = 50.0, 100.0, 10.0
    mesh = mesh_solid(_thick_tube(2 * a, 2 * b, 400.0), max_size_mm=12.0)
    steel = SolidMaterial(name="steel", source="x", youngs_modulus=Quantity.parse("200 GPa"),
                          poissons_ratio=0.3)  # fmt: skip
    inside = FaceLoad(tag="bore", pressure=Quantity.parse(f"{p} MPa"))
    case = SolidCase(name="inside", loads=(inside,))
    deck = solid_deck(mesh, material=steel, fixed=["bottom"], cases=[case])
    found = read_results(run_deck(deck, solver=solver, folder=tmp_path / "run")).case("inside")

    xyz = mesh.nodes_mm
    r = np.hypot(xyz[:, 0], xyz[:, 1])
    radial = np.stack([xyz[:, 0] / r, xyz[:, 1] / r, 0 * r], axis=1)
    hoop = np.stack([-xyz[:, 1] / r, xyz[:, 0] / r, 0 * r], axis=1)
    s = found.stress_mpa
    tensor = np.zeros((len(s), 3, 3))
    for k, (i, j) in enumerate(((0, 0), (1, 1), (2, 2), (0, 1), (1, 2), (0, 2))):
        tensor[:, i, j] = tensor[:, j, i] = s[:, k]

    def along(direction):
        return np.einsum("ni,nij,nj->n", direction, tensor, direction)

    band = np.abs(xyz[:, 2] - 300.0) < 15.0
    at_bore, outside = band & np.isclose(r, a), band & np.isclose(r, b)
    assert at_bore.sum() > 10 and outside.sum() > 10
    k = (b**2 + a**2) / (b**2 - a**2)
    assert along(hoop)[at_bore].mean() == pytest.approx(p * k, rel=0.01)
    assert along(hoop)[outside].mean() == pytest.approx(2 * p * a**2 / (b**2 - a**2), rel=0.01)
    assert along(radial)[at_bore].mean() == pytest.approx(-p, rel=0.05)
    grows = np.einsum("ni,ni->n", found.displacement_mm, radial)[at_bore].mean()
    assert grows == pytest.approx(a * p / 200_000 * (k + 0.3), rel=0.01)


def test_a_cantilever_against_the_t1_beam_check(tmp_path):
    """A 25 mm square steel bar 500 mm long, clamped at its root, 100 N down at its tip, read
    against `cantilever_end_load`: F L^3 / (3 E I) = 0.640 mm at the tip, and M c / I at
    mid-span, the moment of a 250 mm cantilever, 9.600 MPa. The tip reads 0.2% short (the
    clamp's held Poisson contraction outweighs shear deflection at L/h = 20) and mid-span
    within 0.01%, so 1% bands both."""
    solver = _ccx()
    pytest.importorskip("netgen")
    from anvilate.analysis.beam import cantilever_end_load
    from anvilate.cae import FaceLoad, SolidCase, SolidMaterial, solid_deck
    from anvilate.mesh import mesh_solid
    from anvilate.units import Quantity

    q = Quantity.parse
    mesh = mesh_solid(_bar(500.0, 25.0), max_size_mm=6.0)
    steel = SolidMaterial(name="steel", source="x", youngs_modulus=q("200 GPa"),
                          poissons_ratio=0.3)  # fmt: skip
    down = FaceLoad(tag="tip", force=(q("0 N"), q("0 N"), q("-100 N")))
    deck = solid_deck(mesh, material=steel, fixed=["root"], cases=[SolidCase(name="tip",
                      loads=(down,))])  # fmt: skip
    found = read_results(run_deck(deck, solver=solver, folder=tmp_path / "run")).case("tip")

    def t1(length):
        return cantilever_end_load(force=q("100 N"), length=q(f"{length} mm"),
                                   second_moment=q(f"{25**4 / 12} mm**4"),
                                   extreme_fibre=q("12.5 mm"),
                                   elastic_modulus=q("200 GPa"))  # fmt: skip

    tip = np.unique(mesh.faces["tip"])
    assert -found.displacement_mm[tip, 2].mean() == pytest.approx(
        t1(500).max_deflection.to("mm").magnitude, rel=0.01)  # fmt: skip
    xyz = mesh.nodes_mm
    mid = np.isclose(xyz[:, 0], 250.0)
    top, bottom = mid & np.isclose(xyz[:, 2], 12.5), mid & np.isclose(xyz[:, 2], -12.5)
    assert top.any() and bottom.any()
    peak = t1(250).max_bending_stress.to("MPa").magnitude
    assert found.stress_mpa[top, 0].mean() == pytest.approx(peak, rel=0.01)
    assert found.stress_mpa[bottom, 0].mean() == pytest.approx(-peak, rel=0.01)
    # Read through the depth at mid-span, the section is all bending and no membrane.
    from anvilate.fea import linearized_stress

    section = linearized_stress(mesh, found, start_mm=(250, 0, -12.5), end_mm=(250, 0, 12.5))
    assert section.bending_mpa[0] == pytest.approx(-peak, rel=0.01)
    assert abs(section.membrane_mpa[0]) < 0.01 * peak


def _quadratic_field():
    """The plate mesh with a made-up stress that is quadratic in position: a ten-node
    tetrahedron with straight edges interpolates it exactly, so a read-off can be checked
    to rounding without a solver."""
    pytest.importorskip("netgen")
    from anvilate.fea import CaseResults
    from test_solid_deck import _plate_mesh

    mesh = _plate_mesh()

    def field(xyz):
        x, y, z = np.asarray(xyz, dtype=float).T
        return np.stack([1 + 0.01 * x + 0.002 * z**2, 2 - 0.03 * y + 0.001 * x * y,
                         0.5 * z, 0.0001 * x**2, -y * 0.01, 3 + 0 * x], axis=-1)  # fmt: skip

    case = CaseResults(name="made-up", displacement_mm=np.zeros_like(mesh.nodes_mm),
                       stress_mpa=field(mesh.nodes_mm))  # fmt: skip
    return mesh, case, field


def test_a_stress_read_at_a_distance_is_the_elements_own_interpolation():
    from anvilate.fea import stress_at_distance

    mesh, case, field = _quadratic_field()
    for start, toward, distance in (((-150, 0, 12.5), (1, 0, 0), 7.0),
                                    ((20, -120, 3), (0, 2, 0), 31.5),
                                    ((-40, 50, 0), (1, 1, 1), 10.0)):  # fmt: skip
        read = stress_at_distance(mesh, case, feature_mm=start, toward=toward,
                                  distance_mm=distance)  # fmt: skip
        point = np.asarray(start) + distance * np.asarray(toward) / np.linalg.norm(toward)
        assert np.allclose(read.at_mm, point)
        assert np.allclose(read.stress_mpa, field(point), atol=1e-9)
        assert f"read {distance:g} mm from" in read.label and "case made-up" in read.label
        assert str(read).startswith(f"{read.von_mises_mpa:.4g} MPa von Mises, read ")


def test_a_linearized_section_splits_membrane_from_bending():
    """Along a section of thickness t, a stress a + b u + c u^2 (u from the start) has the
    membrane part a + b t / 2 + c t^2 / 3, its mean, and the bending part, signed at the
    start, (6 / t^2) times the integral of it times (t/2 - u): -b t / 2 - c t^2 / 2.
    Simpson's rule is exact on that cubic, so both come out to rounding."""
    from anvilate.fea import linearized_stress

    mesh, case, field = _quadratic_field()
    section = linearized_stress(mesh, case, start_mm=(10, 20, 0), end_mm=(10, 20, 25))
    t = 25.0
    # At x = 10 the field's SXX is 1.1 + 0.002 u^2, its SZZ 0.5 u and its SZX constant.
    a, b, c = 1.1, 0.0, 0.002
    assert section.thickness_mm == pytest.approx(t)
    assert section.membrane_mpa[0] == pytest.approx(a + b * t / 2 + c * t**2 / 3, abs=1e-9)
    assert section.bending_mpa[0] == pytest.approx(-b * t / 2 - c * t**2 / 2, abs=1e-9)
    assert section.membrane_mpa[2] == pytest.approx(0.5 * t / 2, abs=1e-9)
    assert section.bending_mpa[2] == pytest.approx(-0.5 * t / 2, abs=1e-9)
    assert section.bending_mpa[5] == pytest.approx(0.0, abs=1e-9)  # a constant does not bend
    assert section.membrane_plus_bending_von_mises_mpa >= section.membrane_von_mises_mpa
    assert "linearized through 25 mm from (10, 20, 0) to (10, 20, 25) mm" in str(section)


@pytest.mark.parametrize(
    ("change", "message"),
    [
        ({"feature_mm": (0, 0)}, "feature_mm is three finite numbers"),
        ({"toward": (0, 0, 0)}, "toward is a direction into the part"),
        ({"distance_mm": 0}, "distance_mm is a positive number"),
        ({"distance_mm": True}, "distance_mm is a positive number"),
        ({"feature_mm": (150, 0, 10), "toward": (1, 0, 0)}, "is outside the mesh"),
    ],
)
def test_a_read_off_that_cannot_be_read_is_refused(change, message):
    from anvilate.fea import SolverError, stress_at_distance

    mesh, case, _field = _quadratic_field()
    arguments = {"feature_mm": (0, 0, 10), "toward": (0, 0, 1), "distance_mm": 5.0} | change
    with pytest.raises(SolverError, match=message):
        stress_at_distance(mesh, case, **arguments)


@pytest.mark.parametrize(
    ("change", "message"),
    [
        ({"end_mm": (0, 0, 0)}, "the same point"),
        ({"points": 40}, "points is an odd whole number"),
        ({"points": 3}, "points is an odd whole number"),
        ({"case": "made-up"}, "case is one CaseResults"),
        ({"mesh": None}, "mesh is the SolidMesh"),
    ],
)
def test_a_section_that_cannot_be_linearized_is_refused(change, message):
    from anvilate.fea import SolverError, linearized_stress

    mesh, case, _field = _quadratic_field()
    arguments = {"mesh": mesh, "case": case, "start_mm": (0, 0, 0), "end_mm": (0, 0, 25)}
    arguments |= change
    with pytest.raises(SolverError, match=message):
        linearized_stress(arguments.pop("mesh"), arguments.pop("case"), **arguments)


def _holed_quarter(half_width: float):
    """A quarter of a square plate 5 mm thick with a 40 mm hole at its centre, as the
    corner x, y >= 0: the hole's quarter at the origin, west and south the two cuts."""
    pytest.importorskip("build123d")
    from build123d import Align, Box, Cylinder, GeomType

    from anvilate.geometry import BuiltGeometry

    shape = (Box(half_width, half_width, 5, align=(Align.MIN,) * 3)
             - Cylinder(20, 5, align=(Align.CENTER, Align.CENTER, Align.MIN)))  # fmt: skip
    faces = {}
    for face in shape.faces():
        c = face.center()
        if face.geom_type == GeomType.CYLINDER:
            tag = "hole"
        elif np.isclose(c.Z, 0) or np.isclose(c.Z, 5):
            tag = "bottom" if np.isclose(c.Z, 0) else "top"
        elif np.isclose(c.X, 0) or np.isclose(c.Y, 0):
            tag = "west" if np.isclose(c.X, 0) else "south"
        else:
            tag = "east" if np.isclose(c.X, half_width) else "north"
        faces[tag] = (face,)
    return BuiltGeometry(name="holed", pattern="test plate with a hole", shape=shape,
                         faces=faces, dimensions_mm={})  # fmt: skip


def _peak_at_the_hole(half_width, folder):
    from anvilate.cae import FaceLoad, SolidCase, SolidMaterial, solid_deck
    from anvilate.mesh import mesh_solid
    from anvilate.units import Quantity

    mesh = mesh_solid(_holed_quarter(half_width), max_size_mm=half_width / 10,
                      sizes_mm={"hole": 2.0})  # fmt: skip
    steel = SolidMaterial(name="steel", source="x", youngs_modulus=Quantity.parse("200 GPa"),
                          poissons_ratio=0.3)  # fmt: skip
    pull = SolidCase(name="pull", loads=(FaceLoad(tag="east", pressure=Quantity.parse("-10 MPa")),))
    deck = solid_deck(mesh, material=steel, fixed=(), cases=[pull],
                      rollers={"west": "x", "south": "y", "bottom": "z"})  # fmt: skip
    found = read_results(run_deck(deck, solver=_ccx(), folder=folder)).case("pull")
    xyz = mesh.nodes_mm
    side = np.isclose(xyz[:, 0], 0) & np.isclose(xyz[:, 1], 20)  # the hole's edge, across
    assert side.sum() >= 3
    assert found.reactions_n["WEST"][0] == pytest.approx(-10 * half_width * 5, rel=1e-6)
    return float(found.stress_mpa[side, 0].mean())


def test_a_plate_with_a_hole_against_the_t1_concentration(tmp_path):
    """A 40 mm hole in a plate pulled at 10 MPa, a quarter model on symmetry rollers, read
    against `elliptical_hole_stress_concentration`: a circle's K_t is Inglis's 3, exact for
    an infinitely wide plate, so the stress across the load at the hole's edge is 30 MPa.

    A finite plate concentrates a little more, and less the wider it is: averaged through
    the thickness, 30.85 MPa at 400 mm wide (W/d = 10), 30.25 at 800 (0.8%) and 30.04 at
    1600. The wide plate is held to 2% and must sit closer than the narrow one."""
    pytest.importorskip("netgen")
    from anvilate.analysis.stress import elliptical_hole_stress_concentration
    from anvilate.units import Quantity

    radius = Quantity.parse("20 mm")
    kt = elliptical_hole_stress_concentration(semi_axis_across_load=radius,
                                              semi_axis_along_load=radius)  # fmt: skip
    assert kt == pytest.approx(3.0)
    narrow = _peak_at_the_hole(200.0, tmp_path / "narrow")
    wide = _peak_at_the_hole(400.0, tmp_path / "wide")
    assert wide == pytest.approx(10 * kt, rel=0.02)
    assert 10 * kt < wide < narrow


# --- natural frequencies -------------------------------------------------------------------


def _bar(length: float, side: float):
    """A square bar along +x from x = 0, its end faces tagged root and tip."""
    pytest.importorskip("build123d")
    from build123d import Align, Box

    from anvilate.geometry import BuiltGeometry

    shape = Box(length, side, side, align=(Align.MIN, Align.CENTER, Align.CENTER))
    faces = {}
    for k, face in enumerate(shape.faces()):
        x = round(face.normal_at().X)
        faces[{1: "tip", -1: "root"}.get(x, f"side{k}")] = (face,)
    return BuiltGeometry(name="bar", pattern="test bar", shape=shape, faces=faces,
                         dimensions_mm={})  # fmt: skip


def _cantilever_modal_deck(size: float, modes: int = 4):
    pytest.importorskip("netgen")
    from anvilate.cae import SolidMaterial, modal_deck
    from anvilate.mesh import mesh_solid
    from anvilate.units import Quantity

    steel = SolidMaterial(name="steel", source="x", youngs_modulus=Quantity.parse("200 GPa"),
                          poissons_ratio=0.3, density=Quantity.parse("7850 kg/m**3"))  # fmt: skip
    return modal_deck(mesh_solid(_bar(400.0, 20.0), max_size_mm=size), material=steel,
                      fixed=["root"], modes=modes)  # fmt: skip


_MODAL = _FIXTURE / "modal"


def test_the_modal_reader_takes_back_each_frequency_and_its_shape():
    """``tests/calculix/modal``: ccx 2.24's four lowest modes of a 400 x 20 x 20 mm steel
    bar held at one end, meshed at 20 mm. A square bar bends alike both ways, so they pair."""
    from anvilate.fea import read_modes

    modes = read_modes(_fixture_run(_MODAL, cases=("modes",)))
    assert modes.version == "2.24" and len(modes.frequencies_hz) == 4
    f = modes.frequencies_hz
    # One element across the bar at 20 mm, so each pair splits by up to 0.1%.
    assert f[0] == pytest.approx(f[1], rel=2e-3) and f[2] == pytest.approx(f[3], rel=2e-3)
    assert 95 < f[0] < 110 and 600 < f[2] < 680
    assert all(shape.shape == modes.shapes[0].shape for shape in modes.shapes)
    assert str(modes).startswith("4 natural frequencies (Hz): ")


def test_the_modal_reader_refuses_a_pairing_it_cannot_make(tmp_path):
    from anvilate.fea import read_modes

    def copy(frd_edit=None, dat_edit=None):
        folder = tmp_path / f"run{len(list(tmp_path.iterdir()))}"
        folder.mkdir()
        for name, edit in (("job.frd", frd_edit), ("job.dat", dat_edit)):
            text = (_MODAL / name).read_text(encoding="ascii")
            (folder / name).write_text(edit(text) if edit else text, encoding="ascii")
        return _fixture_run(folder, cases=("modes",))

    with pytest.raises(SolverError, match="holds no eigenvalue table"):
        read_modes(copy(dat_edit=lambda t: t.replace("E I G E N V A L U E", "E I G E N")))
    with pytest.raises(SolverError, match=r"holds 4 mode shape\(s\) and job\.dat 3"):
        read_modes(copy(dat_edit=lambda t: re.sub(r"\n +4 +\S+ +\S+ +\S+ +\S+\n", "\n\n", t,
                                                   count=1)))  # fmt: skip
    with pytest.raises(SolverError, match="mode 1: job.frd says"):
        read_modes(copy(frd_edit=lambda t: re.sub(r"(  100CL  101 )\S+", r"\g<1>1.000000000",
                                                   t, count=1)))  # fmt: skip
    with pytest.raises(SolverError, match=r"holds 0 step\(s\)"):
        read_results(_fixture_run(_MODAL, cases=("modes",)))
    with pytest.raises(SolverError, match="run is a SolverRun"):
        read_modes(str(_MODAL))


def test_a_modal_deck_refuses_what_it_cannot_say():
    pytest.importorskip("netgen")
    from anvilate.cae import DeckError, SolidMaterial, modal_deck
    from anvilate.mesh import mesh_solid
    from anvilate.units import Quantity

    mesh = mesh_solid(_bar(400.0, 20.0), max_size_mm=40.0)
    plain = SolidMaterial(name="steel", source="x", youngs_modulus=Quantity.parse("200 GPa"),
                          poissons_ratio=0.3)  # fmt: skip
    dense = plain.model_copy(update={"density": Quantity.parse("7850 kg/m**3")})
    for kwargs, match in (({"material": plain}, "states no density"),
                          ({"modes": 0}, "modes is a whole number from 1 to 100"),
                          ({"modes": True}, "modes is a whole number"),
                          ({"fixed": "root"}, "fixed is a sequence of tags"),
                          ({"fixed": []}, "fixed names no tag"),
                          ({"fixed": ["base"]}, "'base' is not a tag of this mesh")):  # fmt: skip
        arguments = {"material": dense, "fixed": ["root"], "modes": 4, **kwargs}
        with pytest.raises(DeckError, match=match):
            modal_deck(mesh, **arguments)
    with pytest.raises(DeckError, match="mesh is a SolidMesh"):
        modal_deck("mesh", material=dense, fixed=["root"], modes=4)
    with pytest.raises(ValueError, match=r"density is .*; it is a positive \[mass\]"):
        SolidMaterial(name="s", source="x", youngs_modulus=Quantity.parse("200 GPa"),
                      poissons_ratio=0.3, density=Quantity.parse("7850 kg/m**2"))  # fmt: skip
    text = modal_deck(mesh, material=dense, fixed=["root"], modes=4).text
    assert "*DENSITY\n7.85e-09\n" in text and "*FREQUENCY\n4\n" in text
    assert "*CLOAD" not in text and text.count("*STEP") == 1


def test_the_modal_fixture_is_what_ccx_writes_today(tmp_path):
    solver = _ccx()
    run = run_deck(_cantilever_modal_deck(20.0), solver=solver, folder=tmp_path / "run")

    def body(path: Path) -> list[str]:
        return [x for x in path.read_text(encoding="ascii").splitlines()
                if not x.startswith(("    1UDATE", "    1UTIME", "    1UCOMPILETIME"))]  # fmt: skip

    assert body(run.frd) == body(_MODAL / "job.frd")
    assert body(run.dat) == body(_MODAL / "job.dat")


def test_a_cantilever_bar_rings_at_euler_bernoulli(tmp_path):
    """400 x 20 x 20 mm steel, clamped at one end. Euler-Bernoulli: f = (beta^2 / 2 pi)
    sqrt(EI / (rho A L^4)), beta L = 1.8751 and 4.6941, so 101.92 Hz and 638.6 Hz. The bar
    is 20 sides long, so the first lands within 0.5%; the second sits 1% low, where shear
    and rotary inertia, which beam theory leaves out, begin to count; it is held to 2%."""
    from anvilate.fea import read_modes

    solver = _ccx()
    modes = read_modes(run_deck(_cantilever_modal_deck(8.0), solver=solver,
                                folder=tmp_path / "run"))  # fmt: skip
    e, i, rho, area, length = 200_000.0, 20.0**4 / 12, 7.85e-9, 400.0, 400.0
    root = np.sqrt(e * i / (rho * area * length**4)) / (2 * np.pi)
    f = modes.frequencies_hz
    assert f[0] == pytest.approx(1.875104**2 * root, rel=0.005)
    assert f[1] == pytest.approx(f[0], rel=1e-3)
    assert f[2] == pytest.approx(4.694091**2 * root, rel=0.02)


# --- steady heat transfer ------------------------------------------------------------------


def _conducting(conductivity: str = "50 W/(m*K)"):
    from anvilate.cae import SolidMaterial
    from anvilate.units import Quantity

    return SolidMaterial(name="steel", source="x", youngs_modulus=Quantity.parse("200 GPa"),
                         poissons_ratio=0.3,
                         conductivity=Quantity.parse(conductivity))  # fmt: skip


def _heated_bar_deck(size: float):
    """The 400 x 20 x 20 mm bar held at 20 degC at its root, heated by 5 mW/mm^2 at its tip
    and 0.05 mW/mm^3 inside, one side convecting to 20 degC at 10 W/(m^2 K)."""
    pytest.importorskip("netgen")
    from anvilate.cae import Film, FixedTemperature, HeatFlux, HeatGeneration, thermal_deck
    from anvilate.mesh import mesh_solid
    from anvilate.units import Quantity

    bar = _bar(400.0, 20.0)
    side = next(tag for tag in bar.faces if tag.startswith("side"))
    return thermal_deck(
        mesh_solid(bar, max_size_mm=size), material=_conducting(),
        temperatures=[FixedTemperature(tag="root", temperature=Quantity.parse("20 degC"),
                                       source="x")],
        fluxes=[HeatFlux(tag="tip", flux=Quantity.parse("5 mW/mm**2"), source="x")],
        films=[Film(tag=side, sink=Quantity.parse("20 degC"),
                    coefficient=Quantity.parse("10 W/(m**2*K)"), source="x")],
        generation=HeatGeneration(rate=Quantity.parse("0.05 MW/m**3"), source="x"),
    )  # fmt: skip


_THERMAL = _FIXTURE / "thermal"


def test_the_temperature_reader_takes_back_the_field():
    """``tests/calculix/thermal``: ccx 2.24's temperatures for the heated bar at 20 mm."""
    from anvilate.fea import read_temperatures

    field = read_temperatures(_fixture_run(_THERMAL, cases=("heat",)))
    assert field.version == "2.24"
    assert field.temperature_c.min() == pytest.approx(20.0, abs=1e-6)
    # Without the film the tip reaches 20 + 40 + 80 = 140 degC (the closed-form test below);
    # the film on one side carries some of the heat away, so the peak is lower.
    assert 20 < field.peak_c < 140
    assert str(field).startswith("temperatures from 20 to ")
    with pytest.raises(SolverError, match=r"holds 0 temperature block\(s\)"):
        read_temperatures(_fixture_run(_MODAL, cases=("modes",)))
    with pytest.raises(SolverError, match=r"holds 0 step\(s\) and the deck 1"):
        read_results(_fixture_run(_THERMAL, cases=("heat",)))
    with pytest.raises(SolverError, match="run is a SolverRun"):
        read_temperatures(str(_THERMAL))


def test_a_thermal_deck_says_each_input_where_calculix_reads_it():
    from anvilate.cae import FixedTemperature, thermal_deck
    from anvilate.units import Quantity

    text = _heated_bar_deck(40.0).text
    assert "*CONDUCTIVITY\n50.0\n" in text and "*HEAT TRANSFER, STEADY STATE\n1., 1.\n" in text
    assert "root, 11, 11, 20.0\n" in text and "EALL, BF, 0.05\n" in text
    assert re.search(r"\n\d+, S[1-4], 5\.0\n", text)
    assert re.search(r"\n\d+, F[1-4], 20\.0, 0\.01\n", text)
    assert "*ELASTIC" not in text and "*NODE FILE\nNT\n" in text
    # Kelvin is converted, not copied.
    pytest.importorskip("netgen")
    from anvilate.mesh import mesh_solid

    mesh = mesh_solid(_bar(400.0, 20.0), max_size_mm=40.0)
    hot = FixedTemperature(tag="root", temperature=Quantity.parse("373.15 K"), source="x")
    assert "root, 11, 11, 100.0\n" in thermal_deck(mesh, material=_conducting(),
                                                   temperatures=[hot]).text  # fmt: skip


def test_each_tag_face_becomes_one_element_face():
    """Every boundary triangle of a tag is exactly one face of one element, by the manual's
    face numbering; the count is the tag's own."""
    pytest.importorskip("netgen")
    from anvilate.cae import _TET_FACES, _element_faces
    from anvilate.mesh import mesh_solid

    mesh = mesh_solid(_bar(400.0, 20.0), max_size_mm=20.0)
    for tag in mesh.faces:
        faces = _element_faces(mesh, tag)
        assert len(faces) == len(mesh.faces[tag])
        triangles = {frozenset(int(n) for n in t[:3]) for t in mesh.faces[tag]}
        for element, face in faces:
            row = mesh.elements[element - 1]
            assert frozenset(int(row[k]) for k in _TET_FACES[face]) in triangles


def test_a_thermal_deck_refuses_what_it_cannot_say():
    pytest.importorskip("netgen")
    from anvilate.cae import (
        DeckError,
        Film,
        FixedTemperature,
        HeatFlux,
        HeatGeneration,
        thermal_deck,
    )
    from anvilate.mesh import mesh_solid
    from anvilate.units import Quantity

    q = Quantity.parse
    mesh = mesh_solid(_bar(400.0, 20.0), max_size_mm=40.0)
    held = [FixedTemperature(tag="root", temperature=q("20 degC"), source="x")]
    flux = [HeatFlux(tag="tip", flux=q("5 mW/mm**2"), source="x")]
    cases = (
        ({"material": _conducting().model_copy(update={"conductivity": None})},
         "states no conductivity"),
        ({"temperatures": [], "fluxes": flux}, "the heat has nowhere to go"),
        ({"temperatures": [FixedTemperature(tag="base", temperature=q("20 degC"),
                                            source="x")]},
         "'base' in temperatures is not a tag"),
        ({"temperatures": held * 2}, "a tag is held at two temperatures"),
        ({"fluxes": [HeatFlux(tag="lid", flux=q("1 mW/mm**2"), source="x")]},
         "'lid' in fluxes is not a tag"),
        ({"generation": q("1 MW/m**3")}, "generation is a HeatGeneration"),
    )  # fmt: skip
    for kwargs, match in cases:
        arguments = {"material": _conducting(), "temperatures": held, **kwargs}
        with pytest.raises(DeckError, match=match):
            thermal_deck(mesh, **arguments)
    with pytest.raises(DeckError, match="mesh is a SolidMesh"):
        thermal_deck("mesh", material=_conducting(), temperatures=held)
    with pytest.raises(RefusalError, match="temperatures is a sequence of FixedTemperature"):
        thermal_deck(mesh, material=_conducting(), temperatures=held[0])
    for build, match in (
        (lambda: _conducting("50 W/m"), r"conductivity is .*; it is a positive \[power\]"),
        (lambda: _conducting("-50 W/(m*K)"), "conductivity is .*; it is a positive"),
        (lambda: FixedTemperature(tag="t", temperature=q("20 m"), source="x"),
         r"temperature is 20 m.*; it is a \[temperature\]"),
        (lambda: HeatFlux(tag="t", flux=q("5 W"), source="x"), r"it is a \[power\] / \[area\]"),
        (lambda: Film(tag="t", sink=q("5 W"), coefficient=q("1 W/(m**2*K)"), source="x"),
         r"sink is .*; it is a \[temperature\]"),
        (lambda: Film(tag="t", sink=q("5 degC"), coefficient=q("0 W/(m**2*K)"), source="x"),
         "coefficient is .*; it is a positive"),
        (lambda: HeatGeneration(rate=q("5 W/m**2"), source="x"), r"\[power\] / \[volume\]"),
    ):  # fmt: skip
        with pytest.raises(ValueError, match=match):
            build()


def test_the_thermal_fixture_is_what_ccx_writes_today(tmp_path):
    solver = _ccx()
    run = run_deck(_heated_bar_deck(20.0), solver=solver, folder=tmp_path / "run")

    def body(path: Path) -> list[str]:
        return [x for x in path.read_text(encoding="ascii").splitlines()
                if not x.startswith(("    1UDATE", "    1UTIME", "    1UCOMPILETIME"))]  # fmt: skip

    assert body(run.frd) == body(_THERMAL / "job.frd")


def test_a_bar_heated_at_its_tip_and_inside_against_closed_form(tmp_path):
    """One-dimensional conduction, root held at T0, flux q into the tip, generation g
    inside, the sides insulated: T(x) = T0 + q x / k + g (L x - x^2 / 2) / k. The profile
    is quadratic, which a ten-node tetrahedron holds exactly; what is left is the .frd's
    six significant figures, so every node lands within 1e-3 K."""
    pytest.importorskip("netgen")
    from anvilate.cae import FixedTemperature, HeatFlux, HeatGeneration, thermal_deck
    from anvilate.fea import read_temperatures
    from anvilate.mesh import mesh_solid
    from anvilate.units import Quantity

    solver = _ccx()
    q = Quantity.parse
    mesh = mesh_solid(_bar(400.0, 20.0), max_size_mm=10.0)
    deck = thermal_deck(
        mesh, material=_conducting(),
        temperatures=[FixedTemperature(tag="root", temperature=q("20 degC"), source="x")],
        fluxes=[HeatFlux(tag="tip", flux=q("0.5 W/cm**2"), source="x")],
        generation=HeatGeneration(rate=q("0.05 MW/m**3"), source="x"),
    )  # fmt: skip
    field = read_temperatures(run_deck(deck, solver=solver, folder=tmp_path / "run"))
    x = mesh.nodes_mm[:, 0]
    exact = 20.0 + 5.0 * x / 50.0 + 0.05 * (400.0 * x - x**2 / 2) / 50.0
    assert np.abs(field.temperature_c - exact).max() < 1e-3
    assert field.peak_c == pytest.approx(140.0, abs=1e-3)
    assert field.at(mesh, "tip") == pytest.approx((140.0, 140.0), abs=1e-3)


def test_a_tube_wall_convecting_outside_against_closed_form(tmp_path):
    """A tube wall, bore 100 mm held at 100 degC, outside convecting to 20 degC at 1,000
    W/(m^2 K), ends insulated: Q' = (Ti - Tsink) / (ln(b/a) / 2 pi k + 1 / 2 pi b h) per
    unit length, T(r) = Ti - Q' ln(r/a) / 2 pi k. The outside lands at 53.525 degC. The
    profile is logarithmic, which a quadratic element only approaches; every node lands
    within 0.1 K at 12 mm."""
    pytest.importorskip("netgen")
    from anvilate.cae import Film, FixedTemperature, thermal_deck
    from anvilate.fea import read_temperatures
    from anvilate.mesh import mesh_solid
    from anvilate.units import Quantity

    solver = _ccx()
    q = Quantity.parse
    mesh = mesh_solid(_thick_tube(100.0, 200.0, 100.0), max_size_mm=12.0)
    deck = thermal_deck(
        mesh, material=_conducting(),
        temperatures=[FixedTemperature(tag="bore", temperature=q("100 degC"), source="x")],
        films=[Film(tag="outside", sink=q("20 degC"), coefficient=q("1000 W/(m**2*K)"),
                    source="x")],
    )  # fmt: skip
    field = read_temperatures(run_deck(deck, solver=solver, folder=tmp_path / "run"))
    a, b, k, h = 50.0, 100.0, 50.0, 1.0
    per_length = 80.0 / (np.log(b / a) / (2 * np.pi * k) + 1 / (2 * np.pi * b * h))
    r = np.hypot(mesh.nodes_mm[:, 0], mesh.nodes_mm[:, 1])
    exact = 100.0 - per_length * np.log(r / a) / (2 * np.pi * k)
    assert np.abs(field.temperature_c - exact).max() < 0.1
    low, high = field.at(mesh, "outside")
    assert (low + high) / 2 == pytest.approx(53.525, abs=0.05)


def test_a_face_flux_lands_where_its_nodal_heats_do(tmp_path):
    """The face numbering, checked by CalculiX itself. A flux written per element face
    (``*DFLUX``, by the manual's face numbers) must give the field the same flux gives as
    the nodal heats it is equivalent to (``*CFLUX``, the shape-function integrals the
    static deck already loads faces with). ``side4`` of this bar meets its elements on a
    face other than 1 and 4, which the tip and the tube's outside never do, so a face number
    mapped to the wrong corners moves heat inside the bar and the two fields part; with the
    numbering right they agree to the .frd's six figures."""
    pytest.importorskip("netgen")
    from anvilate.cae import (
        FixedTemperature,
        HeatFlux,
        _element_faces,
        _f,
        _face_integrals,
        thermal_deck,
    )
    from anvilate.fea import read_temperatures
    from anvilate.mesh import mesh_solid
    from anvilate.units import Quantity

    solver = _ccx()
    q = Quantity.parse
    mesh = mesh_solid(_bar(400.0, 20.0), max_size_mm=20.0)
    faces = {f for _e, f in _element_faces(mesh, "side4")}
    assert faces - {1, 4}, faces
    deck = thermal_deck(
        mesh, material=_conducting(),
        temperatures=[FixedTemperature(tag="root", temperature=q("20 degC"), source="x")],
        fluxes=[HeatFlux(tag="side4", flux=q("1 mW/mm**2"), source="x")],
    )  # fmt: skip
    by_face = read_temperatures(run_deck(deck, solver=solver, folder=tmp_path / "face"))

    triangles = mesh.faces["side4"]
    _vector, scalar = _face_integrals(mesh.nodes_mm[triangles])
    heat = np.zeros(len(mesh.nodes_mm))
    np.add.at(heat, triangles, scalar * 1.0)
    head, rest = deck.text.split("*DFLUX\n")
    nodal = "*CFLUX\n" + "".join(f"{n + 1}, 11, {_f(h)}\n" for n, h in enumerate(heat) if h)
    text = head + nodal + rest[rest.index("*NODE FILE") :]
    digest = hashlib.sha256(text.encode()).hexdigest()
    nodal_deck = deck.model_copy(update={"text": text, "digest": digest})
    by_node = read_temperatures(run_deck(nodal_deck, solver=solver, folder=tmp_path / "node"))
    assert np.abs(by_face.temperature_c - by_node.temperature_c).max() < 1e-3
    assert by_face.peak_c > 50  # the heat went in: 8 W along a 50 W/(m K) bar


# --- the T3 tier, from a Design Spec --------------------------------------------------------


def _plate_spec(**changes):
    """The base-plate example, held on its west face and pushed down on its east face."""
    from anvilate._models import parse_yaml
    from anvilate.spec import parse_spec

    examples = Path(__file__).parents[1] / "examples"
    document = parse_yaml((examples / "base_plate.spec.yaml").read_text(encoding="utf-8"))
    document["supports"] = [{"tag": "west"}]
    document["load_cases"] = [{"name": "tip", "kind": "static", "applied_to": "east",
                               "force": {"magnitude": 50.0, "unit": "kN"},
                               "direction": [0, 0, -1]}]  # fmt: skip
    document["acceptance"] = {"tiers": ["T3_fea"],
                              "max_displacement": {"magnitude": 10.0, "unit": "mm"}}  # fmt: skip
    document.update(changes)
    return parse_spec(document)


def test_a_spec_says_where_it_is_held_and_which_way_it_is_pushed():
    from anvilate.spec import SpecValidationError

    spec = _plate_spec()
    assert [s.tag for s in spec.supports] == ["west"]
    assert spec.load_cases[0].direction == (0.0, 0.0, -1.0)
    for direction in ([0, 0, 0], [0, float("nan"), 1]):
        load = dict(spec.model_dump(mode="json")["load_cases"][0], direction=direction)
        with pytest.raises((SpecValidationError, ValueError), match="direction is"):
            _plate_spec(load_cases=[load])


def test_t3_says_what_it_lacks_before_it_solves(tmp_path, monkeypatch):
    """No supports, no direction, no force, no solver, a face the part has not: each is an
    entry saying so, and none is a pass."""
    from anvilate.fea import t3_entries

    def details(spec, **kwargs):
        found = t3_entries(spec, folder=tmp_path / f"r{len(list(tmp_path.iterdir()))}", **kwargs)
        assert all(e.status.value == "not_evaluated" for e in found)
        return {e.name: e.detail for e in found}

    assert "declares no supports" in details(_plate_spec(supports=[]))["T3 FEA"]
    base = _plate_spec().model_dump(mode="json")["load_cases"][0]
    unaimed = {**base, "name": "unaimed"}
    unaimed.pop("direction")
    mass = {"name": "mass", "kind": "remote_mass", "applied_to": "east",
            "remote_mass": {"magnitude": 5.0, "unit": "kg"}}  # fmt: skip
    found = details(_plate_spec(load_cases=[unaimed, mass]))
    assert "states no direction" in found["T3 FEA, unaimed"]
    assert "T3 applies forces only" in found["T3 FEA, mass"]

    monkeypatch.delenv("ANVILATE_CCX", raising=False)
    monkeypatch.delenv("CONDA_PREFIX", raising=False)
    monkeypatch.setenv("PATH", str(tmp_path / "nowhere"))
    assert "conda install -c conda-forge calculix=2.24" in details(_plate_spec())["T3 FEA, tip"]

    pytest.importorskip("build123d")
    # A face the part does not have is found before anything runs, so the stand-in never is.
    stand_in = _stand_in(tmp_path / "bin", "exit 1")
    elsewhere = {**base, "applied_to": "lid"}
    found = details(_plate_spec(load_cases=[elsewhere]), solver=stand_in)
    assert "'lid' is not a face of the built base_plate" in found["T3 FEA"]


def test_t3_from_a_spec_judges_only_what_converged(tmp_path):
    """The base plate as a 300 mm cantilever, 240 x 25 mm, 50 kN down at its free end.
    Beam theory puts the tip at P L^3 / 3 E I = 7.2 mm; the solid is a little stiffer at
    the clamp and lands at 6.9 mm, converged. Against 10 mm it passes; against 5 mm it
    fails. The peak stress sits on the clamped edge, where refinement keeps changing it, so
    it is not evaluated rather than reported."""
    from anvilate.fea import t3_entries

    solver = _ccx()
    heard = []
    cache = tmp_path / "cache"
    passed = {e.name: e for e in t3_entries(_plate_spec(), folder=tmp_path / "a", solver=solver,
                                            cache=cache, pictures=True,
                                            progress=lambda *a: heard.append(a))}  # fmt: skip
    assert [done for _, done, _ in heard] == list(range(8))
    assert {total for _, _, total in heard} == {8}
    assert heard[0][0].startswith("meshing 1 of 3") and heard[1][0].startswith("solving mesh 1")
    assert [a for a, _, _ in heard[-2:]] == ["judging convergence",
                                             "drawing the contour pictures"]  # fmt: skip
    shown = passed["T3 FEA displacement, tip"]
    assert shown.status.value == "pass", shown.detail
    assert shown.safety_factor == pytest.approx(10.0 / 6.9, rel=0.02)
    assert "converged on three meshes" in shown.detail
    stress = passed["T3 FEA von Mises stress, tip"]
    assert stress.status.value == "not_evaluated" and "did not converge" in stress.detail
    assert "result cache" not in shown.detail
    # The picture sits beside the three run folders and the stress entry names it.
    png = tmp_path / "a" / "01-tip-von-mises.png"
    assert stress.detail.endswith(f"; contour picture {png.resolve()}")
    assert png.read_bytes().startswith(b"\x89PNG") and png.with_suffix(".svg").is_file()
    assert "contour picture" not in shown.detail

    # A tighter limit is the same model and the same cases, so the three solves are read
    # back from the cache (no solver starts: the stand-in would fail if one did), and the
    # entry says so.
    five = {"magnitude": 5.0, "unit": "mm"}
    tight = _plate_spec(acceptance={"tiers": ["T3_fea"], "max_displacement": five})
    refusing = Solver(path=_script(tmp_path / "never", "exit 1\n"), version=solver.version,
                      sha256=solver.sha256, found_by="a test")  # fmt: skip
    failed = {e.name: e for e in t3_entries(tight, folder=tmp_path / "b", solver=refusing,
                                            cache=cache)}  # fmt: skip
    again = failed["T3 FEA displacement, tip"]
    assert again.status.value == "fail", again.detail
    assert "all three read from the result cache" in again.detail
    assert again.safety_factor == pytest.approx(shown.safety_factor / 2, rel=1e-9)


def test_a_frequency_limit_is_cycles_per_time_and_positive():
    """A natural frequency counts cycles. pint reads a revolution as 2 pi radian, so
    3000 rpm would become 314 Hz rather than 50: a unit naming an angle is refused."""
    from anvilate.spec import SpecValidationError

    def limit(magnitude, unit):
        stated = {"magnitude": magnitude, "unit": unit}
        return _plate_spec(acceptance={"tiers": ["T3_fea"], "min_frequency": stated})

    assert str(limit(3000, "1/min").acceptance.min_frequency) == "3000 1/min"
    refused = ((3000, "rpm", "a unit that names an angle"), (0, "Hz", "positive"),
               (-5, "Hz", "positive"), (5, "mm", "1 / \\[time\\]"))  # fmt: skip
    for magnitude, unit, said in refused:
        with pytest.raises((SpecValidationError, ValueError), match=said):
            limit(magnitude, unit)


def test_t3_judges_the_first_natural_frequency_against_the_spec(tmp_path):
    """The base plate held on its west face as a 300 mm cantilever, 25 mm thick. Beam
    theory rings it at (1.875^2 / 2 pi) sqrt(E h^2 / 12 rho) / L^2 = 226.5 Hz; the 240 mm
    wide plate is stiffened by Poisson's ratio across its width and lands 2.4% higher,
    converged. Judged at the lower of the finest mesh and the extrapolated value, it passes
    a 150 Hz floor and fails a 300 Hz one, read back from the cache. A spec judged on its
    frequency alone needs no load case."""
    from anvilate.fea import t3_entries
    from anvilate.standards.materials import default_materials_db

    solver = _ccx()
    cache = tmp_path / "cache"

    def floor(hz, **changes):
        acceptance = {"tiers": ["T3_fea"], "min_frequency": {"magnitude": hz, "unit": "Hz"}}
        return _plate_spec(acceptance=acceptance, **changes)

    spec = floor(150.0, load_cases=[])
    found = t3_entries(spec, folder=tmp_path / "a", solver=solver, cache=cache)
    assert [e.name for e in found] == ["T3 FEA first natural frequency"]
    entry = found[0]
    assert entry.status.value == "pass", entry.detail
    record = default_materials_db().get(spec.material.ref)
    e = record.elastic_modulus.quantity.to("Pa").magnitude
    rho = record.density.quantity.to("kg/m**3").magnitude
    beam = 1.875**2 / (2 * math.pi) * math.sqrt(e * 0.025**2 / (12 * rho)) / 0.3**2
    assert beam == pytest.approx(226.5, abs=0.1)
    ringing = entry.safety_factor * 150.0
    assert ringing == pytest.approx(beam * 1.024, rel=0.01)
    assert "held by west" in entry.detail and "converged on three meshes" in entry.detail
    assert sorted(p.name for p in (tmp_path / "a").iterdir()) == ["modal-1", "modal-2",
                                                                  "modal-3"]  # fmt: skip

    refusing = Solver(path=_script(tmp_path / "never", "exit 1\n"), version=solver.version,
                      sha256=solver.sha256, found_by="a test")  # fmt: skip
    tight = t3_entries(floor(300.0, load_cases=[]), folder=tmp_path / "b", solver=refusing,
                       cache=cache)[0]  # fmt: skip
    assert tight.status.value == "fail", tight.detail
    assert tight.safety_factor == pytest.approx(ringing / 300.0, rel=1e-9)
    assert "all three read from the result cache" in tight.detail

    # With a load case beside it, the static entries come first and the frequency last.
    both = [e.name for e in t3_entries(floor(150.0), folder=tmp_path / "c", solver=solver,
                                       cache=cache)]  # fmt: skip
    assert both == ["T3 FEA displacement, tip", "T3 FEA von Mises stress, tip",
                    "T3 FEA first natural frequency"]  # fmt: skip


def test_the_t3_task_runs_the_solve_from_the_spec(tmp_path, monkeypatch):
    """The MCP task's card carries the solve's entries in place of the screen's one."""
    from anvilate.mcp import _run_fea_validation_task

    monkeypatch.setenv("ANVILATE_CCX", str(_ccx().path))
    document = _plate_spec().model_dump(mode="json")
    card = _run_fea_validation_task({"spec": document})["scorecard"]
    names = {entry["name"]: entry["status"] for entry in card["entries"]}
    assert "T3 FEA" not in names
    assert names["T3 FEA displacement, tip"] == "pass"
    assert names["T3 FEA von Mises stress, tip"] == "not_evaluated"


def test_the_t3_task_returns_the_picture_and_keeps_its_files(tmp_path, monkeypatch):
    """The stress picture comes back as an image the model can look at. With no output
    folder nothing is written and the entry says the picture is in the result; with one,
    the picture, the deck and the results are written there, listed, and the entry names the
    picture's file. The second call is the cache's: the same spec, no solve."""
    import base64

    from anvilate.mcp import _run_fea_validation_task, _task_call_result

    monkeypatch.setenv("ANVILATE_CCX", str(_ccx().path))
    monkeypatch.delenv("ANVILATE_OUT", raising=False)
    document = _plate_spec().model_dump(mode="json")
    bare = _run_fea_validation_task({"spec": document})
    (picture,) = bare["pictures"]
    png = base64.b64decode(picture["image"])
    assert png.startswith(b"\x89PNG") and picture["case"] == "tip" and "file" not in picture
    assert "files" not in bare
    stress = {e["name"]: e for e in bare["scorecard"]["entries"]}["T3 FEA von Mises stress, tip"]
    assert stress["detail"].endswith("contour picture returned with this result as an image "
                                     "(the server has no output folder)")  # fmt: skip
    reply = _task_call_result(bare)
    assert [block["type"] for block in reply["content"]] == ["text", "image"]
    assert reply["content"][1] == {"type": "image", "data": picture["image"],
                                   "mimeType": "image/png"}  # fmt: skip
    assert picture["image"] not in reply["content"][0]["text"]
    assert reply["structuredContent"] == bare

    out = tmp_path / "out"
    monkeypatch.setenv("ANVILATE_OUT", str(out))
    kept = _run_fea_validation_task({"spec": document})
    names = sorted(Path(f["path"]).name for f in kept["files"])
    assert names == ["bp1-t3-01-tip-von-mises.png", "bp1-t3-01-tip-von-mises.svg",
                     "bp1-t3.dat", "bp1-t3.frd", "bp1-t3.inp"]  # fmt: skip
    for file in kept["files"]:
        assert len(Path(file["path"]).read_bytes()) == file["bytes"]
    (picture,) = kept["pictures"]
    assert Path(picture["file"]["path"]).read_bytes() == png, "the cached solve drew another"
    stress = {e["name"]: e for e in kept["scorecard"]["entries"]}["T3 FEA von Mises stress, tip"]
    assert stress["detail"].endswith(f"; contour picture {picture['file']['path']}")
    assert "all three read from the result cache" in stress["detail"]


# --- NAFEMS benchmarks ----------------------------------------------------------------------
#
# Each target is read from a public reproduction, never recalled, and the reproduction is named.


def _nafems_t4_at_e(size: float, folder: Path) -> float:
    """NAFEMS T4, "Two-dimensional heat transfer with convection" (NAFEMS TNSB Rev. 3, "The
    Standard NAFEMS Benchmarks", October 1990), as the Abaqus Benchmarks Guide 2016, section
    4.3.4, reproduces it; read 2026-12-14 from its text and its figure bmkt4.png.

    The figure: a 0.6 x 1.0 m plate, A (0, 0), B (0.6, 0), C (0.6, 1.0), D (0, 1.0), point E
    on BC 0.2 m above B. The text: conductivity 52 W/m degC; AB held at 100 degC; DA
    insulated; BC and CD convecting to 0 degC at 750 W/m^2 degC; target 18.3 degC at E.

    Modelled as a 10 mm slab with insulated faces, so the field is two-dimensional. E is
    read from the BC-face nodes near it, by a quadratic fit along y: the mesh has no node
    there by construction.
    """
    pytest.importorskip("netgen")
    pytest.importorskip("build123d")
    import numpy as np
    from build123d import Align, Box

    from anvilate.cae import Film, FixedTemperature, SolidMaterial, thermal_deck
    from anvilate.fea import read_temperatures
    from anvilate.geometry import BuiltGeometry
    from anvilate.mesh import mesh_solid
    from anvilate.units import Quantity

    q = Quantity.parse
    shape = Box(600, 1000, 10, align=(Align.MIN, Align.MIN, Align.MIN))
    edges = {(0, -1): "AB", (1, 0): "BC", (0, 1): "CD", (-1, 0): "DA"}
    faces = {edges.get((round(f.normal_at().X), round(f.normal_at().Y)), f"face{k}"): (f,)
             for k, f in enumerate(shape.faces())}  # fmt: skip
    plate = BuiltGeometry(name="t4", pattern="NAFEMS T4", shape=shape, faces=faces,
                          dimensions_mm={})  # fmt: skip
    material = SolidMaterial(name="t4", source="NAFEMS T4", youngs_modulus=q("200 GPa"),
                             poissons_ratio=0.3, conductivity=q("52 W/(m*K)"))  # fmt: skip
    mesh = mesh_solid(plate, max_size_mm=size)
    deck = thermal_deck(
        mesh, material=material,
        temperatures=[FixedTemperature(tag="AB", temperature=q("100 degC"), source="T4")],
        films=[Film(tag=edge, sink=q("0 degC"), coefficient=q("750 W/(m**2*K)"), source="T4")
               for edge in ("BC", "CD")],
    )  # fmt: skip
    field = read_temperatures(run_deck(deck, solver=_ccx(), folder=folder))
    nodes = mesh.nodes_mm
    near = (np.abs(nodes[:, 0] - 600) < 1e-6) & (np.abs(nodes[:, 1] - 200) < 2 * size)
    return float(np.polyfit(nodes[near, 1] - 200, field.temperature_c[near], 2)[-1])


def test_nafems_t4_lands_on_its_published_temperature(tmp_path):
    """18.3 degC at E, to three figures; at 25 mm this lands at 18.26 (0.25% under), and
    refining from 50 mm moves toward it. Abaqus's own fine-mesh results in the same guide
    are 18.9 for its linear quadrilaterals."""
    coarse = _nafems_t4_at_e(50.0, tmp_path / "coarse")
    fine = _nafems_t4_at_e(25.0, tmp_path / "fine")
    assert fine == pytest.approx(18.3, rel=0.005)
    assert abs(fine - 18.3) < abs(coarse - 18.3)


def test_nafems_le1_lands_on_its_published_stress(tmp_path):
    """NAFEMS LE1, "Plane stress elements - elliptic membrane" (NAFEMS TNSB Rev. 3, 1990), as
    the Abaqus Benchmarks Guide 2016, section 4.2.1, reproduces it; read 2026-12-14 from its
    text, its figure exxle1-model.png and its two condition images. Inside
    (x/2)^2 + y^2 = 1, outside (x/3.25)^2 + (y/2.75)^2 = 1, thickness 0.1; AB (on x = 0)
    u_x = 0, CD (on y = 0) u_y = 0; 10 MPa outward on BC; E 210 GPa, nu 0.3. Target: the
    tangential stress sigma_yy at D (2, 0) is 92.7 MPa.

    Solved in millimetres with rollers on AB and CD and on one flat face along z, so the
    slab is free to thin. At 200 mm with 25 mm along DA the nodes on the edge through D
    average 92.71 MPa; the same guide's CPS8 fine mesh gives 92.81."""
    from anvilate.cae import FaceLoad, SolidCase, SolidMaterial, solid_deck
    from anvilate.mesh import mesh_solid
    from anvilate.units import Quantity
    from test_solid_mesh import _elliptic_ring

    mesh = mesh_solid(_elliptic_ring(), max_size_mm=200.0, sizes_mm={"DA": 25.0})
    steel = SolidMaterial(name="le1", source="NAFEMS LE1",
                          youngs_modulus=Quantity.parse("210 GPa"), poissons_ratio=0.3)  # fmt: skip
    outward = FaceLoad(tag="BC", pressure=Quantity.parse("-10 MPa"))  # negative: it pulls
    deck = solid_deck(mesh, material=steel, fixed=(), cases=(SolidCase(name="pull",
                      loads=(outward,)),), rollers={"AB": "x", "CD": "y", "z0": "z"})  # fmt: skip
    result = read_results(run_deck(deck, solver=_ccx(), folder=tmp_path / "le1")).case("pull")
    nodes = mesh.nodes_mm
    at_d = (np.abs(nodes[:, 0] - 2000) < 1e-3) & (np.abs(nodes[:, 1]) < 1e-3)
    assert at_d.sum() >= 3  # the edge through D, along the thickness
    assert result.stress_mpa[at_d, 1].mean() == pytest.approx(92.7, rel=0.005)
    # Equilibrium: the outward pull on BC resolves to 10 MPa over its projections, 2750 mm
    # (onto x = 0) and 3250 mm (onto y = 0) by 100 mm, and each roller carries its share.
    # Node B sits on AB and on the loaded BC, so AB's other components are not zero.
    assert result.reactions_n["AB"][0] == pytest.approx(-10 * 2750 * 100, rel=1e-4)
    assert result.reactions_n["CD"][1] == pytest.approx(-10 * 3250 * 100, rel=1e-4)


def _thick_plate():
    """NAFEMS LE10's quarter ring, 600 mm thick about z = 0, as two halves fused: the curved
    faces stay split at mid-thickness, so the line EE' around the outside is an edge the
    mesh has nodes on. Tags: AB, CD, top, bottom, and BC and DA each as _lo and _hi."""
    from build123d import Align, Box, Ellipse, Pos, extrude

    from anvilate.geometry import BuiltGeometry

    def half(z0):
        ring = extrude(Ellipse(3250, 2750), 300) - extrude(Ellipse(2000, 1000), 300)
        return Pos(0, 0, z0) * (ring & Box(4000, 4000, 300, align=(Align.MIN,) * 3))

    shape = half(-300).solids()[0].fuse(half(0).solids()[0])
    faces = {}
    for face in shape.faces():
        c = face.center()
        if abs(abs(c.Z) - 300) < 1e-6:
            name = "top" if c.Z > 0 else "bottom"
        elif abs(c.X) < 1e-6:
            name = "AB"
        elif abs(c.Y) < 1e-6:
            name = "CD"
        else:
            inner = (c.X / 2000) ** 2 + (c.Y / 1000) ** 2 < 1.5
            name = ("DA" if inner else "BC") + ("_hi" if c.Z > 0 else "_lo")
        faces[name] = (face,)
    return BuiltGeometry(name="le10", pattern="NAFEMS LE10", shape=shape, faces=faces,
                         dimensions_mm={})  # fmt: skip


def _nafems_le10_at_d(size, near, folder):
    from anvilate.cae import FaceLoad, SolidCase, SolidMaterial, solid_deck
    from anvilate.mesh import mesh_solid
    from anvilate.units import Quantity

    mesh = mesh_solid(_thick_plate(), max_size_mm=size, sizes_mm={"DA_lo": near, "DA_hi": near})
    steel = SolidMaterial(name="le10", source="NAFEMS LE10",
                          youngs_modulus=Quantity.parse("210 GPa"), poissons_ratio=0.3)  # fmt: skip
    down = FaceLoad(tag="top", pressure=Quantity.parse("1 MPa"))
    pressed = SolidCase(name="press", loads=(down,))
    deck = solid_deck(mesh, material=steel, fixed=(), cases=(pressed,),
                      rollers={"AB": "x", "CD": "y", "BC_lo": "xy", "BC_hi": "xy",
                               ("BC_lo", "BC_hi"): "z"})  # fmt: skip
    result = read_results(run_deck(deck, solver=_ccx(), folder=folder)).case("press")
    nodes = mesh.nodes_mm
    at_d = np.flatnonzero((np.abs(nodes[:, 0] - 2000) < 1e-3) & (np.abs(nodes[:, 1]) < 1e-3)
                          & (np.abs(nodes[:, 2] - 300) < 1e-3))  # fmt: skip
    assert len(at_d) == 1
    # The edge set is named for both tags; CalculiX prints set names in upper case.
    return float(result.stress_mpa[at_d[0], 1]), result.reactions_n["BC_LO_BC_HI"]


def test_nafems_le10_lands_on_its_published_stress(tmp_path):
    """NAFEMS LE10, "Thick plate under pressure" (NAFEMS TNSB Rev. 3, 1990), as the Abaqus
    Benchmarks Guide 2016, section 4.2.10, reproduces it; read 2026-12-14 from its text, its
    figure exxle10-model.png and its condition images. LE1's ring, 0.6 m thick; u_y = 0 on
    DCD'C', u_x = 0 on ABA'B', u_x = u_y = 0 on BCB'C', u_z = 0 on the line EE' around the
    outside at mid-thickness; 1 MPa down on the top; E 210 GPa, nu 0.3. Target: sigma_yy at
    D, on the top, is -5.38 MPa.

    D is a corner where the stress turns sharply, so its nodal value is mesh-sensitive: the
    guide's own C3D10 runs give -5.44 coarse and -5.77 fine. Here 300 mm (100 mm along DA)
    gives -5.51, 200 mm (50 mm) -5.48, and 150 mm (25 mm, 87 s, not run) -5.41."""
    coarse, _ = _nafems_le10_at_d(300.0, 100.0, tmp_path / "coarse")
    fine, edge = _nafems_le10_at_d(200.0, 50.0, tmp_path / "fine")
    assert fine == pytest.approx(-5.38, rel=0.025)
    assert abs(fine + 5.38) < abs(coarse + 5.38)
    # The line EE' is the only vertical support: it carries the whole pressure on the top,
    # 1 MPa over the quarter ring's area between the two ellipses.
    top = math.pi / 4 * (3250 * 2750 - 2000 * 1000)
    assert edge[2] == pytest.approx(top, rel=1e-4)


# --- assemblies ----------------------------------------------------------------------------


def test_a_wall_is_linearized_through_a_curved_surface_exactly():
    """A tube's wall from r = 40 to r = 50 mm at every 10 degrees. Read through each
    element's own quadratic map, a ten-node element carries a field that is linear in x
    exactly, curved or not: with sigma_xx = x the membrane part is 45 cos(theta) and the
    bending part -5 cos(theta). Read as straight-sided, 35 of the 36 sections were refused
    as outside the mesh, the points on the curved surfaces lying just off the straight
    elements. A point truly outside the tube is still refused."""
    pytest.importorskip("netgen")
    from build123d import Cylinder

    from anvilate.fea import CaseResults, linearized_stress
    from anvilate.geometry import BuiltGeometry
    from anvilate.mesh import mesh_solid

    shape = Cylinder(50, 40) - Cylinder(40, 40)
    built = BuiltGeometry(name="tube", pattern="tube", shape=shape, dimensions_mm={},
                          faces={f"f{k}": (f,) for k, f in enumerate(shape.faces())})  # fmt: skip
    mesh = mesh_solid(built, max_size_mm=15.0)
    stress = np.zeros((len(mesh.nodes_mm), 6))
    stress[:, 0] = mesh.nodes_mm[:, 0]
    case = CaseResults(name="x", displacement_mm=np.zeros((len(mesh.nodes_mm), 3)),
                       stress_mpa=stress, reactions_n={})  # fmt: skip
    for theta in np.radians(np.arange(0, 360, 10)):
        u = np.array([np.cos(theta), np.sin(theta), 0.0])
        wall = linearized_stress(mesh, case, start_mm=40 * u + [0, 0, 20],
                                 end_mm=50 * u + [0, 0, 20], points=11)  # fmt: skip
        assert wall.membrane_mpa[0] == pytest.approx(45 * np.cos(theta), abs=1e-6)
        assert wall.bending_mpa[0] == pytest.approx(-5 * np.cos(theta), abs=1e-6)
    with pytest.raises(SolverError, match="outside the mesh"):
        linearized_stress(mesh, case, start_mm=(40, 0, 20), end_mm=(51, 0, 20), points=11)


def _stacked_bars(gap: float):
    """Two 40 mm square steel bars 100 mm long, one standing on the other ``gap`` mm above
    it, meshed apart at 10 and 14 mm so the faces where they meet do not share a node."""
    pytest.importorskip("netgen")
    pytest.importorskip("build123d")
    from build123d import Align, Box, Pos

    from anvilate.geometry import BuiltGeometry
    from anvilate.mesh import join_meshes, mesh_solid

    def bar(z0):
        shape = Pos(0, 0, z0) * Box(40, 40, 100, align=(Align.CENTER, Align.CENTER, Align.MIN))
        faces = {}
        for k, face in enumerate(shape.faces()):
            z = face.center().Z
            tag = "bottom" if np.isclose(z, z0) else "top" if np.isclose(z, z0 + 100) else f"s{k}"
            faces[tag] = (face,)
        return BuiltGeometry(name="bar", pattern="test bar", shape=shape, faces=faces,
                             dimensions_mm={})  # fmt: skip

    return join_meshes({"lower": mesh_solid(bar(0.0), max_size_mm=10.0),
                        "upper": mesh_solid(bar(100.0 + gap), max_size_mm=14.0)})  # fmt: skip


def _tied_pull(mesh, upper_gpa=None):
    from anvilate.cae import FaceLoad, SolidCase, SolidMaterial, solid_deck
    from anvilate.units import Quantity

    q = Quantity.parse
    steel = SolidMaterial(name="steel", source="x", youngs_modulus=q("200 GPa"),
                          poissons_ratio=0.3)  # fmt: skip
    material = steel
    if upper_gpa is not None:
        other = SolidMaterial(name="other", source="x", youngs_modulus=q(f"{upper_gpa} GPa"),
                              poissons_ratio=0.33)  # fmt: skip
        material = {"lower": steel, "upper": other}
    up = FaceLoad(tag="upper_top", force=(q("0 N"), q("0 N"), q("10000 N")))
    return solid_deck(mesh, material=material, fixed=["lower_bottom"],
                      cases=[SolidCase(name="pull", loads=(up,))],
                      ties=[("lower_top", "upper_bottom")])  # fmt: skip


def test_two_parts_tied_where_they_meet_stretch_as_one_bar(tmp_path):
    """A *TIE holds the finer lower bar's top to the coarser upper bar's bottom: pulled 10 kN,
    the pair stretches F L / (E A) = 10,000 x 200 / (200,000 x 1,600) = 0.00625 mm, read
    0.65% short (the clamp's held Poisson contraction, as the single plate reads), and the
    support carries the whole pull."""
    mesh = _stacked_bars(0.0)
    found = read_results(run_deck(_tied_pull(mesh), solver=_ccx(),
                                  folder=tmp_path / "run")).case("pull")  # fmt: skip
    top = np.unique(mesh.faces["upper_top"])
    assert found.displacement_mm[top, 2].mean() == pytest.approx(0.00625, rel=0.015)
    assert found.reactions_n["LOWER_BOTTOM"][2] == pytest.approx(-10_000.0, rel=1e-6)


def test_a_steel_bar_tied_to_an_aluminium_one_stretches_as_two_springs(tmp_path):
    """Each part its own material: steel below at 200 GPa, 70 GPa above. In series the pair
    stretches F L / A (1 / E1 + 1 / E2) = 10,000 x 100 / 1,600 x (1 / 200,000 + 1 / 70,000)
    = 0.012054 mm; the steel-only pair, 0.00625, is half that, so a deck that gave the upper
    bar the lower's material could not pass."""
    mesh = _stacked_bars(0.0)
    found = read_results(run_deck(_tied_pull(mesh, upper_gpa=70), solver=_ccx(),
                                  folder=tmp_path / "run")).case("pull")  # fmt: skip
    top = np.unique(mesh.faces["upper_top"])
    expected = 10_000 * 100 / 1_600 * (1 / 200_000 + 1 / 70_000)
    assert found.displacement_mm[top, 2].mean() == pytest.approx(expected, rel=0.015)


def _stacked_plates():
    """Two mounting plates, one bolted on the other through their four-hole patterns.

    The example plate's counterbore is left off: it opens wider on the top than its hole
    does on the bottom, so the upper plate's foot would overhang it and those nodes find no
    face to tie to, which the run rightly refuses. Without it the two footprints match."""
    from anvilate._models import parse_yaml
    from anvilate.product import parse_product

    plate = parse_yaml((Path(__file__).resolve().parents[1] / "examples" / "parts"
                        / "mounting_plate.spec.yaml").read_text(encoding="utf-8"))  # fmt: skip
    plate["element_params"]["holes"] = []
    holes = ["m6_1_1", "m6_2_1", "m6_2_2", "m6_1_2"]
    return parse_product({
        "name": "stack",
        "definitions": [{"id": "plate", "identity": {"description": "plate", "source": "make"},
                         "spec": plate,
                         "interfaces": [
                             {"name": "seat", "kind": "bolt_pattern", "face": "top",
                              "features": holes},
                             {"name": "foot", "kind": "bolt_pattern", "face": "bottom",
                              "features": holes}]}],
        "instances": [{"name": "lower", "item": "plate"}, {"name": "upper", "item": "plate"}],
        "ground": "lower",
        "connections": [{"on": "lower.seat", "place": "upper.foot"}],
        "open_interfaces": [{"at": "lower.foot", "reason": "on the bench"},
                            {"at": "upper.seat", "reason": "nothing on it"}],
    })  # fmt: skip


def test_a_products_parts_are_meshed_where_it_placed_them_and_tied_where_they_connect(
    tmp_path,
):
    """The upper plate is meshed in its own frame and moved 6 mm up, as the product placed
    it; its foot is tied to the lower plate's seat, each plate takes its spec's material,
    and the result says the bolted pattern was idealized as bonded. Solved, the two faces
    move together and the support carries the whole pull."""
    pytest.importorskip("netgen")
    from anvilate.cae import FaceLoad, SolidCase, solid_deck
    from anvilate.fea import product_mesh
    from anvilate.units import Quantity

    meshed = product_mesh(_stacked_plates(), max_size_mm=8.0)
    assert meshed.parts == {"stack/lower": "lower", "stack/upper": "upper"}
    assert meshed.ties == (("upper_bottom", "lower_top"),)
    assert {m.name for m in meshed.materials.values()} == {"ASTM-A36"}
    (said,) = meshed.idealized
    assert said.startswith("stack: lower.seat ~ upper.foot (bolt_pattern) idealized as bonded")
    assert "hand screens" in said
    upper = meshed.mesh.nodes_mm[np.unique(meshed.mesh.faces[meshed.tag("stack/upper", "top")])]
    assert np.allclose(upper[:, 2], 12.0)

    q = Quantity.parse
    lift = FaceLoad(tag=meshed.tag("stack/upper", "top"), force=(q("0 N"), q("0 N"), q("1000 N")))
    deck = solid_deck(meshed.mesh, material=meshed.materials, fixed=["lower_bottom"],
                      cases=[SolidCase(name="lift", loads=(lift,))], ties=meshed.ties)  # fmt: skip
    found = read_results(run_deck(deck, solver=_ccx(), folder=tmp_path / "run")).case("lift")
    assert found.reactions_n["LOWER_BOTTOM"][2] == pytest.approx(-1000.0, rel=1e-6)
    faces = meshed.mesh.faces
    seat = found.displacement_mm[np.unique(faces["lower_top"]), 2].mean()
    foot = found.displacement_mm[np.unique(faces["upper_bottom"]), 2].mean()
    assert seat > 0 and foot == pytest.approx(seat, rel=0.02)


def test_a_sub_products_own_connections_are_tied_where_the_whole_placed_it():
    """A tower whose ground is the two-plate stack: the stack's parts keep their paths under
    the tower, and the connection the stack declares is tied under those names."""
    pytest.importorskip("netgen")
    from anvilate.fea import product_mesh
    from anvilate.product import parse_product

    tower = parse_product({
        "name": "tower",
        "definitions": [{"id": "stack", "identity": {"description": "stack", "source": "make"},
                         "product": "stack"}],
        "instances": [{"name": "stack", "item": "stack"}],
        "ground": "stack",
    })  # fmt: skip
    meshed = product_mesh(tower, max_size_mm=12.0, library={"stack": _stacked_plates()})
    assert meshed.parts == {"tower/stack/lower": "stacklower", "tower/stack/upper": "stackupper"}
    assert meshed.ties == (("stackupper_bottom", "stacklower_top"),)
    (said,) = meshed.idealized
    assert said.startswith("tower/stack: lower.seat ~ upper.foot (bolt_pattern)")
    top = meshed.mesh.nodes_mm[np.unique(meshed.mesh.faces[meshed.tag("tower/stack/upper", "top")])]
    assert np.allclose(top[:, 2], 12.0)

    # Patterned, the stack is placed twice and each member's own connection is tied: this
    # raised a KeyError on the unlabelled path before.
    patterned = tower.model_copy(update={"instances": (tower.instances[0].model_copy(update={
        "pattern": {"kind": "linear", "count": 2, "direction": "z",
                    "spacing": {"magnitude": 12.0, "unit": "mm"}}}),)})  # fmt: skip
    patterned = parse_product(patterned.model_dump(mode="json", exclude_none=True))
    twice = product_mesh(patterned, max_size_mm=12.0, library={"stack": _stacked_plates()})
    assert twice.ties == (("stack1upper_bottom", "stack1lower_top"),
                          ("stack2upper_bottom", "stack2lower_top"))  # fmt: skip


def test_each_member_of_a_pattern_a_connection_places_is_tied_to_the_face_it_sits_on(
    tmp_path, monkeypatch
):
    """Two plates patterned 120 mm apart along x on one 360 mm plate: each member's foot is
    tied to the base's top, each placed where the pattern put it, and pulled up together
    the base carries both pulls. Placing an item on the pattern instead is refused: which
    member it sits on is not stated."""
    pytest.importorskip("netgen")
    from anvilate._models import parse_yaml
    from anvilate.cae import FaceLoad, SolidCase, solid_deck
    from anvilate.fea import product_mesh
    from anvilate.product import parse_product
    from anvilate.units import Quantity

    plate = parse_yaml((Path(__file__).resolve().parents[1] / "examples" / "parts"
                        / "mounting_plate.spec.yaml").read_text(encoding="utf-8"))  # fmt: skip
    plate["element_params"]["holes"] = []  # no counterbore, as in _stacked_plates
    base = copy.deepcopy(plate)
    base["element_params"]["width"] = {"magnitude": 360.0, "unit": "mm"}
    holes = ["m6_1_1", "m6_2_1", "m6_2_2", "m6_1_2"]

    def item(name, spec, face):
        return {"id": name, "identity": {"description": name, "source": "make"}, "spec": spec,
                "interfaces": [{"name": "mount", "kind": "bolt_pattern", "face": face,
                                "features": holes}]}  # fmt: skip

    document = {
        "name": "rack",
        "definitions": [item("base", base, "top"), item("tile", plate, "bottom")],
        "instances": [{"name": "base", "item": "base"},
                      {"name": "tile", "item": "tile",
                       "pattern": {"kind": "linear", "count": 2, "direction": "x",
                                   "spacing": {"magnitude": 120.0, "unit": "mm"}}}],
        "ground": "base",
        "connections": [{"on": "base.mount", "place": "tile.mount"}],
    }  # fmt: skip
    meshed = product_mesh(parse_product(document), max_size_mm=12.0)
    assert meshed.ties == (("tile1_bottom", "base_top"), ("tile2_bottom", "base_top"))
    # The two tiles are one item meshed once: the same elements, the second moved 120 mm.
    import anvilate.mesh as meshing

    calls = []
    real = meshing.mesh_solid
    monkeypatch.setattr(meshing, "mesh_solid", lambda *a, **k: calls.append(1) or real(*a, **k))
    again = product_mesh(parse_product(document), max_size_mm=12.0)
    assert len(calls) == 2  # the base and the tile, not three
    tiles = [again.mesh.parts[n] for n in ("tile1", "tile2")]
    assert tiles[0][1] - tiles[0][0] == tiles[1][1] - tiles[1][0]
    assert len(meshed.idealized) == 2
    second = meshed.mesh.nodes_mm[np.unique(meshed.mesh.faces["tile2_top"])]
    assert second[:, 0].min() == pytest.approx(60.0) and second[:, 0].max() == pytest.approx(180)

    q = Quantity.parse
    pull = (q("0 N"), q("0 N"), q("500 N"))
    deck = solid_deck(meshed.mesh, material=meshed.materials, fixed=["base_bottom"],
                      cases=[SolidCase(name="lift", loads=(FaceLoad(tag="tile1_top", force=pull),
                                                           FaceLoad(tag="tile2_top", force=pull)))],
                      ties=meshed.ties)  # fmt: skip
    found = read_results(run_deck(deck, solver=_ccx(), folder=tmp_path / "run")).case("lift")
    assert found.reactions_n["BASE_BOTTOM"][2] == pytest.approx(-1000.0, rel=1e-6)

    document["connections"] = [{"on": "tile.mount", "place": "base.mount"}]
    document["ground"] = "tile"
    document["instances"] = document["instances"][::-1]
    with pytest.raises(SolverError, match="places an item on the pattern tile"):
        product_mesh(parse_product(document), max_size_mm=12.0)


def _collar_on_shaft():
    """A shaft collar on the first step of the drive shaft, its bore bound to the step by a
    bore and a shaft interface and its bottom flush with the shaft's drive end. The shaft's
    keyway and end chamfer are left off, so the collar's whole bore lies on the step."""
    from anvilate._models import parse_yaml
    from anvilate.product import parse_product

    parts = Path(__file__).resolve().parents[1] / "examples" / "parts"
    shaft = parse_yaml((parts / "stepped_shaft.spec.yaml").read_text(encoding="utf-8"))
    shaft["element_params"]["keyways"] = []
    del shaft["element_params"]["end_chamfer"]
    collar = parse_yaml((parts / "shaft_collar.spec.yaml").read_text(encoding="utf-8"))
    return parse_product({
        "name": "drive",
        "definitions": [
            {"id": "shaft", "identity": {"description": "shaft", "source": "make"},
             "spec": shaft,
             "interfaces": [{"name": "seat", "kind": "shaft", "features": ["step_1"]}]},
            {"id": "collar", "identity": {"description": "collar", "source": "make"},
             "spec": collar,
             "interfaces": [{"name": "hub", "kind": "bore", "features": ["bore"]}]}],
        "instances": [{"name": "shaft", "item": "shaft"}, {"name": "collar", "item": "collar"}],
        "ground": "shaft",
        "connections": [{"on": "shaft.seat", "place": "collar.hub"}],
        "mates": [{"id": "flush", "kind": "edge_flush",
                   "place": {"part": "collar", "face": "bottom"},
                   "on": {"part": "shaft", "face": "bottom"}}],
    })  # fmt: skip


def test_a_collar_on_a_shaft_is_tied_over_its_bore_and_carries_the_load(tmp_path):
    """An axis connection ties the round faces its two features stand on: the collar's bore,
    the shorter, held to the shaft's first step. Their facets do not coincide on a 10 mm
    radius, so the tie states a tolerance from the step's own facet sag.

    Pushed 1 kN along the axis away from the held end, the collar takes the shaft with it:
    the held end carries the whole load, and the collar moves as far as the shaft stretches
    between the collar's mid-width and the shoulder it is held at, F L / (E A) over the two
    steps, within 5%."""
    pytest.importorskip("netgen")
    from anvilate.cae import FaceLoad, SolidCase, solid_deck
    from anvilate.fea import product_mesh
    from anvilate.units import Quantity

    meshed = product_mesh(_collar_on_shaft(), max_size_mm=5.0)
    assert meshed.ties == (("collar_bore", "shaft_step_1"),)
    (said,) = meshed.idealized
    assert said.startswith("drive: shaft.seat ~ collar.hub (bore) idealized as bonded: "
                           "collar_bore held to shaft_step_1 over the whole surface")  # fmt: skip

    q = Quantity.parse
    push = FaceLoad(tag=meshed.tag("drive/collar", "top"),
                    force=(q("0 N"), q("0 N"), q("-1000 N")))  # fmt: skip
    deck = solid_deck(meshed.mesh, material=meshed.materials,
                      fixed=[meshed.tag("drive/shaft", "top")],
                      cases=[SolidCase(name="push", loads=(push,))], ties=meshed.ties)  # fmt: skip
    assert "*TIE, NAME=TIE1, POSITION TOLERANCE=" in deck.text
    found = read_results(run_deck(deck, solver=_ccx(), folder=tmp_path / "run")).case("push")
    assert found.reactions_n["SHAFT_TOP"][2] == pytest.approx(1000.0, rel=1e-6)

    # The shaft is held on its top faces, the far end and the shoulder at z = 100 mm, so
    # it stretches from the collar's mid-width over 32.5 mm of the 20 mm step and 60 mm of
    # the 30 mm one.
    e = meshed.materials["shaft"].youngs_modulus.to("MPa").magnitude
    stretch = 1000.0 * (32.5 / (math.pi * 10.0**2) + 60.0 / (math.pi * 15.0**2)) / e
    moved = found.displacement_mm[np.unique(meshed.mesh.faces["collar_bore"]), 2].mean()
    assert -moved == pytest.approx(stretch, rel=0.05)


def test_a_product_is_judged_item_by_item_and_its_connections_are_stated_bonded(tmp_path):
    """add-local-fea 3.3: a product T3 result names each item's peak stress by path, judged
    against that item's own yield only where it converged, and states every connection as
    bonded in an entry that is never a pass. The collar's peak changes 21% at the last
    refinement, so at the default 5% gate nothing is judged; at a 25% gate both peaks are,
    against the yield of their material, and a factor no stress can meet fails them."""
    netgen = pytest.importorskip("netgen")
    from anvilate.fea import product_mesh, product_t3_entries
    from anvilate.scorecard import CheckStatus
    from anvilate.units import Quantity

    q = Quantity.parse
    push = {"push": [("drive/collar", "top", (q("0 N"), q("0 N"), q("-1000 N")))]}
    held = [("drive/shaft", "top")]

    def run(folder: str, **extra: object) -> dict:
        found = product_t3_entries(_collar_on_shaft(), fixed=held, cases=push,
                                   folder=tmp_path / folder, sizes_mm=(8.0, 5.5, 3.8),
                                   solver=_ccx(), **extra)  # fmt: skip
        return {e.name: e for e in found}

    strict = run("strict")
    assert list(strict) == ["T3 FEA von Mises stress, push, drive/shaft",
                            "T3 FEA von Mises stress, push, drive/collar",
                            "T3 FEA connections"]  # fmt: skip
    collar = strict["T3 FEA von Mises stress, push, drive/collar"]
    assert collar.status is CheckStatus.NOT_EVALUATED and "did not converge" in collar.detail
    assert collar.detail.endswith("1 connection idealized as bonded (T3 FEA connections)")
    bonded = strict["T3 FEA connections"]
    assert bonded.status is CheckStatus.NOT_EVALUATED
    (said,) = product_mesh(_collar_on_shaft(), max_size_mm=8.0).idealized
    assert bonded.detail == f"this run does not judge a joint, it bonds it: {said}"

    loose = run("loose", gate=0.25)
    yield_mpa, cited = product_mesh(_collar_on_shaft(), max_size_mm=8.0).strengths["collar"]
    for path in ("drive/shaft", "drive/collar"):
        entry = loose[f"T3 FEA von Mises stress, push, {path}"]
        assert entry.status is CheckStatus.PASS, entry.detail
        peak = float(entry.detail.split("peak von Mises stress ")[1].split(" MPa")[0])
        # 1 kN through the 20 mm step is 3.2 MPa nominal; the peaks sit at the corners.
        assert 3.0 < peak < 12.0
        assert entry.safety_factor == pytest.approx(yield_mpa / peak, rel=1e-3)
        assert f"against the yield strength of {cited}" in entry.detail
        assert f"by netgen-mesher {netgen.__version__}, CalculiX 2.24 (sha256 " in entry.detail

    # Each item is judged on its own refinement, so its cell counts are its own, and the
    # two items' counts make the product's at each size.
    def cells(path: str) -> list[int]:
        found = re.search(
            r"on (\d+), (\d+), (\d+) cells", loose[f"T3 FEA von Mises stress, push, {path}"].detail
        )
        return [int(n) for n in found.groups()]

    whole = [len(product_mesh(_collar_on_shaft(), max_size_mm=h).mesh.elements)
             for h in (8.0, 5.5, 3.8)]  # fmt: skip
    assert [a + b for a, b in zip(cells("drive/shaft"), cells("drive/collar"),
                                  strict=True)] == whole  # fmt: skip
    assert cells("drive/collar") != whole
    tight = run("tight", gate=0.25, min_safety_factor=1e3)
    assert {e.status for n, e in tight.items() if n != "T3 FEA connections"} == {CheckStatus.FAIL}


def test_a_product_run_without_a_solver_says_so_and_bad_arguments_are_refused(
    tmp_path, monkeypatch
):
    from anvilate.fea import SolverError, product_t3_entries
    from anvilate.scorecard import CheckStatus
    from anvilate.units import Quantity

    force = tuple(Quantity.parse(f"{v} N") for v in (0, 0, -1))
    good = {"fixed": [("drive/shaft", "top")], "sizes_mm": (8.0, 5.5, 3.8),
            "cases": {"push": [("drive/collar", "top", force)]}}  # fmt: skip
    for bad, subject in (({"fixed": []}, "fixed"), ({"fixed": "drive/shaft"}, "fixed"),
                         ({"cases": {"push": []}}, "cases"),
                         ({"sizes_mm": (3.8, 5.5, 8.0)}, "sizes_mm"),
                         ({"min_safety_factor": 0}, "min_safety_factor")):  # fmt: skip
        with pytest.raises(SolverError) as refused:
            product_t3_entries(_collar_on_shaft(), folder=tmp_path / "b", **{**good, **bad})
        assert refused.value.remedies[0].subject == subject, bad
    (tmp_path / "full").mkdir()
    (tmp_path / "full" / "x").write_text("")
    with pytest.raises(SolverError, match="new or empty folder"):
        product_t3_entries(_collar_on_shaft(), folder=tmp_path / "full", **good)

    # A gate of zero is refused before any solve, not quietly taken as the 5% default.
    for gate in (0, 0.0, 1.5):
        with pytest.raises(SolverError) as refused:
            product_t3_entries(_collar_on_shaft(), folder=tmp_path / "g", gate=gate, **good)
        assert refused.value.remedies[0].subject == "gate"
    assert not (tmp_path / "g").exists()

    _no_solver_anywhere(monkeypatch)
    (entry,) = product_t3_entries(_collar_on_shaft(), folder=tmp_path / "c", **good)
    assert (entry.name, entry.status) == ("T3 FEA, push", CheckStatus.NOT_EVALUATED)
    assert "CalculiX" in entry.detail and not (tmp_path / "c").exists()


def test_a_hand_stress_and_a_mesh_stress_are_compared_inside_a_stated_band():
    """add-local-fea 2.4, the requirement's scenario: a T1 stress of 120 MPa beside a
    converged T3 205 MPa at the same place is a warning naming both and their ratio, 1.71;
    the same check read at 126 MPa is inside a 15% band and passes. The padeye example's
    real net-tension entry is compared the same way."""
    import yaml

    from anvilate.derivation import Derivation, SymbolValue
    from anvilate.fea import SolverError, tier_comparison
    from anvilate.scorecard import CheckStatus, ScorecardEntry
    from anvilate.screening import screen_spec
    from anvilate.spec import parse_spec
    from anvilate.units import Quantity

    q = Quantity.parse
    root = ScorecardEntry(
        name="cantilever root bending", status=CheckStatus.PASS, detail="M c / I",
        derivation=Derivation(
            symbolic="σ = M c / I",
            inputs=(SymbolValue(symbol="M", description="root moment", value=q("1.2 kN*m")),),
            result=SymbolValue(symbol="σ", description="root stress", value=q("120 MPa")),
            citation="beam theory"))  # fmt: skip
    warned = tier_comparison(root, 205.0, where="at the root tag", band=0.15)
    assert warned.status is CheckStatus.WARNING
    assert warned.name == "T1 versus T3, cantilever root bending"
    assert "T1 σ = 120 MPa (cantilever root bending), T3 205 MPa at the root tag" in warned.detail
    assert "T3/T1 = 1.71" in warned.detail and "beyond the stated band of 15%" in warned.detail
    agreed = tier_comparison(root, 126.0, where="at the root tag", band=0.15)
    assert agreed.status is CheckStatus.PASS and "inside the stated band" in agreed.detail
    # The band is symmetric in stress, 85 and 115 against 100 alike, and printed as stated.
    hundred = root.model_copy(
        update={
            "derivation": root.derivation.model_copy(
                update={
                    "result": SymbolValue(symbol="σ", description="root stress", value=q("100 MPa"))
                }
            )
        }
    )
    for t3 in (85.0, 115.0):
        assert tier_comparison(hundred, t3, where="here", band=0.15).status is CheckStatus.PASS
    eighth = tier_comparison(hundred, 112.4, where="here", band=0.125)
    assert "inside the stated band of 12.5%" in eighth.detail

    examples = Path(__file__).resolve().parents[1] / "examples"
    card = screen_spec(parse_spec(yaml.safe_load((examples / "padeye.spec.yaml").read_text())))
    net = next(e for e in card.entries if e.name == "padeye net tension")
    assert tier_comparison(net, 37.5 * 1.1, where="across the net section",
                           band=0.15).status is CheckStatus.PASS  # fmt: skip

    for bad, subject in (({"t1": card.entries[0].model_copy(update={"derivation": None})}, "t1"),
                         ({"t3_mpa": float("nan")}, "t3_mpa"), ({"band": 0}, "band"),
                         ({"band": 1.5}, "band"), ({"where": " "}, "where")):  # fmt: skip
        arguments = {"t1": root, "t3_mpa": 1.0, "where": "here", "band": 0.1, **bad}
        with pytest.raises(SolverError) as refused:
            tier_comparison(**arguments)
        assert refused.value.remedies[0].subject == subject, bad


def test_an_axis_connection_with_no_face_to_tie_is_refused_and_a_sub_product_offers_none():
    """A mounting plate's holes are features with no face of their own, so a pin bound into
    one has nothing to tie over: refused by name, not meshed untied. A connection to a
    sub-product as a whole cannot be declared at all, since a sub-product offers no
    interface."""
    pytest.importorskip("netgen")
    from anvilate._models import parse_yaml
    from anvilate.fea import product_mesh
    from anvilate.product import ProductError, parse_product

    plate = parse_yaml((Path(__file__).resolve().parents[1] / "examples" / "parts"
                        / "mounting_plate.spec.yaml").read_text(encoding="utf-8"))  # fmt: skip
    plate["element_params"]["holes"] = []

    def item(name, kind):
        return {"id": name, "identity": {"description": name, "source": "make"},
                "spec": copy.deepcopy(plate),
                "interfaces": [{"name": "axis", "kind": kind, "features": ["m6_1_1"]}]}  # fmt: skip

    pair = {
        "name": "pair",
        "definitions": [item("a", "hole"), item("c", "pin")],
        "instances": [{"name": "a", "item": "a"}, {"name": "c", "item": "c"}],
        "ground": "a",
        "connections": [{"on": "a.axis", "place": "c.axis"}],
        "mates": [{"id": "sit", "kind": "face_to_face", "place": {"part": "c", "face": "bottom"},
                   "on": {"part": "a", "face": "top"}}],
    }  # fmt: skip
    refused = r"a.axis ~ c.axis is on an axis \(pin\) at pair/c's feature 'm6_1_1', and the"
    with pytest.raises(SolverError, match=refused + " part names no face"):
        product_mesh(parse_product(pair), max_size_mm=20.0)
    outer = {
        "name": "outer",
        "definitions": [item("a", "hole"),
                        {"id": "p", "identity": {"description": "p", "source": "make"},
                         "product": "pair"}],
        "instances": [{"name": "a", "item": "a"}, {"name": "p", "item": "p"}],
        "ground": "a",
        "connections": [{"on": "a.axis", "place": "p.axis"}],
    }  # fmt: skip
    with pytest.raises(ProductError, match="'p' offers no interface 'axis'"):
        parse_product(outer)


def test_a_product_with_a_placeholder_is_refused_by_name():
    pytest.importorskip("netgen")
    from anvilate.fea import product_mesh
    from anvilate.product import parse_product
    from test_interfaces import _plate_with_motor

    with pytest.raises(SolverError, match="drive/motor is a placeholder with no built solid"):
        product_mesh(parse_product(_plate_with_motor()), max_size_mm=8.0)
    with pytest.raises(SolverError, match="product is a Product"):
        product_mesh({"name": "x"}, max_size_mm=8.0)
    with pytest.raises(SolverError, match="no item at 'stack/lid'"):
        product_mesh(_stacked_plates(), max_size_mm=12.0).tag("stack/lid", "top")


def test_a_tie_that_did_not_connect_fails_the_run(tmp_path):
    """5 mm apart, no slave node finds a master face within the solver's tolerance. CalculiX
    2.24 finishes anyway, with the upper bar free, and lists the nodes in
    job_WarnNodeMissTiedContact.nam; the run is refused naming the tie and the count, and
    nothing is stored in the cache to be read back as an answer."""
    cache = tmp_path / "cache"
    with pytest.raises(SolverError, match=r"tie lower_top held to upper_bottom: \d+ node\(s\) "
                                          r"found no master face") as refused:  # fmt: skip
        run_deck(_tied_pull(_stacked_bars(5.0)), solver=_ccx(), folder=tmp_path / "run",
                 cache=cache)  # fmt: skip
    assert "a tie did not connect" in str(refused.value)
    assert (tmp_path / "run" / "job_WarnNodeMissTiedContact.nam").is_file()
    assert not cache.exists() or not any(cache.iterdir())


# --- thermal stress -------------------------------------------------------------------------


def _expanding():
    from anvilate.units import Quantity

    return _conducting().model_copy(update={"expansion": Quantity.parse("12e-6 / K")})


def _heated_static(mesh, fixed, cases, field, tmp_path, name):
    from anvilate.cae import solid_deck

    deck = solid_deck(mesh, material=_expanding(), fixed=fixed, cases=cases,
                      temperature_c=field, stress_free_c=20.0)  # fmt: skip
    return read_results(run_deck(deck, solver=_ccx(), folder=tmp_path / name))


def test_a_bar_heated_free_grows_and_one_held_at_both_ends_is_squeezed(tmp_path):
    """400 x 20 x 20 mm steel, alpha 12e-6 / K, heated 100 K from stress-free. Held at its
    root only, its tip moves alpha dT L = 0.48 mm (0.7% more here: the clamped root cannot
    widen, which lengthens it a little through Poisson) and the bar away from the clamp
    carries no stress. Held at both ends, its middle carries the stress the strain it was
    denied needs, -E alpha dT = -240 MPa, uniaxial because its sides are free there."""
    pytest.importorskip("netgen")
    from anvilate.cae import SolidCase
    from anvilate.mesh import mesh_solid

    _ccx()
    mesh = mesh_solid(_bar(400.0, 20.0), max_size_mm=10.0)
    hot = np.full(len(mesh.nodes_mm), 120.0)
    heat = [SolidCase(name="heat")]
    x = mesh.nodes_mm[:, 0]
    free = _heated_static(mesh, ["root"], heat, hot, tmp_path, "free").case("heat")
    assert free.displacement_mm[:, 0].max() == pytest.approx(0.48, rel=0.01)
    assert np.abs(free.von_mises_mpa[x > 100]).max() < 1.0

    held = _heated_static(mesh, ["root", "tip"], heat, hot, tmp_path, "held").case("heat")
    middle = (x > 150) & (x < 250)
    assert held.stress_mpa[middle, 0] == pytest.approx(-240.0, rel=0.02)
    assert np.abs(held.stress_mpa[middle, 1:3]).max() < 0.02 * 240


def test_a_temperature_field_solved_then_carried_into_the_stress_step(tmp_path):
    """The sequence: a steady field on the mesh, then a static step on the same mesh loaded
    by it and by a 40 kN pull. The bar is held at 20 degC at its root and 120 degC at its
    tip, so the field is linear and its mean rise is 50 K: the tip moves alpha 50 L = 0.24
    mm for the heat plus F L / E A = 0.2 mm for the pull, 0.44 mm together."""
    pytest.importorskip("netgen")
    from anvilate.cae import FaceLoad, FixedTemperature, SolidCase, thermal_deck
    from anvilate.fea import read_temperatures
    from anvilate.mesh import mesh_solid
    from anvilate.units import Quantity

    solver = _ccx()
    q = Quantity.parse
    mesh = mesh_solid(_bar(400.0, 20.0), max_size_mm=10.0)
    ends = [FixedTemperature(tag="root", temperature=q("20 degC"), source="x"),
            FixedTemperature(tag="tip", temperature=q("120 degC"), source="x")]  # fmt: skip
    field = read_temperatures(run_deck(thermal_deck(mesh, material=_conducting(),
                                                    temperatures=ends),
                                       solver=solver, folder=tmp_path / "heat"))  # fmt: skip
    pull = FaceLoad(tag="tip", force=(q("40 kN"), q("0 kN"), q("0 kN")))
    cases = [SolidCase(name="hot", loads=(pull,)), SolidCase(name="cold", loads=(pull,))]
    results = _heated_static(mesh, ["root"], cases, field.temperature_c, tmp_path, "stress")
    assert results.case("hot").displacement_mm[:, 0].max() == pytest.approx(0.44, rel=0.01)


def test_a_temperature_field_is_refused_where_it_cannot_be_said():
    pytest.importorskip("netgen")
    from anvilate.cae import DeckError, SolidCase, SolidMaterial, solid_deck
    from anvilate.mesh import mesh_solid
    from anvilate.units import Quantity

    mesh = mesh_solid(_bar(400.0, 20.0), max_size_mm=40.0)
    hot = np.full(len(mesh.nodes_mm), 120.0)
    heat = [SolidCase(name="heat")]
    base = {"material": _expanding(), "fixed": ["root"], "cases": heat, "temperature_c": hot,
            "stress_free_c": 20.0}  # fmt: skip
    for change, match in (
        ({"temperature_c": None, "stress_free_c": None}, "nothing loads them"),
        ({"temperature_c": None}, "stated with no temperature_c"),
        ({"format": "bdf"}, "keyword deck only"),
        ({"material": _conducting()}, "states no expansion coefficient"),
        ({"stress_free_c": None}, "stress_free_c is the temperature"),
        ({"stress_free_c": float("nan")}, "stress_free_c is the temperature"),
        ({"temperature_c": hot[:-1]}, "one finite number per node"),
        ({"temperature_c": np.where(np.arange(len(hot)) == 3, np.inf, hot)},
         "one finite number per node"),
        ({"temperature_c": ["warm"] * len(hot)}, "one number per node"),
    ):  # fmt: skip
        with pytest.raises(DeckError, match=match):
            solid_deck(mesh, **{**base, **change})
    with pytest.raises(ValueError, match=r"expansion is .*; it is a finite 1 / \[temperature\]"):
        SolidMaterial(name="s", source="x", youngs_modulus=Quantity.parse("200 GPa"),
                      poissons_ratio=0.3, expansion=Quantity.parse("12e-6 m"))  # fmt: skip
    text = solid_deck(mesh, **base).text
    assert "*EXPANSION\n1.2e-05\n" in text
    assert "*INITIAL CONDITIONS, TYPE=TEMPERATURE\nNALL, 20.0\n" in text
    assert text.count("*TEMPERATURE\n") == 1 and "\n1, 120.0\n" in text


def test_the_fea_page_states_what_the_library_does():
    """``docs/fea.md`` quotes the admitted version, the install command, the gate and the
    default meshes; each is held here against the constant it describes."""
    from anvilate import fea

    page = (Path(__file__).parents[1] / "docs" / "fea.md").read_text(encoding="utf-8")
    for version in fea.SOLVER_VERSIONS:
        assert f"Only CalculiX {version} is admitted" in page
    assert f"`{fea._INSTALL}`" in page
    assert f"under {fea.CONVERGENCE_GATE:.0%}" in page
    six, nine, finest = (f"{k:g}" for k in fea._MESH_DIVISORS)
    assert f"largest extent over {six}, {nine} and {finest}" in page


# --- interface forces read from a CalculiX run --------------------------------------------


def _printed_bar(tmp_path, prints: str):
    """The 100 mm bar held at its root and pushed 100 N in +y at its tip, its deck printing
    ``prints`` in the step; the tip's nodes are a set of their own."""
    pytest.importorskip("netgen")
    from anvilate.cae import AnalysisDeck, FaceLoad, SolidCase, SolidMaterial, solid_deck
    from anvilate.mesh import mesh_solid
    from anvilate.units import Quantity

    q = Quantity.parse
    mesh = mesh_solid(_bar(100.0, 10.0), max_size_mm=5.0)
    steel = SolidMaterial(name="steel", youngs_modulus=q("200 GPa"), poissons_ratio=0.3,
                          source="a test bar")  # fmt: skip
    push = FaceLoad(tag="tip", force=(q("0 N"), q("100 N"), q("0 N")))
    deck = solid_deck(mesh, material=steel, fixed=["root"],
                      cases=[SolidCase(name="up", loads=(push,))])  # fmt: skip
    tip = np.unique(mesh.faces["tip"]) + 1
    nset = "*NSET, NSET=tip\n" + "\n".join(", ".join(str(n) for n in tip[i : i + 16])
                                           for i in range(0, len(tip), 16)) + "\n"  # fmt: skip
    text = deck.text.replace("*STEP", nset + "*STEP", 1)
    text = text.replace("*END STEP", prints + "*END STEP")
    digest = hashlib.sha256(text.encode()).hexdigest()
    printed = AnalysisDeck.model_validate({**deck.model_dump(), "text": text, "digest": digest})
    return run_deck(printed, solver=_ccx(), folder=tmp_path / "run")


def test_a_calculix_runs_node_forces_are_its_interfaces_and_they_balance(tmp_path):
    """CalculiX prints, at each node, the external force on the body there: the support's
    reaction at the held root and the applied load at the tip. Read per set, the root
    carries the 100 N and the moment of it about the root, 100 N over 100 mm, and the two
    sets together balance."""
    from anvilate.cae import read_calculix_interface_forces

    run = _printed_bar(tmp_path, "*NODE PRINT, NSET=root\nRF\n*NODE PRINT, NSET=tip\nRF\n")
    read = read_calculix_interface_forces(run.dat, run.frd, units="N-mm",
                                          coordinate_system="the bar's own")  # fmt: skip
    assert read.source.solver == "CalculiX" and read.source.version == "2.24"
    assert read.source.sha256 == hashlib.sha256(run.dat.read_bytes()).hexdigest()
    (root,) = read.at("ROOT")
    (tip,) = read.at("TIP")
    assert root.case == tip.case == "step 1"
    assert root.force_n == pytest.approx((0.0, -100.0, 0.0), abs=1e-3)
    assert tip.force_n == pytest.approx((0.0, 100.0, 0.0), abs=1e-3)
    assert root.moment_nmm[2] == pytest.approx(-1.0e4, rel=1e-3)
    assert read.unbalanced == ()
    # Stated in metres, the same file is a thousand times longer and the moment with it.
    metres = read_calculix_interface_forces(run.dat, run.frd, units="N-m",
                                            coordinate_system="the bar's own")  # fmt: skip
    assert metres.at("ROOT")[0].moment_nmm[2] == pytest.approx(-1.0e7, rel=1e-3)

    # The root alone is not the whole free body: the tip's load is missing from it.
    alone = _printed_bar(tmp_path / "alone", "*NODE PRINT, NSET=root\nRF\n")
    half = read_calculix_interface_forces(alone.dat, alone.frd, units="N-mm",
                                          coordinate_system="the bar's own")  # fmt: skip
    assert half.unbalanced == ("step 1",)
    assert half.balance[0].residual_force_n == pytest.approx(100.0, rel=1e-3)

    # Every node beside the root's own: each root node would be counted twice.
    with pytest.raises(RefusalError, match="printed under both ROOT and NALL"):
        both = _printed_bar(tmp_path / "both", "*NODE PRINT, NSET=root\nRF\n"
                                               "*NODE PRINT, NSET=NALL\nRF\n")  # fmt: skip
        read_calculix_interface_forces(both.dat, both.frd, units="N-mm",
                                       coordinate_system="the bar's own")  # fmt: skip


def _frd(path: Path, nodes: dict[int, tuple[float, float, float]], version: str = "2.24"):
    """A .frd node block in the long ASCII form of the GraphiX 2.24 manual's chapter 11."""
    lines = [f"    1UVERSION           Version {version}",
             f"    2C{'':18}{len(nodes):12d}{'':37}1"]  # fmt: skip
    lines += [f" -1{n:10d}{x:12.5E}{y:12.5E}{z:12.5E}" for n, (x, y, z) in nodes.items()]
    lines += [" -3", "9999"]
    path.write_text("\n".join(lines) + "\n", encoding="ascii")
    return path


def _dat(path: Path, *blocks: tuple[int, str, float, dict[int, tuple[float, float, float]]]):
    """A .dat of RF prints as CalculiX 2.24 writes them: step headers, then one block per set."""
    lines, step = [], 0
    for at_step, name, at, forces in blocks:
        if at_step != step:
            lines += ["", f"                        S T E P {at_step:7d}", ""]
            step = at_step
        lines += [f" forces (fx,fy,fz) for set {name} and time  {at:.7E}", ""]
        lines += [f" {n:9d} {x:13.6E} {y:13.6E} {z:13.6E}" for n, (x, y, z) in forces.items()]
        lines.append("")
    path.write_text("\n".join(lines) + "\n", encoding="ascii")
    return path


def test_a_calculix_force_file_is_read_by_node_number_and_refused_where_it_cannot_be():
    """The nodes are matched by number, not by position: a file from another deck may
    number them with gaps. A step printed at two times is two cases. What cannot be read
    as one run's free body is refused by name, before any number is returned."""
    import tempfile

    from anvilate.cae import read_calculix_interface_forces

    with tempfile.TemporaryDirectory() as folder:
        here = Path(folder)
        frd = _frd(here / "job.frd", {10: (0.0, -1.0, 0.0), 30: (0.0, 1.0, 0.0),
                                      77: (5.0, 0.0, 0.0)})  # fmt: skip
        dat = _dat(here / "job.dat",
                   (1, "A", 0.5, {10: (-1.0, 0.0, 0.0), 30: (-1.0, 0.0, 0.0)}),
                   (1, "B", 0.5, {77: (2.0, 0.0, 0.0)}),
                   (1, "A", 1.0, {10: (-2.0, 0.0, 0.0), 30: (-2.0, 0.0, 0.0)}),
                   (1, "B", 1.0, {77: (4.0, 0.0, 0.0)}))  # fmt: skip
        read = read_calculix_interface_forces(dat, frd, units="N-mm", coordinate_system="x")
        assert [load.case for load in read.at("A")] == ["step 1 at time 0.5", "step 1 at time 1"]
        assert read.at("A")[1].force_n == pytest.approx((-4.0, 0.0, 0.0))
        assert read.at("A")[1].about_mm == pytest.approx((0.0, 0.0, 0.0))
        assert read.unbalanced == ()

        refused = [
            ({"units": None}, "records no unit system, and CalculiX writes none"),
            ({"units": "SI"}, "is not one of"),
            ({"tolerance": 2.0}, "tolerance is a fraction"),
        ]
        for changed, said in refused:
            given = {"units": "N-mm", "coordinate_system": "x", **changed}
            with pytest.raises(RefusalError, match=said):
                read_calculix_interface_forces(dat, frd, **given)
        with pytest.raises(RefusalError, match="node 99 is not one of the 3 nodes in job.frd"):
            read_calculix_interface_forces(_dat(here / "other.dat", (1, "A", 1.0,
                                                                     {99: (1.0, 0, 0)})),
                                           frd, units="N-mm", coordinate_system="x")  # fmt: skip
        empty = here / "empty.dat"
        empty.write_text("\n                        S T E P       1\n\n total force (fx,fy,fz) "
                         "for set A and time  0.1000000E+01\n\n  1.0 0.0 0.0\n")  # fmt: skip
        with pytest.raises(RefusalError, match="holds no node forces.*without TOTALS=ONLY"):
            read_calculix_interface_forces(empty, frd, units="N-mm", coordinate_system="x")
        with pytest.raises(RefusalError, match="written by CalculiX 2.17"):
            read_calculix_interface_forces(dat, _frd(here / "old.frd", {10: (0, 0, 0)}, "2.17"),
                                           units="N-mm", coordinate_system="x")  # fmt: skip


# --- worked case: a gear reducer housing (add-local-fea 3.4) ---------------------------------


def _reducer_reactions():
    """The bearing reactions of a 16 kW, 1,500 rpm single-stage spur reducer, 20 teeth on
    60 mm into 60 on 180 mm, each shaft on two bearings 240 mm apart with its gear at 80 mm:
    solved by the two-bearing statics of add-drive-trains, not written here."""
    from anvilate.drivetrain import (
        DriveInput,
        DriveShaft,
        DriveTrain,
        Gear,
        Mesh,
        ShaftStation,
        ShaftSupport,
        derive_flow,
        solve_shaft_statics,
    )
    from anvilate.units import Quantity

    q = Quantity.parse
    shafts = tuple(
        DriveShaft(name=name, carries=(gear,),
                   supports=(ShaftSupport(name=near, at=q("0 mm")),
                             ShaftSupport(name=far, at=q("240 mm"))),
                   stations=(ShaftStation(item=gear, at=q("80 mm")),))
        for name, gear, near, far in (("pinion shaft", "pinion", "A", "B"),
                                      ("wheel shaft", "wheel", "C", "D")))  # fmt: skip
    train = DriveTrain(
        shafts=shafts,
        gears=(Gear(item="pinion", teeth=20, pitch_diameter=q("60 mm")),
               Gear(item="wheel", teeth=60, pitch_diameter=q("180 mm"))),
        meshes=(Mesh(name="stage", driver="pinion", driven="wheel", efficiency=0.98,
                     source="the gearbox data sheet's declared single-stage efficiency",
                     pressure_angle=q("20 degree")),),
        input=DriveInput(shaft="pinion shaft", speed=q("1500 rpm"), power=q("16 kW")),
    )  # fmt: skip
    flow = derive_flow(train)
    return {r.support: r for shaft in ("pinion shaft", "wheel shaft")
            for r in solve_shaft_statics(train, flow, shaft).reactions}  # fmt: skip


def _reducer_housing():
    """A 250 x 320 x 200 mm steel housing, 10 mm walls, its two shafts' bearings in 47 mm
    bores through the two end walls, 120 mm apart. A shaft runs along x, so its near
    bearing (A, C) sits in the -x wall and its far one (B, D) 240 mm on in the +x wall --
    the 250 mm housing less one 10 mm wall. Seen from outside, each wall's x runs the
    opposite way along y, so one shaft's two bores carry opposite signs."""
    from anvilate._patterns_parts import build_enclosure
    from anvilate.packs import parts
    from anvilate.units import Quantity

    q = Quantity.parse

    def bore(tag, x):
        return parts.Hole(tag=tag, x=q(f"{x} mm"), y=q("-5 mm"), diameter=q("47 mm"))

    return build_enclosure(parts.Enclosure(
        name="housing", width=q("250 mm"), length=q("320 mm"), height=q("200 mm"),
        wall=q("10 mm"), material="ASTM-A36",
        wall_holes=(parts.WallHoles(side="-x", holes=(bore("A", 60), bore("C", -60))),
                    parts.WallHoles(side="+x", holes=(bore("B", -60), bore("D", 60)))),
    ))  # fmt: skip


def test_the_reducer_housing_carries_its_bearing_reactions_and_its_oil_heat(tmp_path):
    """add-local-fea 3.4's worked case. Each bearing reaction from the drive-train statics
    is put on its bore, reversed (the shaft pushes the housing the way the bearing pushes
    back on the shaft), and the housing stands on its clamped foot. Under the bearings
    alone the 10 mm steel box barely notices: a micron of deflection, converged, and about
    3 MPa at bore A's inner edge, where a uniform load meets the bore's sharp corner and the
    peak creeps up as the mesh refines -- named as such rather than reported.

    Soaked at an 80 degC sump against 20 degC stress-free, with alpha = 12e-6 /K, the
    housing grows a fifth of a millimetre, converged; but the clamped foot is now the whole
    story: its corner's stress climbs with every mesh, so no peak stress is a result. That
    is the clamp telling the truth about itself, a foot that cannot slide; the study names
    the corner and does not hand back a number to judge."""
    pytest.importorskip("netgen")
    from anvilate.cae import FaceLoad, SolidCase, SolidMaterial
    from anvilate.fea import convergence_study
    from anvilate.standards.materials import default_materials_db
    from anvilate.units import Quantity

    q = Quantity.parse
    reactions = _reducer_reactions()
    assert reactions["A"].magnitude.to("N").magnitude == pytest.approx(2409, abs=1)
    assert reactions["D"].magnitude.to("N").magnitude == pytest.approx(1204, abs=1)
    loads = tuple(FaceLoad(tag=support, force=(q("0 N"), *(q(f"{-c.to('N').magnitude} N")
                                                                  for c in (r.y, r.z))))
                  for support, r in sorted(reactions.items()))  # fmt: skip
    record = default_materials_db().get("ASTM-A36")
    steel = SolidMaterial(
        name=record.id, source=record.elastic_modulus.citation.source,
        youngs_modulus=record.elastic_modulus.quantity, poissons_ratio=record.poisson_ratio.value,
        # SCI, steelconstruction.info "Steel material properties", in the ambient range.
        expansion=q("12e-6 / K"))  # fmt: skip
    housing = _reducer_housing()
    sizes = (24.0, 16.0, 11.0)

    bearings = convergence_study(housing, sizes_mm=sizes, material=steel, fixed=["bottom"],
                                 cases=[SolidCase(name="rated", loads=loads)],
                                 solver=_ccx(), folder=tmp_path / "bearings")  # fmt: skip
    moved = bearings.peaks["rated"]["displacement"]
    assert moved.status == "converged" and moved.values[0] == pytest.approx(0.00092, rel=0.02)
    edge = bearings.peaks["rated"]["von Mises stress"]
    assert edge.status == "diverging" and 3.0 < edge.values[0] < 3.5
    assert bearings.at_mm["rated"]["von Mises stress"][0] == pytest.approx(-115.0)  # bore A

    soaked = convergence_study(housing, sizes_mm=sizes, material=steel, fixed=["bottom"],
                               cases=[SolidCase(name="rated, oil at 80 degC", loads=loads)],
                               solver=_ccx(), folder=tmp_path / "soaked",
                               soak_c=80.0, stress_free_c=20.0)  # fmt: skip
    grown = soaked.peaks["rated, oil at 80 degC"]["displacement"]
    assert grown.status == "converged" and grown.values[0] == pytest.approx(0.2103, rel=0.01)
    corner = soaked.peaks["rated, oil at 80 degC"]["von Mises stress"]
    assert corner.status == "not converged" and corner.values[0] > corner.values[2]
    assert soaked.at_mm["rated, oil at 80 degC"]["von Mises stress"][2] == pytest.approx(0.0)

    # On a foot that slides -- held down along z, and along one edge each in x and y, which
    # stops it drifting without stopping it growing -- the soak strains nothing: the far
    # corner moves alpha dT r = 12e-6 x 60 x 453.4 mm = 0.3265 mm, and the peak stress is
    # back at bore A's edge.
    sliding = convergence_study(
        housing, sizes_mm=sizes, material=steel, fixed=[],
        rollers={"bottom": "z", ("bottom", "left"): "x", ("bottom", "front"): "y"},
        cases=[SolidCase(name="rated, oil at 80 degC", loads=loads)], solver=_ccx(),
        folder=tmp_path / "sliding", soak_c=80.0, stress_free_c=20.0)  # fmt: skip
    free = sliding.peaks["rated, oil at 80 degC"]
    far = 12e-6 * 60.0 * math.dist((0, 0, 0), (250, 320, 200))
    assert free["displacement"].status == "converged"
    assert free["displacement"].values[0] == pytest.approx(far, rel=0.002)
    assert 3.0 < free["von Mises stress"].values[0] < 3.5
    assert sliding.at_mm["rated, oil at 80 degC"]["von Mises stress"][0] == pytest.approx(-115.0)

    with pytest.raises(RefusalError, match="soak_c is one temperature"):
        convergence_study(housing, sizes_mm=sizes, material=steel, fixed=["bottom"],
                          cases=[SolidCase(name="hot", loads=loads)], solver=_ccx(),
                          folder=tmp_path / "bad", soak_c="hot")  # fmt: skip


def test_the_reducer_housing_under_its_oil_heat_as_a_field(tmp_path):
    """The housing's oil heat as a temperature field rather than a soak: the oil-wetted
    floor held at 80 degC, the foot at its 20 degC bedplate, and on each mesh a steady heat
    run finds the field the stress run reads. Held temperatures alone, in one steel, give a
    field the conductivity's value does not change; the deck still states one (Dlubal
    Software knowledge base 001496, after EN 1993-1-2:2005 + AC:2009, 54 - 3.3e-2 theta
    W/(m K), read at a 50 degC mean).

    On the sliding foot the box grows less than the soak's 0.3265 mm, its floor and foot
    cooler than its walls; the peak stress sits at a corner of the foot, where the hot
    floor's edge meets the cold bedplate across one wall's thickness, and it does not
    converge, so it is named and not judged."""
    pytest.importorskip("netgen")
    from anvilate.cae import FaceLoad, FixedTemperature, SolidCase, SolidMaterial
    from anvilate.fea import convergence_study
    from anvilate.standards.materials import default_materials_db
    from anvilate.units import Quantity

    q = Quantity.parse
    loads = tuple(FaceLoad(tag=support, force=(q("0 N"), *(q(f"{-c.to('N').magnitude} N")
                                                                  for c in (r.y, r.z))))
                  for support, r in sorted(_reducer_reactions().items()))  # fmt: skip
    record = default_materials_db().get("ASTM-A36")
    steel = SolidMaterial(
        name=record.id, source=record.elastic_modulus.citation.source,
        youngs_modulus=record.elastic_modulus.quantity, poissons_ratio=record.poisson_ratio.value,
        expansion=q("12e-6 / K"), conductivity=q(f"{54 - 3.3e-2 * 50} W/(m*K)"))  # fmt: skip
    held = [
        FixedTemperature(tag="floor", temperature=q("80 degC"), source="the sump's oil"),
        FixedTemperature(tag="bottom", temperature=q("20 degC"), source="the bedplate"),
    ]
    rollers = {"bottom": "z", ("bottom", "left"): "x", ("bottom", "front"): "y"}
    housing = _reducer_housing()
    study = convergence_study(housing, sizes_mm=(24.0, 16.0, 11.0), material=steel, fixed=[],
                              rollers=rollers, cases=[SolidCase(name="hot", loads=loads)],
                              solver=_ccx(), folder=tmp_path / "field", held=held,
                              stress_free_c=20.0)  # fmt: skip
    grown = study.peaks["hot"]["displacement"]
    assert grown.status == "converged" and grown.values[0] == pytest.approx(0.1940, rel=0.01)
    assert grown.values[0] < 12e-6 * 60.0 * math.dist((0, 0, 0), (250, 320, 200))
    corner = study.peaks["hot"]["von Mises stress"]
    assert corner.status == "not converged" and corner.values[0] > 100.0
    assert study.at_mm["hot"]["von Mises stress"][2] == pytest.approx(0.0)  # on the foot
    assert all((tmp_path / "field" / f"heat-{k}").is_dir() for k in (1, 2, 3))

    with pytest.raises(RefusalError, match="either soak_c or held, not both"):
        convergence_study(housing, sizes_mm=(24.0, 16.0, 11.0), material=steel, fixed=[],
                          rollers=rollers, cases=[SolidCase(name="hot", loads=loads)],
                          solver=_ccx(), folder=tmp_path / "both", held=held, soak_c=80.0,
                          stress_free_c=20.0)  # fmt: skip


def _covered_reducer(coefficients=True):
    """The reducer housing with its top cover: a 10 mm steel plate the size of the box, laid
    on the rim and squared to two of its edges, the rim tied to it. The product declares
    steel's expansion for the soak (SCI, steelconstruction.info "Steel material properties":
    12e-6 per degC in the ambient range)."""
    from anvilate.product import parse_product

    def mm(v):
        return {"magnitude": v, "unit": "mm"}

    def spec(name, kind, params):
        return {"anvilate_spec": "1.3.0", "name": name, "description": name,
                "units": {"value": "SI", "origin": "user_stated"},
                "material": {"ref": "ASTM-A36"}, "manufacturing": {"process": "cnc_milling"},
                "element_type": kind, "element_params": {"name": name, **params},
                "acceptance": {"tiers": ["T1_analytical"]}}  # fmt: skip

    def bore(tag, x):
        return {"tag": tag, "x": mm(x), "y": mm(-5), "diameter": mm(47)}

    housing = spec("housing", "enclosure", {
        "width": mm(250), "length": mm(320), "height": mm(200), "wall": mm(10),
        "wall_holes": [{"side": "-x", "holes": [bore("A", 60), bore("C", -60)]},
                       {"side": "+x", "holes": [bore("B", -60), bore("D", 60)]}]})  # fmt: skip
    cover = spec("cover", "enclosure_lid",
                 {"width": mm(250), "length": mm(320), "thickness": mm(10)})  # fmt: skip
    alpha = [{"material": "ASTM-A36", "coefficient": {"magnitude": 12e-6, "unit": "1/K"},
              "source": "SCI, steelconstruction.info, Steel material properties"}]  # fmt: skip
    return parse_product({
        "name": "reducer",
        "definitions": [
            {"id": "housing", "identity": {"description": "housing", "source": "make"},
             "spec": housing,
             "interfaces": [{"name": "rim", "kind": "mounting_face", "face": "top"}]},
            {"id": "cover", "identity": {"description": "cover", "source": "make"},
             "spec": cover,
             "interfaces": [{"name": "seat", "kind": "mounting_face", "face": "bottom"}]}],
        "instances": [{"name": "housing", "item": "housing"},
                      {"name": "cover", "item": "cover"}],
        "ground": "housing",
        "connections": [{"on": "housing.rim", "place": "cover.seat"}],
        "mates": [{"id": f"cover-{side}", "kind": "edge_flush",
                   "place": {"part": "cover", "face": side},
                   "on": {"part": "housing", "face": side}} for side in ("left", "front")],
        "screening": {"thermal": {
            "range": {"magnitude": 60, "unit": "K"}, "slip": mm(0),
            "source": "an 80 degC sump on a housing built at 20 degC",
            "coefficients": alpha if coefficients else [
                {**alpha[0], "material": "AA-6061-T6"}]}},
    })  # fmt: skip


def test_the_covered_reducer_housing_is_judged_part_by_part_with_its_oil_heat(tmp_path):
    """add-local-fea 3.4 with its cover. The cover's underside spans the open box, so the
    rim, the smaller face, is tied to it rather than the other way about: every rim node
    finds the cover, where cover nodes over the cavity would find nothing. Soaked at the
    80 degC sump on a sliding foot, with the bearing reactions on their bores, the cover is
    judged and passes far from yield; the housing's peak sits at bore A's edge, where it
    does not settle, and is named rather than judged; the bonded rim is stated, not passed."""
    pytest.importorskip("netgen")
    from anvilate.fea import product_mesh, product_t3_entries
    from anvilate.scorecard import CheckStatus
    from anvilate.units import Quantity

    q = Quantity.parse
    product = _covered_reducer()
    meshed = product_mesh(product, max_size_mm=24.0)
    assert meshed.ties == (("housing_top", "cover_bottom"),)

    housing = "reducer/housing"
    loads = [(housing, support, (q("0 N"), *(q(f"{-c.to('N').magnitude} N") for c in (r.y, r.z))))
             for support, r in sorted(_reducer_reactions().items())]  # fmt: skip
    sliding = {(housing, "bottom"): "z", ((housing, "bottom"), (housing, "left")): "x",
               ((housing, "bottom"), (housing, "front")): "y"}  # fmt: skip
    entries = {e.name: e for e in product_t3_entries(
        product, fixed=[], rollers=sliding, cases={"oil at 80 degC": loads},
        folder=tmp_path / "run", sizes_mm=(24.0, 16.0, 11.0), solver=_ccx(),
        soak_c=80.0, stress_free_c=20.0)}  # fmt: skip
    cover = entries["T3 FEA von Mises stress, oil at 80 degC, reducer/cover"]
    assert cover.status is CheckStatus.PASS and cover.safety_factor > 100
    shell = entries["T3 FEA von Mises stress, oil at 80 degC, reducer/housing"]
    assert shell.status is CheckStatus.NOT_EVALUATED and "at (-115, -83.5, 100) mm" in shell.detail
    joint = entries["T3 FEA connections"]
    assert joint.status is CheckStatus.NOT_EVALUATED
    assert "housing_top held to cover_bottom" in joint.detail

    # A soak with a material the product declares no expansion for is refused by name.
    with pytest.raises(RefusalError, match="no expansion coefficient for ASTM-A36"):
        product_t3_entries(_covered_reducer(coefficients=False), fixed=[], rollers=sliding,
                           cases={"hot": loads}, folder=tmp_path / "bare",
                           sizes_mm=(24.0, 16.0, 11.0), solver=_ccx(), soak_c=80.0,
                           stress_free_c=20.0)  # fmt: skip

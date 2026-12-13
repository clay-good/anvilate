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

import dataclasses
import hashlib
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
from anvilate.refusal import CapabilityUnavailable  # noqa: E402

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

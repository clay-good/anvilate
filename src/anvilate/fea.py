"""CalculiX, found, run in a box, and read back.

Three things the FEA tier needs between a deck and a verdict, each written against what the
program was SEEN to do, not what it is remembered to do:

- :func:`find_solver` locates ``ccx`` (an explicit path, then ``ANVILATE_CCX``, then the
  active conda environment, then the path), asks it its version, and refuses one outside
  :data:`SOLVER_VERSIONS`. The executable's SHA-256 is recorded beside the version.
- :func:`run_deck` runs one keyword deck in its own process group, in a folder of its own,
  under a CPU cap, a file-size cap, a memory cap where the platform enforces one, and a
  wall-clock limit. A timeout, a cancel and an interrupt each kill the whole group, so
  nothing the solver started outlives the call.
- :func:`read_results` reads the ``.frd`` and ``.dat`` files back by the column layout of
  the CalculiX GraphiX 2.24 manual, chapter 11 ("Result Format"), and refuses a file
  written by a version it was not checked against.

**The solver's own word is not taken for success.** Read off ccx 2.24 on 2026-12-13:
``ccx -v`` exits 201 having worked; a fatal input error also exits 201; and a part with no
support at all ends ``Job finished`` with exit 0 and displacements of 10^10 mm. A run here
counts as finished only on exit 0, the ``Job finished`` line, no ``*ERROR`` line and a
result file, and equilibrium is the reader's to check, not the solver's.

**What the box is not.** It caps what the solver can consume and leaves nothing running.
It is not a boundary against the solver: ``ccx`` is a native program the user installed,
and nothing here stops it opening a socket or reading a file. That is the same line
:mod:`anvilate.thirdparty` draws for native code, for the same reason.
"""

from __future__ import annotations

import hashlib
import math
import os
import re
import shutil
import signal
import subprocess
import threading
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from .refusal import CapabilityUnavailable, RefusalError, Remedy

__all__ = [
    "SOLVER_VERSIONS",
    "CaseResults",
    "SolidResults",
    "Solver",
    "SolverError",
    "SolverRun",
    "find_solver",
    "read_results",
    "run_deck",
]

#: The CalculiX releases this reader and runner were checked against, by running them.
#: 2.24 changed the binary ``.frd`` layout to double precision (its development log), so a
#: version is admitted only once its files have been read here, not by assumption.
SOLVER_VERSIONS = ("2.24",)

_INSTALL = "conda install -c conda-forge calculix=2.24"
_JOB = "job"
_VERSION_LINE = re.compile(r"This is Version (\d+\.\d+(?:\.\d+)?)\b")


class SolverError(RefusalError, ValueError):
    """The solver could not be found, admitted, run or read."""


class _SolverMissing(CapabilityUnavailable, SolverError):
    """No CalculiX executable where one was looked for."""


_SOURCE = "anvilate.fea (the CalculiX run and its result files)"


def _refuse(message: str, *, subject: str) -> SolverError:
    return SolverError(
        message, remedies=(Remedy(action="replace", subject=subject, source=_SOURCE),)
    )


@dataclass(frozen=True)
class Solver:
    """One CalculiX executable, admitted: where it is, what it said it is, and its digest."""

    path: Path
    version: str
    sha256: str
    found_by: str

    def __str__(self) -> str:
        return (
            f"CalculiX {self.version} at {self.path} ({self.found_by}; sha256 {self.sha256[:12]})"
        )


def find_solver(path: str | Path | None = None) -> Solver:
    """The CalculiX executable to run, found and admitted.

    Looked for in order: ``path`` if given, the ``ANVILATE_CCX`` environment variable, the
    active conda environment's ``bin/ccx``, then ``ccx`` on the path. The first found is
    the one used; it is not passed over for a later one. Its version is what ``ccx -v``
    prints, and one outside :data:`SOLVER_VERSIONS` is refused naming both.
    """
    if path is not None and not isinstance(path, (str, Path)):
        raise _refuse(f"path is the path of a ccx executable; got {type(path).__name__}",
                      subject="path")  # fmt: skip
    found = _locate(path)
    if found is None:
        raise _SolverMissing(
            "the FEA tier needs the CalculiX solver ccx, and none was found (looked at "
            "ANVILATE_CCX, the active conda environment and the path); install "
            f"CalculiX with `{_INSTALL}` or name the executable in ANVILATE_CCX",
            remedies=(Remedy(action="add", subject="the CalculiX solver", source=_INSTALL),),
        )
    executable, how = found
    if not executable.is_file() or not os.access(executable, os.X_OK):
        raise _refuse(f"{executable} ({how}) is not an executable file", subject="path")
    try:
        # ccx -v exits 201 having printed its version (seen on 2.24), so the status is
        # not read; the line is.
        said = subprocess.run([str(executable), "-v"], capture_output=True, text=True,
                              timeout=30, stdin=subprocess.DEVNULL, check=False)  # fmt: skip
    except (OSError, subprocess.TimeoutExpired) as failure:
        raise _refuse(f"{executable} ({how}) did not run: {failure}", subject="path") from None
    match = _VERSION_LINE.search(said.stdout + said.stderr)
    if match is None:
        raise _refuse(f"{executable} ({how}) did not say it is CalculiX: no 'This is Version' "
                      "line from -v", subject="path")  # fmt: skip
    version = match.group(1)
    if version not in SOLVER_VERSIONS:
        raise _refuse(f"{executable} ({how}) is CalculiX {version}; this release reads the "
                      f"files of {', '.join(SOLVER_VERSIONS)} only, checked by running it",
                      subject="path")  # fmt: skip
    digest = hashlib.sha256(executable.read_bytes()).hexdigest()
    return Solver(path=executable, version=version, sha256=digest, found_by=how)


def _locate(path: str | Path | None) -> tuple[Path, str] | None:
    if path is not None:
        return Path(path).resolve(), "named by the caller"
    named = os.environ.get("ANVILATE_CCX")
    if named:
        return Path(named).resolve(), "named by ANVILATE_CCX"
    prefix = os.environ.get("CONDA_PREFIX")
    if prefix:
        candidate = Path(prefix) / ("Library/bin/ccx.exe" if os.name == "nt" else "bin/ccx")
        if candidate.is_file():
            return candidate.resolve(), "the active conda environment"
    on_path = shutil.which("ccx")
    return (Path(on_path).resolve(), "the path") if on_path else None


@dataclass(frozen=True)
class SolverRun:
    """A deck that CalculiX solved: where its files are, and what ran it."""

    solver: Solver
    folder: Path
    cases: tuple[str, ...]
    deck_digest: str

    @property
    def frd(self) -> Path:
        return self.folder / f"{_JOB}.frd"

    @property
    def dat(self) -> Path:
        return self.folder / f"{_JOB}.dat"

    @property
    def log(self) -> Path:
        return self.folder / f"{_JOB}.log"

    def __str__(self) -> str:
        return (f"{len(self.cases)} case(s) solved by CalculiX {self.solver.version}; files "
                f"in {self.folder}")  # fmt: skip


def run_deck(
    deck: Any,
    *,
    solver: Solver,
    folder: str | Path,
    time_s: float = 600.0,
    memory_mb: int = 8192,
    threads: int = 1,
    cancel: threading.Event | None = None,
) -> SolverRun:
    """Solve one keyword deck in ``folder``, which must be new or empty.

    The solver runs as its own process group with its working directory, ``HOME`` and
    ``TMPDIR`` all ``folder`` and nothing else of the caller's environment. Its CPU time is
    capped at ``time_s`` per thread, each file it writes at 4 GiB, and its address space at
    ``memory_mb`` where the platform enforces that (Linux does; macOS does not). The wall
    clock is ``time_s``. Setting ``cancel`` stops it. Whatever stops it, the whole group
    is killed and waited for before this returns or raises, so no process is left behind.
    """
    from .cae import AnalysisDeck

    if not isinstance(deck, AnalysisDeck):
        raise _refuse(f"deck is an AnalysisDeck from anvilate.cae; got {type(deck).__name__}",
                      subject="deck")  # fmt: skip
    if deck.format != "inp":
        raise _refuse(f"CalculiX reads the keyword deck ('inp'); this one is {deck.format!r}",
                      subject="deck")  # fmt: skip
    if not isinstance(solver, Solver):
        raise _refuse("solver is a Solver from anvilate.fea.find_solver", subject="solver")
    for name, value, low in (("time_s", time_s, 0.0), ("memory_mb", memory_mb, 0),
                             ("threads", threads, 0)):  # fmt: skip
        if isinstance(value, bool) or not isinstance(value, (int, float)) \
                or not math.isfinite(value) or value <= low:  # fmt: skip
            raise _refuse(f"{name} is a positive number; got {value!r}", subject=name)
    for name, value in (("memory_mb", memory_mb), ("threads", threads)):
        if not isinstance(value, int):
            raise _refuse(f"{name} is a whole number; got {value!r}", subject=name)
    if cancel is not None and not isinstance(cancel, threading.Event):
        raise _refuse("cancel is a threading.Event", subject="cancel")
    if not isinstance(folder, (str, Path)):
        raise _refuse("folder is the path of a new or empty folder", subject="folder")
    folder = Path(folder)
    if folder.exists() and (not folder.is_dir() or any(folder.iterdir())):
        raise _refuse(f"{folder} is not a new or empty folder; results from two runs in one "
                      "folder cannot be told apart", subject="folder")  # fmt: skip
    folder.mkdir(parents=True, exist_ok=True)
    folder = folder.resolve()
    (folder / f"{_JOB}.inp").write_text(deck.text, encoding="utf-8")

    env = {"HOME": str(folder), "TMPDIR": str(folder), "OMP_NUM_THREADS": str(threads),
           "CCX_NPROC_EQUATION_SOLVER": str(threads), "CCX_NPROC_STIFFNESS": str(threads),
           "CCX_NPROC_RESULTS": str(threads)}  # fmt: skip
    if os.name == "nt":  # pragma: no cover - the dlls beside ccx.exe are found through PATH
        env["PATH"] = str(solver.path.parent)
    cpu_s = math.ceil(time_s) * threads
    log = folder / f"{_JOB}.log"
    start = time.monotonic()
    with log.open("wb") as out:
        process = subprocess.Popen(
            [str(solver.path), "-i", _JOB], cwd=folder, env=env, stdin=subprocess.DEVNULL,
            stdout=out, stderr=subprocess.STDOUT, start_new_session=True,
            preexec_fn=_capped(cpu_s, memory_mb) if os.name == "posix" else None,
        )  # fmt: skip
        stopped = None
        try:
            while process.poll() is None:
                if cancel is not None and cancel.is_set():
                    stopped = "cancelled"
                elif time.monotonic() - start > time_s:
                    stopped = f"stopped at its {time_s:g} s time limit"
                if stopped:
                    break
                try:
                    process.wait(timeout=0.05)
                except subprocess.TimeoutExpired:
                    pass
        finally:
            _kill_group(process)
    text = log.read_bytes().decode("utf-8", errors="replace")
    if stopped:
        raise _refuse(f"the solver was {stopped}; nothing it wrote in {folder} is a result",
                      subject="time_s" if "limit" in stopped else "cancel")  # fmt: skip
    code = process.returncode
    errors = [line.strip() for line in text.splitlines() if "*ERROR" in line]
    if code != 0 or errors or "Job finished" not in text or not (folder / f"{_JOB}.frd").is_file():
        if code is not None and code < 0 and -code == getattr(signal, "SIGXCPU", None):
            why = f"stopped by its CPU cap ({cpu_s} s)"
        elif errors:
            why = "; ".join(errors[:3])
        elif code != 0:
            why = f"exit status {code}"
        else:
            why = "it did not report 'Job finished'"
        raise _refuse(f"the solver did not finish the deck: {why}; its output is in {log}",
                      subject="deck")  # fmt: skip
    return SolverRun(solver=solver, folder=folder, cases=deck.cases, deck_digest=deck.digest)


def _capped(cpu_s: int, memory_mb: int) -> Any:
    def limits() -> None:  # pragma: no cover - runs in the child, between fork and exec
        import resource

        resource.setrlimit(resource.RLIMIT_CPU, (cpu_s, cpu_s + 5))
        size = 4 * 1024**3
        resource.setrlimit(resource.RLIMIT_FSIZE, (size, size))
        try:
            memory = memory_mb * 1024 * 1024
            resource.setrlimit(resource.RLIMIT_AS, (memory, memory))
        except (ValueError, OSError):  # macOS does not enforce an address-space limit
            pass

    return limits


def _kill_group(process: subprocess.Popen[bytes]) -> None:
    """Kill the process group the solver leads, and reap the solver."""
    if os.name == "posix":
        try:
            os.killpg(process.pid, signal.SIGKILL)
        except (ProcessLookupError, PermissionError):  # the group has already gone
            pass
    elif process.poll() is None:  # pragma: no cover - Windows has no process groups here
        process.kill()
    process.wait()


@dataclass(frozen=True)
class CaseResults:
    """One load case as CalculiX solved it, in the deck's units: N, mm, MPa.

    ``displacement_mm`` is ``(n, 3)`` and ``stress_mpa`` ``(n, 6)`` in the order SXX, SYY,
    SZZ, SXY, SYZ, SZX, both indexed like the mesh's nodes. ``reactions_n`` holds, per
    fixed set, the total force the supports exert, as CalculiX prints it. That total leaves
    out any load applied ON the set's own nodes: it goes straight into the support.
    """

    name: str
    displacement_mm: Any
    stress_mpa: Any
    reactions_n: dict[str, tuple[float, float, float]] = field(default_factory=dict)

    @property
    def von_mises_mpa(self) -> Any:
        """The von Mises stress at each node, from the six components."""
        import numpy as np

        s = self.stress_mpa
        return np.sqrt(0.5 * ((s[:, 0] - s[:, 1]) ** 2 + (s[:, 1] - s[:, 2]) ** 2
                              + (s[:, 2] - s[:, 0]) ** 2)
                       + 3 * (s[:, 3] ** 2 + s[:, 4] ** 2 + s[:, 5] ** 2))  # fmt: skip


@dataclass(frozen=True)
class SolidResults:
    """Every case of one run, read back, with the version the files say wrote them."""

    version: str
    cases: tuple[CaseResults, ...]

    def case(self, name: str) -> CaseResults:
        for each in self.cases:
            if each.name == name:
                return each
        raise _refuse(f"no case named {name!r}; the cases are {[c.name for c in self.cases]}",
                      subject="name")  # fmt: skip


_NAMES = {"DISP": ("D1", "D2", "D3"), "STRESS": ("SXX", "SYY", "SZZ", "SXY", "SYZ", "SZX")}


def read_results(run: SolverRun) -> SolidResults:
    """The displacements, stresses and support reactions of every case in ``run``.

    The ``.frd`` is read by the fixed columns of the GraphiX 2.24 manual's chapter 11, and
    only in its ASCII forms; a binary one is refused by name. A file whose header names a
    version outside :data:`SOLVER_VERSIONS` is refused before a value is read. Each step
    is matched to the deck's case of the same position, and a count that differs is
    refused rather than paired up.
    """
    import numpy as np

    if not isinstance(run, SolverRun):
        raise _refuse("run is a SolverRun from anvilate.fea.run_deck", subject="run")
    name = run.frd.name
    try:
        lines = run.frd.read_text(encoding="ascii").splitlines()
    except (OSError, UnicodeDecodeError) as failure:
        raise _refuse(f"{name} could not be read as ASCII: {failure}", subject="run") from None
    version = None
    nodes = 0
    steps: dict[int, dict[str, Any]] = {}
    i = 0
    while i < len(lines):
        line = lines[i]
        head = line[:6]
        if line.startswith("    1UVERSION"):
            found = re.search(r"Version\s+(\S+)", line)
            version = found.group(1) if found else None
            if version not in SOLVER_VERSIONS:
                raise _refuse(f"{name} was written by CalculiX {version}; this reader was "
                              f"checked against {', '.join(SOLVER_VERSIONS)} only",
                              subject="run")  # fmt: skip
        elif head in ("    2C", "    3C"):
            # (1X,'   2','C',18X,I12,37X,I1): the count, then the format indicator.
            fmt = _int(line[73:74], name, i)
            if fmt not in (0, 1):
                raise _refuse(f"{name} line {i + 1}: binary format {fmt}; only the ASCII "
                              "forms are read", subject="run")  # fmt: skip
            if head == "    2C":
                nodes = _int(line[24:36], name, i)
            i = _skip_block(lines, i + 1, name)
            continue
        elif head == "  100C":
            if version is None:
                raise _refuse(f"{name} names no version before its results", subject="run")
            # (1X,' 100','C',6A1,E12.5,I12,20A1,I2,I5,10A1,I2)
            step = _int(line[58:63], name, i)
            fmt = _int(line[73:75], name, i)
            if fmt not in (0, 1):
                raise _refuse(f"{name} line {i + 1}: binary format {fmt}; only the ASCII "
                              "forms are read", subject="run")  # fmt: skip
            dataset, values, i = _result_block(lines, i + 1, nodes, fmt, name, np)
            if dataset in _NAMES:
                steps.setdefault(step, {})[dataset] = values
            continue
        i += 1
    if version is None:
        raise _refuse(f"{name} names no CalculiX version", subject="run")
    order = sorted(steps)
    if len(order) != len(run.cases):
        raise _refuse(f"{name} holds {len(order)} step(s) and the deck {len(run.cases)} "
                      "case(s)", subject="run")  # fmt: skip
    reactions = _dat_totals(run.dat, len(order))
    cases = []
    for case, step, totals in zip(run.cases, order, reactions, strict=True):
        found = steps[step]
        missing = [k for k in _NAMES if k not in found]
        if missing:
            raise _refuse(f"{name} step {step} has no {', '.join(missing)} block",
                          subject="run")  # fmt: skip
        cases.append(CaseResults(name=case, displacement_mm=found["DISP"],
                                 stress_mpa=found["STRESS"], reactions_n=totals))  # fmt: skip
    return SolidResults(version=version, cases=tuple(cases))


def _int(text: str, name: str, index: int) -> int:
    try:
        return int(text)
    except ValueError:
        raise _refuse(f"{name} line {index + 1}: {text!r} is not the number the layout puts "
                      "there", subject="run") from None  # fmt: skip


def _skip_block(lines: list[str], i: int, name: str) -> int:
    while i < len(lines):
        if lines[i].startswith(" -3"):
            return i + 1
        i += 1
    raise _refuse(f"{name} ends inside a block", subject="run")


def _result_block(lines: list[str], i: int, nodes: int, fmt: int, name: str,
                  np: Any) -> tuple[str, Any, int]:  # fmt: skip
    """One nodal results block: its dataset name and an ``(nodes, k)`` array."""
    if i >= len(lines) or not lines[i].startswith(" -4"):
        raise _refuse(f"{name} line {i + 1}: a results block without its -4 record",
                      subject="run")  # fmt: skip
    # (1X,I2,2X,8A1,2I5): the dataset name, then the number of entities.
    dataset = lines[i][5:13].strip()
    if _int(lines[i][18:23], name, i) != 1:
        raise _refuse(f"{name} line {i + 1}: material-dependent results are not read",
                      subject="run")  # fmt: skip
    i += 1
    components = []
    while i < len(lines) and lines[i].startswith(" -5"):
        # (1X,I2,2X,8A1,5I5,8A1): IEXIST 1 marks a value cgx computes, not one stored.
        if lines[i][33:38].strip() != "1":
            components.append(lines[i][5:13].strip())
        i += 1
    if dataset in _NAMES and tuple(components) != _NAMES[dataset]:
        raise _refuse(f"{name}: {dataset} holds {components}, not {list(_NAMES[dataset])}",
                      subject="run")  # fmt: skip
    width = 10 if fmt == 1 else 5
    k = len(components)
    values = np.full((nodes, k), np.nan)
    row: list[float] = []
    node = 0
    while i < len(lines) and not lines[i].startswith(" -3"):
        line = lines[i]
        if line.startswith(" -1"):
            node = _int(line[3 : 3 + width], name, i)
            row = []
        elif not line.startswith(" -2"):
            raise _refuse(f"{name} line {i + 1}: not a data record", subject="run")
        body = line[3 + width :]
        try:
            row += [float(body[j : j + 12]) for j in range(0, len(body.rstrip()), 12)]
        except ValueError:
            raise _refuse(f"{name} line {i + 1}: a value is not a number", subject="run") \
                from None  # fmt: skip
        if len(row) == k:
            if not 1 <= node <= nodes:
                raise _refuse(f"{name} line {i + 1}: node {node} is not one of the {nodes}",
                              subject="run")  # fmt: skip
            values[node - 1] = row
        i += 1
    if i >= len(lines):
        raise _refuse(f"{name} ends inside a block", subject="run")
    if np.isnan(values).any():
        raise _refuse(f"{name}: {dataset} leaves {int(np.isnan(values).any(axis=1).sum())} "
                      "node(s) without a value", subject="run")  # fmt: skip
    return dataset, values, i + 1


_TOTAL = re.compile(r"total force \(fx,fy,fz\) for set (\S+) and time")


def _dat_totals(path: Path, count: int) -> list[dict[str, tuple[float, float, float]]]:
    """Each step's printed reaction totals, by set, from the ``.dat`` file."""
    try:
        lines = path.read_text(encoding="ascii").splitlines()
    except (OSError, UnicodeDecodeError) as failure:
        raise _refuse(f"{path.name} could not be read as ASCII: {failure}", subject="run") \
            from None  # fmt: skip
    steps: list[dict[str, tuple[float, float, float]]] = []
    for i, line in enumerate(lines):
        if re.fullmatch(r"\s*S T E P\s+\d+\s*", line):
            steps.append({})
            continue
        found = _TOTAL.search(line)
        if found is None:
            continue
        numbers = next((x for x in lines[i + 1 : i + 4] if x.strip()), "").split()
        if not steps or len(numbers) != 3:
            raise _refuse(f"{path.name} line {i + 1}: a total without its three components",
                          subject="run")  # fmt: skip
        try:
            steps[-1][found.group(1)] = (float(numbers[0]), float(numbers[1]), float(numbers[2]))
        except ValueError:
            raise _refuse(f"{path.name} line {i + 2}: a total is not a number",
                          subject="run") from None  # fmt: skip
    if len(steps) != count:
        raise _refuse(f"{path.name} holds {len(steps)} step(s) and the results {count}",
                      subject="run")  # fmt: skip
    return steps

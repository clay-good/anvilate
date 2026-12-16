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
- A run given a ``cache`` folder is looked up there first by the content digest of its
  deck, the solver's own SHA-256 and the thread count. A hit copies the files back, each
  checked against the digest it was stored under, and starts no process; the run says it
  was cached. A miss solves and stores.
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

import dataclasses
import hashlib
import math
import os
import re
import shutil
import signal
import subprocess
import threading
import time
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from ._models import each_one
from .refusal import CapabilityUnavailable, RefusalError, Remedy

__all__ = [
    "SOLVER_VERSIONS",
    "CONVERGENCE_GATE",
    "CaseResults",
    "ConvergenceStudy",
    "GridConvergence",
    "Linearized",
    "ReadOff",
    "ModalResults",
    "ProductMesh",
    "ThermalResults",
    "SolidResults",
    "Solver",
    "SolverError",
    "SolverRun",
    "convergence_study",
    "find_solver",
    "grid_convergence",
    "linearized_stress",
    "product_mesh",
    "product_t3_entries",
    "tier_comparison",
    "read_modes",
    "read_results",
    "read_temperatures",
    "run_deck",
    "stress_at_distance",
    "t3_entries",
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

    def component(self) -> Any:
        """This solver as an evidence bundle's BOM entry: CalculiX, its version and the
        SHA-256 of the executable, for ``EnvironmentBOM.of_this_environment(extra=...)``.
        A solver is no Python package, so nothing else would list it, and two builds of
        2.24 differ only in the digest."""
        from .attestation import Component, ComponentKind

        return Component(name="CalculiX", version=self.version,
                         kind=ComponentKind.APPLICATION, sha256=self.sha256)  # fmt: skip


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
    cached: bool = False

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
        how = ", read from the result cache" if self.cached else ""
        return (f"{len(self.cases)} case(s) solved by CalculiX {self.solver.version}{how}; "
                f"files in {self.folder}")  # fmt: skip


def run_deck(
    deck: Any,
    *,
    solver: Solver,
    folder: str | Path,
    time_s: float = 600.0,
    memory_mb: int = 8192,
    threads: int = 1,
    cancel: threading.Event | None = None,
    cache: str | Path | None = None,
) -> SolverRun:
    """Solve one keyword deck in ``folder``, which must be new or empty.

    With ``cache`` a folder, the run is looked up there first, keyed on the deck's digest
    (which names the mesh, the material, the supports and every case), the solver's
    SHA-256 and version, and ``threads``. A hit copies the stored files into ``folder``,
    each checked against the digest it was stored under, starts no process and returns a
    run marked ``cached``. A stored file that no longer matches is a miss, never a result.
    A run that finishes is stored; a cache that cannot be written leaves the run as it is.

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
    if cache is not None and (not isinstance(cache, (str, Path)) or str(cache) == ""):
        raise _refuse(f"cache is the path of a folder, or None; got {cache!r}", subject="cache")
    folder = Path(folder)
    if folder.exists() and (not folder.is_dir() or any(folder.iterdir())):
        raise _refuse(f"{folder} is not a new or empty folder; results from two runs in one "
                      "folder cannot be told apart", subject="folder")  # fmt: skip
    folder.mkdir(parents=True, exist_ok=True)
    folder = folder.resolve()
    (folder / f"{_JOB}.inp").write_text(deck.text, encoding="utf-8")
    entry = None if cache is None else Path(cache) / _cache_key(deck, solver, threads)
    if entry is not None and _from_cache(entry, folder):
        return SolverRun(solver=solver, folder=folder, cases=deck.cases,
                         deck_digest=deck.digest, cached=True)  # fmt: skip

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
    _ties_connected(deck.text, folder)
    if entry is not None:
        _into_cache(folder, entry, key=entry.name)
    return SolverRun(solver=solver, folder=folder, cases=deck.cases, deck_digest=deck.digest)


# Where CalculiX 2.24 lists the slave nodes of a *TIE that found no master face. Read off a
# run with a 5 mm gap, 2026-12-14: the manual (7.132) names the file
# WarnNodeMissMasterIntersect.nam, and 2.24 writes this one, an *NSET of the node numbers.
_MISSED_TIES = f"{_JOB}_WarnNodeMissTiedContact.nam"
_TIE_SAID = re.compile(r"^\*\* tie (\d+): (\S+) held to (\S+)$", re.MULTILINE)
_TIE_SLAVES = re.compile(r"^\*NSET, NSET=T(\d+)SLAVE\n([\d, \n]*?)(?=^\*)", re.MULTILINE)


def _ties_connected(text: str, folder: Path) -> None:
    """Refuse a run whose tie left slave nodes unconnected: the solver finishes it, with
    that part of the interface free, and what it reports is not the assembly's answer."""
    missed_file = folder / _MISSED_TIES
    if not missed_file.is_file():
        return
    # Bytes decoded with replacement: a stray byte must not hide which nodes it names.
    listed = missed_file.read_bytes().decode("ascii", errors="replace")
    missed = {int(n) for n in re.findall(r"^\s*(\d+)\s*$", listed, re.MULTILINE)}
    if not missed:
        return
    said = {k: f"{slave} held to {master}" for k, slave, master in _TIE_SAID.findall(text)}
    counts = []
    for k, block in _TIE_SLAVES.findall(text):
        on = missed & {int(n) for n in re.findall(r"\d+", block)}
        if on:
            counts.append(f"tie {said.get(k, k)}: {len(on)} node(s)")
    named = "; ".join(counts) or f"{len(missed)} node(s)"
    raise _refuse(f"a tie did not connect, so part of the interface was left free and "
                  f"nothing in {folder} is a result ({named} found no master face within "
                  f"the solver's tolerance; they are listed in {missed_file.name}). Close the "
                  "gap between the tied faces or tie faces that touch", subject="deck")  # fmt: skip


# The files a finished run leaves that a reader or a person reads; the deck is rewritten from
# the deck itself, so it is not stored.
_CACHED = ("frd", "dat", "log", "sta", "cvg")
_MANIFEST = "manifest.json"


def _cache_key(deck: Any, solver: Solver, threads: int) -> str:
    """The content digest a run is stored under: the deck, the solver build, the threads."""
    named = f"deck {deck.digest}\nccx {solver.version} {solver.sha256}\nthreads {threads}\n"
    return hashlib.sha256(named.encode()).hexdigest()


def _from_cache(entry: Path, folder: Path) -> bool:
    """Copy a stored run into ``folder`` if every file is there and still its digest."""
    from ._models import parse_json

    try:
        manifest = parse_json((entry / _MANIFEST).read_text(encoding="utf-8"))
        files = manifest["files"]
        if manifest.get("key") != entry.name or not isinstance(files, dict) \
                or f"{_JOB}.frd" not in files:  # fmt: skip
            return False
        copied = {}
        for name, digest in files.items():
            if name not in {f"{_JOB}.{ext}" for ext in _CACHED}:
                return False
            raw = (entry / name).read_bytes()
            if hashlib.sha256(raw).hexdigest() != digest:
                return False
            copied[name] = raw
    except (OSError, ValueError, KeyError, TypeError):
        return False
    for name, raw in copied.items():
        (folder / name).write_bytes(raw)
    return True


def _into_cache(folder: Path, entry: Path, *, key: str) -> None:
    """Store a finished run's files under ``entry``, whole or not at all."""
    import json
    import tempfile

    try:
        entry.parent.mkdir(parents=True, exist_ok=True)
        staging = Path(tempfile.mkdtemp(prefix=".store-", dir=entry.parent))
    except OSError:
        return
    try:
        files = {}
        for ext in _CACHED:
            source = folder / f"{_JOB}.{ext}"
            if source.is_file():
                raw = source.read_bytes()
                (staging / source.name).write_bytes(raw)
                files[source.name] = hashlib.sha256(raw).hexdigest()
        (staging / _MANIFEST).write_text(json.dumps({"key": key, "files": files}, indent=1),
                                         encoding="utf-8")  # fmt: skip
        if entry.exists():  # a stale or damaged entry: the run just solved replaces it
            shutil.rmtree(entry, ignore_errors=True)
        os.replace(staging, entry)
    except OSError:  # another run stored the same key first, or the cache is not writable
        pass
    finally:
        shutil.rmtree(staging, ignore_errors=True)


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
# Every block whose components are checked: the static ones and a heat transfer's.
_COMPONENTS = {**_NAMES, "NDTEMP": ("T",)}


def read_results(run: SolverRun) -> SolidResults:
    """The displacements, stresses and support reactions of every case in ``run``.

    The ``.frd`` is read by the fixed columns of the GraphiX 2.24 manual's chapter 11, and
    only in its ASCII forms; a binary one is refused by name. A file whose header names a
    version outside :data:`SOLVER_VERSIONS` is refused before a value is read. Each step
    is matched to the deck's case of the same position, and a count that differs is
    refused rather than paired up. A case that moved more than the part's own extent is
    refused: CalculiX finishes a body its supports do not hold, writing displacements of
    1e9 mm, and that is never a linear result.
    """
    import numpy as np

    if not isinstance(run, SolverRun):
        raise _refuse("run is a SolverRun from anvilate.fea.run_deck", subject="run")
    name = run.frd.name
    version, blocks, span = _frd_blocks(run.frd)
    steps: dict[int, dict[str, Any]] = {}
    for step, kind, _value, dataset, values in blocks:
        if kind == 0 and dataset in _NAMES:  # ICTYPE 0: static
            steps.setdefault(step, {})[dataset] = values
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
        # A linear analysis is of small displacements: one larger than the part itself is
        # never a result. It is what a body the supports do not hold gives (the solver
        # finishes, singular, with displacements of 1e9 mm and reactions that do not
        # balance the load), or a load far beyond the range the analysis describes.
        moved = float(np.linalg.norm(found["DISP"], axis=1).max())
        if not moved <= span:
            raise _refuse(f"case {case!r} moved {moved:.4g} mm, more than the part's own "
                          f"{span:.4g} mm: the supports do not hold the part in every "
                          "direction (a roller holds one axis), or the load is far beyond a "
                          "linear analysis", subject="run")  # fmt: skip
        cases.append(CaseResults(name=case, displacement_mm=found["DISP"],
                                 stress_mpa=found["STRESS"], reactions_n=totals))  # fmt: skip
    return SolidResults(version=version, cases=tuple(cases))


def _frd_blocks(path: Path) -> tuple[str, list[tuple[int, int, float, str, Any]], float]:
    """The version a ``.frd`` names, its nodal result blocks, each as ``(NUMSTP, ICTYPE,
    VALUE, dataset, (nodes, k) array)``, and the largest extent of its nodes in mm, read
    by the GraphiX 2.24 manual's columns."""
    import numpy as np

    name = path.name
    try:
        lines = path.read_text(encoding="ascii").splitlines()
    except (OSError, UnicodeDecodeError) as failure:
        raise _refuse(f"{name} could not be read as ASCII: {failure}", subject="run") from None
    version = None
    nodes = 0
    span = float("inf")
    blocks: list[tuple[int, int, float, str, Any]] = []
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
                # (1X,'-1',I5|I10,3E12.5): each node's number, then its coordinates.
                at = 8 if fmt == 0 else 13
                coordinates = []
                for row in lines[i + 1 :]:
                    if not row.startswith(" -1"):
                        break
                    try:
                        coordinates.append([float(row[at + 12 * k : at + 12 * (k + 1)])
                                            for k in range(3)])  # fmt: skip
                    except ValueError:
                        raise _refuse(f"{name}: a node's coordinates are not numbers",
                                      subject="run") from None  # fmt: skip
                if coordinates:
                    span = float(np.ptp(np.asarray(coordinates), axis=0).max())
            i = _skip_block(lines, i + 1, name)
            continue
        elif head == "  100C":
            if version is None:
                raise _refuse(f"{name} names no version before its results", subject="run")
            # (1X,' 100','C',6A1,E12.5,I12,20A1,I2,I5,10A1,I2)
            try:
                value = float(line[12:24])
            except ValueError:
                raise _refuse(f"{name} line {i + 1}: the block's value is not a number",
                              subject="run") from None  # fmt: skip
            kind = _int(line[56:58], name, i)
            step = _int(line[58:63], name, i)
            fmt = _int(line[73:75], name, i)
            if fmt not in (0, 1):
                raise _refuse(f"{name} line {i + 1}: binary format {fmt}; only the ASCII "
                              "forms are read", subject="run")  # fmt: skip
            dataset, values, i = _result_block(lines, i + 1, nodes, fmt, name, np)
            blocks.append((step, kind, value, dataset, values))
            continue
        i += 1
    if version is None:
        raise _refuse(f"{name} names no CalculiX version", subject="run")
    return version, blocks, span


def _frd_nodes(path: Path) -> tuple[str, dict[int, tuple[float, float, float]]]:
    """The version a ``.frd`` names and each of its nodes' coordinates, by node number,
    read by the same columns as :func:`_frd_blocks` but keeping the numbers, which a file
    from another deck need not run in order."""
    name = path.name
    try:
        lines = path.read_text(encoding="ascii").splitlines()
    except (OSError, UnicodeDecodeError) as failure:
        raise _refuse(f"{name} could not be read as ASCII: {failure}", subject="run") from None
    version = None
    for i, line in enumerate(lines):
        if line.startswith("    1UVERSION"):
            found = re.search(r"Version\s+(\S+)", line)
            version = found.group(1) if found else None
            if version not in SOLVER_VERSIONS:
                raise _refuse(f"{name} was written by CalculiX {version}; this reader was "
                              f"checked against {', '.join(SOLVER_VERSIONS)} only",
                              subject="run")  # fmt: skip
        elif line[:6] == "    2C":
            fmt = _int(line[73:74], name, i)
            if fmt not in (0, 1):
                raise _refuse(f"{name} line {i + 1}: binary format {fmt}; only the ASCII "
                              "forms are read", subject="run")  # fmt: skip
            at = 8 if fmt == 0 else 13
            nodes: dict[int, tuple[float, float, float]] = {}
            for row in lines[i + 1 :]:
                if not row.startswith(" -1"):
                    break
                try:
                    nodes[int(row[3:at])] = (float(row[at : at + 12]),
                                             float(row[at + 12 : at + 24]),
                                             float(row[at + 24 : at + 36]))  # fmt: skip
                except ValueError:
                    raise _refuse(f"{name}: a node's number or coordinates are not numbers",
                                  subject="run") from None  # fmt: skip
            if version is None:
                raise _refuse(f"{name} names no CalculiX version", subject="run")
            return version, nodes
    raise _refuse(f"{name} holds no node block", subject="run")


@dataclass(frozen=True)
class ModalResults:
    """A run's natural frequencies, lowest first, and the mode shape of each.

    ``frequencies_hz`` are the cycles-per-time column of the ``.dat`` eigenvalue table, in
    hertz because the deck's time is the second. ``shapes`` are ``(n, 3)`` displacement
    fields, indexed like the mesh's nodes, each scaled as CalculiX scales it (mass-
    normalised), so only their shape is meaningful, not their size.
    """

    version: str
    frequencies_hz: tuple[float, ...]
    shapes: tuple[Any, ...]

    def __str__(self) -> str:
        listed = ", ".join(f"{f:.4g}" for f in self.frequencies_hz)
        return f"{len(self.frequencies_hz)} natural frequencies (Hz): {listed}"


_EIGEN_ROW = re.compile(r"\s*(\d+)\s+(\S+)\s+(\S+)\s+(\S+)\s+(\S+)\s*")


def read_modes(run: SolverRun) -> ModalResults:
    """The natural frequencies and mode shapes of a :func:`~anvilate.cae.modal_deck` run.

    The frequencies are read from the ``.dat`` file's eigenvalue table, and each is checked
    against the value its mode-shape block in the ``.frd`` carries; a count or a value that
    differs is refused rather than paired up.
    """
    if not isinstance(run, SolverRun):
        raise _refuse("run is a SolverRun from anvilate.fea.run_deck", subject="run")
    version, blocks, _span = _frd_blocks(run.frd)
    shapes = sorted((step, value, values) for step, kind, value, dataset, values in blocks
                    if kind == 2 and dataset == "DISP")  # fmt: skip
    try:
        lines = run.dat.read_text(encoding="ascii").splitlines()
    except (OSError, UnicodeDecodeError) as failure:
        raise _refuse(f"{run.dat.name} could not be read as ASCII: {failure}", subject="run") \
            from None  # fmt: skip
    frequencies: list[float] = []
    reading = False
    for line in lines:
        if "E I G E N V A L U E   O U T P U T" in line:
            reading = True
            continue
        if not reading:
            continue
        row = _EIGEN_ROW.fullmatch(line)
        if row is not None:
            if int(row.group(1)) != len(frequencies) + 1:
                raise _refuse(f"{run.dat.name}: mode {row.group(1)} out of order",
                              subject="run")  # fmt: skip
            frequencies.append(float(row.group(4)))
        elif frequencies and not line.strip():
            break
    if not frequencies:
        raise _refuse(f"{run.dat.name} holds no eigenvalue table; was the deck a modal one?",
                      subject="run")  # fmt: skip
    if len(shapes) != len(frequencies):
        raise _refuse(f"{run.frd.name} holds {len(shapes)} mode shape(s) and {run.dat.name} "
                      f"{len(frequencies)} frequencies", subject="run")  # fmt: skip
    for (step, value, _values), frequency in zip(shapes, frequencies, strict=True):
        if not math.isclose(value, frequency, rel_tol=1e-6):
            raise _refuse(f"mode {step}: {run.frd.name} says {value} Hz and {run.dat.name} "
                          f"{frequency} Hz", subject="run")  # fmt: skip
    return ModalResults(version=version, frequencies_hz=tuple(frequencies),
                        shapes=tuple(values for _s, _v, values in shapes))  # fmt: skip


@dataclass(frozen=True)
class ThermalResults:
    """A steady heat transfer's temperature at every node, in degrees Celsius, indexed like
    the mesh's nodes."""

    version: str
    temperature_c: Any

    @property
    def peak_c(self) -> float:
        """The highest temperature anywhere in the solid."""
        return float(self.temperature_c.max())

    def at(self, mesh: Any, tag: str) -> tuple[float, float]:
        """The lowest and highest temperature on the faces of ``tag`` of ``mesh``, the mesh
        the deck was written from."""
        import numpy as np

        if tag not in getattr(mesh, "faces", {}):
            raise _refuse(f"'{tag}' is not a tag of this mesh", subject="tag")
        if len(mesh.nodes_mm) != len(self.temperature_c):
            raise _refuse(f"the mesh has {len(mesh.nodes_mm)} nodes and these results "
                          f"{len(self.temperature_c)}; read them on the mesh the deck was "
                          "written from", subject="mesh")  # fmt: skip
        on = self.temperature_c[np.unique(mesh.faces[tag])]
        return float(on.min()), float(on.max())

    def __str__(self) -> str:
        t = self.temperature_c
        return (f"temperatures from {float(t.min()):.4g} to {float(t.max()):.4g} degC on "
                f"{len(t)} nodes (CalculiX {self.version})")  # fmt: skip


def read_temperatures(run: SolverRun) -> ThermalResults:
    """The nodal temperatures of a :func:`~anvilate.cae.thermal_deck` run: its one
    ``NDTEMP`` block, read by the same columns as :func:`read_results`."""
    if not isinstance(run, SolverRun):
        raise _refuse("run is a SolverRun from anvilate.fea.run_deck", subject="run")
    version, blocks, _span = _frd_blocks(run.frd)
    found = [values for _step, _kind, _value, dataset, values in blocks if dataset == "NDTEMP"]
    if len(found) != 1:
        raise _refuse(f"{run.frd.name} holds {len(found)} temperature block(s), not the one "
                      "a steady heat transfer writes", subject="run")  # fmt: skip
    return ThermalResults(version=version, temperature_c=found[0][:, 0])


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
    if dataset in _COMPONENTS and tuple(components) != _COMPONENTS[dataset]:
        raise _refuse(f"{name}: {dataset} holds {components}, not "
                      f"{list(_COMPONENTS[dataset])}",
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


# --- read-offs: what a singular peak is read as instead ------------------------------------


def _von_mises(s: Any) -> float:
    return math.sqrt(0.5 * ((s[0] - s[1]) ** 2 + (s[1] - s[2]) ** 2 + (s[2] - s[0]) ** 2)
                     + 3 * (s[3] ** 2 + s[4] ** 2 + s[5] ** 2))  # fmt: skip


def _a_point(value: Any, named: str) -> Any:
    import numpy as np

    try:
        point = np.asarray(value, dtype=float)
    except (TypeError, ValueError):
        point = None
    if point is None or point.shape != (3,) or not np.isfinite(point).all():
        raise _refuse(f"{named} is three finite numbers, x, y and z in mm; got {value!r}",
                      subject=named)  # fmt: skip
    return point


def _sampled(mesh: Any, case: CaseResults, points: Any) -> Any:
    """The nodal stress at each of ``points`` (``(k, 3)`` mm), ``(k, 6)`` MPa, through the
    quadratic shape functions of the ten-node tetrahedron that holds each point."""
    import numpy as np

    from .mesh import SolidMesh

    if not isinstance(mesh, SolidMesh):
        raise _refuse(f"mesh is the SolidMesh the case was solved on; got {type(mesh).__name__}",
                      subject="mesh")  # fmt: skip
    if not isinstance(case, CaseResults) or len(case.stress_mpa) != len(mesh.nodes_mm):
        raise _refuse("case is one CaseResults read from a run of this mesh's deck",
                      subject="case")  # fmt: skip
    corners = mesh.nodes_mm[mesh.elements[:, :4]]
    inverse = np.linalg.inv(np.transpose(corners[:, 1:] - corners[:, :1], (0, 2, 1)))
    span = float(np.ptp(mesh.nodes_mm, axis=0).max())
    out = np.zeros((len(points), 6))
    for k, point in enumerate(points):
        tail = np.einsum("mij,mj->mi", inverse, point - corners[:, 0])
        weights = np.concatenate([1 - tail.sum(axis=1)[:, None], tail], axis=1)
        # Each element as its corners alone is straight-sided; Netgen puts the midside nodes
        # on the curved surface, so a point near a curved wall can lie outside every
        # straight element and inside a curved one. The nearest few are inverted through
        # their own quadratic map, which also reads a curved element's point exactly.
        found, depth = None, -np.inf
        for element in np.argsort(-weights.min(axis=1))[:8]:
            if weights[element].min() < -0.5:
                break
            local = _inverted(mesh.nodes_mm[mesh.elements[element]], point,
                              tail[element], span)  # fmt: skip
            inside = None if local is None else min(1 - local.sum(), local.min())
            if inside is not None and inside > depth:
                found, depth = (element, local), inside
        if found is None:
            x, y, z = point
            raise _refuse(f"({x:.4g}, {y:.4g}, {z:.4g}) mm is outside the mesh; a stress is "
                          "read inside the part", subject="mesh")  # fmt: skip
        element, local = found
        out[k] = _tet10_shape(local)[0] @ case.stress_mpa[mesh.elements[element]]
    return out


def _tet10_shape(local: Any) -> tuple[Any, Any]:
    """The ten quadratic shape functions at ``local`` (three volume coordinates beyond the
    first corner's), and their derivatives by those three, in the mesh's node order."""
    import numpy as np

    from .mesh import TET10_EDGES

    w = np.array([1 - local.sum(), *local])
    dw = np.vstack([-np.ones(3), np.eye(3)])  # each volume coordinate by the three
    values = [w[i] * (2 * w[i] - 1) for i in range(4)]
    values += [4 * w[i] * w[j] for i, j in TET10_EDGES]
    slopes = [(4 * w[i] - 1) * dw[i] for i in range(4)]
    slopes += [4 * (w[j] * dw[i] + w[i] * dw[j]) for i, j in TET10_EDGES]
    return np.asarray(values), np.asarray(slopes)


def _inverted(nodes: Any, point: Any, guess: Any, span: float) -> Any:
    """The local coordinates of ``point`` in the ten-node element at ``nodes``, solved by
    Newton's method from the straight-sided ``guess``, or None when it does not lie in it."""
    import numpy as np

    local = np.asarray(guess, dtype=float)
    for _ in range(25):
        values, slopes = _tet10_shape(local)
        miss = point - values @ nodes
        if np.linalg.norm(miss) <= 1e-10 * span:
            break
        try:
            local = local + np.linalg.solve(nodes.T @ slopes, miss)
        except np.linalg.LinAlgError:
            return None
    else:
        return None
    return local if min(1 - local.sum(), local.min()) >= -_ON_A_CURVED_FACE else None


#: How far outside an element, in its own volume coordinates, a point may lie and still be
#: read in it. A quadratic face only approximates a curved surface, so a point on the true
#: surface lies just off it: a tube of radius 50 mm meshed at 15 mm puts its surface points
#: up to 7.5e-5 outside. This is ten times that and a thousandth of an element's height.
_ON_A_CURVED_FACE = 1e-3


@dataclass(frozen=True)
class ReadOff:
    """The stress read a declared distance from a feature, and how it was read.

    ``stress_mpa`` is the six components in the order SXX, SYY, SZZ, SXY, SYZ, SZX, taken
    from the solved nodal stress through the quadratic shape functions of the element that
    holds the point; ``label`` says where that is, so the number never stands alone.
    """

    label: str
    at_mm: tuple[float, ...]
    stress_mpa: tuple[float, ...]

    @property
    def von_mises_mpa(self) -> float:
        return _von_mises(self.stress_mpa)

    def __str__(self) -> str:
        return f"{self.von_mises_mpa:.4g} MPa von Mises, {self.label}"


def stress_at_distance(mesh: Any, case: CaseResults, *, feature_mm: Any, toward: Any,
                       distance_mm: float) -> ReadOff:  # fmt: skip
    """The stress ``distance_mm`` from a feature into the part: what a singular peak is read
    as instead, at a distance the method that sets the allowable declares.

    ``feature_mm`` is the point the peak sits at (a :class:`ConvergenceStudy`'s ``at_mm``)
    and ``toward`` a direction into the material; it is normalized. The point reached must
    lie inside ``mesh``, which is the mesh ``case`` was solved on.
    """
    import numpy as np

    start = _a_point(feature_mm, "feature_mm")
    direction = _a_point(toward, "toward")
    length = float(np.linalg.norm(direction))
    if length == 0:
        raise _refuse("toward is a direction into the part; got the zero vector",
                      subject="toward")  # fmt: skip
    if (isinstance(distance_mm, bool) or not isinstance(distance_mm, int | float)
            or not math.isfinite(distance_mm) or distance_mm <= 0):  # fmt: skip
        raise _refuse(f"distance_mm is a positive number of millimetres; got {distance_mm!r}",
                      subject="distance_mm")  # fmt: skip
    unit = direction / length
    point = start + distance_mm * unit
    stress = _sampled(mesh, case, point[None, :])[0]
    x, y, z = start
    u, v, w = unit
    label = (f"read {distance_mm:g} mm from ({x:.4g}, {y:.4g}, {z:.4g}) mm along "
             f"({u:.3g}, {v:.3g}, {w:.3g}), case {case.name}")  # fmt: skip
    return ReadOff(label=label, at_mm=tuple(map(float, point)),
                   stress_mpa=tuple(map(float, stress)))  # fmt: skip


@dataclass(frozen=True)
class Linearized:
    """The membrane and bending stress through a section, and how it was read.

    Along the line from ``start_mm`` to ``end_mm``, of length ``thickness_mm`` t, each
    component's membrane part is its mean, (1/t) of its integral, and its bending part the
    linear part with the same first moment, (6/t^2) times the integral of the stress times
    (t/2 - x), signed at the start; at the end it is the negative. Whatever is left is the
    peak, which the read-off leaves out.
    """

    label: str
    thickness_mm: float
    membrane_mpa: tuple[float, ...]
    bending_mpa: tuple[float, ...]

    @property
    def membrane_von_mises_mpa(self) -> float:
        return _von_mises(self.membrane_mpa)

    @property
    def membrane_plus_bending_von_mises_mpa(self) -> float:
        """The larger of the two surfaces' membrane plus bending, as von Mises."""
        m, b = self.membrane_mpa, self.bending_mpa
        return max(_von_mises([p + q for p, q in zip(m, b, strict=True)]),
                   _von_mises([p - q for p, q in zip(m, b, strict=True)]))  # fmt: skip

    def __str__(self) -> str:
        return (
            f"membrane {self.membrane_von_mises_mpa:.4g} MPa, membrane plus bending "
            f"{self.membrane_plus_bending_von_mises_mpa:.4g} MPa von Mises, {self.label}"
        )


def linearized_stress(mesh: Any, case: CaseResults, *, start_mm: Any, end_mm: Any,
                      points: int = 41) -> Linearized:  # fmt: skip
    """The membrane and bending stress through the section from ``start_mm`` to ``end_mm``,
    each a surface of the part: the read-off for a peak that only a stress through the
    whole wall can be judged by. ``points`` (odd, 5 to 1001) are sampled evenly along the
    line and integrated by Simpson's rule; every one must lie inside ``mesh``."""
    import numpy as np

    start = _a_point(start_mm, "start_mm")
    end = _a_point(end_mm, "end_mm")
    thickness = float(np.linalg.norm(end - start))
    if thickness == 0:
        raise _refuse("start_mm and end_mm are the same point; a section has a thickness",
                      subject="end_mm")  # fmt: skip
    if isinstance(points, bool) or not isinstance(points, int) or not 5 <= points <= 1001 \
            or points % 2 == 0:  # fmt: skip
        raise _refuse(f"points is an odd whole number from 5 to 1001; got {points!r}",
                      subject="points")  # fmt: skip
    x = np.linspace(0.0, thickness, points)
    stress = _sampled(mesh, case, start + np.outer(x / thickness, end - start))
    simpson = np.ones(points)
    simpson[1:-1:2], simpson[2:-1:2] = 4, 2
    simpson *= thickness / (points - 1) / 3
    membrane = simpson @ stress / thickness
    bending = 6 / thickness**2 * (simpson * (thickness / 2 - x)) @ stress
    a = ", ".join(f"{c:.4g}" for c in start)
    b = ", ".join(f"{c:.4g}" for c in end)
    label = f"linearized through {thickness:.4g} mm from ({a}) to ({b}) mm, case {case.name}"
    return Linearized(label=label, thickness_mm=thickness, membrane_mpa=tuple(map(float, membrane)),
                      bending_mpa=tuple(map(float, bending)))  # fmt: skip


# --- a product's parts, meshed and tied ----------------------------------------------------


@dataclass(frozen=True)
class ProductMesh:
    """A product's placed parts as one mesh, ready for :func:`anvilate.cae.solid_deck`.

    ``parts`` maps each item's path to the part name its tags carry (``plate`` gives
    ``plate_top``); ``materials`` is each part's material from its own spec, and ``ties``
    each connection as a ``(slave, master)`` pair of tags: the placed item's face held to
    the face it sits on. ``idealized`` says, connection by connection, what bonding them
    assumes, so no result from this mesh is read as more than it is.
    """

    mesh: Any
    parts: dict[str, str]
    materials: dict[str, Any]
    ties: tuple[tuple[str, str], ...]
    idealized: tuple[str, ...]
    #: Each part's yield strength in MPa and the material it is cited from, as
    #: :func:`t3_entries` judges a part's stress against.
    strengths: dict[str, tuple[float, str]] = field(default_factory=dict)

    def tag(self, path: str, tag: str) -> str:
        """The mesh's name for ``tag`` on the item at ``path``."""
        if path not in self.parts:
            raise _refuse(f"no item at {path!r}; the items are {sorted(self.parts)}",
                          subject="path")  # fmt: skip
        name = f"{self.parts[path]}_{tag}"
        if name not in self.mesh.faces:
            raise _refuse(f"{path} has no face tagged {tag!r}", subject="tag")
        return name


def product_mesh(product: Any, *, max_size_mm: float, library: Any = None,
                 root: Any = None) -> ProductMesh:  # fmt: skip
    """Mesh every part of ``product`` where the product placed it, and tie each connection.

    Each item is meshed in its own frame and moved as the product moved it, so the parts
    share no node; each face connection (a bolt pattern, a mounting face) becomes a tie of
    the placed item's face to the face it sits on, and each part takes the material its spec
    declares. A sub-product's parts are meshed where the whole placed them and its own
    connections are tied too, and each member of a pattern a connection places is tied to
    the face it is placed on. A placeholder or a bought component has no solid or no
    material to solve; a connection placing an item on a pattern, or one on an axis (a
    shaft in a bore), is not tied here yet: each is refused by name rather than solved
    without it.
    """
    import numpy as np

    from .interfaces import KINDS
    from .mesh import join_meshes, mesh_solid
    from .product import Product, _placed_leaves, _resolved_offers, _split

    if not isinstance(product, Product):
        raise _refuse(f"product is a Product from anvilate.product; got {type(product).__name__}",
                      subject="product")  # fmt: skip
    leaves, *_ = _placed_leaves(product, library, None, root)
    meshes, parts, materials, by_path, taken, built = {}, {}, {}, {}, {}, {}
    strengths: dict[str, tuple[float, str]] = {}
    for leaf in leaves:
        relative = leaf.path.split("/", 1)[1]
        if leaf.placeholder or leaf.geometry is None or leaf.spec is None:
            raise _refuse(f"{leaf.path} is a {leaf.kind} with no built solid and material to "
                          "solve; detail it with a Design Spec first",
                          subject="product")  # fmt: skip
        name = re.sub(r"[^A-Za-z0-9]", "", relative)
        name = name if name[:1].isalpha() else f"p{name}"
        if name in taken:
            raise _refuse(f"{taken[name]} and {leaf.path} would both be part {name!r} in the "
                          f"mesh; rename the instance at {leaf.path}",
                          subject="product")  # fmt: skip
        taken[name] = leaf.path
        # An item repeated (a pattern, or one definition placed twice) shares its content
        # key: it is meshed once in its own frame and each copy moved, so every copy also
        # carries the same mesh.
        same = leaf.key or id(leaf.geometry)
        if same not in built:
            built[same] = mesh_solid(leaf.geometry, max_size_mm=max_size_mm)
        mesh = built[same]
        moved = leaf.where.wrapped.Transformation() if leaf.where is not None else None
        if moved is not None:
            matrix = np.array([[moved.Value(i, j) for j in range(1, 5)] for i in range(1, 4)])
            placed = mesh.nodes_mm @ matrix[:, :3].T + matrix[:, 3]
            mesh = dataclasses.replace(mesh, nodes_mm=placed)
        meshes[name], parts[leaf.path] = mesh, name
        materials[name], *strength = _fea_material(leaf.spec)
        strengths[name] = (strength[0], strength[1])
        by_path[leaf.path] = (leaf, name)
    ties: list[tuple[str, str]] = []
    idealized: list[str] = []
    shelf = dict(library or {})

    def tie(node: Any, prefix: str) -> None:
        definitions = {d.id: d for d in node.definitions}
        instances = {i.name: i for i in node.instances}
        for instance in node.instances:
            definition = definitions[instance.item]
            if definition.product is not None:
                # A patterned sub-product is placed once per member, each under its own label.
                count = instance.pattern.count if instance.pattern is not None else 1
                for label in ([instance.name] if count == 1 else
                              [f"{instance.name}[{k + 1}]" for k in range(count)]):  # fmt: skip
                    tie(shelf[definition.product], f"{prefix}/{label}")
        for connection in node.connections:
            said = f"{prefix}: {connection.on} ~ {connection.place}"
            sides = []
            for placed_side, reference in ((True, connection.place), (False, connection.on)):
                item, interface = _split(reference, "connections")
                instance = instances[item]
                definition = definitions[instance.item]
                # A sub-product offers no interface, so parse_product has refused a
                # connection made to one as a whole before it gets here.
                if instance.pattern is None:
                    paths = [f"{prefix}/{item}"]
                elif placed_side:
                    count = instance.pattern.count
                    paths = [f"{prefix}/{item}[{k + 1}]" for k in range(count)]
                else:
                    raise _refuse(f"connection {said} places an item on the pattern {item}, "
                                  "and which member it sits on is not stated; place it on a "
                                  "single instance", subject="product")  # fmt: skip
                names, area = [], 0.0
                for path in paths:
                    leaf, name = by_path[path]
                    offer = _resolved_offers(definition, leaf.geometry, leaf.path)[interface]
                    on_axis = KINDS[offer.kind][0] == "axis"
                    # A face interface ties over its face; an axis one over the round face
                    # its feature stands on, which the part names after the feature.
                    surface = offer.feature if on_axis else offer.face
                    if on_axis and surface not in leaf.geometry.faces:
                        raise _refuse(f"connection {said} is on an axis ({offer.kind}) at "
                                      f"{path}'s feature '{surface}', and the part names no "
                                      f"face for it to tie over; its faces are "
                                      f"{', '.join(sorted(leaf.geometry.faces))}",
                                      subject="product")  # fmt: skip
                    names.append(f"{name}_{surface}")
                    area = sum(face.area for face in leaf.geometry.faces[surface])
                sides.append((names, offer.kind, area))
            (slaves, kind, slave_area), (masters, _, master_area) = sides
            if master_area < slave_area:
                # A slave node finds a master face only where the master covers it, so the
                # smaller of the two surfaces is held to the larger, whichever was placed: on
                # an axis a collar's bore to the step it sits on, and on a face a box's rim to
                # the lid across it, whose underside also spans the open box.
                if len(slaves) > 1:
                    raise _refuse(f"connection {said} places {len(slaves)} members, each "
                                  "longer on the axis than the surface they share, which "
                                  "cannot be held to them all", subject="product")  # fmt: skip
                slaves, masters = masters, slaves
            (master,) = masters
            for slave in slaves:
                ties.append((slave, master))
                if on_axis:
                    idealized.append(f"{said} ({kind}) idealized as bonded: {slave} held to "
                                     f"{master} over the whole surface, at one nominal "
                                     "diameter. What bonding cannot show, the fit's clearance "
                                     "or press and the joint slipping or turning, is left to "
                                     "the connection's own hand screens on the product "
                                     "card")  # fmt: skip
                    continue
                idealized.append(f"{said} ({kind}) idealized as bonded: {slave} held to "
                                 f"{master} over the whole face. What bonding cannot show, a "
                                 "joint separating or slipping, is left to the connection's "
                                 "own hand screens on the product card")  # fmt: skip

    tie(product, product.name)
    return ProductMesh(mesh=join_meshes(meshes), parts=parts, materials=materials,
                       ties=tuple(ties), idealized=tuple(idealized),
                       strengths=strengths)  # fmt: skip


def product_t3_entries(product: Any, *, fixed: Sequence[tuple[str, str]],
                       cases: Mapping[str, Sequence[tuple[str, str, Any]]],
                       folder: str | Path, sizes_mm: Sequence[float],
                       solver: Solver | None = None, library: Any = None,
                       min_safety_factor: float = 1.0, gate: float | None = None,
                       time_s: float = 600.0, soak_c: float | None = None,
                       stress_free_c: float | None = None,
                       rollers: Mapping[Any, str] | None = None) -> tuple[Any, ...]:  # fmt: skip
    """A product's T3 FEA entries: every part meshed where the product placed it, each
    connection tied as :func:`product_mesh` ties it, solved on three meshes, and each item's
    peak von Mises stress judged against its own material's yield where it converged.

    ``fixed`` names the faces the product is held by, each as ``(item path, tag)``; ``cases``
    maps a case name to its loads, each ``(item path, tag, (Fx, Fy, Fz))`` with the force a
    total spread over the tagged faces. ``sizes_mm`` are the three ``max_size_mm`` the whole
    product is meshed at, coarsest first; each mesh is solved in ``folder``'s ``mesh-1`` to
    ``mesh-3``. The entries are one per case and item, ``T3 FEA von Mises stress, <case>,
    <path>``, judged with ``min_safety_factor`` required on yield and at the larger of the
    finest mesh's and the extrapolated peak, converged under ``gate`` (default
    :data:`CONVERGENCE_GATE`); a peak that grows with every mesh is named a
    singularity and judged nothing. One more entry, ``T3 FEA connections``, states each
    connection as bonded and is never a pass: what a tie cannot show, a joint separating,
    slipping or turning, is left to that connection's own hand screens on the product card.
    A missing solver is an entry per case saying so.

    ``soak_c`` holds every node at one temperature, in degC, against ``stress_free_c``, each
    material expanding by the coefficient the product's ``screening.thermal`` declares for
    it; a material it declares none for is refused by name. ``rollers`` maps an
    ``(item path, tag)``, or a pair of them for the edge they share, to the axes it is held
    along, as :func:`~anvilate.cae.solid_deck`'s do; ``fixed`` may then be empty.
    """
    import numpy as np

    from .cae import FaceLoad, SolidCase, solid_deck
    from .scorecard import CheckStatus, ScorecardEntry

    if isinstance(fixed, (str, bytes)) or not all(
            isinstance(f, tuple) and len(f) == 2 for f in fixed) \
            or not (fixed or rollers):  # fmt: skip
        raise _refuse("fixed is a sequence of (item path, tag) pairs, non-empty unless "
                      "rollers hold the product", subject="fixed")  # fmt: skip
    if rollers is not None and not isinstance(rollers, Mapping):
        raise _refuse("rollers maps an (item path, tag), or a pair of them, to the axes it is "
                      "held along", subject="rollers")  # fmt: skip
    if soak_c is not None and (isinstance(soak_c, bool) or not isinstance(soak_c, (int, float))
                               or not math.isfinite(soak_c)):  # fmt: skip
        raise _refuse(f"soak_c is one temperature in degC for every node; got {soak_c!r}",
                      subject="soak_c")  # fmt: skip
    declared = getattr(getattr(product, "screening", None), "thermal", None)
    expansion = {e.material: e.coefficient for e in declared.coefficients} if declared else {}
    if not isinstance(cases, Mapping) or not cases or not all(
            isinstance(loads, Sequence) and loads and all(
                isinstance(load, tuple) and len(load) == 3 for load in loads)
            for loads in cases.values()):  # fmt: skip
        raise _refuse("cases maps each case name to a non-empty sequence of (item path, "
                      "tag, (Fx, Fy, Fz)) loads", subject="cases")  # fmt: skip
    if isinstance(sizes_mm, (str, bytes)) or not isinstance(sizes_mm, Sequence) \
            or len(sizes_mm) != 3 or not all(
                isinstance(h, (int, float)) and not isinstance(h, bool) for h in sizes_mm) \
            or not sizes_mm[0] > sizes_mm[1] > sizes_mm[2]:  # fmt: skip
        raise _refuse(f"sizes_mm holds three mesh sizes, coarsest first; got {sizes_mm!r}",
                      subject="sizes_mm")  # fmt: skip
    if isinstance(min_safety_factor, bool) or not isinstance(min_safety_factor, (int, float)) \
            or not math.isfinite(min_safety_factor) or min_safety_factor <= 0:  # fmt: skip
        raise _refuse(f"min_safety_factor is a positive number; got {min_safety_factor!r}",
                      subject="min_safety_factor")  # fmt: skip
    # Read before the first solve rather than by grid_convergence after the third, and
    # never `gate or default`: a gate of 0 is a bad argument, not a request for 5%.
    gate = CONVERGENCE_GATE if gate is None else gate
    if isinstance(gate, bool) or not isinstance(gate, (int, float)) or not 0 < gate < 1:
        raise _refuse(f"gate is a fraction between 0 and 1; got {gate!r}", subject="gate")
    root = Path(folder) if isinstance(folder, (str, Path)) else None
    if root is None or (root.exists() and (not root.is_dir() or any(root.iterdir()))):
        raise _refuse("folder is the path of a new or empty folder", subject="folder")
    try:
        solver = solver if solver is not None else find_solver()
    except SolverError as missing:
        return tuple(ScorecardEntry(name=f"T3 FEA, {name}", status=CheckStatus.NOT_EVALUATED,
                                    detail=str(missing)) for name in cases)  # fmt: skip

    runs = []
    for k, size in enumerate(sizes_mm, start=1):
        meshed = product_mesh(product, max_size_mm=size, library=library)
        held = [meshed.tag(path, tag) for path, tag in fixed]
        rolled = {(meshed.tag(*key[0]), meshed.tag(*key[1]))
                  if isinstance(key[0], tuple) else meshed.tag(*key): axes
                  for key, axes in (rollers or {}).items()}  # fmt: skip
        materials = meshed.materials
        if soak_c is not None:
            missing = sorted({m.name for m in materials.values() if m.name not in expansion})
            if missing:
                raise _refuse(f"soak_c is stated and the product's screening.thermal declares "
                              f"no expansion coefficient for {', '.join(missing)}",
                              subject="soak_c")  # fmt: skip
            materials = {name: m.model_copy(update={"expansion": expansion[m.name]})
                         for name, m in materials.items()}  # fmt: skip
        soaked = (None if soak_c is None
                  else np.full(len(meshed.mesh.nodes_mm), soak_c, dtype=float))  # fmt: skip
        solved = [SolidCase(name=name, loads=tuple(
            FaceLoad(tag=meshed.tag(path, tag), force=force) for path, tag, force in loads))
            for name, loads in cases.items()]  # fmt: skip
        deck = solid_deck(meshed.mesh, material=materials, fixed=held, cases=solved,
                          ties=meshed.ties, rollers=rolled, temperature_c=soaked,
                          stress_free_c=stress_free_c)  # fmt: skip
        run = run_deck(deck, solver=solver, folder=root / f"mesh-{k}", time_s=time_s)
        runs.append((meshed, read_results(run)))
    counts = [len(meshed.mesh.elements) for meshed, _ in runs]
    if not counts[0] < counts[1] < counts[2]:
        raise _refuse(f"the sizes {list(sizes_mm)} meshed to {counts} tetrahedra; each mesh "
                      "must be finer than the last, so space the sizes further apart",
                      subject="sizes_mm")  # fmt: skip
    finest, _ = runs[2]
    bonded = len(finest.idealized)
    after = (f"; {bonded} connection{'s' if bonded != 1 else ''} idealized as bonded "
             "(T3 FEA connections)" if bonded else "")  # fmt: skip
    entries: list[ScorecardEntry] = []
    for case in cases:
        for path, name in finest.parts.items():
            # Each item is judged on its own refinement: its own element counts, not the
            # whole product's. A small part the coarse sizes already resolve gives the same
            # mesh twice, and the product's ratios would call its unchanged peak converged.
            peaks, own, where = [], [], None
            for meshed, results in reversed(runs):
                start, end = meshed.mesh.parts[name]
                own.append(end - start)
                nodes = np.unique(meshed.mesh.elements[start:end])
                stress = results.case(case).von_mises_mpa[nodes]
                peaks.append(float(stress.max()))
                if where is None:
                    where = meshed.mesh.nodes_mm[nodes[int(np.argmax(stress))]]
            label = f"T3 FEA von Mises stress, {case}, {path}"
            at = f"at ({where[0]:.4g}, {where[1]:.4g}, {where[2]:.4g}) mm"
            try:
                judged = grid_convergence(peaks, tuple(own), gate=gate)
            except SolverError as unjudged:
                # A part the case leaves unstressed has a zero peak, which has no relative
                # change to judge; it is this part's entry, not the end of every other's.
                entries.append(ScorecardEntry(
                    name=label, status=CheckStatus.NOT_EVALUATED,
                    detail=f"the peak von Mises stress {at} could not be judged: {unjudged}"
                           f"{after}"))  # fmt: skip
                continue
            if judged.status != "converged":
                why = (
                    "grows with every refinement, a singularity a linear model does not bound"
                    if judged.status == "diverging"
                    else "did not converge"
                )
                entries.append(
                    ScorecardEntry(
                        name=label,
                        status=CheckStatus.NOT_EVALUATED,
                        detail=f"the peak von Mises stress {at} {why}: {judged}{after}",
                    )
                )
                continue
            value = max(judged.values[0], judged.extrapolated or judged.values[0])
            allowed, cited = finest.strengths[name]
            factor = allowed / value if value > 0 else math.inf
            entries.append(ScorecardEntry(
                name=label,
                status=CheckStatus.PASS if factor >= min_safety_factor else CheckStatus.FAIL,
                detail=(f"peak von Mises stress {value:.4g} MPa {at} against the yield "
                        f"strength of {cited}, {allowed:.4g} MPa; converged ({judged}) by "
                        f"{finest.mesh.mesher}, CalculiX {solver.version} (sha256 "
                        f"{solver.sha256[:12]}){after}"),
                safety_factor=factor, required_safety_factor=float(min_safety_factor),
            ))  # fmt: skip
    if bonded:
        # Named until about 1,500 characters, then counted: a product may hold 512
        # connections, and an entry's detail is bounded at 4,096.
        named: list[str] = []
        for said in finest.idealized:
            if named and sum(len(n) + 2 for n in named) + len(said) > 1_500:
                break
            named.append(said)
        rest = bonded - len(named)
        listed = "; ".join(named) + (f"; and {rest} more" if rest else "")
        entries.append(
            ScorecardEntry(
                name="T3 FEA connections",
                status=CheckStatus.NOT_EVALUATED,
                detail=f"this run does not judge a joint, it bonds it: {listed}",
            )
        )
    return tuple(entries)


def tier_comparison(t1: Any, t3_mpa: float, *, where: str, band: float) -> Any:
    """A hand check's stress beside the FEA stress at the same place, and their ratio.

    ``t1`` is a T1 :class:`~anvilate.scorecard.ScorecardEntry` whose derivation results in a
    stress (a padeye's net tension, a shaft's combined stress); ``t3_mpa`` the converged T3
    stress read at the place that check screens, in MPa (:func:`stress_at_distance` or
    :func:`linearized_stress` read it, rather than the peak, which sits wherever the mesh
    put a corner); ``where`` says where it was read. ``band`` is the agreement the caller
    states, as a fraction: inside it the entry passes, beyond it the entry is a warning
    naming both values and the ratio, because one of the two idealized the part wrongly
    and nothing here says which. There is no default band: an agreement nobody stated is
    not a band.
    """
    from .scorecard import CheckStatus, ScorecardEntry
    from .units import Quantity

    result = getattr(getattr(t1, "derivation", None), "result", None)
    value = getattr(result, "value", None)
    if not (isinstance(value, Quantity) and value.has_dimension("[pressure]")):
        raise _refuse(f"t1 is a T1 scorecard entry whose derivation results in a stress; "
                      f"{getattr(t1, 'name', type(t1).__name__)!r} has "
                      f"{'no derivation' if result is None else f'a result of {value}'}",
                      subject="t1")  # fmt: skip
    if isinstance(t3_mpa, bool) or not isinstance(t3_mpa, (int, float)) \
            or not math.isfinite(t3_mpa) or t3_mpa < 0:  # fmt: skip
        raise _refuse(f"t3_mpa is the T3 stress in MPa, a finite number of zero or more; got "
                      f"{t3_mpa!r}", subject="t3_mpa")  # fmt: skip
    if isinstance(band, bool) or not isinstance(band, (int, float)) \
            or not math.isfinite(band) or not 0 < band < 1:  # fmt: skip
        raise _refuse(f"band is the agreement stated as a fraction between 0 and 1 (0.15 for "
                      f"15%); got {band!r}", subject="band")  # fmt: skip
    if not isinstance(where, str) or not where.strip() or len(where) > 200:
        raise _refuse("where says where the T3 stress was read, in up to 200 characters",
                      subject="where")  # fmt: skip
    hand = float(value.to("MPa").magnitude)
    if hand <= 0:
        raise _refuse(f"{t1.name}'s stress is {hand:g} MPa, and a ratio to it says nothing; "
                      "compare a check whose stress is above zero", subject="t1")  # fmt: skip
    ratio = t3_mpa / hand
    both = (
        f"T1 {result.symbol} = {hand:.4g} MPa ({t1.name}), T3 {t3_mpa:.4g} MPa {where}; "
        f"T3/T1 = {ratio:.3g}"
    )
    # Compared as stresses, not as the ratio's distance from 1: 85 and 115 against 100 sit
    # on a 15% band alike, and 0.85 - 1 is not exactly -0.15 in floating point.
    if abs(t3_mpa - hand) <= band * hand * (1 + 1e-12):
        return ScorecardEntry(
            name=f"T1 versus T3, {t1.name}",
            status=CheckStatus.PASS,
            detail=f"{both}, inside the stated band of {band * 100:g}%",
        )
    return ScorecardEntry(
        name=f"T1 versus T3, {t1.name}", status=CheckStatus.WARNING,
        detail=(f"{both}, beyond the stated band of {band * 100:g}%: the hand method and the mesh "
                "disagree, so one of them idealized the part wrongly; find which before "
                "trusting either"))  # fmt: skip


#: The change in the governing value, between successive meshes, under which a result is
#: converged: the default of `validation-gauntlet`'s mesh convergence gate.
CONVERGENCE_GATE = 0.05


@dataclass(frozen=True)
class GridConvergence:
    """One value on three meshes, judged by the GCI procedure of Celik et al. (2008).

    Index 1 is the finest mesh and 3 the coarsest, as in the paper. ``status`` is
    ``"converged"`` when both refinements change the value by less than ``gate``;
    ``"diverging"`` when it grows in size at both, by at least ``gate`` and by more at the
    finer one, which is how a singularity shows (the peak keeps rising as the mesh closes
    on a sharp corner, a point load or a point support); and ``"not converged"`` otherwise.
    Only a converged value is a result. The order ``p`` and the quantities built on it are
    ``None`` where the procedure does not work: a change of zero, or no fixed point.
    """

    values: tuple[float, float, float]
    cells: tuple[int, int, int]
    r21: float
    r32: float
    gate: float
    status: str
    oscillatory: bool
    e_a21: float
    e_a32: float
    p: float | None
    extrapolated: float | None
    e_ext21: float | None
    gci_fine: float | None

    def __str__(self) -> str:
        f1, f2, f3 = self.values
        order = "no apparent order" if self.p is None else f"p = {self.p:.2f}"
        gci = "" if self.gci_fine is None else f", GCI {self.gci_fine:.1%}"
        return (f"{self.status}: {f3:.6g} -> {f2:.6g} -> {f1:.6g} on {self.cells[2]}, "
                f"{self.cells[1]}, {self.cells[0]} cells (changes {self.e_a32:.1%} then "
                f"{self.e_a21:.1%}, gate {self.gate:.0%}; {order}{gci})")  # fmt: skip


def grid_convergence(values: Sequence[float], cells: Sequence[int], *, dimension: int = 3,
                     gate: float = CONVERGENCE_GATE) -> GridConvergence:  # fmt: skip
    """The GCI procedure on one value from three meshes, given finest first.

    ``values[k]`` is the value on a mesh of ``cells[k]`` cells; the grid size is
    ``(volume / cells) ** (1 / dimension)``, so only the ratios of cell counts enter. The
    equations are the paper's, numbered as there: the apparent order by fixed-point
    iteration of (3a)-(3c), the extrapolated value (4), the approximate and extrapolated
    relative errors (5)-(6), and the fine-grid convergence index with its factor 1.25 (7).
    Its Table 1 is the test.
    """
    for name, given in (("values", values), ("cells", cells)):
        if isinstance(given, (str, bytes)) or not isinstance(given, Sequence) or len(given) != 3:
            raise _refuse(f"{name} holds three entries, finest mesh first; got {given!r}",
                          subject=name)  # fmt: skip
    for value in values:
        if isinstance(value, bool) or not isinstance(value, (int, float)) \
                or not math.isfinite(value):  # fmt: skip
            raise _refuse(f"values are finite numbers; got {value!r}", subject="values")
    for count in cells:
        if isinstance(count, bool) or not isinstance(count, int) or count < 1:
            raise _refuse(f"cells are positive whole numbers; got {count!r}", subject="cells")
    if not cells[0] > cells[1] > cells[2]:
        raise _refuse(f"cells {list(cells)} are not finest first: each mesh must have more "
                      "cells than the next", subject="cells")  # fmt: skip
    if isinstance(dimension, bool) or dimension not in (1, 2, 3):
        raise _refuse(f"dimension is 1, 2 or 3; got {dimension!r}", subject="dimension")
    if isinstance(gate, bool) or not isinstance(gate, (int, float)) or not 0 < gate < 1:
        raise _refuse(f"gate is a fraction between 0 and 1; got {gate!r}", subject="gate")
    f1, f2, f3 = (float(v) for v in values)
    if f1 == 0 or f2 == 0:
        raise _refuse("a value of zero on the two finer meshes has no relative change; judge "
                      "a quantity that is not zero there", subject="values")  # fmt: skip
    r21 = (cells[0] / cells[1]) ** (1 / dimension)
    r32 = (cells[1] / cells[2]) ** (1 / dimension)
    eps21, eps32 = f2 - f1, f3 - f2
    e_a21, e_a32 = abs(eps21 / f1), abs(eps32 / f2)
    oscillatory = eps21 * eps32 < 0
    p = _apparent_order(eps21, eps32, r21, r32)
    extrapolated = e_ext21 = gci = None
    if p is not None:
        extrapolated = (r21**p * f1 - f2) / (r21**p - 1)  # (4)
        if extrapolated != 0:
            e_ext21 = abs((extrapolated - f1) / extrapolated)  # (6)
        gci = 1.25 * e_a21 / (r21**p - 1)  # (7)
    if e_a21 < gate and e_a32 < gate:
        status = "converged"
    elif not oscillatory and abs(f1) > abs(f2) > abs(f3) and e_a21 >= gate and e_a21 >= e_a32:
        status = "diverging"
    else:
        status = "not converged"
    return GridConvergence(values=(f1, f2, f3), cells=(cells[0], cells[1], cells[2]),
                           r21=r21, r32=r32, gate=float(gate), status=status,
                           oscillatory=oscillatory, e_a21=e_a21, e_a32=e_a32, p=p,
                           extrapolated=extrapolated, e_ext21=e_ext21,
                           gci_fine=gci)  # fmt: skip


def _apparent_order(eps21: float, eps32: float, r21: float, r32: float) -> float | None:
    """Eq. (3a)-(3c) by fixed-point iteration from the first term, or ``None``."""
    if eps21 == 0 or eps32 == 0:
        return None
    s = math.copysign(1.0, eps32 / eps21)  # (3c)
    ratio = math.log(abs(eps32 / eps21))
    p = abs(ratio) / math.log(r21)
    for _ in range(500):
        top, bottom = r21**p - s, r32**p - s
        if top <= 0 or bottom <= 0:
            return None
        q = math.log(top / bottom)  # (3b)
        following = abs(ratio + q) / math.log(r21)  # (3a)
        if abs(following - p) < 1e-12:
            return following if following > 0 else None
        p = following
    return None


@dataclass(frozen=True)
class ConvergenceStudy:
    """Every case of one part solved on three meshes, finest first, and each judged.

    ``peaks`` holds, per case, the peak displacement magnitude (mm) and the peak von Mises
    stress (MPa) as :class:`GridConvergence`; ``at_mm`` where on the finest mesh each peak
    sits, so a diverging stress is reported at its place.
    """

    sizes_mm: tuple[float, float, float]
    cells: tuple[int, int, int]
    solver: Solver
    peaks: dict[str, dict[str, GridConvergence]]
    at_mm: dict[str, dict[str, tuple[float, float, float]]]
    cached: tuple[bool, bool, bool] = (False, False, False)
    pictures: dict[str, Path] = field(default_factory=dict)
    #: The mesher and its version, as the finest mesh names it (``netgen-mesher 6.2.2608``).
    mesher: str = ""

    @property
    def provenance(self) -> str:
        """The three meshes and their mesher, the solver and the first twelve characters of
        its SHA-256, and how many solves the result cache answered: what a T3 entry was
        computed by, so a result says which build of each program stands behind it."""
        meshed = f" by {self.mesher}" if self.mesher else ""
        said = (f"three meshes of {self.cells[2]}, {self.cells[1]} and {self.cells[0]} "
                f"tetrahedra{meshed}, CalculiX {self.solver.version} (sha256 "
                f"{self.solver.sha256[:12]})")  # fmt: skip
        hits = sum(self.cached)
        if hits == 3:
            return f"{said}, all three read from the result cache"
        if hits:
            return f"{said}, {hits} of the three read from the result cache"
        return said

    def __str__(self) -> str:
        hits = sum(self.cached)
        note = f", {hits} of the three read from the result cache" if hits else ""
        lines = [f"Three meshes of {self.cells[2]}, {self.cells[1]} and {self.cells[0]} "
                 f"tetrahedra, solved by CalculiX {self.solver.version}{note}:"]  # fmt: skip
        for case, found in self.peaks.items():
            for quantity, judged in found.items():
                x, y, z = self.at_mm[case][quantity]
                lines.append(f"  {case}, {quantity} at ({x:g}, {y:g}, {z:g}) mm: {judged}")
        return "\n".join(lines)


def convergence_study(
    built: Any,
    *,
    sizes_mm: Sequence[float],
    material: Any,
    fixed: Sequence[str],
    cases: Sequence[Any],
    solver: Solver,
    folder: str | Path,
    gate: float = CONVERGENCE_GATE,
    time_s: float = 600.0,
    cache: str | Path | None = None,
    progress: Callable[[str, int, int], None] | None = None,
    pictures: bool = False,
    soak_c: float | None = None,
    stress_free_c: float | None = None,
    rollers: Mapping[str | tuple[str, str], str] | None = None,
    held: Sequence[Any] = (),
) -> ConvergenceStudy:
    """Mesh, solve and read ``built`` at three sizes, coarsest first, and judge each peak.

    Each size is a :func:`~anvilate.mesh.mesh_solid` ``max_size_mm``; each mesh is solved
    in its own sub-folder of ``folder`` (``mesh-1`` the coarsest). Per case the peak
    displacement and the peak von Mises stress go through :func:`grid_convergence`. A peak
    that is not converged is not a result, and a diverging one is a singularity: the place
    it sits is reported so a reading away from it can be taken instead.

    ``cache`` is :func:`run_deck`'s, per mesh. ``progress``, if given, is called with what
    is starting, the steps done and the steps in all: a mesh and a solve per size, then
    the judgment, seven in all.

    With ``pictures``, each case's von Mises stress on the finest mesh is drawn by
    :func:`anvilate.contour.contour_picture` and written to ``folder`` as an SVG and a PNG
    beside the three run folders (an eighth step); ``pictures`` on the study maps each case
    to its PNG.

    ``soak_c`` holds every node of every mesh at one temperature, in degC, against the
    part's ``stress_free_c``: a housing soaked through at its oil's temperature, say. One
    number rather than a field, because each of the three meshes has its own nodes. The
    material must state its ``expansion``; with no other load, a case may have no face load.

    ``held`` gives the part a temperature field instead: each
    :class:`~anvilate.cae.FixedTemperature` holds its tag's faces at its value, and on each
    mesh a :func:`~anvilate.cae.thermal_deck` run (in ``heat-1`` to ``heat-3``) finds the
    steady field the stress run then reads, against ``stress_free_c``. The material must
    state its ``conductivity`` as well; held temperatures alone, in one material, give a
    field that does not depend on the conductivity's value. One of ``soak_c`` and ``held``.

    ``rollers`` is :func:`~anvilate.cae.solid_deck`'s: a tag, or a pair of tags for the edge
    they share, held along the axes named and free along the rest, so a foot can slide
    where a clamp would hold it. ``fixed`` may then be empty.
    """
    import numpy as np

    from .cae import solid_deck
    from .mesh import mesh_solid

    if isinstance(sizes_mm, (str, bytes)) or not isinstance(sizes_mm, Sequence) \
            or len(sizes_mm) != 3:  # fmt: skip
        raise _refuse(f"sizes_mm holds three mesh sizes, coarsest first; got {sizes_mm!r}",
                      subject="sizes_mm")  # fmt: skip
    if not all(isinstance(h, (int, float)) and not isinstance(h, bool) for h in sizes_mm) \
            or not sizes_mm[0] > sizes_mm[1] > sizes_mm[2]:  # fmt: skip
        raise _refuse(f"sizes_mm {list(sizes_mm)} are not three numbers, coarsest first",
                      subject="sizes_mm")  # fmt: skip
    if isinstance(fixed, str):
        raise _refuse(f"fixed is a sequence of tags; got the string {fixed!r}", subject="fixed")
    fixed = each_one(fixed, str, named="fixed")
    root = Path(folder) if isinstance(folder, (str, Path)) else None
    if root is None:
        raise _refuse("folder is the path of a new or empty folder", subject="folder")
    if root.exists() and (not root.is_dir() or any(root.iterdir())):
        raise _refuse(f"{root} is not a new or empty folder", subject="folder")
    if progress is not None and not callable(progress):
        raise _refuse("progress is a callable taking (activity, completed, total), or None",
                      subject="progress")  # fmt: skip
    if soak_c is not None and (isinstance(soak_c, bool) or not isinstance(soak_c, (int, float))
                               or not math.isfinite(soak_c)):  # fmt: skip
        raise _refuse(f"soak_c is one temperature in degC for every node; got {soak_c!r}",
                      subject="soak_c")  # fmt: skip
    from .cae import FixedTemperature, thermal_deck

    held = each_one(held, FixedTemperature, named="held")
    if held and soak_c is not None:
        raise _refuse("soak_c holds every node at one temperature and held gives a field; "
                      "state either soak_c or held, not both", subject="held")  # fmt: skip
    steps = (3 if held else 2) * len(sizes_mm) + 1 + bool(pictures)

    def report(activity: str, done: int) -> None:
        if progress is not None:
            progress(activity, done, steps)

    runs = []
    cached = []
    per = 3 if held else 2
    for k, size in enumerate(sizes_mm, start=1):
        report(f"meshing {k} of 3 at {size:.4g} mm", per * k - per)
        mesh = mesh_solid(built, max_size_mm=size)
        soaked = None if soak_c is None else np.full(len(mesh.nodes_mm), soak_c, dtype=float)
        if held:
            report(f"finding mesh {k} of 3's temperature field", per * k - 2)
            heat = run_deck(thermal_deck(mesh, material=material, temperatures=held),
                            solver=solver, folder=root / f"heat-{k}", time_s=time_s,
                            cache=cache)  # fmt: skip
            soaked = read_temperatures(heat).temperature_c
        deck = solid_deck(mesh, material=material, fixed=fixed, cases=cases,
                          temperature_c=soaked, stress_free_c=stress_free_c,
                          rollers=rollers)  # fmt: skip
        report(f"solving mesh {k} of 3, {len(mesh.elements)} tetrahedra", per * k - 1)
        run = run_deck(deck, solver=solver, folder=root / f"mesh-{k}", time_s=time_s,
                       cache=cache)  # fmt: skip
        runs.append((mesh, read_results(run)))
        cached.append(run.cached)
    report("judging convergence", per * len(sizes_mm))
    counts = [len(mesh.elements) for mesh, _ in runs]
    if not counts[0] < counts[1] < counts[2]:
        raise _refuse(f"the sizes {list(sizes_mm)} meshed to {counts} tetrahedra; each mesh "
                      "must be finer than the last, so space the sizes further apart",
                      subject="sizes_mm")  # fmt: skip
    finest_mesh, finest = runs[2]
    peaks: dict[str, dict[str, GridConvergence]] = {}
    at: dict[str, dict[str, tuple[float, float, float]]] = {}
    for case in finest.cases:
        found: dict[str, list[float]] = {"displacement": [], "von Mises stress": []}
        for _mesh, results in reversed(runs):
            each = results.case(case.name)
            found["displacement"].append(float(np.linalg.norm(each.displacement_mm,
                                                              axis=1).max()))  # fmt: skip
            found["von Mises stress"].append(float(each.von_mises_mpa.max()))
        cells = (counts[2], counts[1], counts[0])
        peaks[case.name] = {q: grid_convergence(v, cells, gate=gate) for q, v in found.items()}
        where = {"displacement": int(np.argmax(np.linalg.norm(case.displacement_mm, axis=1))),
                 "von Mises stress": int(np.argmax(case.von_mises_mpa))}  # fmt: skip
        at[case.name] = {q: tuple(float(c) for c in finest_mesh.nodes_mm[i])
                         for q, i in where.items()}  # fmt: skip
    drawn: dict[str, Path] = {}
    if pictures:
        from .contour import contour_picture

        report("drawing the contour pictures", steps - 1)
        root = root.resolve()
        for index, case in enumerate(finest.cases, start=1):
            picture = contour_picture(finest_mesh, case.von_mises_mpa,
                                      quantity="von Mises stress", unit="MPa",
                                      name=case.name)  # fmt: skip
            # Numbered, because two case names can reduce to the same safe stem.
            stem = f"{index:02d}-{_stem(case.name)}-von-mises"
            (root / f"{stem}.svg").write_bytes(picture.svg)
            (root / f"{stem}.png").write_bytes(picture.png)
            drawn[case.name] = root / f"{stem}.png"
    return ConvergenceStudy(sizes_mm=(float(sizes_mm[0]), float(sizes_mm[1]),
                                      float(sizes_mm[2])),
                            cells=(counts[2], counts[1], counts[0]), solver=solver,
                            peaks=peaks, at_mm=at,
                            cached=(cached[0], cached[1], cached[2]),
                            pictures=drawn, mesher=finest_mesh.mesher)  # fmt: skip


def _stem(name: str) -> str:
    """A case name as part of a file name: letters, digits, dot, dash and underscore."""
    return re.sub(r"[^A-Za-z0-9._-]+", "-", name).strip("-.")[:40] or "case"


def t3_entries(spec: Any, *, folder: str | Path, solver: Solver | None = None,
               sizes_mm: Sequence[float] | None = None, time_s: float = 600.0,
               cache: str | Path | None = None,
               progress: Callable[[str, int, int], None] | None = None,
               pictures: bool = False) -> tuple[Any, ...]:  # fmt: skip
    """A Design Spec's T3 FEA entries: the part built, held by its ``supports``, loaded by
    each static or quasi-static case along its ``direction``, solved on three meshes and
    judged only where the answer converged; and, when the spec declares
    ``acceptance.min_frequency``, its first natural frequency held the same way.

    Per case, the peak displacement against ``acceptance.max_displacement`` (when the spec
    declares one) and the peak von Mises stress against the material's yield strength, with
    ``constraints.min_safety_factor`` as the factor required; the first natural frequency
    against ``acceptance.min_frequency``, judged at the lower of the finest mesh's and the
    extrapolated value (a coarse mesh is too stiff, so it rings high), with the modal runs
    in ``folder``'s ``modal-1`` to ``modal-3``. The gate is
    ``acceptance.fea_convergence_tol``, or :data:`CONVERGENCE_GATE`. The value judged is
    the larger of the finest mesh's and the extrapolated one, so a refinement still to come
    cannot make a pass of a failure. ``sizes_mm`` defaults to the largest extent of the part
    over each of :data:`_MESH_DIVISORS`. Anything the run lacks (no supports, a case with no
    direction, no solver, no mesher, a tag the part does not have) is an entry saying so,
    never a pass. ``cache`` and ``progress`` are :func:`convergence_study`'s; an entry whose
    solves the cache answered says so. With ``pictures``, each case's von Mises contour
    picture is written into ``folder`` and its stress entry names the file.
    """
    from .scorecard import CheckStatus, Need, ScorecardEntry, ValueSource

    def unrun(detail: str, name: str = "T3 FEA", needs: tuple[Need, ...] = ()) -> ScorecardEntry:
        # A cause a document can fix names the declaration; a missing solver, mesher or a
        # peak that did not converge is not one, and names none.
        return ScorecardEntry(name=name, status=CheckStatus.NOT_EVALUATED, detail=detail,
                              needs=needs)  # fmt: skip

    def need(declaration: str, takes: str, **quantity: Any) -> tuple[Need, ...]:
        return (Need(declaration=declaration, takes=takes, sources=(ValueSource.USER,),
                     **quantity),)  # fmt: skip

    if not spec.supports:
        return (unrun("the spec declares no supports, so nothing holds the part; add "
                      "supports: [{tag: ...}] naming the faces it is held by",
                      needs=need("supports", "the faces the part is held by, each a tag of "
                                 "the built part")),)  # fmt: skip
    static = _static_entries(spec, folder=folder, solver=solver, sizes_mm=sizes_mm,
                             time_s=time_s, cache=cache, progress=progress,
                             pictures=pictures, unrun=unrun, need=need)  # fmt: skip
    if spec.acceptance.min_frequency is None:
        return static
    return (*static, _frequency_entry(spec, folder=folder, solver=solver, sizes_mm=sizes_mm,
                                      time_s=time_s, cache=cache, unrun=unrun))  # fmt: skip


def _static_entries(spec: Any, *, folder: str | Path, solver: Solver | None,
                    sizes_mm: Sequence[float] | None, time_s: float,
                    cache: str | Path | None,
                    progress: Callable[[str, int, int], None] | None, pictures: bool,
                    unrun: Callable[..., Any],
                    need: Callable[..., Any]) -> tuple[Any, ...]:  # fmt: skip
    """:func:`t3_entries`' static half: each load case solved, its peaks judged."""
    from .scorecard import CheckStatus, ScorecardEntry
    from .units.format import spoken

    entries: list[ScorecardEntry] = []
    runnable = []
    for case in spec.load_cases:
        named = f"T3 FEA, {case.name}"
        if case.force is None:
            kind = spoken(case.kind.value, joined_by=" ")
            entries.append(unrun(f"load case {case.name} is a {kind} case with no force, and "
                                 "T3 applies forces only", named))  # fmt: skip
        elif case.direction is None:
            aim = need("load_cases.direction", "the way the case's force pushes, as [x, y, z]")
            entries.append(unrun(f"load case {case.name} states no direction, so the way its "
                                 f"{case.force} pushes is unknown; add direction: [x, y, z]",
                                 named, aim))  # fmt: skip
        else:
            runnable.append(case)
    if not runnable:
        # A spec judged on its frequency alone needs no load case, so says nothing missing.
        if entries or spec.acceptance.min_frequency is not None:
            return tuple(entries)
        return (unrun("the spec declares no load case to solve"),)
    try:
        solver = solver if solver is not None else find_solver()
    except SolverError as missing:
        return (*entries, *(unrun(str(missing), f"T3 FEA, {c.name}") for c in runnable))
    from .geometry import GeometryError, UnsupportedGeometry, build_spec

    try:
        built = build_spec(spec)
    except (GeometryError, UnsupportedGeometry) as failure:
        return (*entries, unrun(f"the part could not be built for T3: {failure}"))
    tags = sorted(built.faces)
    for tag in [s.tag for s in spec.supports] + [c.applied_to for c in runnable]:
        if tag not in built.faces:
            return (*entries, unrun(f"'{tag}' is not a face of the built {spec.element_type}; "
                                    f"its faces are {tags}"))  # fmt: skip
    material, yield_mpa, cited = _fea_material(spec)
    gate = spec.acceptance.fea_convergence_tol or CONVERGENCE_GATE
    if sizes_mm is None:
        box = built.shape.bounding_box().size
        extent = max(box.X, box.Y, box.Z)
        sizes_mm = tuple(extent / k for k in _MESH_DIVISORS)
    from .cae import FaceLoad, SolidCase
    from .refusal import RefusalError

    cases = [
        SolidCase(name=c.name, loads=(FaceLoad(tag=c.applied_to, force=_along(c)),))  # fmt: skip
        for c in runnable
    ]
    try:
        study = convergence_study(built, sizes_mm=sizes_mm, material=material,
                                  fixed=[s.tag for s in spec.supports], cases=cases,
                                  solver=solver, folder=folder, gate=gate,
                                  time_s=time_s, cache=cache,
                                  progress=progress, pictures=pictures)  # fmt: skip
    except RefusalError as failure:
        return (*entries, *(unrun(f"the T3 run stopped: {failure}", f"T3 FEA, {c.name}")
                            for c in runnable))  # fmt: skip
    limit = spec.acceptance.max_displacement
    required = (spec.constraints.min_safety_factor.value
                if spec.constraints.min_safety_factor is not None else 1.0)  # fmt: skip
    meshes = study.provenance
    found_before = len(entries)
    for case in runnable:
        peaks, at = study.peaks[case.name], study.at_mm[case.name]
        for quantity, allowed, unit, against in (
            ("displacement", None if limit is None else limit.to("mm").magnitude, "mm",
             "acceptance.max_displacement"),
            ("von Mises stress", yield_mpa, "MPa", f"the yield strength of {cited}"),
        ):  # fmt: skip
            name = f"T3 FEA {quantity}, {case.name}"
            judged = peaks[quantity]
            x, y, z = at[quantity]
            where = f"at ({x:.4g}, {y:.4g}, {z:.4g}) mm"
            if judged.status == "diverging":
                entries.append(unrun(f"the peak {quantity} {where} grows with every "
                                     f"refinement, a singularity a linear model does not "
                                     f"bound: {judged}; read it instead at a declared "
                                     "distance (fea.stress_at_distance) or linearized through "
                                     "a section (fea.linearized_stress)", name))  # fmt: skip
                continue
            if judged.status != "converged":
                entries.append(unrun(f"the peak {quantity} did not converge on {meshes}: "
                                     f"{judged}", name))  # fmt: skip
                continue
            value = max(judged.values[0], judged.extrapolated or judged.values[0])
            if allowed is None:
                entries.append(unrun(f"the peak {quantity} converged to {value:.4g} {unit} "
                                     f"{where}, and the spec declares no {against} to judge "
                                     "it against", name,
                                     need(against, "the largest displacement the part may "
                                          "take", dimension="[length]",
                                          units=("mm",))))  # fmt: skip
                continue
            factor = allowed / value if value > 0 else math.inf
            needed = required if quantity == "von Mises stress" else 1.0
            entries.append(ScorecardEntry(
                name=name,
                status=CheckStatus.PASS if factor >= needed else CheckStatus.FAIL,
                detail=(f"peak {quantity} {value:.4g} {unit} {where} against {against}, "
                        f"{allowed:.4g} {unit}; converged on {meshes} ({judged})"),
                safety_factor=factor, required_safety_factor=needed,
            ))  # fmt: skip
    for k in range(found_before, len(entries)):
        entry = entries[k]
        for case_name, png in study.pictures.items():
            if entry.name == f"T3 FEA von Mises stress, {case_name}":
                shown = f"{entry.detail}; contour picture {png}"
                entries[k] = entry.model_copy(update={"detail": shown})
    return tuple(entries)


def _frequency_entry(spec: Any, *, folder: str | Path, solver: Solver | None,
                     sizes_mm: Sequence[float] | None, time_s: float,
                     cache: str | Path | None, unrun: Callable[..., Any]) -> Any:  # fmt: skip
    """:func:`t3_entries`' modal half: the first natural frequency of the part held by its
    supports, on three meshes, against ``acceptance.min_frequency``."""
    from .cae import modal_deck
    from .geometry import GeometryError, UnsupportedGeometry, build_spec
    from .mesh import mesh_solid
    from .refusal import RefusalError
    from .scorecard import CheckStatus, ScorecardEntry
    from .units.rotation import count_rate_per_second

    name = "T3 FEA first natural frequency"
    limit = spec.acceptance.min_frequency
    floor = count_rate_per_second(limit, name="acceptance.min_frequency")
    try:
        solver = solver if solver is not None else find_solver()
    except SolverError as missing:
        return unrun(str(missing), name)
    try:
        built = build_spec(spec)
    except (GeometryError, UnsupportedGeometry) as failure:
        return unrun(f"the part could not be built for T3: {failure}", name)
    held = [s.tag for s in spec.supports]
    for tag in held:
        if tag not in built.faces:
            return unrun(f"'{tag}' is not a face of the built {spec.element_type}; its faces "
                         f"are {sorted(built.faces)}", name)  # fmt: skip
    material, _yield, _cited = _fea_material(spec)
    if sizes_mm is None:
        box = built.shape.bounding_box().size
        sizes_mm = tuple(max(box.X, box.Y, box.Z) / k for k in _MESH_DIVISORS)
    gate = spec.acceptance.fea_convergence_tol or CONVERGENCE_GATE
    found, counts, cached = [], [], []
    try:
        for k, size in enumerate(sizes_mm, start=1):
            mesh = mesh_solid(built, max_size_mm=size)
            deck = modal_deck(mesh, material=material, fixed=held, modes=1)
            run = run_deck(deck, solver=solver, folder=Path(folder) / f"modal-{k}",
                           time_s=time_s, cache=cache)  # fmt: skip
            found.append(read_modes(run).frequencies_hz[0])
            counts.append(len(mesh.elements))
            cached.append(run.cached)
        judged = grid_convergence(found[::-1], tuple(counts[::-1]), gate=gate)
    except RefusalError as failure:
        return unrun(f"the T3 modal run stopped: {failure}", name)
    meshes = (f"three meshes of {counts[0]}, {counts[1]} and {counts[2]} tetrahedra, "
              f"CalculiX {solver.version}")  # fmt: skip
    hits = sum(cached)
    if hits:
        meshes += (", all three" if hits == 3 else f", {hits} of the three") + \
            " read from the result cache"  # fmt: skip
    if judged.status != "converged":
        return unrun(f"the first natural frequency did not converge on {meshes}: {judged}",
                     name)  # fmt: skip
    value = min(judged.values[0], judged.extrapolated or judged.values[0])
    factor = value / floor
    return ScorecardEntry(
        name=name,
        status=CheckStatus.PASS if factor >= 1.0 else CheckStatus.FAIL,
        detail=(f"first natural frequency {value:.4g} Hz, held by {', '.join(held)}, against "
                f"acceptance.min_frequency {limit} ({floor:.4g} Hz); converged on {meshes} "
                f"({judged})"),
        safety_factor=factor, required_safety_factor=1.0,
    )  # fmt: skip


# The default three meshes: the part's largest extent over each, a refinement ratio of 1.5.
_MESH_DIVISORS = (6.0, 9.0, 13.5)


def _along(case: Any) -> tuple[Any, Any, Any]:
    """A load case's force as three components along its direction, quasi-static scaled."""
    from .units import Quantity

    newtons = case.force.to("N").magnitude * (case.quasi_static_factor or 1.0)
    length = math.sqrt(sum(c * c for c in case.direction))
    x, y, z = (Quantity(magnitude=newtons * c / length, unit="N") for c in case.direction)
    return x, y, z


def _fea_material(spec: Any) -> tuple[Any, float, str]:
    """The spec's material as a solid deck's, its yield strength in MPa, and its citation."""
    from .cae import SolidMaterial
    from .standards.materials import default_materials_db

    record = default_materials_db().get(spec.material.ref)
    cited = f"{record.id} ({record.yield_strength.citation.source})"
    material = SolidMaterial(name=record.id, source=record.elastic_modulus.citation.source,
                             youngs_modulus=record.elastic_modulus.quantity,
                             poissons_ratio=record.poisson_ratio.value,
                             density=record.density.quantity)  # fmt: skip
    return material, float(record.yield_strength.quantity.to("MPa").magnitude), cited

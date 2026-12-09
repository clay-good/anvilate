# Topology seed libraries: the licence review, and what the install metadata says

Research on 2026-12-09 for `add-design-optimization` task 3.1, which asks for an evaluation
of **dl4to4ocp** (MIT) and **DL4TO** (Apache-2.0) as an optional extra on build123d solids,
with the licence review recorded. The licences are the easy part and they both pass. What
decides the question is how each one installs.

## The three candidates

| Project | Licence | On PyPI? | Declared Python | The dependency that decides it |
| --- | --- | --- | --- | --- |
| DL4TO (`github.com/dl4to/dl4to`) | Apache-2.0 | **No** | `min_python = 3.9` (`settings.ini`) | `torch`, unpinned |
| dl4to4ocp (`github.com/yeicor-3d/dl4to4ocp`) | MIT | **No** | `requires-python = ">=3.14,<3.15"` | a vendored copy of DL4TO, plus `sdftoolbox` from a git URL |
| PyTopo3D (`pypi.org/project/pytopo3d`) | MIT | **Yes**, 0.3.0, uploaded 2026-06-16 | `>=3.10` | `pypardiso`, required, not optional |

## What each one rules itself out by

**DL4TO is not a release.** It installs only as `pip install git+https://github.com/dl4to/dl4to`,
its `settings.ini` says `version = 0.0.1`, the repository shows no tags, and its declared
requirements are an unpinned list (`torch numpy scipy plotly ...`). Its `requirements.txt`
is a 176-line conda environment export carrying `torch==1.12.0` and `file:///` build paths
— a snapshot of one machine, not an install specification. A screening library whose answer
has to be reproducible cannot take a dependency whose version is "whatever `torch` resolves
to today".

**dl4to4ocp pins one minor version of Python.** `requires-python = ">=3.14,<3.15"`. This
library is `>=3.11` and its CI runs 3.11 and 3.14, so an extra that works on exactly one of
those is not an extra, it is a second supported configuration. It also vendors DL4TO
(`dl4to = {path = "vendor/dl4to"}`) rather than depending on it, and takes `sdftoolbox` from
a git URL, so installing it means installing a fork of an unreleased project and a git
checkout.

**PyTopo3D is a real release that cannot be installed here.** It is the one candidate that
is on PyPI, MIT, and a `py3-none-any` wheel with no compiled extensions and no PyTorch. It
requires `pypardiso`, unconditionally. `pypardiso` requires `mkl!=2024.0`. And `mkl`
publishes **no arm64 wheel in any version**: its newest release, 2026.2.2, ships
`manylinux_2_28_x86_64` and `win_amd64` and no source distribution, and the last macOS
wheel it ever published was 2023.2.2, `macosx_10_15_x86_64`/`macosx_11_0_x86_64`. So on
Apple Silicon the dependency graph has no solution, and on an Intel Mac it resolves only by
reaching back to a 2023 build of Intel's library.

That is read from the install metadata — `pypi.org/pypi/pytopo3d/json`,
`pypi.org/pypi/pypardiso/json` and `pypi.org/pypi/mkl/json`, each fetched on 2026-12-09 —
and not from an attempted install, which was not run. PyTopo3D's own README makes PyPardiso
optional at *runtime* ("PyPardiso if available, otherwise SciPy's `spsolve`"); it is the
*declared* dependency that is not optional, and a declared dependency is what `pip` has to
solve.

## The verdict

**No topology extra is added.** The task's two named projects are neither of them
installable as a declared optional dependency, and the third candidate's dependency graph
has no solution on this project's own development platform. Nothing here is a judgement
about the mathematics: DL4TO's method is published and PyTopo3D's SIMP implementation looks
like the one a seed would want.

What would change the answer, in the order that would matter:

1. PyTopo3D making `pypardiso` an extra rather than a dependency, which is one line in its
   `pyproject.toml` and which its own README already assumes.
2. dl4to4ocp widening `requires-python` and depending on a released DL4TO.
3. Intel publishing an arm64 `mkl` wheel.

Tasks 3.2 (seed output: density field, picture, labelled mesh) and 3.3 (the docs page) wait
on a dependency that exists. They are not blocked on design: `design.md` already settles
the shape of the answer — "turning a density field into a B-rep is an open research
problem", so a seed is never a part — and that decision stands whatever library eventually
produces the field.

## What this is evidence of, beyond the one answer

The licence review the task asked for was not the gate. All three licences are permissive
and compatible; all three projects fail or pass on their *install metadata*, which is the
thing a licence review does not look at. For an optional extra the questions that decide it
are whether there is a release at all, what Python range it declares, whether any of its
dependencies has a wheel for the platform in hand, and whether a required dependency is one
the project's own documentation treats as optional.

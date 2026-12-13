# Volume meshers: the licence metadata, and the fourth option the decision did not have

Research on 2026-12-10 for `add-local-fea`, whose tasks 1.1 and 1.3 are blocked on a
decision recorded in that change's `design.md`: **Anvilate is MIT and Gmsh is GPL-2.0+**,
and the tasks read as the Gmsh Python API, which is in-process and therefore linking. The
note framed the owner's choice as three options — import it anyway, drive it as a
subprocess, or accept a GPL extra.

It never asked whether a volume mesher exists that is not GPL at all. One does, and the
repository already accepts its licence class.

## What PyPI's metadata says

Read from the PyPI JSON API on 2026-12-10. Every value below is the metadata's own; nothing
here is from an install, because none was attempted.

| Package | Latest | Licence, as declared | Wheels | The catch |
| --- | --- | --- | --- | --- |
| `netgen-mesher` | 6.2.2608 | `license_expression: LGPL-2.1-only` | cp310–cp314, macOS `universal2`, manylinux x86_64, win_amd64 | depends on `netgen-occt==7.8.1`, not read |
| `gmsh` | 4.15.2 | `GPLv2+`, and the OSI classifier | `py2.py3-none`, incl. macOS arm64 | the licence this question is about |
| `tetgen` | 0.8.4 | `license_expression: MIT` | cp310, cp311, cp312-abi3; macOS arm64 | **the label is not the library** — see below |
| `MeshPy` | 2026.1.1 | **absent** — both fields null | cp310–cp315, broad | bundles Triangle and TetGen |
| `pygalmesh` | 0.10.7 (2022) | `GPL-3.0-or-later` | **none**, sdist only | needs system CGAL and Eigen |

## `tetgen` is labelled MIT and is not MIT

Its `license_expression` says `MIT` and its `license_files` names two files. Its own
description says the rest:

> This Python wrapper is licensed under the MIT license. However, the underlying TetGen
> library is licensed under AGPL

So the MIT applies to the wrapper and the AGPL to the thing that does the meshing. Its
description goes on to warn the reader to read the licence "before creating a dynamic link
to this software in your downstream package". A tool that filtered PyPI by the licence
field would have taken this one as permissive and been wrong in the strongest possible
direction — AGPL is stricter than the GPL this whole decision is about. `MeshPy` declares no
licence at all and bundles the same TetGen, plus Triangle.

## Why `netgen-mesher` changes the question

LGPL is not a new class for this project. `pyproject.toml` already carries an `ifc` extra
taking IfcOpenShell (LGPL-3.0-or-later), justified there as the same class as the OCCT
bindings the geometry extra imports, loaded in-process and never modified. An LGPL-2.1
mesher imported in-process sits inside a precedent this repository has already set and
written down, which is a different question from the GPL one and may not need it answered.

Three things keep this a finding and not a recommendation:

1. **`netgen-occt==7.8.1` was not read.** Netgen pulls its own OCCT build, and that
   package's licence is not in the data above. It is the first thing to check, because an
   LGPL front end over a dependency with a worse licence is the `tetgen` trap again.
2. **Netgen is not a drop-in for Gmsh.** The tasks say "Gmsh meshing" with size fields and
   physical groups. Netgen has its own geometry and meshing model, so choosing it rewrites
   what task 1.3 is, rather than just changing an import. That is a design decision with a
   cost, not a free substitution.
3. **Nothing was installed.** No wheel was downloaded and no mesh was generated. The
   metadata says it would install on this project's Pythons — `requires_python >=3.10`
   against this library's `>=3.11`, with a `universal2` macOS wheel whose fat binary covers
   arm64 though its filename does not say so — but "the metadata permits it" and "it works"
   are different claims, and only the first is made here.

## What this does and does not do

It does not tick a task. 1.1 and 1.3 remain blocked on the owner, and deliberately so: the
licence a project may depend on is not a thing to decide while clearing a backlog.

What it changes is the shape of the decision. The owner now chooses among four options
rather than three, one of which stays inside the licence class the project already accepts,
and two of the obvious-looking alternatives are ruled out on their own metadata rather than
on anybody's recollection.

## Decided 2026-12-13

The owner chose `netgen-mesher`; see D7 in `docs/design-decisions.md`. The first open
point above was read before anything was built: `netgen-occt` 7.8.1 declares
`License :: OSI Approved :: GNU Lesser General Public License v2 or later (LGPLv2+)`, so
the OCCT beneath Netgen is no stricter than Netgen. The third is now measured too: the
wheel installed on Python 3.11 on macOS arm64, and it meshes.

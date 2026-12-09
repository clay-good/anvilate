"""A spec embedded in another document is refused the way a spec standing alone is.

A product definition and a combination part each carry a whole DesignSpec. `parse_spec`
refuses a bad one in two ways -- `SpecValidationError` for a field, and
`UnsupportedSchemaVersion` for the document's own version -- and both are the user's document
being wrong. Only the first was translated into the host document's own refusal.

So `anvilate_spec: 1.3.0` written unquoted inside a product reached the CLI as
"internal error: UnsupportedSchemaVersion" and exit 5, the code whose help text reads "an
unexpected internal error", for a mistake that gets exit 3 and the field's name when the same
spec stands alone. A user scripting around exit codes was told anvilate had a bug; a user
reading the line was told the same.

This holds every embedded-spec door to the pair, by exit code and by what the message names.
The two refusals are taken from `parse_spec` itself rather than listed, so a third kind would
join the sweep instead of slipping past it.
"""

from __future__ import annotations

import copy
import io
import sys
from pathlib import Path

import pytest
import yaml

from anvilate.spec import SpecValidationError, UnsupportedSchemaVersion, parse_spec

_REPO = Path(__file__).resolve().parents[1]

#: Each door: the document, where its embedded specs live, and the node a refusal must name.
_DOORS = (
    ("examples/products/cart_frame.product.yaml", ("definitions",), "deck"),
    ("examples/combinations/bracket_on_plate.combination.yaml", ("parts",), "plate"),
)

#: One corruption per kind of refusal `parse_spec` raises, and the kind it has to raise.
_CORRUPTIONS = (
    ("element_type", 12345, SpecValidationError),
    ("anvilate_spec", 12345, UnsupportedSchemaVersion),
)


def _embedded(document: dict, where: tuple[str, ...]) -> tuple[list, int]:
    """The list of items carrying a spec, and the index of the first that does."""
    items = document
    for key in where:
        items = items[key]
    index = next(i for i, item in enumerate(items) if item.get("spec"))
    return items, index


def test_both_refusals_come_out_of_parse_spec_standing_alone():
    """The premise: these two corruptions really do raise the two different kinds.

    Without this, a sweep below could pass because the corruption stopped corrupting.
    """
    document = yaml.safe_load((_REPO / "examples" / "base_plate.spec.yaml").read_text("utf-8"))
    for field, value, kind in _CORRUPTIONS:
        broken = copy.deepcopy(document)
        broken[field] = value
        with pytest.raises(kind):
            parse_spec(broken)
    # And they are different types, or the sweep is testing one thing twice.
    assert len({kind for _f, _v, kind in _CORRUPTIONS}) == 2


def _run(command: str, path: Path) -> tuple[int | str | None, str]:
    """The CLI's own exit code and stderr, which is what a reader and a script both get."""
    from anvilate.cli import main

    err = io.StringIO()
    argv, stderr = sys.argv, sys.stderr
    sys.argv = ["anvilate", command, str(path)]
    sys.stderr = err
    try:
        main()
    except SystemExit as finished:
        return finished.code, err.getvalue()
    finally:
        sys.argv, sys.stderr = argv, stderr
    return None, err.getvalue()


@pytest.mark.parametrize(("document", "where", "node"), _DOORS)
@pytest.mark.parametrize(("field", "value", "kind"), _CORRUPTIONS)
def test_an_embedded_spec_is_refused_as_a_document_not_as_a_crash(
    tmp_path: Path,
    document: str,
    where: tuple[str, ...],
    node: str,
    field: str,
    value: object,
    kind: type,
) -> None:
    source = yaml.safe_load((_REPO / document).read_text("utf-8"))
    items, index = _embedded(source, where)
    items[index]["spec"][field] = value

    path = tmp_path / f"broken{''.join(Path(document).suffixes[-2:])}"
    path.write_text(yaml.safe_dump(source, sort_keys=False), encoding="utf-8")
    command = "combine" if "combination" in document else "check"
    code, said = _run(command, path)

    assert code == 3, f"a bad embedded spec is a bad document (3), not {code}: {said}"
    assert "internal error" not in said, said
    # It names the part the reader has to go and look at, and the field in it.
    assert node in said, said
    assert field in said, said

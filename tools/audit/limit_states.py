"""Write which codes this library answers each shared failure in, and where only one does.

    python tools/audit/limit_states.py            # rewrite docs/api/shared-limit-states.txt
    python tools/audit/limit_states.py --check    # exit 1 if the file is not what this writes

`add-eurocode-steel-pack` 4.2. Two codes answering one failure are two limit states in
`anvilate.limit_states`, and they have to stay two: the methods differ, so one entry naming
both screens would be one entry with two implementations, which is what `implementation`
exists to refuse. The pairing is recorded beside that rule, as each entry's `phenomenon`,
and this is that pairing read out as a page.

Both halves are the answer. A phenomenon several codes answer says the library can be asked
for either; a limit state naming no phenomenon is one only a single code here answers, and
that is the coverage gap a reader comparing packs is actually looking for. Neither half is
written by hand: both are read off the registry, so the page cannot claim coverage the
registry does not hold.
"""

from __future__ import annotations

import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
PAGE = REPO / "docs" / "api" / "shared-limit-states.txt"

#: The code namespaces compared. A namespace is one design code's registered limit states;
#: `parts.`, `machinery.` and the rest are not codes and are left out.
CODES = ("steel.", "eurocode.")


def page() -> str:
    sys.path.insert(0, str(REPO / "src"))
    from anvilate.limit_states import DEFAULT_LIMIT_STATES as registry

    shared = registry.phenomena()
    one_sided = registry.one_sided(*CODES)
    described = {state.id: state.description for state in registry}
    lines = [
        "# Which codes this library answers each shared failure in, and where only one does.",
        "# Written by tools/audit/limit_states.py; the gate is in tests/test_limit_states.py.",
        "#",
        "# A design code is a method, not a failure. AISC 360 and EN 1993-1-1 both answer "
        "'a flexural",
        "# member reaching its bending resistance', by different equations with different partial",
        "# factors, so they are two entries in the registry and must stay two. Each names the",
        "# phenomenon, and these are those names read out.",
        "#",
        f"# {len(shared)} shared phenomena; {len(one_sided)} limit states of "
        f"{', '.join(c.rstrip('.') for c in CODES)} that only one code here answers.",
        "",
        "## Answered in more than one code",
        "",
    ]
    for phenomenon, ids in shared.items():
        lines.append(phenomenon)
        for identifier in ids:
            lines.append(f"      {identifier}  —  {described[identifier]}")
        lines.append("")
    lines += [
        "## Answered in one code only",
        "#",
        "# A statement about this library, never about the codes: EN 1993-1-1 and AISC 360",
        "# both have a lateral-torsional buckling clause, and only one of them is screened",
        "# here. A line leaves this list by being answered in the other code, never by being",
        "# given a phenomenon nothing else names — the registry refuses that.",
        "",
    ]
    lines += [f"{identifier}  —  {described[identifier]}" for identifier in one_sided]
    return "\n".join(lines) + "\n"


def main(argv: list[str]) -> int:
    if "--check" in argv:
        if not PAGE.is_file() or PAGE.read_text(encoding="utf-8") != page():
            print(f"{PAGE.relative_to(REPO)} is stale; run tools/audit/limit_states.py")
            return 1
        return 0
    PAGE.write_text(page(), encoding="utf-8")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))

"""Worked example: a pumped pipe run checked against its available head.

A length of pipe carrying a flow loses head to friction along the wall and to the fittings in
the line. The screen resolves the Darcy-Weisbach head loss and compares it against the head
the system has available: a safety factor below 1 means the pump cannot push the flow through.

The loss turns on three computed quantities, and the screen reports each. For **0.05 m³/s
through a 150 mm pipe, 100 m long**, the mean velocity is v = Q/A = **2.83 m/s**. The
Reynolds number puts the flow in the turbulent regime, where the Colebrook correlation on the
**0.045 mm** wall roughness gives a friction factor of f = **0.0166**. The total head loss is
then the friction term f·(L/D)·v²/2g plus the fitting term ΣK·v²/2g, which comes to
h_L = **6.55 m**. Against **10 m** of available head that is a safety factor of **1.53** — the
run passes, with about a third of the head to spare.

Run it directly (``python examples/pipe_run_head_budget.py``); ``pipe_run_head_budget`` is also
exercised in the test suite.
"""

from __future__ import annotations

from anvilate.packs.hydraulics import PipeRun, screen_pipe_run
from anvilate.scorecard import CheckStatus
from anvilate.units import Quantity

Q = Quantity.parse


def pipe_run():
    """0.05 m³/s through a 150 mm, 100 m pipe with a few fittings, on 10 m of head."""
    return screen_pipe_run(
        PipeRun(
            flow_rate=Q("0.05 m**3/s"),
            diameter=Q("0.15 m"),
            length=Q("100 m"),
            roughness=Q("0.045 mm"),
            fitting_loss_coefficient=5.0,
            kinematic_viscosity=Q("1e-6 m**2/s"),
            available_head=Q("10 m"),
        )
    )


def _inputs(entry) -> dict[str, float]:
    out = {}
    for symbol in entry.derivation.inputs:
        value = symbol.value
        out[symbol.symbol] = value.magnitude if hasattr(value, "magnitude") else value
    return out


def pipe_run_head_budget() -> dict[str, float]:
    """The figures this example's prose turns on, read from the screen's own derivation."""
    entry = pipe_run().entries[0]
    terms = _inputs(entry)
    return {
        "velocity_ms": terms["v"],
        "friction_factor": terms["f"],
        "head_loss_m": entry.derivation.result.value.magnitude,
        "safety_factor": entry.safety_factor,
    }


def main() -> None:
    card = pipe_run()
    entry = card.entries[0]
    figures = pipe_run_head_budget()
    print("--- 0.05 m³/s through a 150 mm pipe, 100 m long, on 10 m of head")
    print(f"  mean velocity:  {figures['velocity_ms']:.2f} m/s")
    print(f"  friction factor: {figures['friction_factor']:.4f}")
    print(f"  head loss:      {figures['head_loss_m']:.2f} m")
    print(f"  {entry.name}: SF {figures['safety_factor']:.2f}")
    state = "PASS" if card.status is CheckStatus.PASS else card.status.value
    print(f"  overall: {state}")


if __name__ == "__main__":
    main()

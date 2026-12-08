# Durability screening

**What a product's life does to it: cycles counted from a load history, modes held clear of
what excites them, and the load a drop puts on what is inside.**

| Function | What it gives you |
| --- | --- |
| `rainflow_count(history, repeating=...)` | The history's cycles by rainflow, with range, mean and count, a range histogram, and the residual of an open count |
| `modal_separation(...)` | Every estimated mode below a ceiling against every declared excitation band, with the separation ratio and the verdict against the program's target |
| `duty_cycle_damage(events, ...)` | Miner damage per pass, per life and in total over named events, each counted by rainflow, with a declared mean-stress correction, naming the event that drives it |
| `o_ring_seal_screen(...)` | An O-ring's squeeze at the cold extreme and fill at the hot one, its extrusion gap against the cited limit, the squeeze left after compression set, and fluid compatibility |
| `retention_after_creep(...)` | The force a snap-fit, boss or press fit keeps after time at temperature, from a declared creep-modulus record |
| `snap_fit_strain_screen(...)` | The strain a snap finger's deflection imposes, against the permissible strain a declared record states at the service temperature |
| `drop_screen(...)` | A drop's energy, landing speed and half-sine pulse, and the peak load on each mounted item |

## Rainflow, open or repeating

A history applied once is counted from its start. A range that contains the starting point
is a half cycle, and what is left unpaired at the end is the residual, counted as half
cycles. A block applied again and again (a flight, a lap) is counted from its most extreme
point, and every count is a full cycle. Declare which with `repeating`; there is no default,
because the two give different damage.

The repeating form reproduces the worked example of [NASA CR-181942](https://ntrs.nasa.gov/citations/19900006166)
(Khosrovaneh and Dowling, 1989). Its history is −2, 1, −3, 5, −1, 3, −4, 4, −2, and it
counts ranges 4, 3, 7 and 9, one cycle each. No public primary document works the open
form numerically. It is held to the result two openly licensed reference implementations
test for the same history, and to invariants: an open count of n reversals is (n − 1)/2
cycles, and the history's whole span is always counted.

Damage over the counted cycles is the library's existing `miner_cumulative_damage`. The
[worked example](../examples/rainflow_block_damage.py) shows the largest cycle of a block
doing 0.99 of the damage. It is the cycle a count of neighbouring swings never sees.

## Damage by event

A duty cycle is named events, each with its stress history, how often it occurs per life,
and its source. Each event is counted by rainflow. Each cycle is turned into a fully
reversed amplitude by the declared correction (none, Goodman, or Smith-Watson-Topper) and
read on the declared Basquin curve. Miner's rule then sums it per pass and per life. The
result gives each event's share and names the one with the largest. A history of fewer than
three reversals has no closed cycle, and it is refused naming its event.

The [bracket example](../examples/bracket_duty_cycle.py) shows why the share matters. A
pothole occurring 4,000 times does 0.97 of the damage, against cornering 300,000 times.
Without the mean-stress correction, the same bracket would appear to pass.

## Seals across temperature

An elastomer expands about ten times as fast as a metal gland. So a seal drawn for 18%
squeeze at room temperature has less at the cold extreme, and fills more of its groove at
the hot one. The screen scales the cross-section and the gland from the drawing's
temperature to each extreme. It holds squeeze and fill to the caller's cited limits, and
the extrusion gap to the limit they read for their pressure and hardness. Squeeze left
after compression set is checked at the cold extreme. A condition the caller did not
declare, such as fluid compatibility, is not evaluated and keeps the seal from passing.
The [cold-squeeze example](../examples/o_ring_cold_squeeze.py) passes on day one and fails
at end of life.

## Embedding in preloaded joints

`embedding_preload_loss` turns the settlement of a joint's faying surfaces into lost
preload: the total settlement over the bolt and clamp stiffnesses in series. The
settlement per interface is the caller's to read and cite. The tables for it are not
public, and none is bundled. `preload_bounds(..., embedding=...)` takes the larger of
it and NASA-STD-5020B's 5% short-term relaxation, rather than adding them. Both are the
same loss, and the standard warns 5% may be too little with several faying surfaces.

## Plastics after time at temperature

A clip or a boss holds by a deflection fixed at assembly. Its force falls with the plastic's
creep modulus, so the retained force is the initial force times E_creep/E. The creep modulus
comes from the caller's record at the service temperature, interpolated in log time between
its points. A temperature the record does not state, or a time outside its points, is not
evaluated. The [clip example](../examples/clip_retention.py) keeps 0.67 of its grip after a
hot summer.

### And the strain it flexes to, at the same temperature

Retention is one half of a clip's life at temperature; the other is whether it could flex
over the lip there at all. A polymer's permissible fibre strain falls as it warms towards
its glass transition — for a glass-filled grade it can halve over the span a datasheet
prints — so the same finger that is at 60% of its allowable at 23 °C can be over it at 85 °C
without a single dimension changing.

`snap_fit_strain_screen` takes the finger's geometry, the service temperature and a
`PermissibleStrainRecord`: the datasheet's own table, one point per temperature it prints.

```python
record = PermissibleStrainRecord(
    points=(
        PermissibleStrainPoint(temperature=Quantity(magnitude=23, unit="degC"), strain=0.02),
        PermissibleStrainPoint(temperature=Quantity(magnitude=85, unit="degC"), strain=0.012),
    ),
    source="the resin datasheet, Table 2",
)
```

The strain is always reported — it is geometry, and needs no material declaration. The
verdict is reported only where the record states an allowable at that temperature, within
half a kelvin, so 296.15 K and 23 °C are one condition. Anywhere else it is not evaluated
and says which temperatures the record does carry.

**Nothing is interpolated between the printed temperatures**, which is the one place this
differs from the creep record above. Time under load has no transition in it, so reading
between two points in log time is a reading of the curve. Temperature does: between 23 °C
and 85 °C a resin can pass its glass transition, where the allowable drops by a step, and a
straight line through the end points reports a value the material never has.

## Modes and drops

A mode inside an excitation band has no separation. Outside it, the separation is
measured from the nearer edge. The bands, the ceiling and the required ratio are the
program's, each with its source: none is bundled.

A drop onto a declared contact stiffness is a half-sine pulse with no rebound loss. Each
mounted item feels the pulse times the half-sine shock amplification at its own natural
frequency, so an item tuned near the worst ratio sees about 1.77 times the peak. The
contact stiffness is the weakest number, and every drop result is labelled an estimate.

## Declaring a duty cycle

A Design Spec (1.21.0) declares its duty cycle under `duty_cycle`, and `anvilate check`
adds one `duty-cycle fatigue` entry. It passes while Miner's damage over one declared life
is at most 1, and states each event's share and the event that drives it.

```yaml
duty_cycle:
  life: {value: {magnitude: 240000, unit: km}, source: vehicle program}
  events:
    - name: pothole
      history: [{magnitude: 0, unit: MPa}, {magnitude: 200, unit: MPa}, ...]
      occurrences_per_life: 1000
      source: strain-gauge trace, run 14
    - name: braking
      blocks: [{range: {magnitude: 300, unit: MPa}, count: 1}]
      occurrences_per_life: 20000
      source: proving-ground braking survey
  curve: {coefficient: {magnitude: 1000, unit: MPa}, exponent: -0.1, source: coupon S-N fit}
  correction: none          # or goodman (with ultimate_strength), smith_watson_topper
```

A life is a time, a distance or a number of cycles. Each event states a measured
`history`, counted by rainflow, or `blocks` of range, mean and count per pass, taken as
declared. A history too short to count, two events with one name, an event with both or
neither, and Goodman without `ultimate_strength` are refused when the document is read.

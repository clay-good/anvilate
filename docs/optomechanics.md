# Opto-mechanics

A lens and its housing both move with temperature, and not together. This page covers what
`anvilate.analysis.optomechanics` screens today, what it refuses, and why it is not a ray
tracer.

## What it screens

| Function | What it answers |
| --- | --- |
| `depth_of_focus(wavelength, f_number)` | How far from best focus a diffraction-limited image stays sharp: ±2·λ·N², by the Rayleigh quarter-wave criterion. f/4 at 550 nm is ±17.6 µm. |
| `thermal_focal_shift(focal_length, refractive_index, dn_dt, glass_cte, temperature_change)` | How far a thin lens's focal length moves: Δf = f·(α_g − (dn/dT)/(n − 1))·ΔT, the glass thermal constant of Jamieson (1981). The glass grows and lengthens f; a rising index shortens it. |
| `athermal_defocus(focal_shift, housing_cte, housing_length, temperature_change)` | Where the image lands relative to the detector the housing carries: δ = Δf − α_h·L·ΔT. Zero is the athermal condition. |
| `athermal_focus_scorecard(...)` | PASS when \|δ\| stays within the depth of focus, FAIL beyond it, with the comparison and the worked line δ = Δf − α_h·L·ΔT on the entry. |
| `miles_random_vibration_grms(natural_frequency, quality_factor, input_asd)` | A single mode's RMS response to flat random input, G_rms = √(π/2·f_n·Q·ASD) (Miles, 1954). Three times it is the 3σ load a mount is sized to. Q is required: the answer goes as √Q, and a default Q is an assumption about somebody else's mount. The ASD is written per hertz (`0.04 1/Hz`), because in a unit string `g` is the gram. |
| `retention_preload(mass, acceleration)` | The axial preload that keeps an element seated against an acceleration in g: P = m·a·g₀. Less, and the lens lifts, rattles and reseats somewhere else. |
| `stress_birefringence_retardance(stress_optic_coefficient, stress, path_length)` | The retardance stress puts into glass, K·σ·t, in nanometres. N-BK7's 2.77×10⁻⁶ mm²/N at 1 MPa over 10 mm is 27.7 nm. |
| `marechal_strehl_ratio(rms_wavefront_error, wavelength)` | The Maréchal approximation S ≈ exp(−(2πσ/λ)²). λ/14 gives S ≈ 0.8, the diffraction limit. |
| `internal_condensation_scorecard(name, coldest_surface_temperature, internal_dew_point or fill_temperature and fill_relative_humidity)` | Whether a sealed housing fogs at its cold soak: the internal dew point against the coldest internal surface. The dew point is the declared purge specification, or the one a fill condition implies through the Magnus relations — a fill at 25 °C and 50% relative humidity condenses below 13.9 °C. With neither declared the screen is not evaluated: an unstated purge is not a dry one. |
| `mount_decenter(mass, acceleration, radial_stiffness)` | How far an element moves sideways in its mount under a lateral acceleration in g: m·a·g₀/k. A 50 g lens at 10 g on a 5 N/µm mount moves 0.98 µm. |
| `decenter_line_of_sight(decenter, focal_length)` | The line-of-sight shift a lens decenter causes, Δ/f: that 0.98 µm behind a 100 mm lens is 9.8 µrad. |
| `tilted_plate_image_shift(thickness, refractive_index, tilt)`, `tilted_plate_focus_shift(...)` | A tilted window or filter offsets every ray along its normal by s = t·[1 − cosθ/√(n² − sin²θ)]. The offset across the beam, s·sinθ, shifts the image sideways, which is a boresight contributor. The change in s·cosθ from the square-on value t·(n − 1)/n is a focus contributor. A 10 mm plate of index 1.5 tilted 5° shifts the image by 291.8 µm and moves focus by +1.4 µm. |
| `mirror_tilt_line_of_sight(tilt)` | A mirror turned through an angle turns the beam through twice it. The tilt must be in an angle unit (rad, mrad, µrad, nrad, deg, arcmin, arcsec, MOA), because the unit layer would otherwise take a strain in mm/m for radians. |
| `ThermalCondition(kind, temperature_change, dwell, time_constant)` and `.qualify(entry)` | What a thermal screen is valid for. The kind — `soak`, `gradient` or `transient` — has no default. `qualify` replaces a soak screen's verdict with not evaluated under a gradient. Under a transient whose dwell is shorter than three time constants, the verdict stands and says it is optimistic, with both durations: a 30-minute dwell against a 20-minute time constant reaches 78% of the change. |
| `dynamic_clearance_scorecard(name, gap, natural_frequency, peak_acceleration, pulse_duration)` | An internal gap against the peak relative displacement a half-sine shock drives across it, x = A·a₀·g₀/ω², with A the undamped shock amplification. A 300 Hz mount under 30 g for 11 ms moves 97.3 µm, which closes a 50 µm gap even though the gap is clear at rest. With no gap declared, the screen is not evaluated. |
| `athermal_bond_thickness(glass_diameter, glass_cte, cell_cte, elastomer_cte)` | The elastomer annulus that keeps a bonded lens radially unstressed across temperature, h = (D/2)·(α_M − α_G)/(α_e − α_M) (Bayar, 1981). A 50 mm crown lens in aluminium with a silicone bond needs about 1.8 mm. Poisson's ratio is not in the formula. A confined, nearly incompressible elastomer expands more effectively than α_e, so the true thickness is smaller. The docstring says so, and the result is the classical estimate. An ordering with no positive thickness is refused. |
| `seal_gland_extremes_scorecard(name, ..., assembly_temperature, cold, hot)` | An O-ring gland at both temperature extremes, not only at assembly. The cord scales with the elastomer's CTE and the gland with the housing's, and squeeze, fill and stretch are each held to the Parker handbook's static-seal bands (15-30 %, at most 85 %, at most 5 %) at cold and at hot. The entry names every ratio out of band and at which extreme. A squeeze that vanishes cold is reported as a leak. |
| `OpticalMaterial`, `N_BK7`, `.cte_over(low, high)`, `.athermal_focus(...)` | Glass as a record, each property carrying its source, with expansion stated per temperature range. The bundled N-BK7 holds only what its CC0 source (the SCHOTT catalogue via refractiveindex.info) states: n_d 1.5168, V_d 64.17, 7.1 ppm/K over 243-343 K, 8.3 ppm/K over 293-573 K, and 2510 kg/m³. dn/dT and the elastic constants are left unstated rather than recalled. Asked for a swing no stated range covers, `cte_over` refuses with a structured remedy naming the missing covering catalogue range, and `athermal_focus` reports not evaluated naming the ranges. |
| `boresight_scorecard(name, first_path, second_path, allowance, rule)` | The angle between two optical paths, not either one's drift. A contributor that moves both paths equally is common-mode: it is named and excluded. One acting on a single path enters in full, named with its path. The terms combine by a declared worst-case or root-sum-square rule. With a path missing the screen is not evaluated, because one path's drift is not a boresight error. |
| `enclosure_rise_scorecard(name, dissipations, allowed_rise, thermal_resistance)` | The temperature rise a housing's own sources drive inside it: the named dissipations summed and multiplied by the declared resistance to ambient, Q·R. The rise is the entry's measured quantity, so a focus or condensation screen can consume it along a [dependency chain](check-dependencies.md) instead of starting from ambient. With sources and no declared heat path the screen is not evaluated: a sealed volume does not shed heat by assumption. |
| `ShockEnvironment(peak_acceleration, pulse_duration, shape, axis, cycles)` and `.equivalent_static_acceleration(natural_frequency, quality_factor)` | A declared shock with its shape (half-sine, square or terminal-peak sawtooth), duration and axis, all required. The damped maximax response of a single mode gives the static acceleration that loads the mount as the shock does, A·a₀. Q is required. The response is integrated numerically and checked against the closed-form undamped half-sine amplification to five figures, and against a long square pulse's step response of 2. On a slow mount, far below the pulse's own frequency, every shape gives the same amplification over ω times the pulse's area, and the work stays bounded at any natural frequency. |
| `Prescription(tool, tool_version, ...)`, `SurfaceDeformation(surface, rms, reflective, refractive_index)` | What an optical-design or FEA tool exported, typed, with the tool and its version carried into every verdict. A surface deformation becomes wavefront error at 2δ for a mirror and (n − 1)·δ for a refracting surface. `.athermal_focus` and `.wavefront_budget` read their inputs from the prescription. An input the export does not carry makes them not evaluated, naming it: a prescription value is never estimated. |
| `preload_temperature_scorecard(name, preload, axial_stiffness, edge_thickness, glass_cte, cell_cte, cold_change, hot_change, max_preload)` | A retained lens's axial preload at each temperature extreme. The cell and the glass edge it clamps grow at different rates, and the stack's declared stiffness turns the mismatch into ΔP = −k·(α_M − α_G)·t_E·ΔT. An aluminium cell holding 100 N on a 5 mm crown edge at 50 N/µm loses it all 30 K hot. The screen fails on loss of contact or on exceeding what the seat may carry. The stiffness is required. |
| `seal_breathing_scorecard(name, fill_pressure, fill_temperature, cold, hot, cycles, mitigation)` | A rigid sealed volume's pressure follows P_f·T/T_f, so a thermal cycle swings it by P_f·(T_h − T_c)/T_f. At 101.3 kPa filled at 20 °C and cycled from −40 °C to 71 °C, that is 38.37 kPa. Repeated cycles with no equalization path, desiccant or purge declared fail, naming the breathing mechanism. With a desiccant or purge, the seal still resists the swing, and the water accumulated over the cycles is left to a humidity-cycling test, which the entry says. |
| `pressure_window_scorecard(name, diameter, thickness, ..., outward, inward)` | A sealing window under the outward differential (altitude, warm) and the inward one (immersion, cold), each through the Timoshenko rim-mounted plate: peak stress 3·(3 + ν)·ΔP·R²/(8·t²) on the face bowed convex. The entry states each direction's stress, face and bow and names the governing one. With neither differential declared, it is not evaluated rather than assuming a sea-level fill. A 50 mm by 5 mm crown window under 100 kPa inward reaches 3.01 MPa on the inner face. |
| `window_pressure_opd(differential, diameter, thickness, elastic_modulus, refractive_index)` | The transmitted wavefront error the bow leaves, 0.00889·(n − 1)·ΔP²·D⁶/(E²·t⁵) (Sparks and Cottis, 1973). Both faces bend together, so only a second-order term survives. The same window at 100 kPa leaves 0.034 nm; a thin, wide one does not. The value is the one the source states, not an RMS. |
| `window_pressure_focus_shift(differential, diameter, thickness, elastic_modulus, poisson_ratio, refractive_index, image_distance)`, `window_pressure_budget_contributors(name, ..., outward, inward)` | The bowed window is a weak concentric meniscus, φ = −(n − 1)·t·κ²/n, with κ the Timoshenko plate's centre curvature 2·(1 − ν)·σ/(E·t). It moves an image L away by L²·|φ|, away from the window, in both directions. The 50 mm by 5 mm crown window at 100 kPa, 100 mm from focus, moves it 0.0023 µm; a 100 mm by 2 mm one moves it 3.61 µm. A bow over half the thickness is refused, since thin-plate theory stops there. `window_pressure_budget_contributors` returns one wavefront and one focus contributor, named for the window and its governing condition, such as `dome (inward 100.0 kPa)`. The wavefront term is half the Sparks–Cottis error, which bounds its RMS whatever the aperture's shape (Popoviciu's inequality). A window with no differential declared is refused. |
| `harness_load_scorecard(name, crossings, mount_stiffness, focal_length, allowed_line_of_sight)` | Each `HarnessCrossing` pulls with its stiffness times its routing offset. The harnesses act in parallel with the mount, so it moves Σk·δ/(k_m + Σk), and the element's line of sight turns through that over f. A 200 N/m display ribbon held 2 mm off and a 20 N/m lead held 1 mm off, on a 10⁵ N/m mount at f = 50 mm, turn it 83.8 µrad. A crossing with no stiffness or routing is not evaluated, naming it, rather than screened as free. |
| `cycling_retention_scorecard(name, requirement, cycles, test_method)` | Always not evaluated, and that is the point. Joints, bonds and preloads drift over repeated cycles, and every screen here is a single excursion. The entry states the requirement and the cycle count and names the test that establishes them, so a card holding it cannot pass on its single-excursion screens. |
| `surface_limits_scorecard(name, surfaces, cold, hot, relative_humidity, irradiance)` | Every coated or cemented surface (`SurfaceLimits`) against the declared environment. A cement rated to 60 °C in a housing that reaches 71 °C fails, naming both. A surface with no rating for a condition the environment states is not evaluated, naming what is missing. The entry states how many surfaces it examined. |
| `outgassing_census_scorecard(name, materials, total_mass_loss_limit, condensable_limit)` | Every non-metallic in a sealed optical volume (`OutgassingRecord`), with its ASTM E595-15 total mass loss and condensable fraction, the test method and the source. The condensable fraction governs, because it is what hazes the coldest optic, and both are compared against the caller's limits. A material with no figures is not evaluated, naming it. The entry lists every material examined, with its figures and source, and the limits applied. |
| `cleanliness_scorecard(name, requirement, assembly_iso_class)` | A `CleanlinessRequirement` names its level, the ISO 14644-1 room class it needs, and the basis for that. No standard derives the room class from the surface level by formula, so the implication is declared and cited. A room dirtier than that class fails. Both rooms' limits at 0.5 µm come from `iso_cleanroom_concentration`, C = 10^N·(0.1/D)^2.08, rounded to three figures as the standard's table prints them: 352,000 per m³ for class 7. With no room declared, the entry is not evaluated. |
| `adjustment_scorecard(name, mechanism, required_correction, vibration)` | An `AdjustmentMechanism` must reach the correction the other screens say it removes, and it must hold once set. A lock holds it. An unlocked screw holds statically only while μ ≥ tan λ, the power-screw self-locking condition. Under vibration an unlocked threaded adjustment fails whatever its friction (Junker). Missing resolution, travel or holding data is not evaluated, naming each. |
| `adjustment_budget_contributors(mechanisms)` | Every adjustment as an alignment-budget contributor, √(resolution² + hysteresis²), because an adjustment that can be set can also move. A 2 µm-resolution screw with 5 µm of backlash contributes 5.39 µm. A mechanism missing either figure is refused, because a contributor left out of a budget is one the budget calls zero. |
| `optical_material_from_refractiveindex(text, name, source)` | An `OpticalMaterial` read from one page of the CC0 refractiveindex.info database: `nd` and `Vd` where the page states them, else its Sellmeier (formula 2) dispersion at the d, F and C lines. A page whose formula disagrees with its own `nd` by more than 5e-4 is refused. Expansion is read per stated range and density in kg/m³, and nothing unstated is filled in. A vendor catalogue page is the user's to supply, or to fetch once with consent through `anvilate.fetch.fetch_dataset`, and none is bundled. The SCHOTT N-BK7 page reads back as the bundled `N_BK7`: nd 1.5168, Vd 64.17. |
| `BeamEnvelope(tag, reason, source, entrance_diameter, half_angle, length)`, `obscuration_scorecard(name, beam, stations)` | The beam as a cone from angles the optical design supplies, with their source: its footprint at z is D₀ + 2·z·tan θ, and `.keepout(anchor, clearance_margin)` emits it as a frustum keepout, so a rib in the beam fails the standard intrusion check. Each `ApertureStation` is screened against the footprint at its distance: the obscured share is one minus the circle–circle overlap over the footprint. A 12 mm baffle 0.5 mm off-centre, 40 mm down a 20 mm beam converging at 5°, obscures 14.8% of its 13.00 mm footprint. A clean result states the stations screened and the smallest clearance. No beam declared is not evaluated. |
| `glass_contact_stress_scorecard(name, preload, contact_diameter, glass_radius, mount_radius, ...)` | The stress a retainer's preload puts into the glass where it touches. The preload spreads as a line load around the contact circle, and Hertz line contact gives the peak compression p₀ = √(p·E*/(π·R)). Glass breaks in tension, estimated as (1 − 2ν)/3·p₀. That relation is exact for a point contact and an approximation for this ring, and the docstring says so. A sharp 0.5 mm edge on a crown lens under 100 N reaches 28.3 MPa of tension. The allowable is the caller's, and the entry states what it is: a fracture probability set by Weibull flaw statistics, not a strength. |
| `wavefront_budget_scorecard(name, contributors, wavelength, strehl_threshold)` | Named RMS contributors combined by root sum of squares and judged against the error at which a **declared** Strehl threshold is met. An empty budget is refused, because a total of nothing would pass. |

[`examples/lens_housing_athermal.py`](../examples/lens_housing_athermal.py) screens one f/4
singlet across 40 K in three housings. Aluminium leaves the image 76.4 µm out of a ±17.6 µm
depth of focus. Titanium misses by 0.8 µm. Invar holds it.

[`examples/lens_focus_budget.py`](../examples/lens_focus_budget.py) is the defect class the
budgets exist for. Three focus screens each pass, and the depth of focus declared as a
[budget](performance-budgets.md) with each term bound to its check fails. Worst-case, they
spend 25.4 µm of ±17.6 µm.

[`examples/sealed_lens_housing.py`](../examples/sealed_lens_housing.py) runs the module end to
end. A sealed housing is screened for self-heating, focus at the hot extreme, fogging at the cold
extreme and its cell gap under shock. Three line-of-sight terms are then bound into a pointing
budget, which passes at 36.2 µrad against 40 µrad in quadrature.

## Angles

Every angle this module takes is read through one check that refuses a bare number and a
unit that is not an angle. The unit layer counts a strain in mm/m as dimensionless too, so
without that check it would convert straight to radians. A test finds every parameter named
for an angle in the source and fails on one that skips the check. `MOA` is the minute of
angle, exactly one arcminute, not the shooter's inch at a hundred yards, which is 4.5%
smaller. The boresight and harness screens print their result in the unit the allowance was
declared in, so an allowance in arcseconds reads back in arcseconds.

## Workflows

Each workflow this module claims ships as an example whose card fails as drawn, for a real
reason, and passes the failing screens once repaired. `tests/test_optomechanics.py` holds
every row here to that. It runs each example, requires a failing entry in `card()`, and
requires each of those entries to pass in `repaired_card()`.

| Workflow | Example | Fails as drawn on | Repair |
| --- | --- | --- | --- |
| Injected-display housing with a beam combiner | [`examples/injected_display_housing.py`](../examples/injected_display_housing.py) | the display ribbon's pull, 358.9 µrad against 100 µrad, and the display-to-world boresight it drags past 400 µrad | a service loop, so the ribbon sits 0.5 mm off its free shape |
| Ruggedized assembly under a declared shock | [`examples/ruggedized_shock_assembly.py`](../examples/ruggedized_shock_assembly.py) | the retainer's sharp edge under the shock preload, a 15 µm gap the 22.0 µm shock swing closes, and a focus screw nothing holds in vibration | a 3 mm edge radius, a 30 µm gap and a jam nut |
| Assembly through a declared thermal range | [`examples/thermal_range_assembly.py`](../examples/thermal_range_assembly.py) | a cement rated to 60 °C in a 71 °C housing, and a sealed volume that breathes | a cement rated to 85 °C and a desiccant; the card then reads not evaluated, because retention after cycling is the test's to show |

The beam-path keepout the display workflow also needs is not generated, because the keepout
envelopes are not built yet.

## Environment profiles

`anvilate.environment_profiles` ships five cited profiles, one per operating class. Binding one
supplies the environment its screens need; `ProfileBinding.mark(entry, ...)` then writes
each value it supplied onto the entry that used it, citation and all, as a class default to
confirm. An override is marked as the user's, naming the value it replaced.

| Profile | Supplies | From | Applies for |
| --- | --- | --- | --- |
| `BENCHTOP` | 20 °C assembly, 101.325 kPa fill | ISO 1:2022, ISO 2533:1975 | operating altitude at most 500 m |
| `HANDHELD` | −32 °C to 43 °C, 40 G 11 ms | MIL-STD-810H Tables 501.7-I, 502.7-I, 516.8-IV (ground) | item mass at most 45.4 kg |
| `VEHICLE_MOUNTED` | −33 °C to 63 °C induced, 20 G 11 ms | the same tables, induced; 516.8-IV note 3 (trucks) | item mass at most 136 kg |
| `AIRBORNE` | −33 °C to 43 °C, 20 G 11 ms, 57.2 kPa ambient | the same tables (flight); Method 500.6 §2.3.1 | item mass at most 136 kg |
| `SEALED_AND_PURGED` | −32 °C to 43 °C, 20 °C and 101.325 kPa fill, a purge | Tables 501.7-I and 502.7-I; ISO 2533:1975 | operating altitude at most 500 m |

A profile supplies where the instrument lives and never what it is. Every declaration a
profile may supply is in `ENVIRONMENT_DECLARATIONS`, and a test holds all five to it. So a
screen that needs a design property still reports it missing by name under any binding.
The glass allowable is one: without it, the contact-stress screen states the tension and is
not evaluated. A profile bound outside its own applicability is refused, naming the bound.

## Drawing indications

`anvilate.optical_tolerances` declares an element's optical tolerances once and renders the
ISO 10110 indications a drawing carries: `0/20` for stress birefringence, `1/3×0.16` for
bubbles, `2/1;1` for inhomogeneity and striae, `3/2(0.5)` for surface form, `4/1'` for
centring, and `5/3×0.16` for surface imperfections. A surface tolerance must name a surface
the element declares as optical, or it is refused. A scratch-dig declared under MIL-PRF-13830B
renders as `60-40 scratch-dig (MIL-PRF-13830B)`, named, and nothing converts it to the ISO
form: the two grade different things. The drawing is the one consumer today. STEP PMI and QIF
do not carry optical characteristics yet.

## What it refuses

| Refused | Why |
| --- | --- |
| A refractive index of 1 or less | A lens in air with n ≤ 1 does not focus, and (n − 1) divides. |
| A glass property with no unit, or the wrong one | dn/dT and a CTE are per-kelvin quantities; a bare number is refused before any arithmetic. |
| A non-finite f-number, wavelength or length | NaN walks past a `<= 0` guard, so every input is checked for finiteness first. |

Glass data is never bundled. dn/dT depends on the wavelength, on the temperature range and
on whether it is quoted relative to air or vacuum. A catalogue value used at the wrong one
is a confident wrong answer, so the caller states the value and owns where it came from.

## Why it is not a ray tracer

These are thin-lens, paraxial relations: one element, one focal length, one image plane. They
answer the screening question — does this housing hold focus over this range, to within the
depth of focus — early, before a prescription exists. They do not model a multi-element
system or field-dependent focus, and the wavefront budget combines errors the caller states
rather than computing any from a prescription. A design whose margin is small is the one to
take to optical design software; the screen says which one that is.

## Status

Built (`openspec/changes/add-optomechanical-module`, 1.1–1.4, 2.1–2.4, 3.1–3.5, 4.1–4.4,
5.1, 5.2, 6.1, 6.2, 7.1, 7.2, 8.1, 8.2, 9.1, 9.2, 10.1–10.9, 11.1, 11.2, 11.4, 11.5, 11.6 and 12.1–12.3):
focus, pointing, wavefront and boresight screens, retention and shock, sealing, breathing
and condensation, windows, coatings and cements, outgassing and cleanliness, harnesses,
adjustments, the three workflow examples above, a catalogued failure mode declared by
every screen in the module, the five environment profiles, and glass records read from
refractiveindex.info, and the beam envelope with its obscuration screen. Not built yet: the
RMS form and focus share of a window's wavefront error (the rest of 11.3).

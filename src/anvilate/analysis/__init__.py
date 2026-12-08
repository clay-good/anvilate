"""Anvilate T1 analytical checks: closed-form, deterministic, no solver.

The T1 validation tier screens a design with handbook closed-form solutions
(Roark, Shigley) before any FEA — fast, deterministic, and unit-checked. The
modules:

- :mod:`~anvilate.analysis.accumulator` — gas-charged hydraulic accumulators: the usable
  fluid volume delivered between two pressures, and its inverse (the size a duty needs)
- :mod:`~anvilate.analysis.acoustics` — machinery-noise arithmetic (for plant/industrial
  work): the decibel sum of several sources and the inverse-square distance attenuation;
  plus acoustic resonance — the Helmholtz resonator f = (c/2π)·√(A/(V·L)) and the open-
  (n·c/2L) and closed-pipe ((2n−1)·c/4L) resonant modes; and moving-source acoustics — the
  Doppler-shifted frequency f' = f·(c + v_o)/(c − v_s), the source speed a shift implies, and
  the Mach cone half-angle μ = arcsin(1/M) of a supersonic source; plus room acoustics — the
  partition mass-law transmission loss, the Sabine reverberation time, and the room constant
  R = S·ᾱ/(1−ᾱ) with the critical distance d_c = 0.141·√(Q·R) where the reverberant field takes
  over; plus ultrasonic-NDT interface acoustics — the characteristic impedance Z = ρ·c and the
  intensity reflection ((Z₂−Z₁)/(Z₂+Z₁))² and transmission 4·Z₁·Z₂/(Z₁+Z₂)² coefficients at a
  boundary
- :mod:`~anvilate.analysis.adhesive` — bonded joints: the lap-joint average shear
  stress against the datasheet lap-shear strength, and the axial and torque
  capacity of a cylindrical retaining-compound bond
- :mod:`~anvilate.analysis.antenna` — free-space RF link (Friis) and aperture antennas: the
  free-space path loss (4π·d/λ)², the received power P_t·G_t·G_r·(λ/4π·d)², the maximum
  line-of-sight range, plus the aperture gain η·4π·A/λ², the effective aperture A_e = G·λ²/(4π)
  any antenna presents and the aperture efficiency A_e/A_phys it implies, the beamwidth ≈70·λ/D,
  and the dish diameter a target gain needs (gains as linear ratios, not dBi)
- :mod:`~anvilate.analysis.channel_capacity` — information-theory link capacity: the Shannon-Hartley
  limit C = B·log2(1+SNR), the bandwidth a target capacity needs B = C/log2(1+SNR), and the
  noiseless Nyquist M-level capacity 2·B·log2(M) (bits per second)
- :mod:`~anvilate.analysis.data_converter` — ADC quantization: the ideal SNR = 6.02·N + 1.76 dB
  ("6 dB per bit"), the quantization step LSB = V_FS/2^N, and the effective number of bits
  ENOB = (SNR−1.76)/6.02 a measured SNR implies
- :mod:`~anvilate.analysis.chemical_equilibrium` — reaction thermodynamics: the Gibbs free energy
  ΔG = ΔH − T·ΔS (spontaneity), the equilibrium constant K = exp(−ΔG/RT), and the van 't Hoff shift
  K₂/K₁ = exp(−(ΔH/R)(1/T₂−1/T₁)) of K with temperature
- :mod:`~anvilate.analysis.acid_base` — acid-base buffers: the Henderson-Hasselbalch buffer pH
  pH = pKa + log₁₀([A⁻]/[HA]), and the base-to-acid ratio [A⁻]/[HA] = 10^(pH−pKa) a target pH needs
- :mod:`~anvilate.analysis.circular_motion` — uniform circular motion: the centripetal acceleration
  v²/r, the centripetal force m·v²/r, and the maximum no-slip cornering speed √(µ·g·r) on a flat
  curve
- :mod:`~anvilate.analysis.clarifier` — sedimentation-basin / clarifier hydraulic design: the
  hydraulic retention time τ = V/Q, the surface overflow rate Q/A (the critical settling velocity a
  particle must beat to be captured, pairing with the Stokes settling velocity of the drag module),
  and the weir loading rate Q/L
- :mod:`~anvilate.analysis.clausius_clapeyron` — Clausius-Clapeyron vapor-pressure relations from
  the latent heat: the vapor pressure P = P₁·exp[(ΔH_vap/R)·(1/T₁ − 1/T)] at a temperature, the
  boiling temperature at a pressure (why water boils cooler up a mountain), and the enthalpy of
  vaporization ΔH_vap = −R·ln(P₂/P₁)/(1/T₂ − 1/T₁) from two vapor-pressure points
- :mod:`~anvilate.analysis.noise_figure` — RF receiver noise: the linear noise factor from a dB
  figure, the Friis cascade F = F1 + (F2−1)/G1 + … (why the first stage dominates), and the
  equivalent noise temperature T_e = (F−1)·T0
- :mod:`~anvilate.analysis.transmission_line` — RF impedance matching: the reflection coefficient
  Γ = (Z_L−Z_0)/(Z_L+Z_0), the voltage standing-wave ratio (1+|Γ|)/(1−|Γ|), and the return loss
  −20·log10|Γ| — how well a load is matched to a line; plus the coaxial characteristic impedance
  Z_0 = (59.96/√ε_r)·ln(b/a) the geometry itself sets, the source of the Z_0 the three above consume
- :mod:`~anvilate.analysis.wave` — the universal wave relation v = f·λ solved each way: the wave
  speed f·λ, the wavelength v/f a frequency produces, and the frequency v/λ a wavelength gives
- :mod:`~anvilate.analysis.waveguide` — rectangular-waveguide dispersion (TE10): the cutoff
  f_c = c/(2a), the guide wavelength λ_g = (c/f)/√(1−(f_c/f)²), and the phase velocity
  v_p = c/√(1−(f_c/f)²) (which exceeds c) above cutoff; plus the general TE_mn/TM_mn cutoff
  (c/2)·√((m/a)²+(n/b)²), which is what fixes the TOP of the single-mode band
- :mod:`~anvilate.analysis.plasma` — plasma physics: the electron plasma frequency f_p (the radio
  cutoff of the ionosphere), the Debye screening length λ_D = √(ε₀·k·T/(n·e²)), and the plasma
  parameter N_D (particles in a Debye sphere; ≫1 for a true collective plasma), and the plasma
  beta β = 2μ₀nkT/B² — plasma pressure against magnetic pressure, the figure of merit of magnetic
  confinement
- :mod:`~anvilate.analysis.cyclone` — gas cyclone dust separator: the Lapple cut diameter
  d_pc = √[9·μ·B/(2π·N_e·V_i·(ρ_p−ρ))] collected at 50%, and the fractional collection efficiency
  η = 1/(1 + (d_pc/d_p)²) of any particle size
- :mod:`~anvilate.analysis.cyclotron` — charged-particle motion in a magnetic field: the cyclotron
  frequency f_c = q·B/(2π·m) (speed-independent), the Larmor orbit radius r = m·v/(q·B), and the
  mass-spectrometry inverse m = q·B/(2π·f_c)
- :mod:`~anvilate.analysis.arrhenius` — thermally-activated reaction rates: the rate constant
  k = A·e^(−Ea/RT), the acceleration factor k2/k1 = e^((Ea/R)(1/T1−1/T2)) between two temperatures
  (accelerated life testing), and the activation energy Ea extracted from two measured rates
- :mod:`~anvilate.analysis.atmosphere` — barometric (isothermal-atmosphere) law: the pressure
  p = p0·exp(−h/H) that decays exponentially with altitude, the scale height H = R·T/(M·g)
  (~8.4 km for air), and the altimeter inverse h = H·ln(p0/p) recovering altitude from pressure;
  plus the ISA troposphere the real tables use, p = p0·(1 − L·h/T0)^(g·M/(R·L)) — a power law, not
  an exponential, because the air aloft cools at ~6.5 K/km and so stays denser
- :mod:`~anvilate.analysis.atomic_spectra` — hydrogen-like Bohr model: the energy level
  E_n = −13.606·Z²/n² eV, the orbit radius r_n = n²·a₀/Z, and the Rydberg transition wavelength
  1/λ = R·Z²·(1/n₁²−1/n₂²) (hydrogen's 656 nm Balmer line)
- :mod:`~anvilate.analysis.axial` — direct axial stress, section area, the
  minimum area an axial load requires, and the axial elongation and stiffness
- :mod:`~anvilate.analysis.beam` — bending (cantilever / simply-supported /
  fixed-fixed / fixed-pinned; point, distributed, triangular, patch, and
  applied-couple loads), transverse shear, shear flow (VQ/I) and built-up-beam
  fastener spacing, section second moments (rectangular, circular, hollow circle,
  box tube, and I-section), the plastic section modulus / fully-plastic hinge
  moment (solid and hollow rectangle and circle, I-section), the plastic
  collapse load (point and distributed) of a simply-supported, fixed-fixed, and
  propped-cantilever beam, and the bearing-misalignment slope (simply-supported end
  under a central or distributed load, and cantilever tip under an end or
  distributed load); and the AISC 360 design strengths of a steel member — flexure
  of a round HSS (§F8), a rectangular HSS (§F7), and minor-axis I-shapes (§F6); web
  shear of an I-shape (§G2.1), a round HSS (§G4), and a rectangular HSS (§G5); the
  web local yielding, crippling, and compression buckling at a concentrated load
  (§J10) with the bearing length a reaction needs; and slender-web plate girders
  (§F5 R_pg and compression-flange stress, §G2.2 tension-field shear)
- :mod:`~anvilate.analysis.beam_foundation` — beam on a continuous elastic
  foundation (Hetényi): the characteristic parameter β, and the peak deflection and
  bending moment a point load makes on a long (effectively infinite) beam
- :mod:`~anvilate.analysis.plate` — flat-plate bending (simply-supported
  rectangle via the exact Navier series; circular, simply-supported and clamped,
  under uniform pressure or a central point load), the clamped-cover thickness a
  pressure requires, the column base-plate thickness a bearing pressure requires
  (AISC Design Guide 1), elastic plate/web buckling,
  and the compression/shear-buckling coefficients
- :mod:`~anvilate.analysis.section` — ``CrossSection`` bundling area, second
  moment, extreme fibre, section modulus, and radius of gyration; the bending
  stress a moment makes and the minimum section modulus it requires; the channel
  shear centre and the doubly-symmetric warping constant C_w = I_y·h²/4
- :mod:`~anvilate.analysis.aisc_compactness` — AISC 360 Table B4.1b flexural
  classification: the flange and web plastic (λ_p) and noncompact (λ_r) slenderness
  limits, and the compact/noncompact/slender class an element's slenderness falls in
- :mod:`~anvilate.analysis.en1993_classification` — the Eurocode counterpart: EN 1993-1-1
  §5.5 and Table 5.2 cross-section classification, classes 1 to 4 from a part's c/t against
  limits that scale with ε = √(235/f_y). Internal parts, outstand flanges, angles and
  tubular sections each on their own sheet, with the combined bending-and-compression
  branches on α and ψ; a rolled I-section's web and flange classified together, the root
  radius out of both, with the least favourable governing. Read from the European
  Commission JRC report that reproduces Table 5.2, and checked against the two
  classifications that report works in full
- :mod:`~anvilate.analysis.en1993_resistance` — what the class is for: EN 1993-1-1 §6.2
  cross-section resistance. Tension (the gross section's plastic resistance against the net
  section's ultimate, the smaller governing), compression, bending with the modulus its
  class calls for, plastic shear with its f_y/√3, and the interactions — the §6.2.8 shear
  reduction, §6.2.9.1's axial reduction of the plastic moment with its a ≤ 0,5 cap, and
  §6.2.9's biaxial sum. Every partial factor is an argument with no default, because it is
  a nationally determined parameter — and those are typed here too: `recommended_annex()`
  carries EN 1993-1-1's own γ_M0 = 1,00, γ_M1 = 1,00, γ_M2 = 1,25, λ_LT,0 ≤ 0,40 and
  β ≥ 0,75 with their citation, and `national_annex` replaces any of them with a member
  state's, each override needing its own clause. Nothing reaches for it on its own: a design
  is worked under one jurisdiction's annex and the pack cannot know which
- :mod:`~anvilate.analysis.en1993_buckling` — and what the MEMBER can carry: EN 1993-1-1
  §6.3.1 flexural buckling and §6.3.2 lateral-torsional buckling. The five European design
  buckling curves and their imperfection factors, the non-dimensional slenderness, the
  reduction factor χ (which the lateral-torsional general method shares verbatim), both
  curve-selection tables — a rolled I with h/b ≤ 2 is curve *a* generally and curve *b*
  alternatively — and the alternative method's own second cap at 1/λ̄_LT². N_cr comes from
  `column.euler_buckling_load` and M_cr is declared, because EN 1993-1-1 gives neither
- :mod:`~anvilate.analysis.en1993_interaction` — and what a member carrying BOTH can:
  EN 1993-1-1 §6.3.3, bending and axial compression. The two interaction inequalities, and
  Annex B (Method 2)'s factors for them — which method applies is a declaration with no
  default, because Annex A and Annex B are alternatives that disagree, and Annex A refuses
  rather than answering under the other's name. k_yy's bound is a ceiling and k_zy's is a
  floor, which is the pair's one real trap
- :mod:`~anvilate.analysis.en1993_bolts` — and how the members are joined: EN 1993-1-8 §3,
  bolted connections BY CATEGORY. The five categories of Table 3.2 and the different set of
  checks each asks for, both strength tables, Table 3.4's shear, bearing, tension and
  punching resistances with their combined check, and slip resistance from a declared slip
  factor — the friction surface's class, not the bolt's. Three places where the source
  disagrees with itself are recorded rather than smoothed: inner-bolt k_1 refuses outright
- :mod:`~anvilate.analysis.en1993_welds` — and how they are welded: EN 1993-1-8 §4.5.3,
  fillet welds BY THE DECLARED METHOD. The directional method's two inequalities, the
  simplified method's f_vw,d, Table 4.1's correlation factor, and the split of a force onto
  an equal-leg throat. The methods disagree across a weld, so neither is a default
- :mod:`~anvilate.analysis.column` — Euler and Johnson buckling, slenderness,
  the minimum section second moment a load requires, the eccentric-load secant
  stress, the Perry-Robertson imperfect-column stress, the lateral-torsional
  buckling moment of an unbraced beam, and the empirical Rankine-Gordon column
  stress; and the AISC 360 steel checks — the §E3 flexural buckling stress, the
  §F2 lateral-torsional bracing limits L_p and L_r with the inelastic-LTB moment
  between them, the §F3 flange-local-buckling moment (noncompact interpolation and
  slender-flange elastic form), the §H1.1 beam-column interaction (uniaxial or biaxial), and the
  alignment-chart effective-length factor K of a framed column (braced and sway)
  from its joint stiffness ratios, and the §C2 second-order moment amplifiers B₁
  (member P-δ) and B₂ (story P-Δ)
- :mod:`~anvilate.analysis.torsion` — the torque a power/speed makes, solid and
  hollow shaft torsion, twist, torsional stiffness, and the shaft diameter a
  torque requires — the static von Mises size and the DE-Goodman and DE-Gerber
  fatigue sizes for a rotating shaft under reversed bending and steady torque;
  thin-walled
  rectangular (box) tube torsion (Bredt), thin
  open-section (strip) torsion, general closed thin-tube (Bredt) torsion, and
  solid rectangular, elliptical, and equilateral-triangle bar torsion
- :mod:`~anvilate.analysis.power_screw` — square-thread lead-screw raise/lower
  torque, the load a given input torque can raise (jack capacity), efficiency, the
  self-locking condition, and the collar (thrust-bearing) friction torque
- :mod:`~anvilate.analysis.ball_screw` — ball-screw drive torque T = F·L/(2π·η) and
  the back-driving torque T_b = F·L·η_b/(2π) a holding brake must resist (not self-locking)
- :mod:`~anvilate.analysis.work_energy` — classical work-energy basics: the kinetic energy
  ½·m·v², the gravitational potential energy m·g·h, and the work W = F·d a constant force does
  (the low-speed, energy-method companion to relativity and impact)
- :mod:`~anvilate.analysis.momentum` — classical momentum-impulse basics: the linear momentum
  p = m·v, the impulse J = F·Δt (= Δp), and the average collision force m·Δv/Δt behind crumple
  zones and airbags
- :mod:`~anvilate.analysis.worm` — worm-drive reduction ratio, lead angle,
  mesh efficiency, the efficiency-corrected wheel output torque, the self-locking
  condition, and the input tangential and separating (radial) tooth forces
- :mod:`~anvilate.analysis.clutch` — disc and cone clutch / brake friction torque
  (uniform-wear and uniform-pressure), the clamp force a torque requires, and the
  engagement slip energy ½·(I₁I₂/(I₁+I₂))·Δω² and brake absorbed energy ½·I·ω²
  the friction faces must dissipate
- :mod:`~anvilate.analysis.coating` — protective-coating film thickness and coverage: the dry film
  DFT = WFT·VS from the wet film and volume solids, the wet film WFT = DFT/VS to apply for a target
  dry thickness, and the theoretical coverage VS/DFT a paint take-off is built on
- :mod:`~anvilate.analysis.pressure_vessel` — thin-wall cylinder and sphere,
  exact Lamé thick-wall cylinder (closed or open ends) and sphere, the wall
  thickness a pressure requires (membrane and ASME VIII code form) and the ASME
  maximum allowable working pressure (MAWP) a wall gives, and the
  external-pressure collapse (buckling) pressure of a long cylinder and a sphere,
  the classical axial-compression buckling stress of a thin cylindrical shell, and
  the diametral growth a pressurized thin cylinder or sphere breathes
- :mod:`~anvilate.analysis.interference` — thick-wall press/shrink-fit (Lamé)
- :mod:`~anvilate.analysis.journal_bearing` — journal (plain) bearing Petroff
  friction torque and power loss, unit load, Sommerfeld number, the minimum
  oil-film thickness from the eccentricity ratio, and the specific film (lambda)
  ratio that sets the lubrication regime
- :mod:`~anvilate.analysis.contact` — Hertzian point (sphere) and line (cylinder) contact
- :mod:`~anvilate.analysis.control_valve` — control-valve sizing (turbulent liquid): the flow
  Q = Cv·√(ΔP/SG) a valve passes, the Cv a duty requires, and the valve authority
  N = ΔP_valve/(ΔP_valve + ΔP_system) that governs controllability
- :mod:`~anvilate.analysis.ventilation` — indoor-air-quality airflow: ASHRAE 62.1
  breathing-zone outdoor air, air changes per hour and the airflow a target rate
  needs, and contaminant dilution airflow
- :mod:`~anvilate.analysis.vortex_shedding` — flow-induced vibration: the Strouhal
  shedding frequency f_s = St·V/D, the lock-in velocity that resonates a structure,
  the reduced velocity that screens the risk, and the Scruton mass-damping number
  Sc = 4π·m·ζ/(ρ·D²) that says whether landing in the lock-in band actually matters
- :mod:`~anvilate.analysis.wear` — Archard sliding-wear law: the worn volume and wear
  depth of a sliding contact, the sliding distance (wear life) a depth limit allows, and
  the plain-bearing PV (pressure × velocity) factor against its overheating limit
- :mod:`~anvilate.analysis.corrosion` — electrochemical metal loss: the ASTM G1
  weight-loss penetration rate, the Faraday rate from a corrosion current density,
  the remaining wall life above a retirement thickness, and the electrode kinetics that supply the
  corrosion current — the Tafel activation overpotential η = b·log₁₀(i/i₀) and the Stern-Geary
  i_corr = B/R_p from a linear-polarization-resistance test
- :mod:`~anvilate.analysis.nernst` — Nernst electrochemistry: the cell potential
  E = E0 − (RT/nF)·ln Q away from standard conditions, the ~59 mV/decade Nernst slope
  2.303·RT/(nF) of a potentiometric sensor, and the reaction quotient a measured potential implies
- :mod:`~anvilate.analysis.colligative` — colligative properties (particle-count only): the osmotic
  pressure π = i·c·R·T (reverse-osmosis floor), the freezing-point depression ΔTf = i·Kf·b (road
  salt, antifreeze), and the boiling-point elevation ΔTb = i·Kb·b
- :mod:`~anvilate.analysis.coupling` — rigid flange-coupling torque, per-bolt
  shear force, and the bolt count a torque requires
- :mod:`~anvilate.analysis.creep` — high-temperature creep-rupture screening by the
  Larson-Miller parameter P = T·(C + log10 t_r): the parameter from a temperature and
  rupture time, its inverses for the rupture life and the limiting service temperature a
  required life allows, and the Robinson life-fraction damage Σ(t_i/t_r,i) of a
  varying-condition service spectrum
- :mod:`~anvilate.analysis.bearing` — rolling-bearing ISO 281 basic rating life
  (millions of revolutions and running hours) and the dynamic rating a target life
  requires, static load safety factor, the
  combined-load equivalent dynamic and static loads, the reliability
  life-adjustment factor a₁, and the four rolling-element defect frequencies (ball-pass outer/inner,
  cage/train, and ball-spin) that flag raceway and element faults in vibration monitoring
- :mod:`~anvilate.analysis.belt` — belt / capstan (Euler-Eytelwein) friction:
  tension ratio, slack tension, transmissible force (still and at speed, with
  centrifugal tension and the max-power belt speed), V-belt wedge friction,
  open- and crossed-belt-drive geometry (length and wrap angle), transmitted power
  and the tight-side tension a required power needs, and mean tension
- :mod:`~anvilate.analysis.chain` — roller-chain drive geometry: chain length in
  pitches, mean chain speed, the chordal (polygon-action) speed variation of
  a sprocket (and the fewest teeth a smoothness target allows), and the working
  tension from transmitted power
- :mod:`~anvilate.analysis.cable` — uniformly loaded cable (parabolic) midspan
  sag, peak support tension, and developed arc length, and the exact catenary
  (heavy-cable) sag, arc length, and peak tension
- :mod:`~anvilate.analysis.calorimetry` — sensible and latent heat: the sensible heat Q = m·c·ΔT to
  change a temperature, the latent heat Q = m·L of a phase change, and the mixing equilibrium
  temperature (m₁c₁T₁ + m₂c₂T₂)/(m₁c₁ + m₂c₂) two bodies settle at
- :mod:`~anvilate.analysis.cam` — cam-follower rise kinematics (SHM, cycloidal,
  parabolic, and 3-4-5 polynomial profiles): follower displacement, velocity, and
  acceleration at a cam angle, the translating roller-follower pressure angle, and
  the minimum base circle a maximum pressure angle allows
- :mod:`~anvilate.analysis.capillary_flow` — capillary imbibition (Washburn): the Young-Laplace
  suction Δp = 2σ·cosθ/r, the wicking penetration L = √(σ·r·cosθ·t/(2μ)) that grows as √t, and the
  time t = 2μL²/(σ·r·cosθ) to reach a distance (the dynamic partner to static capillary rise)
- :mod:`~anvilate.analysis.geneva` — external Geneva (intermittent-indexing)
  mechanism geometry: index angle, crank and driven engagement radii, and the
  advance/dwell fraction of the cycle
- :mod:`~anvilate.analysis.hydraulic_cylinder` — fluid-cylinder actuator sizing:
  the extend and retract force (bore vs annular area), the extend and retract speed
  from the supply flow, and the rod-side pressure intensification of a blocked stroke
- :mod:`~anvilate.analysis.hydraulic_motor` — rotary positive-displacement pump/motor:
  the pump flow Q = D·N·η_v a displacement delivers, the motor torque T = D·Δp/(2π)·η_m
  a pressure drop produces, and the motor speed N = Q·η_v/D a supply flow drives — the
  rotary complement of hydraulic_cylinder, distinct from the centrifugal pump module
- :mod:`~anvilate.analysis.hydraulic_press` — Pascal hydraulic press (the fluid lever): the
  transmitted pressure F_in/A_in, the multiplied output force F_in·(A_out/A_in), and the input
  stroke s_out·(A_out/A_in) — force gained, stroke paid, work conserved
- :mod:`~anvilate.analysis.pneumatics` — compressed-air systems: the receiver hold-up
  time V·Δp/(Q·p_atm) and the receiver volume a required hold-up needs
- :mod:`~anvilate.analysis.polarization` — light polarization (Malus's law): the transmitted
  intensity I = I₀·cos²θ through an analyzer, the analyzer angle arccos(√(I/I₀)) for a target
  attenuation, and the I₀/2 an ideal polarizer passes of unpolarized light
- :mod:`~anvilate.analysis.compressible_flow` — gas dynamics: the speed of sound √(γRT),
  the Mach number, the stagnation-to-static temperature ratio, the critical pressure
  ratio and choked mass flow that size a relief valve, the isentropic area ratio A/A*
  that sets a converging-diverging nozzle's exit Mach, the normal-shock (Rankine-
  Hugoniot) downstream Mach, pressure jump, and irreversible stagnation-pressure loss,
  and the supersonic-expansion Prandtl-Meyer angle ν(M), the Mach angle asin(1/M), and
  the maximum turning angle ν(∞) an attached expansion fan can negotiate
- :mod:`~anvilate.analysis.gas_compression` — gas compression: the ideal-gas density,
  the isothermal and adiabatic compression power that bracket a compressor's duty, the
  adiabatic discharge temperature that sets intercooling, and the optimal per-stage ratio
  and power of a multi-stage machine; plus the reciprocating machine's volumetric efficiency
  η_v = 1 − C·(r^(1/n) − 1), the clearance re-expansion derate that decides how much gas is
  actually delivered and why a single stage stops near 4:1
- :mod:`~anvilate.analysis.gas_transport` — temperature-dependent gas transport properties: the
  Sutherland-law dynamic viscosity µ_ref·(T/T_ref)^1.5·(T_ref+S)/(T+S) and thermal conductivity
  that both climb with temperature, and the Prandtl number Pr = µ·c_p/k that feeds the convection
  correlations
- :mod:`~anvilate.analysis.ideal_gas` — the ideal gas law PV = nRT solved for each variable: the
  pressure nRT/V, the volume nRT/P, and the amount PV/(RT) a cylinder holds (moles form, distinct
  from gas_compression's mass-density ρ = PM/RT)
- :mod:`~anvilate.analysis.real_gas` — real (non-ideal) gas behaviour beyond PV = nRT: the
  compressibility factor Z = P·v̄/(R·T) that measures the deviation, the real molar volume
  v̄ = Z·R·T/P it implies, the Van der Waals equation P = R·T/(v̄ − b) − a/v̄², and its two
  constants a = 27R²T_c²/(64P_c) and b = R·T_c/(8P_c) recovered from the critical point
- :mod:`~anvilate.analysis.reactor` — isothermal first-order reactor design: the Damköhler number
  Da = k·τ, and the conversions it sets for a plug-flow reactor X = 1 − exp(−Da) and a
  stirred-tank reactor X = Da/(1 + Da) — plus the n-tanks-in-series cascade
  X = 1 − 1/(1 + Da/n)ⁿ that spans between those two limits
- :mod:`~anvilate.analysis.reaction_kinetics` — batch integrated rate laws: first-order decay
  C = C₀·e^(−k·t) with its concentration-independent half-life ln2/k and the time −ln(1−X)/k a
  target conversion needs; second-order C = C₀/(1 + k·C₀·t) with its C₀-dependent half-life 1/(k·C₀)
- :mod:`~anvilate.analysis.kinetic_theory` — kinetic theory of gases: the rms molecular speed
  √(3RT/M), the mean molecular speed √(8RT/(πM)), and the mean free path k·T/(√2·π·d²·P)
  between collisions — the molecular picture behind effusion, diffusion, and rarefied flow — plus
  the most probable speed √(2RT/M), completing the three Maxwell-Boltzmann speeds whose ratio is
  fixed at 1 : 1.128 : 1.225 for every gas
- :mod:`~anvilate.analysis.rocket_propulsion` — ideal rocket nozzle and mission: the exhaust
  velocity v_e = √(2γ/(γ−1)·R·T_c·(1 − (p_e/p_c)^((γ−1)/γ))), the thrust
  F = ṁ·v_e + (p_e − p_a)·A_e and specific impulse I_sp = F/(ṁ·g₀), and the Tsiolkovsky
  Δv = I_sp·g₀·ln(m₀/m_f) with the propellant fraction ζ = 1 − exp(−Δv/(I_sp·g₀)) it needs; and
  the performance split — characteristic velocity c* = p_c·A_t/ṁ (chamber), thrust coefficient
  C_F = F/(p_c·A_t) (nozzle), and the thrust F = C_F·p_c·A_t a throat sizes to
- :mod:`~anvilate.analysis.gravitation` — Newtonian gravitation: the force F = G·m₁·m₂/r², the
  surface gravity g = G·M/R², and the standard gravitational parameter μ = G·M that feeds the
  orbital-mechanics relations (turning a body's mass into the motion around it)
- :mod:`~anvilate.analysis.orbital_mechanics` — two-body coasting and transfers: the circular
  orbital speed v = √(μ/r), the Kepler period T = 2π·√(r³/μ), the escape velocity
  v_esc = √(2μ/r) = √2·v_circ, the Hohmann two-burn transfer Δv's and coast time t = π·√(a³/μ),
  and the elliptical vis-viva speed v = √(μ(2/r − 1/a)), specific energy ε = −μ/(2a), and
  semi-major axis a = (r_p + r_a)/2; plus the launch-window geometry to go with the synodic
  cadence — the departure phase angle φ = π·(1 − ((r₁+r₂)/(2r₂))^1.5) the target must lead by
  (about 44° for Earth→Mars)
- :mod:`~anvilate.analysis.combustion` — furnace/boiler combustion: the stoichiometric
  air-fuel ratio from an ultimate analysis, the excess air read from flue-gas oxygen
  (EA = O₂/(20.9−O₂)), the actual air-fuel ratio a burner runs at, the equivalence ratio
  φ = AFR_stoich/AFR_actual = 1/(1+EA) that grades lean/rich, and the Siegert dry flue-gas
  loss and the combustion efficiency it leaves, plus the adiabatic flame temperature
  T₀ + LHV/[(1+AFR)·c_p] that the heating value and air-fuel ratio exist to produce
- :mod:`~anvilate.analysis.comminution` — size-reduction energy laws: Rittinger's (n = 2,
  E = C_R·(1/x₂ − 1/x₁), fine grinding), Kick's (n = 1, E = C_K·ln(x₁/x₂), coarse crushing), and
  Bond's (n = 1.5, W = W_i·(10/√P₈₀ − 10/√F₈₀), the mill-sizing standard)
- :mod:`~anvilate.analysis.power_cycles` — air-standard power-cycle efficiencies: the
  Otto (η = 1 − 1/r^(γ−1)), Diesel (with a cutoff ratio), and Brayton gas-turbine
  (η = 1 − 1/r_p^((γ−1)/γ)) ideal thermal efficiencies, the Carnot ceiling
  η = 1 − T_c/T_h no engine can beat, and the second-law efficiency η/η_Carnot
  that grades a real engine against it
- :mod:`~anvilate.analysis.isentropic_efficiency` — turbomachinery isentropic and polytropic
  efficiency: the compressor η_c = (T₂ₛ − T₁)/(T₂ₐ − T₁) and turbine η_t = (T₁ − T₂ₐ)/(T₁ − T₂ₛ)
  that bridge the reversible ideal to a real stage, the actual discharge temperature
  T₂ₐ = T₁ + (T₂ₛ − T₁)/η_c a real compressor reaches and its turbine mirror
  T₂ₐ = T₁ − η_t·(T₁ − T₂ₛ), the isentropic exhaust T₂ₛ = T₁·r^(−(γ−1)/γ) that mirror needs,
  and the polytropic (small-stage) efficiency
  with its isentropic conversion (η_c < η_p on compression, η_t > η_p on expansion)
- :mod:`~anvilate.analysis.flow_measurement` — differential-pressure flow metering: the
  orifice/venturi/nozzle discharge Q = C_d·A/√(1−β⁴)·√(2Δp/ρ), its pressure-drop sizing
  inverse, the pitot-tube point velocity √(2Δp/ρ), and its forward dynamic pressure ½ρV²; plus the
  ISO 5167-2 permanent (unrecovered) loss an orifice plate charges — the pumping bill left after
  the jet re-expands, which is what decides orifice against venturi
- :mod:`~anvilate.analysis.fluid_statics` — fluid statics: the hydrostatic pressure
  ρ·g·h, the resultant force on a submerged plane surface and its center-of-pressure
  depth, the Archimedes buoyant force on a submerged body, the metacentric height and
  righting moment that decide a floating body's stability, the stack-effect pressure that
  air buoyancy draws over a building or chimney height, the capillary rise of a liquid
  in a fine tube or pore, and the Weber number We = ρ·V²·L/σ that screens a droplet or jet
  for surface-tension breakup
- :mod:`~anvilate.analysis.naval_architecture` — displacement-hull naval architecture: the hull
  speed v = √(g·L/(2π)) (the ~1.34·√L_ft-knot ceiling), the Froude number Fr = v/√(g·L), and the
  block coefficient C_b = ∇/(L·B·T) that measures how full the underwater hull is, and the natural
  roll period T = 2π·k/√(g·GM) — the comfort criterion that usually binds before stability does
- :mod:`~anvilate.analysis.pipe_flow` — incompressible pipe hydraulics: the Reynolds
  number, the Darcy friction factor (laminar 64/Re and turbulent Swamee-Jain), the
  Darcy-Weisbach friction head loss and fitting minor losses, the pressure drop ρ·g·h a
  pump must overcome, the empirical Hazen-Williams head loss and flow capacity for
  water mains, the hydraulic diameter that carries the round-pipe relations over to a
  non-circular duct, the Joukowsky water-hammer surge pressure with its critical
  valve-closure time, the cavitation number σ = (p−p_v)/(½·ρ·V²) that screens a
  valve or orifice for cavitation, the laminar Hagen-Poiseuille flow Q = π·ΔP·r⁴/(8·μ·L)
  with its pressure- and radius-sizing inverses (microchannels, capillaries, viscometry), and the
  hydrodynamic (0.05·Re·D) and thermal (0.05·Re·Pr·D) entry lengths — with the ≈10·D turbulent
  estimate — that say where the fully-developed friction and heat-transfer correlations start, and
  the wall shear stress τ_w = f·ρ·V²/8 the same friction exerts on the pipe surface (the form
  erosion-corrosion and scour limits are written in)
- :mod:`~anvilate.analysis.packed_bed` — packed- and fluidized-bed flow: the Ergun pressure drop
  (viscous Kozeny-Carman plus inertial Burke-Plummer terms) through a bed of particles, the bed void
  fraction ε = 1 − ρ_bulk/ρ_p from the bulk and particle densities, and the minimum fluidization
  velocity U_mf = d_p²·(ρ_p−ρ)·g·ε³/(150·μ·(1−ε)) at which the bed lifts into a fluidized state,
  plus the specific surface area a_v = 6(1−ε)/d_p the Ergun constants are built on — the catalyst,
  adsorption, and transfer area that packing size trades against pressure drop
- :mod:`~anvilate.analysis.open_channel` — free-surface open-channel flow: the hydraulic
  radius, Manning's velocity and discharge V,Q = (1/n)·R^(2/3)·S^(1/2), the Froude number
  and rectangular critical depth that classify the flow as sub- or supercritical, the
  flow geometry of trapezoidal (canal) and partially-full circular (culvert) sections, the
  hydraulic jump (sequent depth and energy dissipated) below a spillway, the specific
  energy E = y + V²/2g with its critical-depth minimum, rectangular, V-notch, and
  broad-crested weir discharge for gauging channel flow and rating spillway sills, and
  the rational-method peak runoff Q = C·i·A that sets the drainage design flow
- :mod:`~anvilate.analysis.tank_flow` — tank draining: the Torricelli efflux velocity √(2gh)
  and the time to drain a tank between two levels through a bottom orifice
- :mod:`~anvilate.analysis.electrical` — electrical feeder sizing (for plant/industrial
  work): three-phase real and apparent power, the line current a load draws, the motor
  full-load current (input over efficiency) and its NEC 125% branch-circuit ampacity,
  the motor synchronous speed (120·f/p) and slip, the locked-rotor starting current
  from the NEMA code letter, conductor resistance ρ·L/A, the
  three-phase voltage drop along a feeder, the capacitor kVAR to
  correct a poor power factor, the transformer full-load and available fault current
  (the AIC rating downstream gear must interrupt), the ideal-transformer voltage/current/
  impedance transformation (V_s = V_p/n, I_s = I_p·n, Z_p = n²·Z_s), the transformer efficiency
  and copper/core-loss split with the √(P_fe/P_cu) load of peak efficiency and the voltage
  regulation (V_nl−V_fl)/V_fl, the Dwight earthing
  resistance of a driven ground rod and of rods in parallel, and the AC skin depth √(ρ/(π·f·μ))
- :mod:`~anvilate.analysis.electromagnetic_induction` — Faraday induction: the motional EMF = B·L·v
  of a moving conductor, the Faraday EMF = N·ΔΦ/Δt from a changing flux, and the self-induced
  back-EMF = L·ΔI/Δt that opposes a current change
- :mod:`~anvilate.analysis.reactive_circuit` — reactive components: the energy a
  capacitor (½·C·V²) and an inductor (½·L·I²) store, the RC/RL first-order time
  constants and the RC filter cutoff f_c = 1/(2π·R·C), the LC resonant frequency
  f₀ = 1/(2π·√(L·C)), and the parallel-plate capacitor — capacitance ε₀·ε_r·A/d, charge
  Q = C·V, and plate field E = V/d
- :mod:`~anvilate.analysis.diode` — semiconductor-diode (Shockley) behavior: the thermal voltage
  V_T = k·T/q, the ideal-diode current I = I_s·(e^(V/(n·V_T)) − 1), and the forward voltage at a
  target current V = n·V_T·ln(I/I_s + 1) — the operating point of a rectifier or LED
- :mod:`~anvilate.analysis.pn_junction` — pn-junction electrostatics (abrupt): the built-in
  potential V_bi = (kT/q)·ln(N_A·N_D/n_i²), the depletion width W = √(2ε·V_bi/q·(1/N_A+1/N_D)), and
  the junction capacitance ε/W per area (the varactor's tunable capacitance)
- :mod:`~anvilate.analysis.dc_circuit` — DC resistive basics: Ohm's law V = I·R, the resistive
  (Joule) power P = I²·R a resistor dissipates, and the parallel equivalent R = 1/Σ(1/Rᵢ)
- :mod:`~anvilate.analysis.dc_dc_converter` — switching-regulator transfer functions (ideal, CCM):
  the buck V_out = D·V_in (step-down), the boost V_out = V_in/(1−D) (step-up), and the buck-boost
  V_out = V_in·D/(1−D) (either), all set by the duty cycle D
- :mod:`~anvilate.analysis.dc_motor` — DC (permanent-magnet) motor constants: the back-EMF
  E = K_e·ω a spinning motor generates, the torque T = K_t·I current produces (K_e and K_t equal in
  SI), and the terminal voltage V = E + I·R_a a driver must supply
- :mod:`~anvilate.analysis.thermal_noise` — Johnson-Nyquist thermal noise: the noise voltage
  V = √(4·k·T·R·B), the available noise power k·T·B (the −174 dBm/Hz floor at 290 K), and the noise
  current √(4·k·T·B/R) — the electrical noise floor every amplifier and sensor sits on
- :mod:`~anvilate.analysis.op_amp` — ideal op-amp stages: the non-inverting gain 1 + Rf/Rg, the
  inverting gain −Rf/Rin, and the gain-bandwidth tradeoff f = GBW/|A| that caps a stage's bandwidth
  as its gain rises
- :mod:`~anvilate.analysis.diffusion` — Fickian mass transport: the steady flux J = D·ΔC/L through
  a barrier (Fick's first law), the penetration length x = √(D·t) a diffusion front reaches, and the
  time t = x²/D to diffuse a distance — the mass-transport analog of heat conduction — plus the
  Stokes-Einstein diffusivity D = k_B·T/(6πμr) that supplies the D every one of them consumes
- :mod:`~anvilate.analysis.diffraction` — wave diffraction: the Bragg reflection angle
  θ = arcsin(n·λ/2d) and its crystal-plane-spacing inverse d = n·λ/(2·sinθ) (X-ray diffraction), and
  the grating diffraction angle θ = arcsin(m·λ/D) that disperses a spectrum
- :mod:`~anvilate.analysis.thin_film` — anti-reflection coatings: the quarter-wave thickness
  t = λ/(4n) that cancels a reflection, the ideal coating index n = √(n_medium·n_substrate), and the
  wavelength λ = 4·n·t a given coating is tuned to
- :mod:`~anvilate.analysis.tolerance_stack` — assembly tolerance stackup: the worst-case sum
  T_wc = Σ|tᵢ| that is 100%-guaranteed and the statistical root-sum-square T_rss = √(Σtᵢ²) that
  is the realistic spread for independent, capable processes
- :mod:`~anvilate.analysis.fresnel` — surface reflection: the normal-incidence reflectance
  R = ((n1−n2)/(n1+n2))² (4% at an air-glass face), the two-surface slab transmittance (1−R)², and
  the Brewster polarizing angle arctan(n2/n1) — the bare reflection AR coatings fight — and the
  full oblique-incidence pair R_s and R_p, which split apart with angle (R_p vanishing exactly at
  Brewster) and are why polarized lenses cut glare
- :mod:`~anvilate.analysis.friction` — dry (Coulomb) friction: the friction force F = µ·N, the
  angle of repose θ = arctan(µ) a slope or stockpile stands at, and the force W·(sin θ + µ·cos θ)
  to drag a load up an incline
- :mod:`~anvilate.analysis.fuel_cell` — fuel-cell performance: the reversible voltage
  E_rev = −ΔG/(n·F), the thermodynamic (max) efficiency η = ΔG/ΔH, and the voltage efficiency
  η_V = V_cell/E_rev that grades a cell against its reversible potential
- :mod:`~anvilate.analysis.magnetics` — magnetic actuators and circuits: the solenoid field
  B = μ₀·n·I, the Maxwell magnetic pressure p = B²/(2·μ₀), the electromagnet holding force
  F = B²·A/(2·μ₀), and the magnetic circuit (Hopkinson's law) — MMF = N·I, reluctance
  R = l/(μ·A), and flux Φ = MMF/R
- :mod:`~anvilate.analysis.hall_effect` — Hall-effect sensing: the transverse Hall voltage
  V_H = I·B/(n·q·t) a field induces across a biased sample, the field a Hall sensor reports
  from it (B = V_H·n·q·t/I), and the semiconductor carrier density a Hall measurement reveals
  (n = I·B/(q·t·V_H))
- :mod:`~anvilate.analysis.hall_petch` — grain-size strengthening: the Hall-Petch yield strength
  σ_y = σ_0 + k·d^(−1/2) that grain refinement produces, and the grain size d = [k/(σ_y−σ_0)]²
  a target strength requires
- :mod:`~anvilate.analysis.energy_storage` — battery/UPS backup sizing: the bank
  capacity a load needs (C = P·t/(V·DoD·η)), a bank's usable energy, the runtime
  a given bank delivers, and the round-trip efficiency and the delivered energy
  it yields (E_out = E_stored·η)
- :mod:`~anvilate.analysis.embodied_carbon` — cradle-to-gate embodied carbon at screening
  grade: a mass-specific carbon factor carrying its EN 15978 module scope, source, dataset
  identity and uncertainty band; the material a machining yield throws away but still
  emitted; an itemised estimate that refuses to sum factors quoted over different module
  scopes and names the contribution carrying the most; and a scorecard against a carbon
  budget that reports NOT_EVALUATED rather than zero when a factor is missing
- :mod:`~anvilate.analysis.engineering_economics` — time value of money for economic screening: the
  present value F/(1+i)^n of a future amount, the future value P·(1+i)^n of a present one, the
  present and future value of a uniform payment series, the level loan payment (capital recovery),
  the simple payback period C/A, the net present value ΣCFₜ/(1+i)^t of a cash-flow stream, the
  benefit-cost ratio, straight-line depreciation (C−S)/n, and the discounted payback period
  n = −ln(1 − C·i/A)/ln(1+i) that the simple one's own docstring admits it is missing
- :mod:`~anvilate.analysis.exergy` — exergy (availability / Second-Law) analysis: the exergy of
  heat X_Q = Q·(1 − T₀/T) (its Carnot-weighted available-work content), the specific flow exergy
  ψ = Δh − T₀·Δs of a stream, and the Gouy-Stodola exergy destruction İ = T₀·Ṡ_gen — the lost work
  a First-Law energy balance can never show
- :mod:`~anvilate.analysis.battery_peukert` — Peukert discharge-rate derating: the runtime at a
  high current t = (C/I_r)·(I_r/I)^k, the capacity actually delivered C·(I_r/I)^(k−1), and the
  Peukert exponent fitted from two discharge tests — the fast-drain penalty energy_storage ignores
- :mod:`~anvilate.analysis.solar_cell` — photovoltaic cell I-V characterization: the fill factor
  FF = (V_mp·I_mp)/(V_oc·I_sc), the maximum power P_max = FF·V_oc·I_sc, and the conversion
  efficiency η = P_max/(G·A) — the cell-level metrics behind the array power of solar_pv — and the
  open-circuit voltage V_oc = (n·k·T/q)·ln(I_L/I₀ + 1) all three of them consume, logarithmic in
  light and falling with temperature
- :mod:`~anvilate.analysis.solar_geometry` — solar position geometry: the declination
  δ = 23.45°·sin(360·(284+n)/365) (Cooper), the solar-noon altitude α = 90° − |φ − δ|, and the
  atmospheric air mass AM = 1/sin(α) (the AM1.5 rating point) — the resource behind solar_pv; plus
  how LONG the sun is up beside how HIGH it gets — the sunset hour angle ω_s = arccos(−tanφ·tanδ)
  and the day length N = 2·ω_s/15 (exactly 12 h at every equinox; raises inside the polar circles)
- :mod:`~anvilate.analysis.solar_pv` — photovoltaic array sizing: a module's power
  (P = G·A·η), the daily energy an array yields (E = P·PSH·D), the array rating
  a daily load needs, the cell-temperature (NOCT) and its power derating
  (P = P_stc·[1 + γ·(T_cell − 25)]), and the IEC 61724 plant KPIs — the specific yield
  Y_f = E/P_rated (kWh/kWp) and the performance ratio PR = E/(P_rated·H) that grades a real
  plant against its potential — pairs with energy_storage for off-grid design
- :mod:`~anvilate.analysis.solar_thermal` — flat-plate collector performance: the
  instantaneous efficiency η = η₀ − a₁·ΔT/G − a₂·ΔT²/G from the collector test curve,
  the useful heat it delivers (Q = η·G·A), and the no-flow stagnation temperature
  (η → 0) that sets the loop's material and pressure-relief limits
- :mod:`~anvilate.analysis.wind_power` — wind-turbine power: the ½·ρ·V³ power density
  in the wind (cube law), the P = ½·ρ·A·V³·C_p a rotor delivers, the Betz limit
  16/27 ceiling on the power coefficient, the tip speed ratio λ = ω·R/V, and the
  capacity factor CF = E/(P·t), plus the power-law (Hellmann) wind shear V₂ = V₁·(h₂/h₁)^α that
  carries a met-mast measurement up to hub height — the input every formula above starts from
- :mod:`~anvilate.analysis.wing_aerodynamics` — finite-wing aerodynamics: the lift force
  L = ½·ρ·V²·S·C_L, the induced-drag coefficient C_Di = C_L²/(π·e·AR) that a lifting finite-span
  wing pays, the stall speed V = √(2·W/(ρ·S·C_L,max)) below which the wing cannot hold weight, the
  lift-to-drag (glide) ratio L/D = C_L/C_D with the still-air glide range R = (L/D)·h it gives, and
  the wing loading W/S that sizes the whole design
- :mod:`~anvilate.analysis.hydro_power` — hydro-turbine power: the net head a
  turbine sees after penstock loss (H_net = H_gross − h_loss), the P = ρ·g·Q·H·η
  a plant delivers (linear in flow and head), and the flow a target output needs
  (Q = P/(ρ·g·H·η)); plus tidal-barrage energy E = ½·ρ·g·A·h² per tide (scaling with the *square*
  of the tidal range) and its average power E/T — completes the renewable set with
  solar_pv/solar_thermal/wind_power; plus the turbine specific speed
  Ω_s = ω·√(P/ρ)/(g·H)^1.25 that picks Pelton, Francis, or Kaplan (a power-based group, distinct
  from the flow-based pump one)
- :mod:`~anvilate.analysis.anchorage` — anchor forces under a base moment: which bolt of a
  pattern goes into tension first and how much, from a declared lateral force at a height,
  the weight, the centre of gravity and the anchor positions. Rigid-base statics after
  Drake and Elkin's AISC Engineering Journal method, with the compression resultant at the
  leeward anchor row, shear shared equally and **no friction relied on**; it produces the
  demand a concrete or steel anchor capacity is checked against. Plus the sweep for the
  governing plan direction of a clause that says "in any direction", whose answer is
  across the pattern's short side and not, as it looks, the diagonal. Plus the other route
  to the same answer: a declared base frame's solved support reactions, each one an anchor's
  demand directly — which reproduces the rigid-base statics to the last digit and derives
  the centre of gravity and the lever from the declaration instead of being told them
- :mod:`~anvilate.analysis.nonstructural_seismic` — the seismic design force on a piece of
  equipment, by the edition that governs it. The 2022 form
  (Fp = 0.4·S_DS·I_p·W_p·(H_f/R_μ)·(C_AR/R_po)) read from the 2020 NEHRP Provisions, the
  text ASCE/SEI 7-22 adopted, with H_f's tenth-power height term and R_μ = (1.1R/Ω_0)^½
  floored at 1.3; and the 2016 form beside it, because both editions are in force
  jurisdiction by jurisdiction. Every tabulated coefficient arrives carrying the table it
  was read from, since the standard's component tables are copyrighted and none is bundled.
  Plus the concurrent vertical force no coefficient reduces, and §13.3.1.7's rule that a
  declared non-seismic case larger than Fp governs the strength
- :mod:`~anvilate.analysis.dowel_yield` — dowel-type timber connections by the yield limit
  equations (AWC TR12 Table 1-1, the generalized published form of the NDS equations): the six
  Johansen modes of a bolt, lag screw, nail or screw through wood, the unreduced 5% offset
  yield value of each and which one governs, with the two modes a double-shear connection
  cannot reach reported as not applicable rather than silently dropped; plus the dowel bearing
  strength from specific gravity and the Hankinson value at an angle to the grain
- :mod:`~anvilate.analysis.drag` — fluid-dynamic forces: the drag force ½·ρ·V²·C_d·A (wind
  load on a sign, current on a member), the terminal (settling) velocity where drag balances
  weight, the jet impact force ρ·Q·V·(1−cos θ) a stream delivers to a surface, and the
  low-Reynolds Stokes settling velocity and drag on a small sphere
- :mod:`~anvilate.analysis.coriolis` — rotating-frame / geophysical effects: the Coriolis
  acceleration a = 2·Ω·v on a moving body, the Coriolis parameter f = 2·Ω·sin(lat) that sets
  geophysical flow, and the Rossby number Ro = U/(f·L) that says whether rotation dominates
- :mod:`~anvilate.analysis.hvac_duct` — air-duct sizing: the ASHRAE circular equivalent
  diameter of a rectangular duct (equal friction), the fan total pressure Pt = Ps + Pv,
  and the fan shaft power P = Q·Δp/η
- :mod:`~anvilate.analysis.rectifier` — full-wave rectifier capacitor-input filter: the
  peak-to-peak ripple V_r = I/(2·f·C), the reservoir capacitor for a target ripple, the mean
  DC output V_dc ≈ V_peak − I/(4·f·C), and the ripple factor γ = 1/(4·√3·f·R·C)
- :mod:`~anvilate.analysis.refrigeration` — refrigeration and heat-pump cycle performance:
  the Carnot cooling and heating COP ceilings, the actual COP = Q/W, the
  second-law efficiency (COP over Carnot) that grades the machine itself, and the
  vapor-compression cycle from state enthalpies — the refrigeration effect q_L, the compressor
  work w_c, and the refrigerant mass flow ṁ = Q_L/q_L a cooling load circulates
- :mod:`~anvilate.analysis.psychrometrics` — moist-air properties for HVAC and drying: the
  Magnus saturation vapor pressure, the humidity ratio and relative humidity, the dew-point
  temperature, the moist-air enthalpy and cooling-coil load for capacity sizing, the
  sensible/latent split with the sensible heat ratio SHR = Q_s/(Q_s + Q_l), the
  adiabatic mixing of two air streams (mass-weighted temperature and humidity ratio),
  the cooling-coil bypass factor against its apparent dew point, and the direct
  evaporative-cooler saturation effectiveness toward the wet-bulb; plus the moist-air specific
  volume v = R_da·T·(1 + 1.608·W)/p that turns a volumetric air flow into the dry-air mass flow
  every load above is written in
- :mod:`~anvilate.analysis.cooling_tower` — cooling-tower performance against the
  wet-bulb floor: the range R = T_hot − T_cold it cools the water, the approach
  A = T_cold − T_wb that measures tower capability, and the effectiveness
  ε = R/(R + A) — the fraction of the available cooling achieved
- :mod:`~anvilate.analysis.conveyor` — belt-conveyor (bulk-material) sizing: the
  mass flow ṁ = ρ·A·v it carries, the belt speed a target throughput needs
  (v = ṁ/(ρ·A)), and the irreducible lift power P = ṁ·g·H to raise the material —
  distinct from the power-transmission belts of :mod:`~anvilate.analysis.belt`
- :mod:`~anvilate.analysis.bulk_solids` — granular handling: the Beverloo hopper discharge
  rate W = C·ρ·√g·(D − k·d)^2.5 and its orifice-sizing inverse, and the conical stockpile
  volume V = (π/3)·R³·tan φ
- :mod:`~anvilate.analysis.screw_conveyor` — screw-conveyor (auger) capacity: the volumetric
  throughput Q = (π/4)(D²−d²)·P·N·f swept by the flight, the mass rate ṁ = Q·ρ it feeds, and
  the screw speed a target capacity needs (N = Q/[(π/4)(D²−d²)·P·f])
- :mod:`~anvilate.analysis.pump` — pump sizing: the hydraulic power ρ·g·Q·H, the shaft
  power P/η the driver must supply, the dimensionless specific speed that picks the
  impeller type, the affinity laws that scale flow, head, and power (∝ N, N², N³)
  when the same pump runs at a new speed, the available NPSH and cavitation margin
  at the suction, and the API 610 minimum-flow screen — the temperature rise
  ΔT = g·H·(1−η)/(c_p·η) the pump's own inefficiency puts into the liquid (flow-independent,
  and it runs away toward shut-off)
- :mod:`~anvilate.analysis.turbomachinery` — impeller Euler head: the blade tip speed
  U = π·D·N, the outlet swirl velocity c_θ = U − c_m/tan β from the vane-angle velocity
  triangle (backward/radial/forward-curved), and the Euler head H = (U₂·c_θ2 − U₁·c_θ1)/g —
  the loss-free ceiling the delivered head of :mod:`~anvilate.analysis.pump` falls below, plus the
  Stanitz slip factor σ = 1 − 0.63π/Z that steps down from that ceiling for a finite blade count
- :mod:`~anvilate.analysis.ultrasonic_testing` — ultrasonic NDT geometry: the near-field length
  N = D²·f/(4·c) (test beyond it), the far-field beam divergence θ = arcsin(1.22·c/(f·D)), and
  the pulse-echo depth d = c·t/2 for thickness gauging and flaw sizing
- :mod:`~anvilate.analysis.vacuum_electronics` — vacuum electron emission: the Richardson-Dushman
  saturation current J = A·T²·exp(−W/kT), the Schottky field lowering ΔW = √(e³·E/(4π·ε₀)) of the
  work function, and the Child-Langmuir space-charge-limited current J = (4/9)·ε₀·√(2e/m)·V^{3/2}/d²
- :mod:`~anvilate.analysis.vacuum_system` — vacuum pump-down: the ideal pump-down time
  t = (V/S)·ln(P₁/P₂), the throughput Q = S·P (gas load) that sizes a pump against a leak, and the
  line that throttles them — molecular-flow tube conductance C = (π/12)·v̄·d³/L and the series
  effective speed S_eff = S·C/(S + C) the chamber actually sees
- :mod:`~anvilate.analysis.vapor_liquid_equilibrium` — ideal (Raoult's-law) VLE for distillation:
  the partial pressure p_i = x_i·P_i*, the relative volatility α = P_light*/P_heavy*, the binary
  equilibrium vapor composition y = α·x/(1 + (α−1)·x), and the Fenske minimum stages
  N_min = ln[(x_D/(1−x_D))·((1−x_B)/x_B)]/ln(α) at total reflux
- :mod:`~anvilate.analysis.slider_crank` — slider-crank (piston) exact
  displacement from top dead centre, slider velocity, slider acceleration, the
  connecting-rod obliquity side thrust on the piston, and the crank torque a piston
  force makes (T = F·dx/dθ)
- :mod:`~anvilate.analysis.scotch_yoke` — scotch-yoke pure simple-harmonic
  displacement, velocity, and acceleration (the infinite-rod slider-crank limit)
- :mod:`~anvilate.analysis.universal_joint` — Cardan (Hooke) universal-joint kinematics: the
  instantaneous speed ratio cosβ/(1−sin²β·cos²θ), the maximum ratio 1/cosβ, and the peak-to-peak
  speed fluctuation 1/cosβ − cosβ that a single joint's angle produces
- :mod:`~anvilate.analysis.fourbar` — four-bar linkage Grashof rotatability
  criterion, mechanism-type classification, and the transmission angle at a given
  input angle; plus the two numbers a crank-rocker is actually specified by — the
  rocker swing ψ between its toggle positions and the quick-return time ratio
  Q = (180°+α)/(180°−α) the advance angle α produces
- :mod:`~anvilate.analysis.brake` — band-brake torque, the tight-side tension a
  torque requires, the peak lining pressure, and the simple/differential lever
  force; short-shoe (block) brake lever statics; the self-energizing /
  self-locking distinction for both
- :mod:`~anvilate.analysis.building_loads` — ASCE 7 environmental design loads:
  the wind velocity pressure (0.613·Kz·Kzt·Kd·Ke·V²), the MWFRS surface design
  pressure it drives, and the components-and-cladding net pressure
  (p = qh·(GCp − GCpi)); the seismic response coefficient (Cs = SDS·Ie/R), its
  long-period cap (Cs_max = SD1·Ie/(T·R)) and the approximate fundamental period
  (Ta = Ct·hn^x) that sets it, the equivalent-lateral-force base shear V = Cs·W
  and its vertical distribution to
  each floor (Fx = V·wx·hx^k/Σwi·hi^k), the bounded diaphragm design force Fpx,
  the accidental torsional moment (Mta = Vx·0.05·L·Ax) and its amplification
  factor Ax, the Cd-amplified design story drift
  (Δ = Cd·δxe/Ie) and the allowable drift it is checked against, the P-delta
  stability coefficient (θ = Pₓ·Δ/(Vₓ·hsx·Cd)) and its stability ceiling, the
  combined seismic load effect E = ρ·Q_E ± 0.2·SDS·D fed to the combinations, the
  flat- and sloped-roof snow loads
  (pf = 0.7·Ce·Ct·Is·pg, ps = Cs·pf), the snow density and leeward drift height
  (hd = 0.416·lu^⅓·(pg+0.479)^¼ − 0.457) for a drift surcharge, the
  tributary-area live-load reduction
  (L = L0·(0.25 + 4.57/√(KLL·AT))), and the ponded-water rain load
  (R = 0.0098·(ds + dh))
- :mod:`~anvilate.analysis.curved_beam` — Winkler curved-beam bending
  (rectangular, trapezoidal, circular, and composite T/I/box/stepped sections):
  shifted neutral axis and the unequal inner/outer fibre stresses of hooks,
  clamps, and links; and the thin circular ring's diametral deflection, peak
  moment under opposing loads, and external-pressure buckling load
- :mod:`~anvilate.analysis.illumination` — lighting design: point-source
  inverse-square cosine illuminance, the lumen method (room illuminance and
  its luminaire-count inverse), the room cavity ratio that sets the coefficient
  of utilization, and installed lighting power density
- :mod:`~anvilate.analysis.photometry` — luminous efficacy: the lamp efficacy Φ_v/P (lm/W), the
  luminous flux P·efficacy a lamp emits, and the overall luminous efficiency efficacy/683 (fraction
  of the 555 nm ideal) — the source-side efficiency feeding the lumen method
- :mod:`~anvilate.analysis.optical_instruments` — visual-instrument angular magnification: the
  telescope M = f_o/f_e, the simple magnifier M = D/f (D the 250 mm near point), and the compound
  microscope M = (L/f_o)·(D/f_e) — distinct from the single-lens imaging of optics
- :mod:`~anvilate.analysis.optical_interference` — two-beam and single-slit optical interference:
  Young's double-slit fringe spacing Δy = λ·L/d and fringe angle arcsin(m·λ/d), the wavelength
  inverse λ = Δy·d/L, and the single-slit diffraction minimum arcsin(m·λ/a)
- :mod:`~anvilate.analysis.optics` — geometric optics for optomechanical design: the thin-lens
  image distance d_i = f·d_o/(d_o − f), the transverse magnification m = −d_i/d_o, the Rayleigh
  diffraction limit θ = 1.22·λ/D on resolving power, the lens speed side — the f-number
  N = f/D, the focused Airy spot d = 2.44·λ·N, the hyperfocal distance H = f²/(N·c), and the
  depth-of-field near and far limits H·s/(H ± s) it sets (far limit → ∞ at the hyperfocal distance);
  refraction — Snell's law, the total-internal-reflection critical angle, and fibre NA; and lens
  design — the lensmaker's f from (n−1)(1/R₁−1/R₂), the diopter power 1/f, and two thin lenses in
  contact combining as 1/f = 1/f₁ + 1/f₂
- :mod:`~anvilate.analysis.optomechanics` — a lens kept in focus across temperature: the
  diffraction-limited depth of focus ±2·λ·N², the thin-lens thermal focal shift
  f·(α_g − (dn/dT)/(n − 1))·ΔT, the housing's own growth α_h·L·ΔT, and the defocus between
  them judged against the depth of focus; Miles' random-vibration G_rms = √(π/2·f_n·Q·ASD),
  the axial retention preload m·a, stress birefringence K·σ·t, and a root-sum-square
  wavefront budget judged by the Maréchal Strehl ratio exp(−(2πσ/λ)²), and a sealed
  housing's internal dew point against its coldest surface at cold soak; and the line of
  sight — a mount's decenter m·a·g₀/k, the shift Δ/f it causes, a mirror's doubled tilt, and a
  tilted plate's offset t·[1 − cosθ/√(n² − sin²θ)] into boresight and focus;
  a thermal condition declared as a soak, gradient or transient, which a soak screen refuses
  or calls optimistic when it does not describe; and an internal gap against the
  displacement A·a₀·g₀/ω² a half-sine shock drives across it; and Bayar's athermal
  elastomer bond thickness (D/2)·(α_M − α_G)/(α_e − α_M); and an O-ring gland held to its
  squeeze, fill and stretch bands at both temperature extremes; and optical glass as a
  cited record whose expansion is refused outside the range its catalogue states it for;
  and the boresight between two paths, with common-mode motion named and left out; and the
  internal rise Q·R an enclosure's own dissipation drives, for thermal screens to consume;
  and a declared shock environment whose damped maximax response gives the equivalent
  static acceleration, Q required; and a design tool's prescription, typed and traced to the
  tool, whose missing inputs are reported rather than estimated; and a retained lens's
  preload at each temperature extreme, P₀ − k·(α_M − α_G)·t_E·ΔT; and the Hertz contact
  stress a retainer puts into the glass, held to an allowable stated as a fracture probability;
  and the pressure swing P_f·(T_h − T_c)/T_f a thermal cycle pumps across a sealed volume,
  the stress it bends into a window in each direction, and the wavefront error
  0.00889·(n − 1)·ΔP²·D⁶/(E²·t⁵) the bow leaves; and the mount shift Σk·δ/(k_m + Σk) the
  harnesses crossing a mount pull into it; a glass record read from a CC0
  refractiveindex.info page, its index from the stated nd or the page's own Sellmeier
  formula; a beam envelope D₀ + 2·z·tan θ emitted as a keepout, and each clear aperture's
  obscured share of it; with retention after cycling stated as verification-only, naming
  its test; and every coated and cemented surface held to its own
  temperature, humidity and irradiance ratings; and an outgassing census of every
  non-metallic in the sealed volume, the condensable fraction governing; and a cleanliness
  requirement against the room built in, by the ISO 14644-1 limit 10^N·(0.1/D)^2.08; and
  each adjustment's reach and holding, and its √(resolution² + hysteresis²) budget term
- :mod:`~anvilate.analysis.fiber_optics` — fiber chromatic dispersion: the pulse broadening
  Δτ = D·L·Δλ over a link, the dispersion-limited bit rate B = 1/(4·Δτ), and the reach
  L = 1/(4·B·D·Δλ) a target bit rate allows before dispersion compensation is needed
- :mod:`~anvilate.analysis.fire_protection` — fire-sprinkler hydraulics: the K-factor discharge
  Q = K·√P a head delivers at a residual pressure, and the pressure P = (Q/K)² a target flow needs
  at the most remote sprinkler
- :mod:`~anvilate.analysis.gaussian_beam` — Gaussian-beam (laser) propagation: the Rayleigh range
  z_R = π·w₀²/λ, the spreading radius w(z) = w₀·√(1 + (z/z_R)²), the diffraction divergence
  θ = λ/(π·w₀) and its waist inverse, and the focused spot w_f = λ·f/(π·w) a lens forms
- :mod:`~anvilate.analysis.photon` — photon (Planck) quanta: the photon energy E = h·c/λ, the
  wavelength matching an energy λ = h·c/E (e.g. a semiconductor band gap), and the photon flux
  Φ = P·λ/(h·c) a beam of a given optical power delivers — for detectors, solar cells, and LEDs
- :mod:`~anvilate.analysis.photodetector` — photodiode / optical-receiver detection: the
  responsivity R = η·q·λ/(h·c) (amps per watt of light), the photocurrent I = R·P_opt it delivers,
  and the fundamental shot-noise current i_n = √(2·q·I·B) that floors a receiver's signal-to-noise,
  plus the noise-equivalent power NEP = i_n/R those two imply — the sensitivity floor where a link
  budget stops
- :mod:`~anvilate.analysis.radiation_pressure` — light momentum and radiation pressure: the photon
  momentum p = h/λ, the radiation pressure P = (1+R)·I/c on a surface of reflectivity R, and the
  radiation force (1+R)·I·A/c that drives a solar sail
- :mod:`~anvilate.analysis.spectroscopy` — Beer-Lambert absorption: the absorbance A = ε·c·l, the
  transmittance T = 10^(−A) a sample passes, and the concentration a measured absorbance implies
  c = A/(ε·l) — the working equation of UV-Vis colorimetry
- :mod:`~anvilate.analysis.quantum` — photoelectric, matter-wave, and uncertainty quanta: the
  photoelectron energy KE = h·f − φ, the threshold frequency f0 = φ/h, the de Broglie wavelength
  λ = h/(m·v), and the Heisenberg minima Δp = ℏ/(2·Δx), Δx = ℏ/(2·Δp), and ΔE = ℏ/(2·Δt)
- :mod:`~anvilate.analysis.relativity` — special relativity: the Lorentz factor γ = 1/√(1−(v/c)²),
  the time dilation t = γ·t0 of a moving clock (GPS, muons), the relativistic kinetic energy
  (γ−1)·m·c², the length contraction L0/γ, the relativistic momentum γ·m·v, and the relativistic
  Doppler shift f0·√((1±β)/(1∓β)) (redshift/blueshift)
- :mod:`~anvilate.analysis.reliability` — Weibull reliability: the survival R(t) = exp(−(t/η)^β),
  the hazard rate h(t) = (β/η)·(t/η)^(β−1) (infant-mortality/constant/wear-out as β ≷ 1), the
  mean time to failure η·Γ(1+1/β), the steady-state availability A = MTBF/(MTBF+MTTR), and the
  series (Π R_i) and parallel (1 − Π(1−R_i)) system-reliability composition rules, and the design
  inverse t = η·(−ln R)^(1/β) that turns a target reliability into a B10-style life
- :mod:`~anvilate.analysis.radar` — radar Doppler and range equation: the two-way Doppler shift
  f_d = 2·v·f0/c and the speed-gun inverse, the maximum unambiguous velocity PRF·c/(4·f0) and range
  c/(2·PRF), and the range equation — echo power P_t·G²·λ²·σ/((4π)³·R⁴) and detection range R_max
- :mod:`~anvilate.analysis.impact` — drop / suddenly-applied shock-load
  amplification factor and the horizontal (kinetic-energy) impact force
  (energy method)
- :mod:`~anvilate.analysis.projectile` — drag-free launch trajectory (conveyor discharge,
  jet/spray throw, safe fragment distance): the range R = v²·sin(2θ)/g, the peak height
  H = v²·sin²θ/(2g), and the time of flight t = 2·v·sin θ/g
- :mod:`~anvilate.analysis.process_capability` — SPC process capability: the potential index
  Cp = (USL−LSL)/(6σ), the centering-adjusted Cpk = min(USL−µ, µ−LSL)/(3σ), and the expected defect
  rate 10⁶·Φ(−3·Cpk) ppm a normal process yields
- :mod:`~anvilate.analysis.measurement_uncertainty` — ISO GUM measurement uncertainty: the Type A
  standard uncertainty of a mean u = s/√n, the combined standard uncertainty u_c = √(Σuᵢ²) from
  independent contributions, and the expanded uncertainty U = k·u_c reported at a coverage factor
- :mod:`~anvilate.analysis.membrane` — reverse-osmosis membrane transport (solution-diffusion): the
  water flux J_w = A·(ΔP − Δπ), the salt flux J_s = B·ΔC, the permeate concentration C_p = J_s/J_w
  the two of them imply, and the salt rejection R = 1 − C_p/C_f that grades it
- :mod:`~anvilate.analysis.flywheel` — flywheel energy fluctuation, coefficient
  of fluctuation, the inertia a speed-smoothing target requires and the thin-rim
  mass that inertia needs, the rotating
  thin-rim hoop (bursting) stress, burst speed, and radial growth, the solid
  spinning disc's peak centre stress and its full radial/tangential stress
  distribution at any radius, and the annular (bored) disc's bore stress and full
  radial/tangential distribution
- :mod:`~anvilate.analysis.governor` — centrifugal (flyball) governor: the Watt height h = g/ω²
  that sets an engine speed, the running speed ω = √(g/h) a measured height implies, and the Porter
  height h = (g/ω²)·(m+M)/m that a central load raises
- :mod:`~anvilate.analysis.gear` — spur-gear transmitted/radial/normal tooth loads,
  bevel-gear radial/axial (thrust) resolution about the pitch cone, helical-gear
  axial thrust, radial load, and virtual tooth number, pitch-line
  velocity, Barth dynamic factor, Lewis tooth-root bending and the module a bending
  allowable requires, Hertzian surface
  contact stress, the mesh contact ratio, the minimum teeth to avoid undercut,
  the involute function and its Newton inverse, base tangent length (span
  measurement), the arc tooth thickness at any radius (top-land pointed-tooth check),
  the pitch, outside, and root diameters, the standard centre distance and the
  module a fixed centre requires,
  and the operating pressure angle and profile-shift sum for a non-standard centre,
  and train kinematics (signed compound-train value, reverted coaxial constraint,
  planetary Willis-equation speeds and ideal torque split, whole-tooth planet and
  assembly checks), and the vibration-diagnostic mesh frequency GMF = N·f_r and
  tooth-repeat (hunting) frequency GMF/lcm(N_p, N_g)
- :mod:`~anvilate.analysis.fastener` — bolt torque-tension, bearing, shear, the
  ISO 898 tensile stress area / axial stress, the proof load and recommended
  preload, thread-stripping engagement, and
  preloaded-joint load sharing (bolt and member stiffness, stiffness constant,
  bolt/member load, separation), the peak fastener force in an
  eccentrically-loaded shear group (AISC elastic method), and the AISC 360
  connection strengths — bolt shear (§J3.6), bearing/tear-out (§J3.10),
  slip-critical resistance (§J3.8), and block-shear rupture (§J4.3) — with the
  tension-member effective-net-area pieces (the §B4.3b staggered-hole net width
  and the §D3 shear-lag factor)
- :mod:`~anvilate.analysis.keys` — shaft-key shear and bearing stress, the key
  length a torque requires, and the torque a straight spline transmits
- :mod:`~anvilate.analysis.o_ring` — O-ring gland design geometry: the squeeze,
  gland-fill, and stretch fractions a groove must keep in band to seal without
  extruding or over-straining the ring
- :mod:`~anvilate.analysis.linear_regulator` — linear voltage-regulator thermal screen:
  the pass-element dissipation P = (V_in − V_out)·I_load + V_in·I_q and the efficiency
  η = V_out·I_load/(V_in·(I_load + I_q)), capped at V_out/V_in
- :mod:`~anvilate.analysis.living_hinge` — moulded living-hinge fold strain
  ε = θ·t/(2·L) and the minimum web length a permissible flexural strain requires
- :mod:`~anvilate.analysis.load_combinations` — the governing ASCE 7 factored load
  combination (§2.3 LRFD strength and §2.4 ASD) from the dead, live, roof/snow/rain,
  wind, and seismic load effects — dimension-general (force, moment, or stress)
- :mod:`~anvilate.analysis.weld` — fillet-weld throat shear, the weld leg a
  load requires, the peak throat stress of an eccentrically-loaded weld group
  (AISC elastic method), and the AISC 360 fillet-weld design strengths — the base
  §J2.4 weld-metal strength, the directional (sin θ) increase, and the companion
  §J4.2 base-metal shear rupture
- :mod:`~anvilate.analysis.welding_heat` — arc-welding process heat input: the arc
  power P = U·I, the heat input Q = η·U·I/v per unit length that sets the cooling
  rate and HAZ, and the travel speed a target heat input needs (v = η·U·I/Q)
- :mod:`~anvilate.analysis.rivet` — riveted-joint tearing/shearing/crushing
  strength, governing mode, and efficiency
- :mod:`~anvilate.analysis.rigging` — multi-leg sling lifting statics: the
  sling-angle tension multiplier 1/sin θ, each leg's tension, and the inward
  horizontal force at the pick points (the eyebolt/lifting-beam side load); plus
  the block-and-tackle actual mechanical advantage with per-sheave friction and
  the lead-line (winch) tension it implies
- :mod:`~anvilate.analysis.servo` — servo drivetrain sizing: the load inertia
  reflected through a gear ratio (J/i²), the vendor inertia-ratio screen, the
  motor torque an acceleration demands, the inertia-matching optimal ratio, the
  thermal RMS torque of a repeating duty cycle, and the peak velocity and
  acceleration a trapezoidal point-to-point move profile demands
- :mod:`~anvilate.analysis.winch` — winch-drum spooling geometry: the working
  radius and line pull at each rope layer (a fuller drum pulls less) and the
  tight-wound rope length a drum stores
- :mod:`~anvilate.analysis.wire_rope` — wire rope over a sheave: the wire bending
  stress E_r·d_w/D, the minimum sheave a bending allowable permits, the equivalent
  bending load folded into the rope's strength margin, and the rope-on-sheave
  bearing pressure 2F/(d·D)
- :mod:`~anvilate.analysis.spring` — helical-spring shear (Wahl), rate, active
  coils for a rate, solid (fully-compressed) length, stored
  energy, series/parallel combination, lateral (column) buckling, leaf-spring
  stress and rate, the helical torsion spring's angular rate and inner-fibre
  bending stress, the Belleville (disc) washer's Almen-Laszlo load-deflection
  curve and flat load, and the flat spiral (clock) spring's rate and stress
- :mod:`~anvilate.analysis.thermal` — thermal growth, constrained thermal
  stress, thermal-shock (quench) surface stress, the thermal-buckling ("sun kink")
  temperature rise of a held bar, the triaxial (fully-constrained) thermal stress,
  the through-wall linear-gradient bending stress of a restrained wall,
  shrink-fit assembly temperature, CTE-mismatch (differential) joint stress, and the
  Timoshenko bimetallic-strip curvature and cantilever tip deflection; plus
  heat-transfer screening — conduction/convection/spreading thermal resistances and
  their series/parallel network, the temperature rise Q·R and its junction-margin
  scorecard, straight-fin efficiency with its effectiveness ε_fin = η·A_f/A_c go/no-go metric and
  single-fin resistance 1/(η·h·A_f), the fin-array count a target resistance
  needs, and the flat-plate forced (laminar and turbulent) and vertical-plate natural
  convection coefficients with their validity ranges; plus heat-exchanger sizing — the LMTD,
  duty Q = U·A·ΔT_lm and its area/NTU inverses, the effectiveness-NTU relations, and now the
  overall coefficient U = 1/(1/h_i + R″_f,i + t/k + R″_f,o + 1/h_o) built from the film, wall, and
  fouling resistances, with the fouling factor and cleanliness factor a drop in U implies; plus
  radiation exchange — the two-surface gray-body network, the Hottel crossed-strings view factor,
  the view-factor reciprocity relation, and the 1/(N+1) radiation-shield reduction factor
- :mod:`~anvilate.analysis.condensation` — Nusselt filmwise condensation (phase-change
  heat transfer): the vertical-plate coefficient h = 0.943·[…/(μ·ΔT·L)]^¼ and the
  horizontal-tube form (0.729/D), the condensate rate ṁ = h·A·ΔT/h_fg they drive, and the
  Rohsenow film-subcooling correction h_fg' = h_fg·(1 + 0.68·Ja) to feed back into them
- :mod:`~anvilate.analysis.boiling` — nucleate boiling: the Rohsenow flux
  q″ = μ_l·h_fg·√(g·Δρ/σ)·[c_pl·ΔT_e/(C_sf·h_fg·Pr^n)]³, its ΔT_e inverse, and Zuber's
  critical-heat-flux burnout limit q″_max = 0.149·h_fg·√ρ_v·[σ·g·Δρ]^¼; plus the film-boiling
  regime past burnout — the Zuber-Berenson minimum flux 0.09·ρ_v·h_fg·[g·σ·Δρ/(ρ_l+ρ_v)²]^¼ at which
  the vapor blanket collapses (the Leidenfrost point), and the Bromley coefficient
  h = 0.62·[k_v³·ρ_v·Δρ·g·h′_fg/(μ_v·D·ΔT_e)]^¼ across the blanket on a horizontal cylinder
- :mod:`~anvilate.analysis.boundary_layer` — laminar flat-plate (Blasius) boundary layer: the
  thickness δ = 5·x/√Re_x, the local skin-friction coefficient C_f = 0.664/√Re_x, and the average
  plate drag coefficient C_D = 1.328/√Re_L (all for Re below the ~5e5 laminar-turbulent transition);
  plus the 1/7-power-law turbulent counterparts past transition — δ = 0.37·x/Re_x^(1/5),
  C_f = 0.0592/Re_x^(1/5), and C_D = 0.074/Re_L^(1/5) — the regime real plates and hulls run in;
  plus the integral thicknesses the conservation laws are actually written in, the displacement
  δ* = 1.721·x/√Re_x (the effective area a duct loses) and the momentum θ = 0.664·x/√Re_x (drag is
  ρU²θ), with their ratio the shape factor H = δ*/θ that warns of separation
- :mod:`~anvilate.analysis.thermoelectric` — solid-state Peltier/Seebeck devices: the
  Seebeck voltage V = α·ΔT, the net cooling Q_c = α·I·T_c − ½·I²·R − K·ΔT, and the
  single-stage cooling limit ΔT_max = ½·(α²/(R·K))·T_c², the Peltier COP ceiling, and — running the
  same module backwards as a generator — the efficiency limit η_C·(M−1)/(M+T_c/T_h), about a fifth
  of Carnot at ZT ≈ 1
- :mod:`~anvilate.analysis.strain_gauge` — strain-gauge instrumentation: the strain from a
  gauge's fractional resistance change ε = (ΔR/R)/GF, the Wheatstone-bridge output ratio
  V_o/V_ex = n·GF·ε/4 (n = 1/2/4 for quarter/half/full bridge), and the inverse that turns a
  bridge reading back into strain (and, via E, the stress the part carries)
- :mod:`~anvilate.analysis.temperature_sensor` — resistance temperature sensors: the platinum RTD
  R = R₀·[1 + α·(T − T₀)] with its temperature inverse (a Pt100's near-linear reading), and the NTC
  thermistor R = R₀·exp[β·(1/T − 1/T₀)] (the exponential β-parameter model) with the
  β = ln(R₁/R₂)/(1/T₁ − 1/T₂) fit that recovers it from two datasheet calibration points
- :mod:`~anvilate.analysis.piezoelectric` — piezoelectric transducers: the charge a force
  generates Q = d33·F (direct effect — sensors, harvesters), the open-circuit voltage a stress
  produces V = g33·σ·t, and the force behind a measured charge F = Q/d33 (piezo load-washer readout)
- :mod:`~anvilate.analysis.radioactivity` — radioactive decay: the decay constant λ = ln2/T½ a
  half-life fixes, the activity remaining after a time A = A0·2^(−t/T½), and the storage time to
  decay to a target activity t = T½·log2(A0/A); plus the specific activity a = ln2·N_A/(T½·M) of a
  pure nuclide — where the A0 the others consume comes from, and why a short half-life makes a
  speck of material fierce (Co-60 ≈ 1131 Ci/g)
- :mod:`~anvilate.analysis.radiation_shielding` — gamma/x-ray shielding (narrow-beam Beer-Lambert):
  the transmitted fraction T = e^(−μ·x), the half-value layer HVL = ln2/μ that halves the beam, and
  the shield thickness for a target transmission x = −ln(T)/μ
- :mod:`~anvilate.analysis.mass_energy` — mass-energy equivalence: the rest energy E = m·c² (≈90 TJ
  per gram, the nuclear-yield accounting), its mass-from-energy inverse m = E/c², and the binding
  energy per nucleon B/A (peaks near iron — fusion and fission both release energy toward it)
- :mod:`~anvilate.analysis.mass_transfer` — convective mass transfer and the heat-mass-momentum
  analogy: the Schmidt number Sc = ν/D_AB (the Prandtl twin), the Sherwood number Sh = k_c·L/D_AB
  (the Nusselt twin), the Lewis number Le = α/D_AB = Sc/Pr behind the air-water wet-bulb
  coincidence, the Stanton number St = Nu/(Re·Pr) and Colburn j-factor j_H = St·Pr^(2/3), and the
  Chilton-Colburn recovery of k_c = h/(ρ·c_p·Le^(2/3)) from a heat-transfer coefficient
- :mod:`~anvilate.analysis.compton` — Compton scattering: the wavelength shift Δλ = λ_C·(1−cos θ)
  (λ_C = 2.426 pm, angle-only), the scattered photon wavelength λ + Δλ, and the recoil electron
  energy h·c·(1/λ − 1/λ′) — the dominant medium-energy gamma interaction
- :mod:`~anvilate.analysis.dynamics` — modal screens: SDOF and Rayleigh
  estimates, the mass-on-beam frequencies (cantilever tip, simply-supported and
  fixed-fixed central, with the Rayleigh beam-mass correction), the Dunkerley
  multi-mass combination, distributed-mass beam
  fundamentals, taut-string/cable transverse modes, disc-on-shaft and two-rotor
  drivetrain torsional modes,
  and damped-vibration measures (damped frequency, the second-order step-response
  percent overshoot / settling time / peak time, log decrement, quality factor,
  critical damping coefficient, isolator transmissibility and its design inverse
  (the mount natural frequency and static deflection a target isolation needs),
  forced-response dynamic
  magnification and phase, and the base-excitation seismic-instrument response);
  the Design Guide 11 walking-vibration acceleration ratio a floor is judged by;
  simple and physical (rigid-body) pendulum periods; the solid-disc and annular
  (hollow-cylinder) polar mass moments of inertia; the rotating-unbalance
  centrifugal force, the counterweight that balances it, and the ISO 1940
  balance-grade permissible eccentricity;
  and the Den Hartog tuned-mass-damper optimal tuning
- :mod:`~anvilate.analysis.elastic_constants` — isotropic elastic-constant conversions: the bulk
  modulus K = E/(3(1−2ν)), the shear modulus G = E/(2(1+ν)), the Lamé first parameter
  λ = Eν/((1+ν)(1−2ν)), and Young's modulus from bulk and shear E = 9KG/(3K+G) — the constants an
  FEA solver or the wave-speed relations need
- :mod:`~anvilate.analysis.elastic_waves` — elastic wave speeds in solids: the thin-bar longitudinal
  speed √(E/ρ), the shear (transverse) speed √(G/ρ), and the bulk P-wave speed √((K+4G/3)/ρ) — the
  velocities behind ultrasonic NDT and P/S-wave seismology
- :mod:`~anvilate.analysis.gyroscope` — rigid-rotor gyroscopic effects: the spin angular
  momentum L = I·ω, the precession rate Ω = M/(I·ω) an applied moment produces, and the
  reaction couple M = I·ω·Ω a forced precession puts on the bearings
- :mod:`~anvilate.analysis.stress` — von Mises and octahedral-shear combination,
  the plane principal stresses and their orientation angle, the maximum shear,
  Tresca, combined axial+bending, and the Inglis elliptical-hole
  stress-concentration factor
- :mod:`~anvilate.analysis.fracture` — linear-elastic fracture mechanics: mode-I
  stress-intensity factor, the critical crack length for fast fracture, the
  Paris-Erdogan fatigue crack-growth rate and integrated propagation life, the
  Irwin crack-tip plastic-zone size, and the ASTM E399 plane-strain thickness a
  valid K_IC requires
- :mod:`~anvilate.analysis.fatigue` — Goodman, Soderberg, and Gerber fatigue,
  the max/min → amplitude/mean cyclic-stress converter, the Goodman and
  Smith-Watson-Topper equivalent reversed stresses, the fatigue notch factor
  (with the Neuber and Peterson notch sensitivities that feed it),
  the steel endurance-limit estimate with its Marin correction to the real
  part, the Basquin S-N finite-life law,
  Palmgren-Miner cumulative damage over a load spectrum, and the EN 1993-1-9 weld
  detail-category fatigue curve (endurance and allowable-range, the thickness
  size-effect, and a spectrum scorecard that will not pass without a chosen category)
- :mod:`~anvilate.analysis.gasket` — bolted-flange gasket bolt loads (ASME VIII
  Appendix 2): the gasket seating load (π·b·G·y), the operating load (hydrostatic
  end force plus the m-factor residual gasket reaction), and the governing (larger)
  bolt load a flange is sized for
- :mod:`~anvilate.analysis.sheetmetal` — sheet-metal bending flat-pattern geometry:
  the neutral-axis radius and bend allowance (K-factor), the outside setback and
  bend deduction, the developed blank length of a multi-bend strip, the minimum
  bend radius a material's ductility allows, the air (V-die) bending force, and the
  shear-cutting / round-hole punching force and the stripping force to clear the punch,
  the deep-drawing cup blank diameter, draw ratio, and drawing force, and the elastic
  springback of a bend — the factor K_s = R_i/R_f, the sprung radius, and the sprung
  angle a press brake must overbend to beat
- :mod:`~anvilate.analysis.machining` — metal-cutting parameters: the surface cutting
  speed V = π·D·N and its spindle-speed inverse N = V/(π·D), the material removal rate
  MRR = V·f·d, the Taylor tool life T = (C/V)^(1/n) that trades speed for edge life, and the
  theoretical turned-surface roughness Ra ≈ f²/(32·r) and peak-to-valley Rt ≈ f²/(8·r) with the
  feed f = √(32·r·Ra) that meets a finish target, and the spindle power P = k_s·MRR the cut
  actually demands
- :mod:`~anvilate.analysis.casting` — metal-casting solidification: the casting modulus
  M = V/A that governs freezing, Chvorinov's solidification time t = B·M², and the
  riser modulus M_r ≈ 1.2·M that makes the riser freeze last and take the shrinkage
- :mod:`~anvilate.analysis.centrifugal_casting` — casting in a spinning mold: the G-factor
  G = ω²·r/g that sets quality, the spin speed ω = √(G·g/r) to reach it, and the
  metallostatic wall pressure p = ½·ρ·ω²·(r_o² − r_i²) that packs the outer skin
- :mod:`~anvilate.analysis.centrifuge` — centrifugal separation: the Stokes sedimentation
  velocity in a centrifugal field v = d²·Δρ·ω²·r/(18·μ), and the settling time for a particle
  to reach the wall t = 18·μ·ln(r_o/r_i)/(ω²·d²·Δρ) — the radius-integrated tubular/decanter
  sizing relation (the field itself is the G-factor of
  :mod:`~anvilate.analysis.centrifugal_casting`)
- :mod:`~anvilate.analysis.casting_gating` — gating-system flow: the mold fill time
  t = V/(C_d·A·√(2gh)), the choke area A = V/(C_d·t·√(2gh)) for a target time, and the
  anti-aspiration sprue taper A_top/A_bottom = √(h_bottom/h_top)
- :mod:`~anvilate.analysis.forging` — open-die (bulk-deformation) forging: the true
  strain ε = ln(h₀/h₁) of an upset, the Hollomon flow stress σ = K·εⁿ that work-
  hardening sets, and the press load F = σ·π·r²·(1 + 2μr/(3h)) with its friction hill
- :mod:`~anvilate.analysis.rolling` — flat rolling: the maximum draft Δh_max = μ²·R
  the rolls can bite, the roll-strip contact length L = √(R·Δh), and the roll
  separating force F = Y_avg·w·L the mill stand must carry
- :mod:`~anvilate.analysis.rotor_momentum` — rotor hover (actuator-disk momentum theory): the
  induced downwash v_h = √(T/(2·ρ·A)), the ideal hover power P = T^{3/2}/√(2·ρ·A), and the figure
  of merit FM = P_ideal/P_actual that rates a real rotor's hover efficiency
- :mod:`~anvilate.analysis.extrusion` — direct extrusion: the extrusion ratio
  R = A₀/A_f, the ram pressure p = Y_avg·ln(R)/η (ideal work over a deformation
  efficiency), and the ram force F = p·A₀ that sizes the press
- :mod:`~anvilate.analysis.wire_drawing` — wire/rod drawing: the draw stress
  σ_d = Y·ln(A₀/A_f)·(1 + μ/tan α), the draw force F = σ_d·A_f, and the maximum
  area reduction per pass r_max = 1 − exp(−1/(1 + μ/tan α)) before the wire snaps
- :mod:`~anvilate.analysis.shear_spinning` — metal spinning by the sine law: the spun wall
  t_f = t₀·sin α, the thickness reduction r = 1 − sin α, and the cone half-angle a target
  wall needs α = arcsin(t_f/t₀) — steep cones exceed one-pass spinnability
- :mod:`~anvilate.analysis.grinding` — surface-grinding process signature: the specific
  removal rate Q′_w = a_e·v_w, the equivalent chip thickness h_eq = Q′_w/v_s that tracks
  grain force and burn, and the specific energy u = P/(b·Q′_w) that sets the surface heat
- :mod:`~anvilate.analysis.broaching` — broaching in a single stroke: the teeth in cut
  n = ⌊L/p⌋, the cutting force F = k_s·n·w·t, and the pull-broach tensile capacity
  F_max = σ_allow·A_root that caps the load before the bar snaps
- :mod:`~anvilate.analysis.drilling` — twist drilling sized on torque: the removal rate
  MRR = (π/4)·d²·f·N, the spindle torque M = u·f·d²/8, and the feed a torque limit allows
  f_max = 8·M_limit/(u·d²) before the drill stalls
- :mod:`~anvilate.analysis.ecm` — electrochemical machining by Faraday dissolution: the
  removal rate Q = I·EW/(ρ·F), the feed rate f = J·EW/(ρ·F), and the self-regulating gap
  g = κ·U·EW/(ρ·F·f) that shorts out if the feed is pushed too fast
- :mod:`~anvilate.analysis.laser_cutting` — laser cutting as a power balance: the specific
  removal energy e_m = c·ΔT + L_f, the cutting speed v = η·P/(ρ·t·w·e_m), and the greatest
  thickness a laser can sever t_max = η·P/(ρ·v·w·e_m)
- :mod:`~anvilate.analysis.level_turn` — steady coordinated level-turn flight mechanics: the load
  factor n = 1/cos φ a bank imposes (and its inverse), the turn radius R = V²/(g·tan φ) and rate
  ω = g·tan φ/V, the accelerated stall speed V_s·√n, and the bank a target turn rate needs
- :mod:`~anvilate.analysis.edm` — electrical discharge machining by spark erosion: the
  discharge energy per pulse E = U·I·t_on, the duty factor τ = t_on/(t_on + t_off), and the
  removal rate MRR = k·I·τ — the roughing-versus-finishing trade made numerical
- :mod:`~anvilate.analysis.shot_peening` — shot-peening coverage by Avrami statistics: the
  coverage rate λ = (π·d²/4)·φ, the coverage C = 1 − exp(−λ·t), and the exposure a target
  coverage needs t = −ln(1 − C)/λ (100% unreachable, so 98% is "full coverage")
- :mod:`~anvilate.analysis.electroplating` — electroplating by Faraday deposition: the mass
  plated m = EW·I·t·η/F, the coating thickness δ = EW·I·t·η/(F·ρ·A), and the run time a
  target thickness needs t = δ·F·ρ·A/(EW·I·η) — the deposition mirror of ecm/corrosion
- :mod:`~anvilate.analysis.electrostatics` — Coulomb electrostatics: the force k·q₁·q₂/r² between
  point charges, the field E = k·q/r² a charge sets up, and the potential V = k·q/r — the
  charge-based mirror of gravitation
- :mod:`~anvilate.analysis.resistance_welding` — resistance spot welding by Joule heating:
  the heat Q = I²·R·t, the current a schedule needs I = √(Q/(R·t)), and the nugget melting
  energy E = ρ·V·(c·ΔT + L_f) whose ratio to Q is the low thermal efficiency
- :mod:`~anvilate.analysis.snapfit` — constant-section cantilever snap-fit design by
  strain: the permissible deflection a material allowable permits, the peak root strain
  a required undercut imposes, the finger deflection (spring) force, and the mating
  (assembly) force over the lead-in ramp — and that strain screened against a declared
  permissible-strain record at the service temperature, never interpolated between the
  temperatures the datasheet prints
- :mod:`~anvilate.analysis.injection_molding` — injection-moulding process: the clamp
  force F = A·p a mould needs (and the inverse max projected area a machine's tonnage
  allows), and the cooling time t = (s²/π²α)·ln[…] that dominates the cycle (goes as
  wall thickness squared) — the process side of snapfit/living_hinge part design
- :mod:`~anvilate.analysis.thermoforming` — vacuum-forming by conservation of volume: the
  areal draw ratio S = A_part/A_sheet, the average wall t_avg = t_sheet/S it thins to, and
  the starting sheet gauge t_sheet = t_min·S a target wall needs
- :mod:`~anvilate.analysis.nds_timber` — the NDS wood adjusted design value
  F' = F·∏Cᵢ (the reference value times its visible factor chain, with the Table
  2.3.2 load-duration factor), the bending scorecard (not evaluated without a
  reference value), the column stability factor C_P (Ylinen) and its Euler buckling
  stress, and the §3.9.2 combined bending + axial interaction
- :mod:`~anvilate.analysis.cold_formed_steel` — the AISI S100 effective-width method
  (Winter): the plate slenderness λ that decides whether a thin compression element is
  fully effective, and the reduced effective width above the limit
- :mod:`~anvilate.analysis.lifting_device` — ASME BTH-1 below-the-hook lifting
  devices: the Design Category that sets the design factor N_d (2.00 vs 3.00 — a 50%
  difference in every allowable), the Service Class that decides whether a fatigue
  analysis is required at all, the §3-2/§3-3 allowable stresses, and screens that
  report a Class 1+ device with no cycle data as NOT_EVALUATED rather than passing it
- :mod:`~anvilate.analysis.aluminum` — Aluminum Design Manual member checks: the
  unified straight-line/Euler buckling stress from the alloy-temper's buckling
  constants (column, beam, or local buckling), the tension stress F = min(F_ty,
  F_tu/k_t), and the ADM 2020 screens — the §B.4 buckling constants computed from the
  alloy's own F_cy and E, local buckling of a flat element by edge support (§B.5.4),
  member buckling (§E.3), lateral-torsional buckling (§F.4.2), the §H.1 combined
  interaction, and a compression screen that runs the parent metal and the
  weld-affected zone side by side and says which governed
- :mod:`~anvilate.analysis.composite` — fiber-composite micromechanics (rule of
  mixtures): the longitudinal (iso-strain) modulus and strength, and the transverse
  (iso-stress inverse-rule) modulus of a unidirectional laminate from its fiber and
  matrix properties and volume fraction
- :mod:`~anvilate.analysis.laminate` — classical lamination theory: the ABD matrix of
  a ply stack, mid-plane strains and curvatures under running loads, each ply's stresses,
  and first-ply failure by maximum stress, maximum strain and Tsai-Wu
- :mod:`~anvilate.analysis.random_vibration` — a declared breakpoint spectrum integrated
  to Grms on log-log segments, Miles' response at a mount's natural frequency, the 3σ
  peak, and its combination with a quasi-static load by a declared rule
- :mod:`~anvilate.analysis.shell_buckling` — the NASA SP-8007 empirical knockdown factor
  for thin cylinders in axial compression and bending, and the knocked-down design
  buckling stress built on the classical one
- :mod:`~anvilate.analysis.preloaded_joint` — NASA-STD-5020B preloaded joints: preload
  bounds with the tightening method's uncertainty and relaxation, separation, ultimate and
  yield margins with separation-before-rupture decided, and slip
- :mod:`~anvilate.analysis.crippling` — Gerard's closed-form crippling stress of formed
  and extruded thin-walled sections by their corners and flanges (NACA TN 3784), refused
  above each form's cutoff
- :mod:`~anvilate.analysis.plasticity` — a Ramberg-Osgood curve fitted at F_0.7 and
  F_0.85, and the tangent-modulus column and plasticity-reduced plate buckling stresses of
  the Astronautic Structures Manual §C2
- :mod:`~anvilate.analysis.lugs` — a lug's axial, transverse and oblique static strength
  by the Air Force Stress Analysis Manual's method (AFFDL-TR-69-42 §9), with each chart
  coefficient declared where it was read and a geometry off the end of a curve reported as
  not evaluated
- :mod:`~anvilate.analysis.concrete_anchorage` — what an anchor in concrete can take
  before the concrete goes, to ETAG 001 Annex C: the tension cone of §5.2.2.4 with its
  area ratio, edge, shell-spalling and eccentricity factors, pull-out from the anchor's
  own ETA value, pry-out behind the anchor (§5.2.3.3) and the edge cone in shear
  (§5.2.3.4) with its angle and thickness factors, and the two directions brought together
  by the interaction of §5.2.4
- :mod:`~anvilate.analysis.fastener_group` — in-plane load shared over a bolt pattern by
  stiffness or shank area, eccentricity included, and each fastener's NASA-STD-5020B
  shear-tension interaction and pull-through
- :mod:`~anvilate.analysis.sandwich` — a sandwich panel's local modes by NASA CR-1457:
  intracell dimpling, face wrinkling, shear crimping, core shear and insert pull-out, each
  with how conservative its coefficient is, and not evaluated where an input is missing
- :mod:`~anvilate.analysis.durability` — estimated modes held clear of declared
  excitation bands, and a drop onto a declared contact as a half-sine pulse with the load
  each mounted item feels
- :mod:`~anvilate.analysis.rainflow` — rainflow cycle counting of a load history, as a
  repeating block (NASA CR-181942) or applied once with its residual half cycles (ASTM
  E1049 §5.4.4)
- :mod:`~anvilate.analysis.duty_cycle` — fatigue over a duty cycle: named events counted
  by rainflow, a declared mean-stress correction, Basquin lives, and Miner's rule per pass,
  per life and in total, naming the event that drives it
- :mod:`~anvilate.analysis.plastic_retention` — the force a snap-fit, boss or press fit
  keeps after time at temperature, from a declared creep-modulus record, never extrapolated
- :mod:`~anvilate.analysis.geotechnical` — soil mechanics closed forms: the Rankine
  active/passive earth-pressure coefficients and resultant thrust on a retaining wall
  (with the cohesive-soil active and passive pressures, the tension-crack depth, and the
  sloped-backfill coefficient for an embankment behind the wall),
  the Terzaghi bearing-capacity factors and ultimate pressure of a strip footing (with
  Vesić shape and depth factors and Meyerhof load-inclination factors that correct it for
  a rectangular embedded footing under an inclined load), the allowable pressure from the
  ultimate over a factor of safety and the required spread-footing area it sizes (net of
  overburden),
  Terzaghi 1D consolidation settlement with its time-rate factor, retaining-wall
  external stability (overturning, sliding, and eccentric base-pressure) checks, the
  infinite-slope factor of safety, the 2:1 vertical stress increase under a footing, the
  α-method pile capacity (shaft skin friction plus end bearing) for deep foundations, and
  groundwater seepage (Darcy flow, seepage velocity, and the critical gradient and piping
  factor of safety), and the Janssen silo pressure of stored granular material
- :mod:`~anvilate.analysis.road_curve` — highway/rail curve superelevation and sight
  distance (AASHTO): the minimum curve radius a design speed needs (R = v²/(g·(e+f))),
  the friction-free ideal superelevation rate, the maximum speed a banked curve can be
  taken at, and the stopping sight distance SSD = v·t + v²/(2·(a+g·G)) — reaction plus
  braking, grade-adjusted — that a curve must keep clear, and the middle ordinate
  M = R(1 − cos(Δ/2)), the fourth standard curve element and the horizontal sightline offset a
  barrier or cut slope must clear on the inside of the bend
- :mod:`~anvilate.analysis.vehicle` — vehicle road load for drivetrain/EV sizing: the rolling
  resistance F = C_rr·m·g, the grade resistance F = m·g·sin θ, and the tractive power P = F·v
  a steady speed demands (aerodynamic drag from :mod:`~anvilate.analysis.drag`)
- :mod:`~anvilate.analysis.vehicle_stability` — vehicle rollover/tipping stability (the failure
  mode before sliding): the static stability factor SSF = t/(2·h) that equals the rollover
  threshold in g, the flat-curve rollover speed v = √(SSF·g·R), and the cornering lateral load
  transfer ΔF = m·a_y·h/t
- :mod:`~anvilate.analysis.masonry` — TMS 402 masonry allowable-stress design: the
  slenderness-reduced allowable axial stress F_a = 0.25·f'm·[1 − (h/140r)²] of an
  unreinforced member, the axial capacity of a reinforced masonry column, and the
  combined axial-plus-flexure unity check f_a/F_a + f_b/F_b that governs a wall under
  gravity and out-of-plane wind
- :mod:`~anvilate.analysis.reinforced_concrete` — ACI 318 reinforced-concrete design: the
  Whitney stress-block depth a = A_s·f_y/(0.85·f'c·b) and nominal flexural moment
  M_n = A_s·f_y·(d − a/2), the concrete and steel shear strengths V_c and V_s, the
  development length, and the balanced-section and cracking-moment checks
- :mod:`~anvilate.analysis.prestressed_concrete` — T. Y. Lin load balancing: the
  uniform load a parabolic tendon balances (w_b = 8·P·e/L²), the service bottom-fibre
  stress (which collapses to −P/A under the balanced load), the top-fibre stress that governs at
  transfer (two of its three terms flip, and it is the one that shows the release tension), and the
  cracking moment M_cr = f_r·S + P·(S/A + e)

Note: :mod:`~anvilate.analysis.pressure_vessel` also carries the ASME VIII head forms
(ellipsoidal, torispherical, hemispherical/sphere — each sizing and MAWP) and the
ASME B31.3 process-piping checks (straight-pipe wall and rating with the ordered-wall
gross-up, branch reinforcement area, and the displacement stress-range allowable).

Further analytical cases land here as they are built out (see
openspec/specs/validation-gauntlet/).
"""

from __future__ import annotations

from .accumulator import (
    accumulator_size_for_volume,
    accumulator_usable_volume,
)
from .acid_base import (
    buffer_ratio_for_ph,
    henderson_hasselbalch_ph,
)
from .acoustics import (
    acoustic_impedance,
    acoustic_reflection_coefficient,
    acoustic_transmission_coefficient,
    beat_frequency,
    closed_pipe_resonance_frequency,
    coincidence_critical_frequency,
    composite_transmission_loss,
    critical_distance,
    doppler_shifted_frequency,
    doppler_velocity_from_shift,
    eyring_reverberation_time,
    helmholtz_resonator_frequency,
    inverse_square_attenuation,
    mach_cone_angle,
    mass_law_transmission_loss,
    noise_dose_fraction,
    open_pipe_resonance_frequency,
    permissible_exposure_time,
    room_constant,
    room_sound_pressure_level,
    sabine_reverberation_time,
    schroeder_frequency,
    sound_level_sum,
    sound_power_level_from_intensity,
    sound_pressure_from_power_level,
)
from .adhesive import (
    cylindrical_bond_axial_capacity,
    cylindrical_bond_torque_capacity,
    lap_joint_average_shear_stress,
)
from .aisc_compactness import (
    CompactnessClass,
    classify_flexural_element,
    flexural_flange_slenderness_limits,
    flexural_web_slenderness_limits,
)
from .aluminum import (
    AlloyProperties,
    AluminumCompressionStrength,
    AluminumLimitState,
    BucklingConstants,
    EdgeSupport,
    TemperGroup,
    aluminum_buckling_constants,
    aluminum_buckling_stress,
    aluminum_combined_interaction,
    aluminum_compression_scorecard,
    aluminum_compression_strength,
    aluminum_elastic_local_buckling_stress,
    aluminum_lateral_torsional_moment,
    aluminum_local_buckling_stress,
    aluminum_member_buckling_stress,
    aluminum_tension_stress,
)
from .anchorage import (
    ANCHORAGE_METHOD,
    DIRECTION_SWEEP_STEPS,
    AnchorageDemand,
    AnchorDemand,
    AnchorPosition,
    FrameAnchorage,
    FrameAnchorDemand,
    anchor_pattern_demand,
    frame_anchor_demand,
    governing_anchor_direction,
)
from .antenna import (
    antenna_far_field_distance,
    aperture_antenna_gain,
    aperture_efficiency,
    dish_diameter_for_gain,
    effective_aperture,
    free_space_path_loss,
    fresnel_zone_radius,
    max_line_of_sight_range,
    parabolic_beamwidth,
    radiation_resistance_short_dipole,
    received_power,
)
from .arrhenius import (
    arrhenius_activation_energy,
    arrhenius_rate_constant,
    arrhenius_rate_ratio,
)
from .atmosphere import (
    barometric_altitude,
    barometric_pressure,
    lapse_rate_pressure,
    scale_height,
)
from .atomic_spectra import (
    bohr_energy_level,
    bohr_orbit_radius,
    moseley_k_alpha_wavelength,
    rydberg_transition_wavelength,
)
from .axial import (
    axial_elongation,
    axial_stiffness,
    axial_stress,
    circular_area,
    required_axial_area,
)
from .ball_screw import (
    ball_screw_back_drive_torque,
    ball_screw_drive_torque,
)
from .battery_peukert import (
    peukert_effective_capacity,
    peukert_exponent_from_two_rates,
    peukert_runtime,
)
from .beam import (
    SHEAR_FORM_CIRCULAR,
    SHEAR_FORM_RECTANGULAR,
    BeamBendingResult,
    aisc_bearing_length_for_web_yielding,
    aisc_minor_axis_flexural_strength,
    aisc_plate_girder_bending_factor,
    aisc_plate_girder_flange_stress,
    aisc_rectangular_hss_flexural_strength,
    aisc_rectangular_hss_shear_strength,
    aisc_round_hss_flexural_strength,
    aisc_round_hss_shear_strength,
    aisc_tension_field_shear_strength,
    aisc_web_compression_buckling_strength,
    aisc_web_crippling_strength,
    aisc_web_local_yielding_strength,
    aisc_web_shear_strength,
    cantilever_center_patch_load,
    cantilever_end_load,
    cantilever_end_load_tip_slope,
    cantilever_end_moment,
    cantilever_offset_load,
    cantilever_offset_moment,
    cantilever_partial_uniform_load,
    cantilever_triangular_load,
    cantilever_triangular_load_peak_at_tip,
    cantilever_uniform_load,
    cantilever_uniform_load_tip_slope,
    circular_plastic_section_modulus,
    circular_second_moment,
    deflection_scorecard,
    fastener_spacing_for_shear_flow,
    fixed_fixed_center_load,
    fixed_fixed_center_patch_load,
    fixed_fixed_offset_load,
    fixed_fixed_partial_uniform_load,
    fixed_fixed_plastic_collapse_load,
    fixed_fixed_plastic_collapse_udl,
    fixed_fixed_triangular_load,
    fixed_fixed_uniform_load,
    fixed_pinned_center_load,
    fixed_pinned_center_patch_load,
    fixed_pinned_end_moment,
    fixed_pinned_offset_load,
    fixed_pinned_partial_uniform_load,
    fixed_pinned_triangular_load,
    fixed_pinned_triangular_load_peak_at_prop,
    fixed_pinned_uniform_load,
    hollow_circular_plastic_section_modulus,
    hollow_circular_second_moment,
    i_section_minor_axis_plastic_section_modulus,
    i_section_plastic_section_modulus,
    i_section_second_moment,
    max_transverse_shear_stress,
    overhang_tip_load,
    overhang_uniform_load,
    plastic_moment,
    propped_cantilever_plastic_collapse_load,
    propped_cantilever_plastic_collapse_udl,
    rectangular_plastic_section_modulus,
    rectangular_second_moment,
    rectangular_tube_plastic_section_modulus,
    rectangular_tube_second_moment,
    shear_flow,
    simply_supported_center_load,
    simply_supported_center_load_support_slope,
    simply_supported_center_patch_load,
    simply_supported_end_moment,
    simply_supported_offset_load,
    simply_supported_offset_load_deflection_at,
    simply_supported_offset_load_slope_at,
    simply_supported_offset_moment,
    simply_supported_offset_moment_deflection_at,
    simply_supported_offset_moment_slope_at,
    simply_supported_partial_uniform_load,
    simply_supported_plastic_collapse_load,
    simply_supported_plastic_collapse_udl,
    simply_supported_symmetric_point_loads,
    simply_supported_triangular_load,
    simply_supported_uniform_load,
    simply_supported_uniform_load_support_slope,
    span_deflection_limit,
    two_span_continuous_interior_reaction,
    two_span_continuous_middle_moment,
)
from .beam_foundation import (
    beam_on_elastic_foundation_max_deflection,
    beam_on_elastic_foundation_max_moment,
    foundation_characteristic_parameter,
)
from .bearing import (
    BALL_BEARING_LIFE_EXPONENT,
    BEARING_WEIBULL_SLOPE,
    ROLLER_BEARING_LIFE_EXPONENT,
    bearing_ball_pass_frequency_inner,
    bearing_ball_pass_frequency_outer,
    bearing_ball_spin_frequency,
    bearing_basic_rating_life,
    bearing_cubic_mean_load,
    bearing_equivalent_dynamic_load,
    bearing_equivalent_static_load,
    bearing_fundamental_train_frequency,
    bearing_life_hours,
    bearing_rating_for_life,
    bearing_reliability_life_factor,
    bearing_static_safety_factor,
)
from .belt import (
    belt_centrifugal_tension,
    belt_length,
    belt_max_transmissible_force,
    belt_max_transmissible_force_at_speed,
    belt_mean_tension,
    belt_slack_tension,
    belt_speed_for_max_power,
    belt_tight_tension_for_power,
    belt_transmitted_power,
    belt_wrap_angle,
    capstan_tension_ratio,
    crossed_belt_length,
    crossed_belt_wrap_angle,
    vee_belt_effective_friction,
)
from .boiling import (
    critical_heat_flux,
    film_boiling_coefficient,
    film_boiling_total_coefficient,
    minimum_film_boiling_heat_flux,
    nucleate_boiling_excess_temperature,
    nucleate_boiling_heat_flux,
)
from .boundary_layer import (
    boundary_layer_shape_factor,
    laminar_boundary_layer_thickness,
    laminar_displacement_thickness,
    laminar_momentum_thickness,
    laminar_plate_drag_coefficient,
    laminar_skin_friction_coefficient,
    turbulent_boundary_layer_thickness,
    turbulent_displacement_thickness,
    turbulent_momentum_thickness,
    turbulent_plate_drag_coefficient,
    turbulent_skin_friction_coefficient,
)
from .brake import (
    band_brake_max_lining_pressure,
    band_brake_tight_tension_for_torque,
    band_brake_torque,
    differential_band_brake_actuation_force,
    differential_band_brake_is_self_locking,
    short_shoe_brake_torque,
    short_shoe_is_self_locking,
    short_shoe_normal_force,
)
from .broaching import (
    broaching_cutting_force,
    broaching_pull_capacity,
    broaching_teeth_in_cut,
)
from .building_loads import (
    allowable_story_drift,
    approximate_fundamental_period,
    components_cladding_net_pressure,
    flat_roof_snow_load,
    leeward_snow_drift_height,
    rain_load,
    reduced_live_load,
    seismic_accidental_torsional_moment,
    seismic_base_shear,
    seismic_design_story_drift,
    seismic_diaphragm_force,
    seismic_load_effect,
    seismic_response_coefficient,
    seismic_response_coefficient_upper_limit,
    seismic_stability_coefficient,
    seismic_stability_coefficient_limit,
    seismic_torsional_amplification_factor,
    seismic_vertical_force_distribution,
    sloped_roof_snow_load,
    snow_density,
    wind_design_pressure,
    wind_velocity_pressure,
)
from .bulk_solids import (
    beverloo_discharge_rate,
    beverloo_orifice_for_rate,
    conical_stockpile_volume,
)
from .cable import (
    catenary_arc_length,
    catenary_max_tension,
    catenary_sag,
    parabolic_cable_length,
    parabolic_cable_max_tension,
    parabolic_cable_sag,
)
from .calorimetry import (
    flash_steam_fraction,
    latent_heat,
    mixing_equilibrium_temperature,
    sensible_heat,
)
from .cam import (
    CamMotion,
    cam_base_circle_for_pressure_angle,
    cam_follower_motion,
    cam_pressure_angle,
)
from .capillary_flow import (
    washburn_capillary_pressure,
    washburn_penetration_length,
    washburn_penetration_time,
)
from .casting import (
    casting_modulus,
    chvorinov_solidification_time,
    riser_modulus_for_feeding,
)
from .casting_gating import (
    gating_choke_area,
    gating_fill_time,
    sprue_taper_ratio,
)
from .centrifugal_casting import (
    centrifugal_g_factor,
    centrifugal_speed_for_g_factor,
    centrifugal_wall_pressure,
)
from .centrifuge import (
    centrifugal_sedimentation_velocity,
    centrifuge_settling_time,
)
from .chain import (
    chain_length_in_pitches,
    chain_speed,
    chain_working_tension,
    chordal_speed_variation,
    minimum_sprocket_teeth_for_chordal_variation,
    sprocket_pitch_diameter,
)
from .channel_capacity import (
    nyquist_channel_capacity,
    shannon_capacity,
    shannon_minimum_eb_n0,
    shannon_required_bandwidth,
    spectral_efficiency,
)
from .chemical_equilibrium import (
    equilibrium_constant,
    gibbs_free_energy_change,
    vant_hoff_constant_ratio,
)
from .circular_motion import (
    centripetal_acceleration,
    centripetal_force,
    maximum_cornering_speed,
)
from .clarifier import (
    hydraulic_retention_time,
    surface_overflow_rate,
    weir_loading_rate,
)
from .clausius_clapeyron import (
    clausius_clapeyron_boiling_temperature,
    clausius_clapeyron_enthalpy_of_vaporization,
    clausius_clapeyron_vapor_pressure,
)
from .clutch import (
    UNIFORM_PRESSURE,
    UNIFORM_WEAR,
    brake_absorbed_energy,
    centrifugal_clutch_engagement_speed,
    centrifugal_clutch_torque,
    clutch_engagement_energy,
    cone_clutch_torque,
    disc_clutch_force_for_torque,
    disc_clutch_torque,
)
from .coating import (
    coating_dry_film_thickness,
    coating_theoretical_coverage,
    coating_wet_film_thickness,
)
from .cold_formed_steel import (
    PREQUALIFIED_LIPPED_CHANNEL,
    DSMLimitState,
    DSMStrength,
    ElasticBuckling,
    PrequalifiedLimits,
    aisi_effective_width,
    aisi_plate_slenderness,
    dsm_compression_strength,
    dsm_flexural_strength,
    dsm_scorecard,
)
from .colligative import (
    boiling_point_elevation,
    freezing_point_depression,
    osmotic_pressure,
)
from .column import (
    ColumnEnd,
    aisc_beam_column_interaction,
    aisc_effective_length_factor_braced,
    aisc_effective_length_factor_sway,
    aisc_effective_radius_of_gyration,
    aisc_elastic_ltb_stress,
    aisc_flange_local_buckling_moment,
    aisc_flexural_buckling_stress,
    aisc_inelastic_ltb_limit,
    aisc_inelastic_ltb_moment,
    aisc_moment_amplifier_b1,
    aisc_moment_amplifier_b2,
    aisc_plastic_bracing_limit,
    aisc_slender_flange_moment,
    euler_buckling_load,
    euler_critical_stress,
    euler_second_moment_for_load,
    johnson_critical_stress,
    lateral_torsional_buckling_moment,
    perry_robertson_stress,
    radius_of_gyration,
    rankine_gordon_stress,
    secant_column_max_stress,
    slenderness_ratio,
    transition_slenderness,
)
from .combustion import (
    actual_air_fuel_ratio,
    adiabatic_flame_temperature,
    combustion_efficiency,
    equivalence_ratio,
    equivalence_ratio_from_excess_air,
    excess_air_from_flue_oxygen,
    lower_heating_value,
    siegert_dry_flue_gas_loss,
    stoichiometric_air_fuel_ratio,
    wobbe_index,
)
from .comminution import (
    bond_comminution_work,
    kick_comminution_energy,
    rittinger_comminution_energy,
)
from .composite import (
    composite_longitudinal_cte,
    composite_major_poisson_ratio,
    composite_shear_modulus_inverse_rule,
    critical_fiber_length,
    fiber_volume_fraction_from_weight_fraction,
    off_axis_modulus,
    rule_of_mixtures_modulus,
    rule_of_mixtures_strength,
    transverse_modulus_inverse_rule,
    tsai_hill_failure_index,
)
from .compressible_flow import (
    choked_mass_flow_rate,
    critical_pressure_ratio,
    eckert_number,
    isentropic_area_ratio,
    mach_angle,
    mach_number,
    maximum_turning_angle,
    normal_shock_density_ratio,
    normal_shock_downstream_mach,
    normal_shock_pressure_ratio,
    normal_shock_stagnation_pressure_ratio,
    normal_shock_temperature_ratio,
    prandtl_meyer_angle,
    speed_of_sound,
    stagnation_density_ratio,
    stagnation_pressure_ratio,
    stagnation_temperature_ratio,
)
from .compton import (
    compton_electron_energy,
    compton_scattered_wavelength,
    compton_wavelength_shift,
)
from .concrete_anchorage import (
    AnchorLoading,
    ConcreteAnchorResistance,
    ConcreteCondition,
    DeclaredAnchorResistance,
    EdgeReinforcement,
    InstallationSafety,
    concrete_anchor_interaction_scorecard,
    concrete_anchor_scorecard,
    concrete_cone_tension_resistance,
    concrete_edge_shear_resistance,
    critical_spacing,
    pry_out_shear_resistance,
    pull_out_tension_resistance,
)
from .condensation import (
    condensation_modified_latent_heat,
    condensation_rate,
    condensation_tube_bank_coefficient,
    film_condensation_horizontal_tube_coefficient,
    film_condensation_vertical_plate_coefficient,
    jakob_number,
)
from .contact import (
    HertzContact,
    HertzLineContact,
    hertz_cylinder_contact,
    hertz_effective_modulus,
    hertz_sphere_approach,
    hertz_sphere_contact,
)
from .control_valve import (
    required_flow_coefficient,
    valve_authority,
    valve_flow_rate,
)
from .conveyor import (
    belt_speed_for_capacity,
    conveyor_lift_power,
    conveyor_mass_flow,
)
from .cooling_tower import (
    cooling_tower_approach,
    cooling_tower_blowdown_rate,
    cooling_tower_effectiveness,
    cooling_tower_evaporation_rate,
    cooling_tower_makeup_rate,
    cooling_tower_range,
)
from .coriolis import (
    coriolis_acceleration,
    coriolis_parameter,
    ekman_number,
    foucault_precession_period,
    rossby_number,
)
from .corrosion import (
    corrosion_penetration_rate,
    faraday_corrosion_rate,
    pitting_resistance_equivalent,
    remaining_wall_life,
    sacrificial_anode_life,
    stern_geary_corrosion_current,
    tafel_overpotential,
)
from .coupling import (
    flange_coupling_bolt_count,
    flange_coupling_bolt_force,
    flange_coupling_torque,
)
from .creep import (
    LARSON_MILLER_CONSTANT,
    creep_life_fraction_damage,
    larson_miller_parameter,
    larson_miller_rupture_life,
    larson_miller_temperature_limit,
)
from .crippling import (
    CripplingSection,
    CripplingStress,
    gerard_crippling_stress,
)
from .curved_beam import (
    CurvedBeamStress,
    circular_curved_beam_stress,
    composite_curved_beam_stress,
    rectangular_curved_beam_stress,
    thin_ring_buckling_pressure,
    thin_ring_diametral_deflection,
    thin_ring_max_moment,
    trapezoidal_curved_beam_stress,
)
from .cyclone import (
    cyclone_collection_efficiency,
    cyclone_cut_diameter,
    cyclone_pressure_drop,
)
from .cyclotron import (
    cyclotron_frequency,
    cyclotron_mass_from_frequency,
    larmor_radius,
)
from .data_converter import (
    aperture_jitter_snr_limit,
    effective_number_of_bits,
    oversampling_ratio_for_bits,
    oversampling_snr_gain,
    quantization_noise_voltage,
    quantization_snr,
    quantization_step,
)
from .dc_circuit import (
    maximum_power_transfer,
    ohms_law_voltage,
    parallel_resistance,
    resistive_power,
)
from .dc_dc_converter import (
    boost_duty_cycle_for_output,
    boost_output_voltage,
    buck_boost_duty_cycle_for_output,
    buck_boost_output_voltage,
    buck_duty_cycle_for_output,
    buck_inductor_peak_current,
    buck_inductor_ripple_current,
    buck_minimum_inductance_for_ccm,
    buck_output_voltage,
    buck_output_voltage_ripple,
)
from .dc_motor import (
    dc_motor_back_emf,
    dc_motor_terminal_voltage,
    dc_motor_torque,
)
from .diffraction import (
    bragg_angle,
    bragg_plane_spacing,
    grating_angular_dispersion,
    grating_diffraction_angle,
    grating_resolved_wavelength_separation,
    grating_resolving_power,
)
from .diffusion import (
    diffusion_length,
    diffusion_time,
    error_function_concentration,
    steady_diffusion_flux,
    stokes_einstein_diffusivity,
)
from .diode import (
    diode_current,
    diode_voltage,
    led_resistor_power,
    led_series_resistor,
    thermal_voltage,
)
from .dowel_yield import (
    BEARING_FORMULA_CITATION,
    DOUBLE_SHEAR_MODES,
    TR12_CITATION,
    DowelConnection,
    DowelYield,
    ModeCapacity,
    ShearPlanes,
    YieldMode,
    dowel_bearing_strength,
    dowel_yield_capacity,
    hankinson_bearing_strength,
)
from .drag import (
    archimedes_number,
    drag_force,
    galilei_number,
    jet_impact_force,
    sphere_drag_coefficient,
    stokes_drag_force,
    stokes_settling_velocity,
    terminal_velocity,
)
from .drilling import (
    drilling_feed_for_torque_limit,
    drilling_material_removal_rate,
    drilling_torque,
)
from .durability import (
    DropScreen,
    ExcitationBand,
    ModeSeparation,
    MountedItem,
    MountedItemLoad,
    drop_screen,
    modal_separation,
)
from .duty_cycle import (
    BasquinCurve,
    DutyCycleDamage,
    DutyEvent,
    EventDamage,
    MeanStressCorrection,
    StressBlock,
    duty_cycle_damage,
)
from .dynamics import (
    STANDARD_GRAVITY,
    ShockRegime,
    angular_acceleration_from_torque,
    annular_disc_polar_mass_moment,
    balance_correction_mass,
    balance_quality_permissible_eccentricity,
    base_excitation_relative_transmissibility,
    cantilever_fundamental_frequency,
    cantilever_tip_mass_frequency,
    clamped_annular_plate_fundamental_frequency,
    clamped_circular_plate_fundamental_frequency,
    clamped_plate_fundamental_frequency,
    conical_pendulum_period,
    conical_pendulum_speed,
    critical_damping_coefficient,
    damped_natural_frequency,
    damping_ratio_from_half_power_bandwidth,
    damping_ratio_from_log_decrement,
    dunkerley_fundamental_frequency,
    dynamic_magnification_factor,
    fixed_fixed_center_mass_frequency,
    fixed_fixed_fundamental_frequency,
    fixed_pinned_fundamental_frequency,
    floor_vibration_peak_acceleration_ratio,
    frequency_scorecard,
    half_sine_shock_amplification,
    half_sine_shock_regime,
    half_sine_shock_scorecard,
    isolation_scorecard,
    isolator_frequency_ratio_for_transmissibility,
    isolator_natural_frequency_for_transmissibility,
    isolator_selection_scorecard,
    isolator_static_deflection_for_transmissibility,
    logarithmic_decrement,
    natural_frequency,
    natural_frequency_from_deflection,
    parallel_axis_mass_moment,
    physical_pendulum_period,
    plate_fundamental_frequency_derivation,
    quality_factor,
    quality_factor_from_half_power_bandwidth,
    resonance_phase_angle,
    rotating_unbalance_force,
    simple_pendulum_period,
    simply_supported_annular_plate_fundamental_frequency,
    simply_supported_center_mass_frequency,
    simply_supported_circular_plate_fundamental_frequency,
    simply_supported_fundamental_frequency,
    simply_supported_plate_fundamental_frequency,
    solid_disc_polar_mass_moment,
    spring_surge_frequency,
    step_response_peak_time,
    step_response_percent_overshoot,
    step_response_settling_time,
    string_natural_frequency,
    torsional_natural_frequency,
    transmissibility,
    tuned_mass_damper_optimal_damping,
    tuned_mass_damper_optimal_frequency_ratio,
    two_rotor_torsional_natural_frequency,
)
from .ecm import (
    ecm_equilibrium_gap,
    ecm_feed_rate,
    ecm_material_removal_rate,
)
from .edm import (
    edm_discharge_energy,
    edm_duty_factor,
    edm_material_removal_rate,
)
from .elastic_constants import (
    bulk_modulus_from_youngs_poisson,
    lame_first_parameter,
    shear_modulus_from_youngs_poisson,
    youngs_modulus_from_bulk_shear,
)
from .elastic_waves import (
    bar_wave_speed,
    bulk_longitudinal_wave_speed,
    rayleigh_wave_speed,
    shear_wave_speed,
)
from .electrical import (
    apparent_power_three_phase,
    capacitance_for_reactive_power,
    conductor_resistance,
    ground_rod_resistance,
    line_current_for_power,
    motor_branch_circuit_ampacity,
    motor_full_load_current,
    motor_locked_rotor_current,
    motor_slip,
    motor_slip_frequency,
    motor_synchronous_speed,
    parallel_ground_electrodes_resistance,
    power_factor_correction_kvar,
    skin_depth,
    three_phase_power,
    transformer_available_fault_current,
    transformer_efficiency,
    transformer_full_load_current,
    transformer_maximum_efficiency_load_fraction,
    transformer_reflected_impedance,
    transformer_secondary_current,
    transformer_secondary_voltage,
    transformer_voltage_regulation,
    voltage_drop_single_phase,
    voltage_drop_three_phase,
)
from .electromagnetic_induction import (
    coupling_coefficient,
    faraday_induced_emf,
    motional_emf,
    mutual_inductance_emf,
    self_induced_emf,
)
from .electroplating import (
    electroplating_deposition_thickness,
    electroplating_mass_deposited,
    electroplating_time_for_thickness,
)
from .electrostatics import (
    coaxial_capacitance,
    coulomb_force,
    electric_field_energy_density,
    electric_field_point_charge,
    electric_potential_point_charge,
)
from .embodied_carbon import (
    CarbonContribution,
    CarbonFactor,
    EmbodiedCarbonEstimate,
    ModuleScope,
    carbon_contribution,
    carbon_factor_from_openepd,
    embodied_carbon_estimate,
    embodied_carbon_scorecard,
    material_loss_mass,
    with_declared_factors,
)
from .en1993_bolts import (
    BoltCategory,
    BoltClass,
    BoltPosition,
    BoltShearPlane,
    FrictionClass,
    HoleType,
    bearing_factor_alpha_b,
    bearing_factor_k1,
    bearing_resistance,
    bolt_strengths,
    bolt_tension_resistance,
    category_requirements,
    combined_shear_and_tension,
    preload_force,
    preloadable_class_for_category,
    punching_shear_resistance,
    shear_factor,
    shear_resistance_per_plane,
    slip_factor,
    slip_resistance,
)
from .en1993_buckling import (
    EuropeanBucklingCurve,
    buckling_may_be_neglected,
    buckling_reduction_factor,
    curve_imperfection_factor,
    flexural_buckling_resistance,
    lateral_torsional_buckling_resistance,
    lateral_torsional_curve,
    lateral_torsional_reduction_rolled,
    lateral_torsional_slenderness,
    non_dimensional_slenderness,
    reference_slenderness,
    rolled_i_flexural_buckling_curve,
)
from .en1993_classification import (
    FlangeTip,
    PartStress,
    SectionClass,
    angle_in_compression_class,
    bending_and_compression_web_parameters,
    en1993_epsilon,
    internal_part_class,
    outstand_flange_class,
    rolled_box_section_class,
    rolled_i_section_class,
    tubular_section_class,
)
from .en1993_interaction import (
    InteractionMethod,
    TorsionalSusceptibility,
    axial_utilisation,
    beam_column_utilisations,
    equivalent_uniform_moment_factor,
    hollow_section_kzy_allowance,
    interaction_factor_kyy,
    interaction_factor_kyz,
    interaction_factor_kzy,
    interaction_factor_kzz,
)
from .en1993_resistance import (
    NationalAnnex,
    NationallyDeterminedParameter,
    NationalParameter,
    TensionGoverned,
    TensionResistance,
    axial_reduction_negligible,
    bending_resistance,
    bending_resistance_with_shear,
    biaxial_bending_utilisation,
    compression_resistance,
    hollow_section_shear_area,
    i_section_shear_area,
    national_annex,
    recommended_annex,
    reduced_plastic_moment_major,
    reduced_plastic_moment_minor,
    shear_buckling_check_needed,
    shear_reduction_rho,
    shear_resistance,
    tension_resistance,
)
from .en1993_welds import (
    FilletWeldMethod,
    WeldedSteelGrade,
    fillet_weld_design_shear_strength,
    fillet_weld_throat_components,
    fillet_weld_utilisations,
    weld_correlation_factor,
)
from .energy_storage import (
    battery_backup_time,
    battery_bank_capacity,
    battery_delivered_energy,
    battery_round_trip_efficiency,
    c_rate,
    current_from_c_rate,
    discharge_time_from_c_rate,
    usable_battery_energy,
)
from .engineering_economics import (
    annuity_future_value,
    annuity_present_value,
    benefit_cost_ratio,
    declining_balance_depreciation,
    discounted_payback_period,
    future_value,
    loan_payment,
    net_present_value,
    present_value,
    simple_payback_period,
    straight_line_depreciation,
)
from .exergy import (
    entropy_generation_heat_transfer,
    exergy_of_heat,
    flow_exergy,
    irreversibility_from_entropy_generation,
)
from .extrusion import (
    extrusion_force,
    extrusion_pressure,
    extrusion_ratio,
)
from .fastener import (
    NUT_FACTOR_AS_RECEIVED,
    aisc_tension_member_design_strength,
    bearing_stress,
    block_shear_strength,
    bolt_axial_stiffness,
    bolt_axial_stress,
    bolt_bearing_strength,
    bolt_diameter_for_shear,
    bolt_load_in_joint,
    bolt_preload_from_torque,
    bolt_proof_load,
    bolt_shear_strength,
    bolt_shear_stress,
    bolt_tensile_stress_area,
    eccentric_shear_group_peak_force,
    joint_separation_load,
    joint_stiffness_factor,
    member_clamp_load_in_joint,
    member_stiffness_frustum,
    net_width_staggered_holes,
    preloaded_bolt_cyclic_stress,
    recommended_bolt_preload,
    shear_lag_factor,
    slip_critical_resistance,
    thread_engagement_for_load,
    thread_stripping_shear_area,
    thread_stripping_stress,
    torque_for_preload,
)
from .fastener_group import (
    FastenerGroupResult,
    FastenerLoad,
    GroupFastener,
    ShearPlane,
    fastener_group_loads,
)
from .fatigue import (
    CyclicStress,
    basquin_cycles_to_failure,
    basquin_stress_for_life,
    coffin_manson_reversals,
    cyclic_stress_components,
    estimated_endurance_limit,
    fatigue_notch_factor,
    gerber_safety_factor,
    gerber_scorecard,
    goodman_equivalent_reversed_stress,
    goodman_safety_factor,
    goodman_scorecard,
    marin_endurance_limit,
    miner_cumulative_damage,
    miner_spectrum_repeats_to_failure,
    morrow_equivalent_reversed_stress,
    neuber_notch_sensitivity,
    peterson_notch_sensitivity,
    smith_watson_topper_stress,
    soderberg_safety_factor,
    soderberg_scorecard,
    strain_life_total_amplitude,
    weld_constant_amplitude_fatigue_limit,
    weld_cutoff_limit,
    weld_detail_allowable_stress_range,
    weld_detail_endurance_cycles,
    weld_effective_stress_range,
    weld_fatigue_scorecard,
    weld_mean_stress_factor,
    weld_nominal_stress_range_limit,
    weld_size_corrected_detail_category,
    weld_size_effect_factor,
)
from .fiber_optics import (
    chromatic_dispersion_broadening,
    dispersion_limited_bit_rate,
    dispersion_limited_distance,
    fiber_mode_count,
    fiber_single_mode_cutoff_wavelength,
    fiber_v_number,
    modal_dispersion_broadening,
)
from .fire_protection import (
    hydrant_flow_test,
    sprinkler_discharge,
    sprinkler_pressure_for_flow,
)
from .flow_measurement import (
    differential_pressure_for_flow,
    dynamic_pressure,
    obstruction_meter_flow_rate,
    orifice_permanent_pressure_loss,
    pitot_velocity,
)
from .fluid_statics import (
    bond_number,
    buoyant_force,
    capillary_number,
    capillary_rise,
    center_of_pressure_depth,
    hydrostatic_force_on_plane,
    hydrostatic_pressure,
    metacentric_height,
    morton_number,
    ohnesorge_number,
    righting_moment,
    stack_effect_pressure,
    weber_number,
)
from .flywheel import (
    coefficient_of_fluctuation,
    flywheel_energy_fluctuation,
    flywheel_inertia_for_fluctuation,
    flywheel_stored_energy,
    rim_flywheel_mass,
    rotating_annular_disc_bore_stress,
    rotating_annular_disc_radial_stress,
    rotating_annular_disc_tangential_stress,
    rotating_rim_burst_speed,
    rotating_rim_hoop_stress,
    rotating_rim_radial_growth,
    rotating_solid_disc_max_stress,
    rotating_solid_disc_radial_stress,
    rotating_solid_disc_tangential_stress,
)
from .forging import (
    flow_stress_power_law,
    forging_true_strain,
    open_die_forging_load,
)
from .fourbar import (
    fourbar_rocker_swing_angle,
    fourbar_time_ratio,
    fourbar_transmission_angle,
    fourbar_type,
    is_grashof,
)
from .fracture import (
    FADAssessment,
    SurfaceFlaw,
    charpy_toughness_estimate,
    crack_tip_opening_displacement,
    crack_tip_plastic_zone_size,
    critical_crack_length,
    critical_fracture_stress,
    fad_assessment,
    fad_limit_load_ratio,
    fad_option1_curve,
    fad_scorecard,
    griffith_fracture_stress,
    newman_raju_surface_flaw_sif,
    paris_law_crack_growth_rate,
    paris_law_cycles_to_failure,
    plane_strain_thickness_requirement,
    strain_energy_release_rate,
    stress_intensity_factor,
    surface_flaw_reference_stress,
)
from .fresnel import (
    brewster_angle,
    fresnel_normal_reflectance,
    fresnel_p_reflectance,
    fresnel_s_reflectance,
    slab_transmittance,
)
from .friction import (
    angle_of_repose,
    force_to_slide_up_incline,
    friction_force,
)
from .fuel_cell import (
    reversible_cell_voltage,
    thermodynamic_efficiency,
    voltage_efficiency,
)
from .gas_compression import (
    adiabatic_compression_power,
    adiabatic_discharge_temperature,
    compressor_volumetric_efficiency,
    ideal_gas_density,
    isothermal_compression_power,
    multistage_compression_power,
    optimal_stage_pressure_ratio,
)
from .gas_transport import (
    prandtl_number,
    sutherland_thermal_conductivity,
    sutherland_viscosity,
)
from .gasket import (
    gasket_operating_load,
    gasket_seating_load,
    governing_gasket_bolt_load,
)
from .gaussian_beam import (
    beam_divergence_half_angle,
    beam_radius_at_distance,
    beam_waist_for_divergence,
    focused_spot_radius,
    gaussian_beam_peak_intensity,
    rayleigh_range,
)
from .gear import (
    PlanetaryTorques,
    agma_bending_stress,
    agma_contact_stress,
    agma_module_for_bending_stress,
    barth_velocity_factor,
    base_tangent_length,
    bevel_gear_axial_load,
    bevel_gear_radial_load,
    bevel_pitch_cone_angle,
    gear_center_distance,
    gear_contact_stress,
    gear_mesh_frequency,
    gear_module_for_center_distance,
    gear_normal_load,
    gear_outside_diameter,
    gear_pitch_diameter,
    gear_radial_load,
    gear_root_diameter,
    gear_tangential_load,
    gear_tooth_repeat_frequency,
    gear_tooth_thickness_at_radius,
    gear_train_efficiency,
    gear_train_value,
    helical_face_contact_ratio,
    helical_gear_axial_thrust,
    helical_gear_radial_load,
    helical_virtual_teeth,
    involute_angle,
    involute_function,
    lewis_bending_stress,
    lewis_module_for_bending_stress,
    minimum_teeth_to_avoid_undercut,
    operating_pressure_angle,
    pitch_line_velocity,
    planetary_can_assemble,
    planetary_planet_teeth,
    planetary_speed,
    planetary_torques,
    profile_shift_sum_for_center_distance,
    reverted_train_is_coaxial,
    spur_gear_contact_ratio,
)
from .geneva import (
    geneva_advance_fraction,
    geneva_crank_radius,
    geneva_driven_radius,
    geneva_dwell_fraction,
    geneva_index_angle,
)
from .geotechnical import (
    allowable_bearing_from_ultimate,
    at_rest_earth_pressure_coefficient,
    bearing_capacity_factors,
    bearing_depth_factors,
    bearing_inclination_factors,
    bearing_shape_factors,
    boussinesq_point_load_stress,
    consolidation_settlement,
    consolidation_time,
    consolidation_time_factor,
    coulomb_active_earth_pressure_coefficient,
    critical_hydraulic_gradient,
    darcy_seepage_flow,
    eccentric_base_pressure,
    infinite_slope_factor_of_safety,
    janssen_silo_pressure,
    overconsolidated_at_rest_coefficient,
    pile_allowable_capacity,
    pile_end_bearing_capacity,
    pile_group_efficiency,
    pile_skin_friction_capacity,
    piping_factor_of_safety,
    rankine_active_pressure_cohesive,
    rankine_earth_pressure_coefficient,
    rankine_lateral_thrust,
    rankine_passive_pressure_cohesive,
    rankine_sloped_backfill_coefficient,
    required_spread_footing_area,
    retaining_wall_overturning_factor,
    retaining_wall_sliding_factor,
    seepage_velocity,
    tension_crack_depth,
    terzaghi_bearing_capacity,
    vertical_stress_increase_2to1,
)
from .governor import (
    porter_governor_height,
    watt_governor_height,
    watt_governor_speed,
)
from .gravitation import (
    gravitational_force,
    gravitational_parameter,
    surface_gravity,
)
from .grinding import (
    grinding_equivalent_chip_thickness,
    grinding_specific_energy,
    grinding_specific_removal_rate,
)
from .gyroscope import (
    gyroscopic_precession_rate,
    gyroscopic_reaction_moment,
    gyroscopic_spin_angular_momentum,
)
from .hall_effect import (
    hall_carrier_density,
    hall_flux_density_from_voltage,
    hall_voltage,
)
from .hall_petch import (
    hall_petch_grain_diameter_for_yield,
    hall_petch_yield_strength,
)
from .hvac_duct import (
    circular_equivalent_diameter,
    fan_power,
    fan_total_pressure,
)
from .hydraulic_cylinder import (
    cylinder_extend_force,
    cylinder_extend_speed,
    cylinder_regen_extend_force,
    cylinder_regen_extend_speed,
    cylinder_retract_force,
    cylinder_retract_speed,
    cylinder_rodside_intensified_pressure,
)
from .hydraulic_motor import (
    hydraulic_motor_speed,
    hydraulic_motor_torque,
    hydraulic_pump_flow_rate,
)
from .hydraulic_press import (
    hydraulic_press_input_stroke,
    hydraulic_press_output_force,
    hydraulic_press_transmitted_pressure,
)
from .hydro_power import (
    hydro_flow_for_power,
    hydro_net_head,
    hydro_turbine_power,
    tidal_average_power,
    tidal_barrage_energy,
    turbine_specific_speed,
)
from .ideal_gas import (
    ideal_gas_moles,
    ideal_gas_pressure,
    ideal_gas_temperature,
    ideal_gas_volume,
)
from .illumination import (
    diffuse_surface_luminance,
    illuminance_for_target_luminance,
    lighting_power_density,
    lumen_method_illuminance,
    lumen_method_luminaire_count,
    point_source_illuminance,
    room_cavity_ratio,
)
from .impact import (
    SUDDENLY_APPLIED_FACTOR,
    horizontal_impact_force,
    impact_factor,
    impact_stress,
)
from .injection_molding import (
    injection_clamp_force,
    injection_cooling_time,
    max_projected_area_for_clamp,
)
from .interference import (
    InterferenceFit,
    interference_axial_capacity,
    interference_fit,
    interference_for_contact_pressure,
    interference_torque_capacity,
    shrink_fit_temperature_rise,
)
from .isentropic_efficiency import (
    compressor_actual_discharge_temperature,
    compressor_isentropic_efficiency,
    compressor_isentropic_from_polytropic,
    compressor_polytropic_efficiency,
    isentropic_expansion_temperature,
    turbine_actual_discharge_temperature,
    turbine_isentropic_efficiency,
    turbine_isentropic_from_polytropic,
    turbine_polytropic_efficiency,
)
from .journal_bearing import (
    journal_bearing_minimum_film_thickness,
    journal_bearing_unit_load,
    petroff_friction_coefficient,
    petroff_friction_power,
    petroff_friction_torque,
    sommerfeld_number,
    specific_film_ratio,
)
from .keys import (
    KeyLengthRequirement,
    key_bearing_stress,
    key_length_for_torque,
    key_shear_stress,
    key_tangential_force,
    spline_torque_capacity,
)
from .kinetic_theory import (
    knudsen_number,
    mean_free_path,
    mean_molecular_speed,
    most_probable_molecular_speed,
    rms_molecular_speed,
)
from .laminate import (
    FirstPlyFailure,
    Lamina,
    LaminateResponse,
    LaminateStiffness,
    Ply,
    PlyFailure,
    PlyResult,
    first_ply_failure,
    laminate_response,
    laminate_stiffness,
    reduced_stiffness,
    transformed_reduced_stiffness,
)
from .laser_cutting import (
    laser_cutting_speed,
    laser_max_cut_thickness,
    laser_specific_removal_energy,
)
from .level_turn import (
    accelerated_stall_speed,
    bank_angle_for_load_factor,
    bank_angle_for_turn_rate,
    load_factor_from_bank_angle,
    turn_radius,
    turn_rate,
)
from .lifting_device import (
    BTH1Allowables,
    BTH1LimitState,
    DesignCategory,
    LifterDevice,
    LifterMemberStress,
    LifterPinPlate,
    ServiceClass,
    bth1_allowable_for,
    bth1_allowable_stresses,
    bth1_fatigue_scorecard,
    bth1_member_scorecard,
    bth1_pin_plate_scorecard,
    screen_lifter_device,
    service_class_for_cycles,
)
from .linear_regulator import (
    linear_regulator_dissipation,
    linear_regulator_efficiency,
)
from .living_hinge import (
    living_hinge_fold_strain,
    living_hinge_web_length_for_strain,
)
from .load_combinations import (
    asce7_asd_factored_load,
    asce7_lrfd_factored_load,
)
from .lugs import (
    LugAllowable,
    LugChartValue,
    LugMode,
    LugObliqueAllowable,
    lug_axial_allowable,
    lug_bushing_allowable,
    lug_oblique_allowable,
    lug_oblique_scorecard,
    lug_scorecard,
    lug_shape_parameter,
    lug_transverse_allowable,
)
from .machining import (
    cutting_power,
    cutting_speed,
    feed_for_surface_roughness,
    material_removal_rate,
    peak_to_valley_roughness,
    spindle_speed_for_cutting_speed,
    taylor_tool_life,
    theoretical_surface_roughness,
)
from .magnetics import (
    coil_inductance,
    electromagnet_holding_force,
    magnetic_flux,
    magnetic_pressure,
    magnetic_reluctance,
    magnetomotive_force,
    solenoid_magnetic_field,
)
from .masonry import (
    masonry_allowable_axial_stress,
    masonry_allowable_flexural_stress,
    masonry_column_axial_capacity,
    masonry_combined_stress_ratio,
)
from .mass_energy import (
    binding_energy_per_nucleon,
    mass_from_energy,
    rest_energy,
)
from .mass_transfer import (
    chilton_colburn_mass_transfer_coefficient,
    colburn_j_factor,
    lewis_number,
    mass_peclet_number,
    overall_mass_transfer_coefficient,
    schmidt_number,
    sherwood_number,
    stanton_number,
)
from .measurement_uncertainty import (
    combined_standard_uncertainty,
    expanded_uncertainty,
    standard_uncertainty_of_mean,
)
from .membrane import (
    membrane_permeate_concentration,
    membrane_salt_flux,
    reverse_osmosis_water_flux,
    salt_rejection,
)
from .momentum import (
    angular_impulse,
    average_impact_force,
    coefficient_of_restitution_from_rebound,
    impulse,
    linear_momentum,
    rebound_height,
)
from .naval_architecture import (
    block_coefficient,
    hull_froude_number,
    hull_speed,
    ittc_friction_coefficient,
    roll_period,
)
from .nds_timber import (
    LoadDuration,
    nds_adjusted_design_value,
    nds_beam_slenderness_ratio,
    nds_beam_stability_factor,
    nds_bearing_area_factor,
    nds_bearing_scorecard,
    nds_bearing_stress,
    nds_bending_buckling_stress,
    nds_bending_scorecard,
    nds_column_stability_factor,
    nds_combined_bending_compression,
    nds_compression_scorecard,
    nds_euler_buckling_stress,
    nds_geometry_factor,
    nds_group_action_factor,
    nds_load_duration_factor,
    nds_shear_scorecard,
    nds_shear_stress,
)
from .nernst import (
    nernst_potential,
    nernst_reaction_quotient,
    nernst_slope,
)
from .noise_figure import (
    cascade_noise_factor,
    equivalent_noise_temperature,
    noise_factor_from_figure,
    receiver_minimum_detectable_signal,
)
from .nonstructural_seismic import (
    ComponentForce,
    ComponentForceEdition,
    ForceBound,
    LateralLoadCase,
    TabulatedCoefficient,
    component_seismic_design_force_asce_7_16,
    component_seismic_design_force_asce_7_22,
    component_vertical_seismic_force,
    governing_lateral_load_case,
    height_amplification_factor,
    structure_ductility_reduction_factor,
)
from .o_ring import (
    SealCondition,
    SealScreen,
    o_ring_gland_fill_fraction,
    o_ring_seal_screen,
    o_ring_squeeze_fraction,
    o_ring_stretch_fraction,
)
from .op_amp import (
    gain_bandwidth_limited_bandwidth,
    inverting_gain,
    noninverting_gain,
    rise_time_from_bandwidth,
    slew_rate_full_power_bandwidth,
)
from .open_channel import (
    broad_crested_weir_flow,
    circular_channel_properties,
    critical_depth_rectangular,
    froude_number,
    hydraulic_jump_downstream_depth,
    hydraulic_jump_energy_loss,
    hydraulic_radius,
    manning_flow_rate,
    manning_flow_velocity,
    minimum_specific_energy_rectangular,
    rational_method_peak_runoff,
    rectangular_weir_flow,
    specific_energy,
    trapezoidal_channel_properties,
    triangular_weir_flow,
)
from .optical_instruments import (
    magnifier_angular_magnification,
    microscope_magnification,
    telescope_angular_magnification,
)
from .optical_interference import (
    double_slit_fringe_angle,
    double_slit_fringe_spacing,
    single_slit_minimum_angle,
    wavelength_from_fringe_spacing,
)
from .optics import (
    abbe_number,
    combined_thin_lens_focal_length,
    critical_angle,
    depth_of_field_far_limit,
    depth_of_field_near_limit,
    diffraction_limited_angular_resolution,
    diffraction_limited_spot_diameter,
    fiber_numerical_aperture,
    hyperfocal_distance,
    lens_f_number,
    lens_power,
    lens_transverse_magnification,
    lensmaker_focal_length,
    snell_refraction_angle,
    thin_lens_image_distance,
)
from .optomechanics import (
    N_BK7,
    AdjustmentMechanism,
    ApertureStation,
    BeamEnvelope,
    BreathingMitigation,
    CleanlinessRequirement,
    HarnessCrossing,
    OpticalMaterial,
    OutgassingRecord,
    OutsideValidRange,
    Prescription,
    RangedProperty,
    ShockEnvironment,
    ShockPulse,
    SurfaceDeformation,
    SurfaceLimits,
    SurfaceTreatment,
    ThermalCondition,
    ThermalConditionKind,
    adjustment_budget_contributors,
    adjustment_scorecard,
    athermal_bond_thickness,
    athermal_defocus,
    athermal_focus_scorecard,
    boresight_scorecard,
    cleanliness_scorecard,
    cycling_retention_scorecard,
    decenter_line_of_sight,
    depth_of_focus,
    dynamic_clearance_scorecard,
    enclosure_rise_scorecard,
    glass_contact_stress_scorecard,
    harness_load_scorecard,
    internal_condensation_scorecard,
    iso_cleanroom_concentration,
    marechal_strehl_ratio,
    miles_random_vibration_grms,
    mirror_tilt_line_of_sight,
    mount_decenter,
    obscuration_scorecard,
    optical_material_from_refractiveindex,
    outgassing_census_scorecard,
    preload_temperature_scorecard,
    pressure_window_scorecard,
    retention_preload,
    seal_breathing_scorecard,
    seal_gland_extremes_scorecard,
    stress_birefringence_retardance,
    surface_limits_scorecard,
    thermal_focal_shift,
    tilted_plate_focus_shift,
    tilted_plate_image_shift,
    wavefront_budget_scorecard,
    window_pressure_budget_contributors,
    window_pressure_focus_shift,
    window_pressure_opd,
)
from .orbital_mechanics import (
    circular_orbit_velocity,
    escape_velocity,
    hohmann_first_burn_delta_v,
    hohmann_phase_angle,
    hohmann_second_burn_delta_v,
    hohmann_transfer_time,
    orbit_specific_energy,
    orbital_period,
    semi_major_axis_from_apsides,
    synodic_period,
    vis_viva_velocity,
)
from .packed_bed import (
    ergun_pressure_drop,
    minimum_fluidization_velocity,
    packed_bed_void_fraction,
    specific_surface_area,
)
from .photodetector import (
    noise_equivalent_power,
    photodiode_current,
    photodiode_responsivity,
    shot_noise_current,
    specific_detectivity,
)
from .photometry import (
    luminous_efficacy,
    luminous_efficiency,
    luminous_flux_from_power,
)
from .photon import (
    photon_energy,
    photon_flux,
    photon_wavelength_from_energy,
)
from .piezoelectric import (
    piezoelectric_charge,
    piezoelectric_force_from_charge,
    piezoelectric_open_circuit_voltage,
)
from .pipe_flow import (
    cavitation_number,
    darcy_friction_factor,
    darcy_weisbach_head_loss,
    dean_number,
    graetz_number,
    hagen_poiseuille_flow_rate,
    hagen_poiseuille_pressure_drop,
    hagen_poiseuille_radius_for_flow,
    hazen_williams_flow_capacity,
    hazen_williams_head_loss,
    hydraulic_diameter,
    joukowsky_surge_pressure,
    laminar_hydrodynamic_entry_length,
    laminar_thermal_entry_length,
    minor_loss_head,
    pipe_pressure_drop,
    pressure_wave_speed,
    reynolds_number,
    surge_wave_period,
    turbulent_entry_length,
    wall_shear_stress,
    womersley_number,
)
from .plasma import (
    alfven_speed,
    debye_length,
    plasma_beta,
    plasma_frequency,
    plasma_parameter,
)
from .plastic_retention import (
    CreepModulusPoint,
    CreepModulusRecord,
    PlasticRetention,
    retention_after_creep,
)
from .plasticity import (
    PlasticBuckling,
    PlateEdge,
    RambergOsgood,
    plastic_column_buckling_stress,
    plastic_plate_buckling_stress,
)
from .plate import (
    DEFAULT_POISSON_RATIO,
    PlateBendingResult,
    base_plate_thickness_for_bearing,
    clamped_annular_plate_uniform_load,
    clamped_circular_plate_center_load_deflection,
    clamped_circular_plate_thickness_for_pressure,
    clamped_circular_plate_uniform_load,
    clamped_plate_uniform_load,
    plate_buckling_stress,
    plate_compression_buckling_coefficient,
    plate_shear_buckling_coefficient,
    simply_supported_annular_plate_uniform_load,
    simply_supported_circular_plate_center_load_deflection,
    simply_supported_circular_plate_uniform_load,
    simply_supported_plate_center_patch_load,
    simply_supported_plate_uniform_load,
)
from .pn_junction import (
    built_in_potential,
    depletion_width,
    junction_capacitance_per_area,
    junction_peak_electric_field,
)
from .pneumatics import (
    air_receiver_holdup_time,
    air_receiver_volume_for_demand,
    cylinder_air_consumption_per_stroke,
    cylinder_free_air_demand,
)
from .polarization import (
    malus_angle_for_intensity,
    malus_transmitted_intensity,
    unpolarized_transmitted_intensity,
)
from .power_cycles import (
    brake_specific_fuel_consumption,
    brake_thermal_efficiency,
    brayton_cycle_efficiency,
    carnot_efficiency,
    diesel_cycle_efficiency,
    heat_engine_second_law_efficiency,
    mean_effective_pressure,
    otto_cycle_efficiency,
)
from .power_screw import (
    lead_angle,
    power_screw_collar_torque,
    power_screw_efficiency,
    power_screw_is_self_locking,
    power_screw_lower_torque,
    power_screw_raise_load,
    power_screw_raise_torque,
)
from .preloaded_joint import (
    EmbeddingLoss,
    FayingSurface,
    JointMargins,
    PreloadBounds,
    PreloadUncertainty,
    TighteningMethod,
    embedding_preload_loss,
    joint_slip_margin,
    preload_bounds,
    preload_uncertainty_from_tests,
    preloaded_joint_margins,
)
from .pressure_vessel import (
    AllowableStress,
    BranchReinforcement,
    FlangeGasketGeometry,
    FlangeMoments,
    FlangeShapeFactors,
    LooseRingFlangeStress,
    NozzleReinforcement,
    ThickWallSphereStress,
    ThickWallStress,
    ThinWallStress,
    asme_appendix_2_flange_moments,
    asme_appendix_2_flange_stress_scorecard,
    asme_appendix_2_gasket_geometry,
    asme_appendix_2_required_bolt_area,
    asme_appendix_2_ring_flange_stress,
    asme_appendix_2_shape_factors,
    asme_b313_allowable_displacement_stress_range,
    asme_b313_bend_stress_intensification,
    asme_b313_branch_reinforcement,
    asme_b313_branch_reinforcement_scorecard,
    asme_b313_branch_required_reinforcement_area,
    asme_b313_displacement_stress,
    asme_b313_minimum_ordered_wall,
    asme_b313_miter_bend_pressure,
    asme_b313_pipe_pressure,
    asme_b313_pipe_wall_thickness,
    asme_b313_pressure_scorecard,
    asme_conical_head_mawp,
    asme_conical_head_thickness,
    asme_cylinder_mawp,
    asme_cylinder_thickness,
    asme_ellipsoidal_head_mawp,
    asme_ellipsoidal_head_thickness,
    asme_spherical_shell_mawp,
    asme_spherical_shell_thickness,
    asme_torispherical_head_mawp,
    asme_torispherical_head_thickness,
    asme_ug37_nozzle_reinforcement,
    asme_ug37_reinforcement_scorecard,
    cylinder_axial_buckling_stress,
    cylinder_external_pressure_buckling,
    sphere_external_pressure_buckling,
    thick_wall_cylinder,
    thick_wall_cylinder_stress_at_radius,
    thick_wall_sphere,
    thin_wall_cylinder,
    thin_wall_cylinder_diametral_growth,
    thin_wall_sphere_diametral_growth,
    thin_wall_sphere_stress,
    thin_wall_thickness_for_pressure,
)
from .prestressed_concrete import (
    prestress_balanced_load,
    prestress_bottom_fiber_stress,
    prestress_cracking_moment,
    prestress_top_fiber_stress,
)
from .process_capability import (
    expected_defect_rate_ppm,
    process_capability_index,
    process_capability_ratio,
)
from .projectile import (
    projectile_launch_angle_for_range,
    projectile_max_height,
    projectile_range,
    projectile_range_from_height,
    projectile_time_of_flight,
)
from .psychrometrics import (
    adiabatic_mixing_humidity_ratio,
    adiabatic_mixing_temperature,
    coil_bypass_factor,
    cooling_coil_load,
    dew_point_temperature,
    evaporative_cooler_effectiveness,
    humidity_ratio,
    latent_heat_load,
    moist_air_enthalpy,
    moist_air_specific_volume,
    relative_humidity,
    saturation_vapor_pressure,
    sensible_heat_load,
    sensible_heat_ratio,
    wet_bulb_temperature,
)
from .pump import (
    affinity_flow_rate,
    affinity_head,
    affinity_power,
    npsh_available,
    npsh_margin,
    pump_hydraulic_power,
    pump_shaft_power,
    pump_specific_speed,
    pump_suction_specific_speed,
    pump_temperature_rise,
)
from .quantum import (
    de_broglie_wavelength,
    minimum_energy_uncertainty,
    minimum_momentum_uncertainty,
    minimum_position_uncertainty,
    particle_in_box_energy,
    particle_in_box_transition_wavelength,
    photoelectric_max_kinetic_energy,
    photoelectric_threshold_frequency,
)
from .radar import (
    max_unambiguous_range,
    max_unambiguous_velocity,
    radar_average_power,
    radar_doppler_shift,
    radar_max_range,
    radar_range_resolution,
    radar_received_power,
    radial_velocity_from_doppler,
)
from .radiation_pressure import (
    photon_momentum,
    radiation_force,
    radiation_pressure_from_intensity,
)
from .radiation_shielding import (
    half_value_layer,
    radiation_transmission_fraction,
    shield_thickness_for_transmission,
)
from .radioactivity import (
    decay_constant_from_half_life,
    remaining_activity,
    specific_activity,
    time_for_activity_decay,
)
from .rainflow import (
    RainflowCount,
    RainflowCycle,
    rainflow_count,
)
from .random_vibration import (
    LoadCombinationRule,
    RandomVibrationLoad,
    miles_response_grms,
    psd_level,
    psd_overall_grms,
    random_vibration_load,
)
from .reaction_kinetics import (
    first_order_concentration,
    first_order_half_life,
    first_order_time_for_conversion,
    second_order_concentration,
    second_order_half_life,
)
from .reactive_circuit import (
    capacitance_for_reactance,
    capacitive_reactance,
    capacitor_charge,
    capacitor_stored_energy,
    first_order_highpass_gain,
    first_order_lowpass_gain,
    inductance_for_reactance,
    inductive_reactance,
    inductor_stored_energy,
    lc_resonant_frequency,
    parallel_plate_capacitance,
    parallel_plate_field,
    rc_charging_voltage,
    rc_cutoff_frequency,
    rc_time_constant,
    resonator_bandwidth,
    rl_time_constant,
    series_rlc_quality_factor,
)
from .reactor import (
    cstr_conversion_first_order,
    cstr_series_conversion_first_order,
    damkohler_number_first_order,
    pfr_conversion_first_order,
)
from .real_gas import (
    compressibility_factor,
    real_gas_molar_volume,
    reduced_pressure,
    reduced_temperature,
    van_der_waals_cohesion_a,
    van_der_waals_covolume_b,
    van_der_waals_pressure,
)
from .rectifier import (
    capacitor_filter_dc_voltage,
    capacitor_filter_ripple_factor,
    capacitor_filter_ripple_voltage,
    filter_capacitance_for_ripple,
)
from .refrigeration import (
    carnot_cop_cooling,
    carnot_cop_heating,
    coefficient_of_performance,
    compressor_work_of_compression,
    condenser_heat_rejection,
    heat_rejection_ratio,
    refrigerant_mass_flow_rate,
    refrigeration_effect,
    second_law_efficiency,
)
from .reinforced_concrete import (
    rc_beam_nominal_moment,
    rc_beta1,
    rc_column_axial_strength,
    rc_column_balanced_point,
    rc_concrete_shear_strength,
    rc_cracking_moment,
    rc_development_length,
    rc_doubly_reinforced_moment,
    rc_effective_moment_of_inertia,
    rc_max_bar_spacing_crack_control,
    rc_maximum_tension_controlled_steel,
    rc_minimum_flexural_steel,
    rc_net_tensile_strain,
    rc_shear_reinforcement_strength,
    rc_stirrup_spacing_for_shear,
    rc_strength_reduction_factor,
    rc_stress_block_depth,
    rc_t_beam_moment,
    rc_tension_steel_for_moment,
    rc_two_way_shear_strength,
)
from .relativity import (
    length_contraction,
    lorentz_factor,
    relativistic_doppler_frequency,
    relativistic_kinetic_energy,
    relativistic_momentum,
    relativistic_velocity_addition,
    time_dilation,
)
from .reliability import (
    k_out_of_n_reliability,
    parallel_system_mtbf,
    parallel_system_reliability,
    series_system_mtbf,
    series_system_reliability,
    steady_state_availability,
    weibull_hazard_rate,
    weibull_life_for_reliability,
    weibull_mean_life,
    weibull_reliability,
)
from .resistance_welding import (
    spot_weld_current_for_heat,
    spot_weld_heat_generated,
    spot_weld_nugget_melting_energy,
)
from .rigging import (
    sling_horizontal_force,
    sling_leg_tension,
    sling_tension_factor,
    tackle_lead_line_tension,
    tackle_mechanical_advantage,
)
from .rivet import (
    RivetedJointStrength,
    riveted_joint_efficiency,
)
from .road_curve import (
    banked_curve_max_speed,
    braking_distance,
    horizontal_curve_external_distance,
    horizontal_curve_length,
    horizontal_curve_middle_ordinate,
    horizontal_curve_tangent_length,
    ideal_superelevation_rate,
    minimum_curve_radius,
    perception_reaction_distance,
    stopping_sight_distance,
)
from .rocket_propulsion import (
    characteristic_velocity,
    nozzle_expansion_ratio,
    rocket_delta_v,
    rocket_exhaust_velocity,
    rocket_propellant_mass_fraction,
    rocket_specific_impulse,
    rocket_thrust,
    thrust_coefficient,
    thrust_from_coefficient,
)
from .rolling import (
    maximum_draft,
    rolling_contact_length,
    rolling_force,
    rolling_power,
)
from .rotor_momentum import (
    figure_of_merit,
    hover_induced_velocity,
    ideal_hover_power,
)
from .sandwich import (
    CoreKind,
    SandwichMode,
    SandwichPanel,
    SandwichScreen,
    sandwich_local_modes,
)
from .scotch_yoke import (
    scotch_yoke_acceleration,
    scotch_yoke_displacement,
    scotch_yoke_velocity,
)
from .screw_conveyor import (
    screw_conveyor_mass_capacity,
    screw_conveyor_speed_for_capacity,
    screw_conveyor_volumetric_capacity,
)
from .section import (
    CompositeBeamStresses,
    CompoundSection,
    CrossSection,
    bending_stress,
    channel_shear_center,
    composite_beam_bending_stresses,
    compound_plastic_section_modulus,
    compound_section_properties,
    required_section_modulus,
    warping_constant_doubly_symmetric,
)
from .servo import (
    inertia_matching_gear_ratio,
    motor_acceleration_torque,
    reflected_inertia_ratio,
    reflected_load_inertia,
    rms_torque_over_cycle,
    trapezoidal_move_acceleration,
    trapezoidal_move_peak_velocity,
)
from .shear_spinning import (
    shear_spinning_half_angle_for_thickness,
    shear_spinning_reduction,
    shear_spinning_wall_thickness,
)
from .sheetmetal import (
    air_bending_force,
    bend_allowance,
    bend_deduction,
    cup_blank_diameter,
    deep_draw_force,
    draw_ratio,
    flat_pattern_length,
    minimum_bend_radius,
    neutral_axis_radius,
    outside_setback,
    round_hole_punching_force,
    shear_cutting_force,
    springback_factor,
    sprung_bend_angle,
    sprung_bend_radius,
    stripping_force,
)
from .shell_buckling import (
    CylinderLoading,
    cylinder_design_buckling_stress,
    sp8007_knockdown_factor,
)
from .shot_peening import (
    peening_coverage,
    peening_impact_coverage_rate,
    peening_time_for_coverage,
)
from .slider_crank import (
    slider_crank_acceleration,
    slider_crank_displacement,
    slider_crank_piston_side_thrust,
    slider_crank_torque,
    slider_crank_velocity,
)
from .snapfit import (
    PermissibleStrainPoint,
    PermissibleStrainRecord,
    SnapFitStrainScreen,
    snap_fit_deflection_force,
    snap_fit_mating_force,
    snap_fit_permissible_deflection,
    snap_fit_strain,
    snap_fit_strain_screen,
)
from .solar_cell import (
    fill_factor,
    solar_cell_efficiency,
    solar_cell_max_power,
    solar_cell_open_circuit_voltage,
)
from .solar_geometry import (
    air_mass,
    daylight_hours,
    solar_altitude_angle,
    solar_altitude_at_noon,
    solar_declination,
    sunset_hour_angle,
)
from .solar_pv import (
    pv_array_power,
    pv_array_size_for_load,
    pv_cell_temperature,
    pv_daily_energy,
    pv_fill_factor,
    pv_performance_ratio,
    pv_specific_yield,
    pv_temperature_derated_power,
)
from .solar_thermal import (
    collector_stagnation_temperature,
    collector_useful_heat,
    flat_plate_collector_efficiency,
)
from .spectroscopy import (
    absorbance,
    concentration_from_absorbance,
    transmittance_from_absorbance,
)
from .spring import (
    BELLEVILLE_PLATEAU_RATIO,
    SPRING_END_CLAMPED_FREE,
    SPRING_END_FIXED_HINGED,
    SPRING_END_HINGED_HINGED,
    SPRING_END_PARALLEL_PLATES,
    SpringBucklingResult,
    belleville_flat_load,
    belleville_washer_force,
    helical_spring_active_coils_for_rate,
    helical_spring_buckling,
    helical_spring_rate,
    helical_spring_solid_length,
    helical_torsion_spring_rate,
    helical_torsion_spring_stress,
    leaf_spring_rate,
    leaf_spring_stress,
    spiral_spring_rate,
    spiral_spring_stress,
    spring_index,
    spring_shear_stress,
    spring_stored_energy,
    springs_in_parallel,
    springs_in_series,
    wahl_factor,
)
from .strain_gauge import (
    gauge_strain_from_resistance,
    strain_from_bridge_output,
    wheatstone_bridge_output,
)
from .stress import (
    CombinedNormalStress,
    combine_axial_bending,
    concentrated_stress,
    elliptical_hole_stress_concentration,
    max_shear_stress_plane,
    octahedral_shear_stress,
    plane_stress_at_angle,
    principal_angle_plane,
    principal_stresses_3d,
    principal_stresses_plane,
    strength_scorecard,
    tresca_equivalent_stress,
    tresca_principal,
    von_mises_bending_torsion,
    von_mises_plane_stress,
    von_mises_principal,
    yield_safety_factor,
)
from .tank_flow import (
    tank_drain_time,
    torricelli_efflux_velocity,
)
from .temperature_sensor import (
    rtd_resistance,
    rtd_temperature,
    thermistor_beta_constant,
    thermistor_resistance,
    thermistor_temperature,
    thermocouple_temperature_from_voltage,
    thermocouple_voltage,
)
from .thermal import (
    DifferentialThermalStress,
    bimetallic_strip_curvature,
    bimetallic_strip_tip_deflection,
    biot_number,
    brinkman_number,
    circular_source_spreading_resistance,
    cleanliness_factor,
    conduction_thermal_resistance,
    confined_liquid_thermal_pressure,
    constrained_thermal_stress,
    convection_thermal_resistance,
    counterflow_effectiveness,
    counterflow_ntu_for_effectiveness,
    critical_insulation_radius,
    crossed_strings_view_factor,
    crossflow_both_unmixed_effectiveness,
    crossflow_cmax_mixed_effectiveness,
    cylinder_crossflow_convection_coefficient,
    cylindrical_conduction_resistance,
    degree_day_cooling_energy,
    degree_day_heating_energy,
    differential_thermal_stress,
    dittus_boelter_convection_coefficient,
    fin_array_count_for_resistance,
    fin_array_thermal_resistance,
    fin_effectiveness,
    fin_efficiency,
    fin_thermal_resistance,
    flat_plate_forced_convection_coefficient,
    flat_plate_turbulent_convection_coefficient,
    fouling_factor_from_coefficients,
    fourier_number,
    free_thermal_expansion,
    grashof_number,
    guided_cantilever_leg_length,
    heat_exchanger_area_for_duty,
    heat_exchanger_duty,
    heat_exchanger_effectiveness_from_temperatures,
    heat_exchanger_ntu,
    heatsink_thermal_resistance_required,
    horizontal_cylinder_natural_convection_coefficient,
    horizontal_plate_natural_convection_coefficient,
    junction_temperature_scorecard,
    laminar_tube_convection_coefficient,
    log_mean_temperature_difference,
    lumped_capacitance_cooling_time,
    lumped_capacitance_excess_temperature,
    lumped_capacitance_time_constant,
    marangoni_number,
    overall_heat_transfer_coefficient,
    parallel_flow_effectiveness,
    parallel_flow_ntu_for_effectiveness,
    parallel_thermal_resistance,
    peclet_number,
    planetary_equilibrium_temperature,
    radiation_heat_transfer,
    radiation_heat_transfer_coefficient,
    radiation_shield_reduction_factor,
    radiation_two_surface_exchange,
    rayleigh_number,
    richardson_number,
    semi_infinite_solid_surface_flux,
    semi_infinite_solid_temperature_rise,
    series_thermal_resistance,
    shell_and_tube_effectiveness,
    shell_and_tube_lmtd_correction_factor,
    shell_and_tube_ntu_for_effectiveness,
    shrink_fit_assembly_temperature,
    sphere_crossflow_convection_coefficient,
    temperature_rise,
    thermal_buckling_temperature_rise,
    thermal_diffusivity,
    thermal_shock_stress,
    thermal_shock_temperature_limit,
    through_wall_gradient_thermal_stress,
    triaxial_constrained_thermal_stress,
    vertical_plate_natural_convection_coefficient,
    view_factor_reciprocity,
    wien_peak_wavelength,
    wien_temperature_from_peak,
)
from .thermal_noise import (
    johnson_noise_current,
    johnson_noise_power,
    johnson_noise_voltage,
)
from .thermoelectric import (
    peltier_cooling_rate,
    seebeck_voltage,
    thermoelectric_figure_of_merit,
    thermoelectric_max_cop,
    thermoelectric_max_efficiency,
    thermoelectric_max_temperature_difference,
    thermoelectric_zt,
)
from .thermoforming import (
    thermoforming_areal_draw_ratio,
    thermoforming_average_wall_thickness,
    thermoforming_sheet_gauge_for_wall,
)
from .thin_film import (
    optimal_ar_coating_index,
    quarter_wave_thickness,
    single_layer_ar_reflectance,
    thin_film_tuned_wavelength,
)
from .tolerance_stack import (
    rss_tolerance_stack,
    worst_case_tolerance_stack,
)
from .torsion import (
    elliptical_bar_torsional_stress,
    elliptical_bar_twist_angle,
    hollow_shaft_diameter_for_bending_torsion,
    hollow_shaft_torsional_stress,
    hollow_shaft_twist_angle,
    open_section_torsion_constant,
    polar_second_moment_hollow,
    polar_second_moment_solid,
    power_from_torque,
    rectangular_bar_torsion_constant,
    rectangular_bar_torsional_stress,
    rectangular_bar_twist_angle,
    rectangular_tube_enclosed_area,
    rectangular_tube_torsional_stress,
    rectangular_tube_twist_angle,
    shaft_diameter_de_gerber,
    shaft_diameter_de_goodman,
    shaft_diameter_for_bending_torsion,
    shaft_diameter_for_torque,
    shaft_torsional_stiffness,
    shaft_torsional_stress,
    shaft_twist_angle,
    shaft_von_mises_stress,
    thin_closed_tube_torsional_stress,
    thin_open_strip_torsion_constant,
    thin_open_strip_torsional_stress,
    thin_open_strip_twist_angle,
    torque_from_power,
    triangular_bar_torsional_stress,
    triangular_bar_twist_angle,
)
from .transmission_line import (
    coaxial_characteristic_impedance,
    mismatch_loss,
    quarter_wave_transformer_impedance,
    reflection_coefficient,
    reflection_coefficient_from_vswr,
    return_loss,
    voltage_standing_wave_ratio,
)
from .turbomachinery import (
    blade_tip_speed,
    euler_head,
    flow_coefficient,
    impeller_outlet_swirl_velocity,
    stage_loading_coefficient,
    stanitz_slip_factor,
)
from .ultrasonic_testing import (
    near_field_length,
    pulse_echo_thickness,
    ultrasonic_beam_divergence,
)
from .universal_joint import (
    universal_joint_max_speed_ratio,
    universal_joint_speed_fluctuation,
    universal_joint_speed_ratio,
)
from .vacuum_electronics import (
    child_langmuir_current_density,
    schottky_barrier_lowering,
    thermionic_current_density,
)
from .vacuum_system import (
    aperture_molecular_conductance,
    effective_pumping_speed,
    molecular_flow_tube_conductance,
    vacuum_pump_down_time,
    vacuum_throughput,
)
from .vapor_liquid_equilibrium import (
    equilibrium_vapor_mole_fraction,
    fenske_minimum_stages,
    gilliland_actual_stages,
    henry_law_partial_pressure,
    raoult_partial_pressure,
    relative_volatility,
    underwood_minimum_reflux,
)
from .vehicle import (
    ackermann_steer_angle,
    grade_resistance_force,
    rolling_resistance_force,
    tractive_power,
)
from .vehicle_stability import (
    lateral_load_transfer,
    rollover_threshold_speed,
    static_stability_factor,
    understeer_gradient,
    vehicle_characteristic_speed,
)
from .ventilation import (
    air_changes_per_hour,
    airflow_for_air_changes,
    breathing_zone_outdoor_airflow,
    dilution_airflow,
)
from .vortex_shedding import (
    lock_in_velocity,
    reduced_velocity,
    scruton_number,
    vortex_shedding_frequency,
)
from .wave import (
    frequency_from_wavelength,
    wave_speed,
    wavelength_from_frequency,
)
from .waveguide import (
    rectangular_waveguide_cutoff_frequency,
    rectangular_waveguide_mode_cutoff_frequency,
    waveguide_group_velocity,
    waveguide_guide_wavelength,
    waveguide_phase_velocity,
    waveguide_te_wave_impedance,
    waveguide_tm_wave_impedance,
)
from .wear import (
    archard_wear_depth,
    archard_wear_volume,
    sliding_contact_pv,
    sliding_distance_for_wear_depth,
)
from .weld import (
    FILLET_THROAT_FACTOR,
    eccentric_weld_group_peak_stress,
    fillet_weld_design_strength,
    fillet_weld_directional_strength,
    fillet_weld_leg_for_load,
    fillet_weld_throat_stress,
    weld_base_metal_shear_strength,
)
from .welding_heat import (
    carbon_equivalent_iiw,
    weld_arc_power,
    weld_heat_input,
    weld_travel_speed_for_heat_input,
)
from .winch import (
    drum_line_pull,
    drum_rope_capacity,
    drum_working_radius,
)
from .wind_power import (
    BETZ_LIMIT,
    actuator_disc_power_coefficient,
    actuator_disc_thrust_coefficient,
    capacity_factor,
    wind_power_density,
    wind_shear_speed,
    wind_turbine_power,
    wind_turbine_rotor_thrust,
    wind_turbine_tip_speed_ratio,
)
from .wing_aerodynamics import (
    finite_wing_lift_curve_slope,
    glide_range,
    induced_drag_coefficient,
    lift_coefficient_required,
    lift_force,
    lift_to_drag_ratio,
    stall_speed,
    wing_loading,
)
from .wire_drawing import (
    wire_drawing_force,
    wire_drawing_max_reduction,
    wire_drawing_stress,
)
from .wire_rope import (
    minimum_sheave_diameter_for_bending_stress,
    wire_rope_bending_stress,
    wire_rope_equivalent_bending_load,
    wire_rope_sheave_pressure,
)
from .work_energy import (
    gravitational_potential_energy,
    kinetic_energy,
    mechanical_power,
    work_done,
)
from .worm import (
    worm_gear_efficiency,
    worm_gear_ratio,
    worm_is_self_locking,
    worm_lead_angle,
    worm_output_torque,
    worm_separating_force,
    worm_tangential_force,
)

__all__ = [
    "DEFAULT_POISSON_RATIO",
    "AlloyProperties",
    "AluminumCompressionStrength",
    "AluminumLimitState",
    "BucklingConstants",
    "EdgeSupport",
    "TemperGroup",
    "DesignCategory",
    "ServiceClass",
    "BTH1Allowables",
    "service_class_for_cycles",
    "bth1_allowable_stresses",
    "bth1_member_scorecard",
    "bth1_fatigue_scorecard",
    "BTH1LimitState",
    "LifterMemberStress",
    "LifterPinPlate",
    "LifterDevice",
    "bth1_allowable_for",
    "bth1_pin_plate_scorecard",
    "screen_lifter_device",
    "aluminum_buckling_constants",
    "aluminum_buckling_stress",
    "aluminum_combined_interaction",
    "aluminum_elastic_local_buckling_stress",
    "aluminum_compression_scorecard",
    "aluminum_compression_strength",
    "aluminum_lateral_torsional_moment",
    "aluminum_local_buckling_stress",
    "aluminum_member_buckling_stress",
    "aluminum_tension_stress",
    "rule_of_mixtures_modulus",
    "rule_of_mixtures_strength",
    "transverse_modulus_inverse_rule",
    "composite_major_poisson_ratio",
    "composite_shear_modulus_inverse_rule",
    "composite_longitudinal_cte",
    "critical_fiber_length",
    "tsai_hill_failure_index",
    "off_axis_modulus",
    "fiber_volume_fraction_from_weight_fraction",
    "Lamina",
    "Ply",
    "LaminateStiffness",
    "PlyResult",
    "LaminateResponse",
    "PlyFailure",
    "FirstPlyFailure",
    "reduced_stiffness",
    "transformed_reduced_stiffness",
    "laminate_stiffness",
    "laminate_response",
    "first_ply_failure",
    "LoadCombinationRule",
    "RandomVibrationLoad",
    "psd_overall_grms",
    "psd_level",
    "miles_response_grms",
    "random_vibration_load",
    "CylinderLoading",
    "sp8007_knockdown_factor",
    "cylinder_design_buckling_stress",
    "TighteningMethod",
    "FayingSurface",
    "PreloadUncertainty",
    "PreloadBounds",
    "JointMargins",
    "preload_uncertainty_from_tests",
    "preload_bounds",
    "preloaded_joint_margins",
    "joint_slip_margin",
    "EmbeddingLoss",
    "embedding_preload_loss",
    "CripplingSection",
    "CripplingStress",
    "gerard_crippling_stress",
    "RambergOsgood",
    "PlateEdge",
    "PlasticBuckling",
    "plastic_column_buckling_stress",
    "plastic_plate_buckling_stress",
    "LugChartValue",
    "LugMode",
    "LugAllowable",
    "LugObliqueAllowable",
    "lug_shape_parameter",
    "lug_axial_allowable",
    "lug_transverse_allowable",
    "lug_bushing_allowable",
    "lug_oblique_allowable",
    "lug_scorecard",
    "lug_oblique_scorecard",
    "ConcreteCondition",
    "InstallationSafety",
    "AnchorLoading",
    "EdgeReinforcement",
    "DeclaredAnchorResistance",
    "ConcreteAnchorResistance",
    "critical_spacing",
    "concrete_cone_tension_resistance",
    "pull_out_tension_resistance",
    "pry_out_shear_resistance",
    "concrete_edge_shear_resistance",
    "concrete_anchor_scorecard",
    "concrete_anchor_interaction_scorecard",
    "ShearPlane",
    "GroupFastener",
    "FastenerLoad",
    "FastenerGroupResult",
    "fastener_group_loads",
    "CoreKind",
    "SandwichPanel",
    "SandwichMode",
    "SandwichScreen",
    "sandwich_local_modes",
    "ExcitationBand",
    "ModeSeparation",
    "modal_separation",
    "MountedItem",
    "MountedItemLoad",
    "DropScreen",
    "drop_screen",
    "RainflowCycle",
    "RainflowCount",
    "rainflow_count",
    "MeanStressCorrection",
    "BasquinCurve",
    "DutyEvent",
    "StressBlock",
    "EventDamage",
    "DutyCycleDamage",
    "duty_cycle_damage",
    "CreepModulusPoint",
    "CreepModulusRecord",
    "PlasticRetention",
    "retention_after_creep",
    "bearing_capacity_factors",
    "bearing_depth_factors",
    "bearing_inclination_factors",
    "bearing_shape_factors",
    "consolidation_settlement",
    "consolidation_time",
    "consolidation_time_factor",
    "critical_hydraulic_gradient",
    "darcy_seepage_flow",
    "eccentric_base_pressure",
    "infinite_slope_factor_of_safety",
    "janssen_silo_pressure",
    "piping_factor_of_safety",
    "pile_allowable_capacity",
    "pile_group_efficiency",
    "pile_end_bearing_capacity",
    "pile_skin_friction_capacity",
    "rankine_active_pressure_cohesive",
    "coulomb_active_earth_pressure_coefficient",
    "rankine_earth_pressure_coefficient",
    "at_rest_earth_pressure_coefficient",
    "overconsolidated_at_rest_coefficient",
    "rankine_lateral_thrust",
    "rankine_passive_pressure_cohesive",
    "rankine_sloped_backfill_coefficient",
    "allowable_bearing_from_ultimate",
    "required_spread_footing_area",
    "retaining_wall_overturning_factor",
    "retaining_wall_sliding_factor",
    "seepage_velocity",
    "boussinesq_point_load_stress",
    "tension_crack_depth",
    "terzaghi_bearing_capacity",
    "vertical_stress_increase_2to1",
    "watt_governor_height",
    "watt_governor_speed",
    "porter_governor_height",
    "gravitational_force",
    "surface_gravity",
    "gravitational_parameter",
    "circular_channel_properties",
    "critical_depth_rectangular",
    "froude_number",
    "hydraulic_jump_downstream_depth",
    "hydraulic_jump_energy_loss",
    "hydraulic_radius",
    "manning_flow_rate",
    "affinity_flow_rate",
    "affinity_head",
    "affinity_power",
    "npsh_available",
    "npsh_margin",
    "pump_hydraulic_power",
    "pump_shaft_power",
    "pump_specific_speed",
    "pump_temperature_rise",
    "pump_suction_specific_speed",
    "blade_tip_speed",
    "impeller_outlet_swirl_velocity",
    "euler_head",
    "flow_coefficient",
    "stage_loading_coefficient",
    "stanitz_slip_factor",
    "near_field_length",
    "ultrasonic_beam_divergence",
    "pulse_echo_thickness",
    "universal_joint_speed_ratio",
    "universal_joint_max_speed_ratio",
    "universal_joint_speed_fluctuation",
    "thermionic_current_density",
    "schottky_barrier_lowering",
    "child_langmuir_current_density",
    "vacuum_pump_down_time",
    "molecular_flow_tube_conductance",
    "aperture_molecular_conductance",
    "effective_pumping_speed",
    "vacuum_throughput",
    "raoult_partial_pressure",
    "henry_law_partial_pressure",
    "relative_volatility",
    "equilibrium_vapor_mole_fraction",
    "fenske_minimum_stages",
    "underwood_minimum_reflux",
    "gilliland_actual_stages",
    "capacitor_stored_energy",
    "inductor_stored_energy",
    "lc_resonant_frequency",
    "capacitive_reactance",
    "capacitance_for_reactance",
    "inductance_for_reactance",
    "inductive_reactance",
    "rc_time_constant",
    "rl_time_constant",
    "first_order_highpass_gain",
    "first_order_lowpass_gain",
    "rc_charging_voltage",
    "rc_cutoff_frequency",
    "series_rlc_quality_factor",
    "resonator_bandwidth",
    "damkohler_number_first_order",
    "pfr_conversion_first_order",
    "cstr_conversion_first_order",
    "cstr_series_conversion_first_order",
    "compressibility_factor",
    "real_gas_molar_volume",
    "reduced_temperature",
    "reduced_pressure",
    "van_der_waals_pressure",
    "van_der_waals_cohesion_a",
    "van_der_waals_covolume_b",
    "capacitor_filter_dc_voltage",
    "capacitor_filter_ripple_factor",
    "capacitor_filter_ripple_voltage",
    "filter_capacitance_for_ripple",
    "parallel_plate_capacitance",
    "capacitor_charge",
    "parallel_plate_field",
    "thermal_voltage",
    "diode_current",
    "diode_voltage",
    "led_resistor_power",
    "led_series_resistor",
    "built_in_potential",
    "depletion_width",
    "junction_capacitance_per_area",
    "junction_peak_electric_field",
    "buck_output_voltage",
    "boost_output_voltage",
    "buck_boost_output_voltage",
    "buck_duty_cycle_for_output",
    "boost_duty_cycle_for_output",
    "buck_boost_duty_cycle_for_output",
    "buck_inductor_peak_current",
    "buck_inductor_ripple_current",
    "buck_output_voltage_ripple",
    "buck_minimum_inductance_for_ccm",
    "dc_motor_back_emf",
    "dc_motor_torque",
    "dc_motor_terminal_voltage",
    "johnson_noise_voltage",
    "johnson_noise_power",
    "johnson_noise_current",
    "noninverting_gain",
    "inverting_gain",
    "gain_bandwidth_limited_bandwidth",
    "slew_rate_full_power_bandwidth",
    "rise_time_from_bandwidth",
    "steady_diffusion_flux",
    "diffusion_length",
    "diffusion_time",
    "error_function_concentration",
    "stokes_einstein_diffusivity",
    "bragg_angle",
    "bragg_plane_spacing",
    "grating_diffraction_angle",
    "grating_resolving_power",
    "grating_resolved_wavelength_separation",
    "grating_angular_dispersion",
    "quarter_wave_thickness",
    "optimal_ar_coating_index",
    "single_layer_ar_reflectance",
    "thin_film_tuned_wavelength",
    "rss_tolerance_stack",
    "worst_case_tolerance_stack",
    "fresnel_normal_reflectance",
    "fresnel_s_reflectance",
    "fresnel_p_reflectance",
    "slab_transmittance",
    "brewster_angle",
    "friction_force",
    "angle_of_repose",
    "force_to_slide_up_incline",
    "reversible_cell_voltage",
    "thermodynamic_efficiency",
    "voltage_efficiency",
    "manning_flow_velocity",
    "broad_crested_weir_flow",
    "minimum_specific_energy_rectangular",
    "rational_method_peak_runoff",
    "rectangular_weir_flow",
    "specific_energy",
    "trapezoidal_channel_properties",
    "triangular_weir_flow",
    "circular_orbit_velocity",
    "orbital_period",
    "escape_velocity",
    "hohmann_first_burn_delta_v",
    "hohmann_phase_angle",
    "hohmann_second_burn_delta_v",
    "hohmann_transfer_time",
    "vis_viva_velocity",
    "orbit_specific_energy",
    "semi_major_axis_from_apsides",
    "synodic_period",
    "cavitation_number",
    "darcy_friction_factor",
    "darcy_weisbach_head_loss",
    "dean_number",
    "graetz_number",
    "hagen_poiseuille_flow_rate",
    "hagen_poiseuille_pressure_drop",
    "hagen_poiseuille_radius_for_flow",
    "hazen_williams_flow_capacity",
    "hazen_williams_head_loss",
    "hydraulic_diameter",
    "joukowsky_surge_pressure",
    "laminar_hydrodynamic_entry_length",
    "laminar_thermal_entry_length",
    "turbulent_entry_length",
    "turbulent_boundary_layer_thickness",
    "turbulent_plate_drag_coefficient",
    "turbulent_skin_friction_coefficient",
    "minor_loss_head",
    "pipe_pressure_drop",
    "pressure_wave_speed",
    "reynolds_number",
    "surge_wave_period",
    "womersley_number",
    "wall_shear_stress",
    "differential_pressure_for_flow",
    "obstruction_meter_flow_rate",
    "orifice_permanent_pressure_loss",
    "pitot_velocity",
    "dynamic_pressure",
    "bond_number",
    "buoyant_force",
    "capillary_number",
    "capillary_rise",
    "center_of_pressure_depth",
    "hydrostatic_force_on_plane",
    "hydrostatic_pressure",
    "metacentric_height",
    "morton_number",
    "ohnesorge_number",
    "righting_moment",
    "stack_effect_pressure",
    "weber_number",
    "adiabatic_compression_power",
    "adiabatic_discharge_temperature",
    "compressor_volumetric_efficiency",
    "ideal_gas_density",
    "isothermal_compression_power",
    "multistage_compression_power",
    "optimal_stage_pressure_ratio",
    "sutherland_viscosity",
    "sutherland_thermal_conductivity",
    "prandtl_number",
    "rms_molecular_speed",
    "mean_molecular_speed",
    "most_probable_molecular_speed",
    "mean_free_path",
    "knudsen_number",
    "air_receiver_holdup_time",
    "air_receiver_volume_for_demand",
    "cylinder_air_consumption_per_stroke",
    "cylinder_free_air_demand",
    "malus_transmitted_intensity",
    "malus_angle_for_intensity",
    "unpolarized_transmitted_intensity",
    "adiabatic_mixing_temperature",
    "adiabatic_mixing_humidity_ratio",
    "coil_bypass_factor",
    "cooling_coil_load",
    "evaporative_cooler_effectiveness",
    "wet_bulb_temperature",
    "dew_point_temperature",
    "humidity_ratio",
    "sensible_heat_load",
    "latent_heat_load",
    "sensible_heat_ratio",
    "moist_air_enthalpy",
    "moist_air_specific_volume",
    "relative_humidity",
    "saturation_vapor_pressure",
    "carnot_cop_cooling",
    "carnot_cop_heating",
    "coefficient_of_performance",
    "second_law_efficiency",
    "refrigeration_effect",
    "compressor_work_of_compression",
    "condenser_heat_rejection",
    "heat_rejection_ratio",
    "refrigerant_mass_flow_rate",
    "cooling_tower_range",
    "cooling_tower_approach",
    "cooling_tower_blowdown_rate",
    "cooling_tower_evaporation_rate",
    "cooling_tower_makeup_rate",
    "cooling_tower_effectiveness",
    "coriolis_acceleration",
    "coriolis_parameter",
    "ekman_number",
    "foucault_precession_period",
    "rossby_number",
    "conveyor_mass_flow",
    "belt_speed_for_capacity",
    "conveyor_lift_power",
    "TR12_CITATION",
    "BEARING_FORMULA_CITATION",
    "YieldMode",
    "ShearPlanes",
    "DOUBLE_SHEAR_MODES",
    "DowelConnection",
    "ModeCapacity",
    "DowelYield",
    "dowel_yield_capacity",
    "dowel_bearing_strength",
    "hankinson_bearing_strength",
    "ANCHORAGE_METHOD",
    "AnchorPosition",
    "AnchorDemand",
    "AnchorageDemand",
    "anchor_pattern_demand",
    "DIRECTION_SWEEP_STEPS",
    "governing_anchor_direction",
    "FrameAnchorDemand",
    "FrameAnchorage",
    "frame_anchor_demand",
    "ComponentForceEdition",
    "ForceBound",
    "TabulatedCoefficient",
    "ComponentForce",
    "LateralLoadCase",
    "height_amplification_factor",
    "structure_ductility_reduction_factor",
    "component_seismic_design_force_asce_7_16",
    "component_seismic_design_force_asce_7_22",
    "component_vertical_seismic_force",
    "governing_lateral_load_case",
    "archimedes_number",
    "galilei_number",
    "drag_force",
    "jet_impact_force",
    "sphere_drag_coefficient",
    "stokes_settling_velocity",
    "stokes_drag_force",
    "terminal_velocity",
    "drilling_material_removal_rate",
    "drilling_torque",
    "drilling_feed_for_torque_limit",
    "tank_drain_time",
    "torricelli_efflux_velocity",
    "rtd_resistance",
    "rtd_temperature",
    "thermistor_resistance",
    "thermistor_temperature",
    "thermistor_beta_constant",
    "thermocouple_voltage",
    "thermocouple_temperature_from_voltage",
    "choked_mass_flow_rate",
    "critical_pressure_ratio",
    "eckert_number",
    "isentropic_area_ratio",
    "stagnation_pressure_ratio",
    "stagnation_density_ratio",
    "mach_number",
    "speed_of_sound",
    "stagnation_temperature_ratio",
    "normal_shock_downstream_mach",
    "normal_shock_pressure_ratio",
    "normal_shock_temperature_ratio",
    "normal_shock_density_ratio",
    "normal_shock_stagnation_pressure_ratio",
    "prandtl_meyer_angle",
    "mach_angle",
    "maximum_turning_angle",
    "film_condensation_vertical_plate_coefficient",
    "film_condensation_horizontal_tube_coefficient",
    "condensation_rate",
    "jakob_number",
    "condensation_modified_latent_heat",
    "condensation_tube_bank_coefficient",
    "apparent_power_three_phase",
    "conductor_resistance",
    "line_current_for_power",
    "motor_full_load_current",
    "motor_branch_circuit_ampacity",
    "motor_synchronous_speed",
    "motor_slip",
    "motor_slip_frequency",
    "motor_locked_rotor_current",
    "capacitance_for_reactive_power",
    "power_factor_correction_kvar",
    "skin_depth",
    "three_phase_power",
    "transformer_full_load_current",
    "transformer_available_fault_current",
    "transformer_secondary_voltage",
    "transformer_secondary_current",
    "transformer_reflected_impedance",
    "transformer_efficiency",
    "transformer_maximum_efficiency_load_fraction",
    "transformer_voltage_regulation",
    "ground_rod_resistance",
    "parallel_ground_electrodes_resistance",
    "voltage_drop_single_phase",
    "voltage_drop_three_phase",
    "motional_emf",
    "faraday_induced_emf",
    "self_induced_emf",
    "mutual_inductance_emf",
    "coupling_coefficient",
    "electroplating_mass_deposited",
    "electroplating_deposition_thickness",
    "electroplating_time_for_thickness",
    "coulomb_force",
    "electric_field_point_charge",
    "electric_potential_point_charge",
    "ModuleScope",
    "CarbonFactor",
    "CarbonContribution",
    "EmbodiedCarbonEstimate",
    "material_loss_mass",
    "carbon_contribution",
    "embodied_carbon_estimate",
    "embodied_carbon_scorecard",
    "carbon_factor_from_openepd",
    "with_declared_factors",
    "electric_field_energy_density",
    "coaxial_capacitance",
    "coaxial_characteristic_impedance",
    "battery_bank_capacity",
    "usable_battery_energy",
    "battery_backup_time",
    "battery_round_trip_efficiency",
    "battery_delivered_energy",
    "c_rate",
    "current_from_c_rate",
    "discharge_time_from_c_rate",
    "present_value",
    "future_value",
    "annuity_present_value",
    "annuity_future_value",
    "loan_payment",
    "simple_payback_period",
    "declining_balance_depreciation",
    "discounted_payback_period",
    "net_present_value",
    "benefit_cost_ratio",
    "straight_line_depreciation",
    "peukert_runtime",
    "peukert_effective_capacity",
    "peukert_exponent_from_two_rates",
    "exergy_of_heat",
    "flow_exergy",
    "irreversibility_from_entropy_generation",
    "entropy_generation_heat_transfer",
    "extrusion_ratio",
    "extrusion_pressure",
    "extrusion_force",
    "fill_factor",
    "solar_cell_max_power",
    "solar_cell_open_circuit_voltage",
    "solar_cell_efficiency",
    "solar_declination",
    "daylight_hours",
    "solar_altitude_at_noon",
    "solar_altitude_angle",
    "sunset_hour_angle",
    "air_mass",
    "pv_array_power",
    "pv_daily_energy",
    "pv_fill_factor",
    "pv_array_size_for_load",
    "pv_cell_temperature",
    "pv_temperature_derated_power",
    "pv_specific_yield",
    "pv_performance_ratio",
    "flat_plate_collector_efficiency",
    "collector_useful_heat",
    "collector_stagnation_temperature",
    "hydro_net_head",
    "hydro_turbine_power",
    "hydro_flow_for_power",
    "tidal_barrage_energy",
    "turbine_specific_speed",
    "tidal_average_power",
    "ideal_gas_pressure",
    "ideal_gas_volume",
    "ideal_gas_moles",
    "ideal_gas_temperature",
    "hydraulic_pump_flow_rate",
    "hydraulic_motor_torque",
    "hydraulic_motor_speed",
    "hydraulic_press_transmitted_pressure",
    "hydraulic_press_output_force",
    "hydraulic_press_input_stroke",
    "accumulator_size_for_volume",
    "accumulator_usable_volume",
    "henderson_hasselbalch_ph",
    "buffer_ratio_for_ph",
    "inverse_square_attenuation",
    "coincidence_critical_frequency",
    "composite_transmission_loss",
    "mass_law_transmission_loss",
    "room_constant",
    "critical_distance",
    "room_sound_pressure_level",
    "noise_dose_fraction",
    "permissible_exposure_time",
    "sabine_reverberation_time",
    "eyring_reverberation_time",
    "schroeder_frequency",
    "sound_level_sum",
    "sound_power_level_from_intensity",
    "sound_pressure_from_power_level",
    "acoustic_impedance",
    "acoustic_reflection_coefficient",
    "acoustic_transmission_coefficient",
    "helmholtz_resonator_frequency",
    "open_pipe_resonance_frequency",
    "closed_pipe_resonance_frequency",
    "doppler_shifted_frequency",
    "beat_frequency",
    "doppler_velocity_from_shift",
    "mach_cone_angle",
    "masonry_allowable_axial_stress",
    "masonry_allowable_flexural_stress",
    "masonry_column_axial_capacity",
    "masonry_combined_stress_ratio",
    "lap_joint_average_shear_stress",
    "cylindrical_bond_axial_capacity",
    "cylindrical_bond_torque_capacity",
    "antenna_far_field_distance",
    "free_space_path_loss",
    "received_power",
    "max_line_of_sight_range",
    "fresnel_zone_radius",
    "aperture_antenna_gain",
    "effective_aperture",
    "aperture_efficiency",
    "parabolic_beamwidth",
    "radiation_resistance_short_dipole",
    "dish_diameter_for_gain",
    "shannon_capacity",
    "shannon_required_bandwidth",
    "nyquist_channel_capacity",
    "spectral_efficiency",
    "shannon_minimum_eb_n0",
    "gibbs_free_energy_change",
    "equilibrium_constant",
    "vant_hoff_constant_ratio",
    "centripetal_acceleration",
    "centripetal_force",
    "maximum_cornering_speed",
    "hydraulic_retention_time",
    "surface_overflow_rate",
    "weir_loading_rate",
    "clausius_clapeyron_vapor_pressure",
    "clausius_clapeyron_enthalpy_of_vaporization",
    "clausius_clapeyron_boiling_temperature",
    "noise_factor_from_figure",
    "receiver_minimum_detectable_signal",
    "cascade_noise_factor",
    "equivalent_noise_temperature",
    "reflection_coefficient",
    "voltage_standing_wave_ratio",
    "return_loss",
    "mismatch_loss",
    "reflection_coefficient_from_vswr",
    "quarter_wave_transformer_impedance",
    "rectangular_waveguide_cutoff_frequency",
    "rectangular_waveguide_mode_cutoff_frequency",
    "waveguide_guide_wavelength",
    "waveguide_phase_velocity",
    "waveguide_group_velocity",
    "waveguide_te_wave_impedance",
    "waveguide_tm_wave_impedance",
    "plasma_frequency",
    "debye_length",
    "plasma_parameter",
    "alfven_speed",
    "plasma_beta",
    "cyclotron_frequency",
    "larmor_radius",
    "cyclotron_mass_from_frequency",
    "quantization_snr",
    "quantization_step",
    "quantization_noise_voltage",
    "oversampling_snr_gain",
    "oversampling_ratio_for_bits",
    "aperture_jitter_snr_limit",
    "effective_number_of_bits",
    "maximum_power_transfer",
    "ohms_law_voltage",
    "resistive_power",
    "parallel_resistance",
    "arrhenius_rate_constant",
    "arrhenius_rate_ratio",
    "arrhenius_activation_energy",
    "barometric_altitude",
    "barometric_pressure",
    "lapse_rate_pressure",
    "scale_height",
    "bohr_energy_level",
    "bohr_orbit_radius",
    "rydberg_transition_wavelength",
    "moseley_k_alpha_wavelength",
    "CompactnessClass",
    "classify_flexural_element",
    "flexural_flange_slenderness_limits",
    "flexural_web_slenderness_limits",
    "SectionClass",
    "PartStress",
    "FlangeTip",
    "en1993_epsilon",
    "internal_part_class",
    "outstand_flange_class",
    "angle_in_compression_class",
    "tubular_section_class",
    "rolled_i_section_class",
    "bending_and_compression_web_parameters",
    "rolled_box_section_class",
    "NationalParameter",
    "NationallyDeterminedParameter",
    "NationalAnnex",
    "recommended_annex",
    "national_annex",
    "TensionGoverned",
    "TensionResistance",
    "bolt_tension_resistance",
    "tension_resistance",
    "compression_resistance",
    "bending_resistance",
    "shear_resistance",
    "hollow_section_shear_area",
    "i_section_shear_area",
    "shear_buckling_check_needed",
    "shear_reduction_rho",
    "bending_resistance_with_shear",
    "axial_reduction_negligible",
    "reduced_plastic_moment_major",
    "reduced_plastic_moment_minor",
    "biaxial_bending_utilisation",
    "EuropeanBucklingCurve",
    "BoltCategory",
    "BoltClass",
    "BoltPosition",
    "FrictionClass",
    "HoleType",
    "BoltShearPlane",
    "bearing_factor_alpha_b",
    "bearing_factor_k1",
    "bearing_resistance",
    "bolt_strengths",
    "category_requirements",
    "combined_shear_and_tension",
    "preload_force",
    "preloadable_class_for_category",
    "punching_shear_resistance",
    "shear_factor",
    "shear_resistance_per_plane",
    "slip_factor",
    "slip_resistance",
    "bolt_tension_resistance",
    "InteractionMethod",
    "TorsionalSusceptibility",
    "axial_utilisation",
    "beam_column_utilisations",
    "equivalent_uniform_moment_factor",
    "hollow_section_kzy_allowance",
    "interaction_factor_kyy",
    "interaction_factor_kyz",
    "interaction_factor_kzy",
    "interaction_factor_kzz",
    "FilletWeldMethod",
    "WeldedSteelGrade",
    "fillet_weld_design_shear_strength",
    "fillet_weld_throat_components",
    "fillet_weld_utilisations",
    "weld_correlation_factor",
    "curve_imperfection_factor",
    "reference_slenderness",
    "non_dimensional_slenderness",
    "buckling_reduction_factor",
    "flexural_buckling_resistance",
    "buckling_may_be_neglected",
    "rolled_i_flexural_buckling_curve",
    "lateral_torsional_curve",
    "lateral_torsional_slenderness",
    "lateral_torsional_reduction_rolled",
    "lateral_torsional_buckling_resistance",
    "axial_stress",
    "axial_elongation",
    "axial_stiffness",
    "circular_area",
    "required_axial_area",
    "ball_screw_drive_torque",
    "ball_screw_back_drive_torque",
    "BeamBendingResult",
    "cantilever_center_patch_load",
    "cantilever_end_load",
    "cantilever_end_moment",
    "cantilever_offset_load",
    "cantilever_offset_moment",
    "cantilever_partial_uniform_load",
    "cantilever_triangular_load",
    "cantilever_triangular_load_peak_at_tip",
    "cantilever_uniform_load",
    "simply_supported_center_load",
    "simply_supported_center_patch_load",
    "simply_supported_end_moment",
    "simply_supported_offset_load",
    "simply_supported_offset_moment",
    "simply_supported_offset_moment_deflection_at",
    "simply_supported_offset_moment_slope_at",
    "simply_supported_partial_uniform_load",
    "simply_supported_symmetric_point_loads",
    "simply_supported_triangular_load",
    "simply_supported_uniform_load",
    "fixed_fixed_center_load",
    "fixed_fixed_center_patch_load",
    "fixed_fixed_offset_load",
    "fixed_fixed_partial_uniform_load",
    "fixed_fixed_triangular_load",
    "fixed_fixed_uniform_load",
    "fixed_pinned_center_load",
    "fixed_pinned_center_patch_load",
    "fixed_pinned_end_moment",
    "fixed_pinned_offset_load",
    "fixed_pinned_partial_uniform_load",
    "fixed_pinned_triangular_load",
    "fixed_pinned_triangular_load_peak_at_prop",
    "fixed_pinned_uniform_load",
    "overhang_tip_load",
    "overhang_uniform_load",
    "rectangular_second_moment",
    "circular_second_moment",
    "hollow_circular_second_moment",
    "rectangular_tube_second_moment",
    "i_section_second_moment",
    "rectangular_plastic_section_modulus",
    "circular_plastic_section_modulus",
    "hollow_circular_plastic_section_modulus",
    "rectangular_tube_plastic_section_modulus",
    "i_section_minor_axis_plastic_section_modulus",
    "i_section_plastic_section_modulus",
    "plastic_moment",
    "simply_supported_plastic_collapse_load",
    "fixed_fixed_plastic_collapse_load",
    "simply_supported_center_load_support_slope",
    "simply_supported_offset_load_deflection_at",
    "simply_supported_offset_load_slope_at",
    "simply_supported_uniform_load_support_slope",
    "cantilever_end_load_tip_slope",
    "cantilever_uniform_load_tip_slope",
    "simply_supported_plastic_collapse_udl",
    "fixed_fixed_plastic_collapse_udl",
    "propped_cantilever_plastic_collapse_load",
    "propped_cantilever_plastic_collapse_udl",
    "CrossSection",
    "bending_stress",
    "required_section_modulus",
    "CompositeBeamStresses",
    "composite_beam_bending_stresses",
    "channel_shear_center",
    "warping_constant_doubly_symmetric",
    "CompoundSection",
    "compound_section_properties",
    "compound_plastic_section_modulus",
    "neutral_axis_radius",
    "bend_allowance",
    "outside_setback",
    "bend_deduction",
    "flat_pattern_length",
    "minimum_bend_radius",
    "air_bending_force",
    "shear_cutting_force",
    "round_hole_punching_force",
    "stripping_force",
    "peening_impact_coverage_rate",
    "peening_coverage",
    "peening_time_for_coverage",
    "cup_blank_diameter",
    "draw_ratio",
    "deep_draw_force",
    "springback_factor",
    "sprung_bend_radius",
    "sprung_bend_angle",
    "RivetedJointStrength",
    "riveted_joint_efficiency",
    "minimum_curve_radius",
    "ideal_superelevation_rate",
    "banked_curve_max_speed",
    "braking_distance",
    "horizontal_curve_tangent_length",
    "horizontal_curve_length",
    "horizontal_curve_external_distance",
    "horizontal_curve_middle_ordinate",
    "perception_reaction_distance",
    "stopping_sight_distance",
    "rocket_exhaust_velocity",
    "rocket_thrust",
    "rocket_specific_impulse",
    "rocket_delta_v",
    "rocket_propellant_mass_fraction",
    "characteristic_velocity",
    "nozzle_expansion_ratio",
    "thrust_coefficient",
    "thrust_from_coefficient",
    "maximum_draft",
    "rolling_contact_length",
    "rolling_force",
    "rolling_power",
    "hover_induced_velocity",
    "ideal_hover_power",
    "figure_of_merit",
    "rc_stress_block_depth",
    "rc_beam_nominal_moment",
    "rc_doubly_reinforced_moment",
    "rc_t_beam_moment",
    "rc_tension_steel_for_moment",
    "rc_concrete_shear_strength",
    "rc_shear_reinforcement_strength",
    "rc_stirrup_spacing_for_shear",
    "rc_column_axial_strength",
    "rc_column_balanced_point",
    "rc_beta1",
    "rc_net_tensile_strain",
    "rc_strength_reduction_factor",
    "rc_development_length",
    "rc_max_bar_spacing_crack_control",
    "rc_minimum_flexural_steel",
    "rc_maximum_tension_controlled_steel",
    "rc_two_way_shear_strength",
    "rc_cracking_moment",
    "rc_effective_moment_of_inertia",
    "spot_weld_heat_generated",
    "spot_weld_current_for_heat",
    "spot_weld_nugget_melting_energy",
    "sling_tension_factor",
    "sling_leg_tension",
    "sling_horizontal_force",
    "tackle_mechanical_advantage",
    "tackle_lead_line_tension",
    "reflected_load_inertia",
    "reflected_inertia_ratio",
    "motor_acceleration_torque",
    "inertia_matching_gear_ratio",
    "rms_torque_over_cycle",
    "trapezoidal_move_peak_velocity",
    "trapezoidal_move_acceleration",
    "shear_spinning_wall_thickness",
    "shear_spinning_reduction",
    "shear_spinning_half_angle_for_thickness",
    "max_transverse_shear_stress",
    "aisc_bearing_length_for_web_yielding",
    "aisc_round_hss_flexural_strength",
    "aisc_minor_axis_flexural_strength",
    "aisc_plate_girder_bending_factor",
    "aisc_plate_girder_flange_stress",
    "aisc_tension_field_shear_strength",
    "aisc_rectangular_hss_flexural_strength",
    "aisc_rectangular_hss_shear_strength",
    "aisc_round_hss_shear_strength",
    "aisc_web_compression_buckling_strength",
    "aisc_web_crippling_strength",
    "aisc_web_local_yielding_strength",
    "aisc_web_shear_strength",
    "two_span_continuous_middle_moment",
    "two_span_continuous_interior_reaction",
    "shear_flow",
    "fastener_spacing_for_shear_flow",
    "deflection_scorecard",
    "span_deflection_limit",
    "SHEAR_FORM_RECTANGULAR",
    "SHEAR_FORM_CIRCULAR",
    "foundation_characteristic_parameter",
    "beam_on_elastic_foundation_max_deflection",
    "beam_on_elastic_foundation_max_moment",
    "BALL_BEARING_LIFE_EXPONENT",
    "BEARING_WEIBULL_SLOPE",
    "ROLLER_BEARING_LIFE_EXPONENT",
    "bearing_basic_rating_life",
    "bearing_rating_for_life",
    "bearing_cubic_mean_load",
    "bearing_life_hours",
    "bearing_static_safety_factor",
    "bearing_equivalent_dynamic_load",
    "bearing_equivalent_static_load",
    "bearing_reliability_life_factor",
    "bearing_ball_pass_frequency_outer",
    "bearing_ball_pass_frequency_inner",
    "bearing_fundamental_train_frequency",
    "bearing_ball_spin_frequency",
    "capstan_tension_ratio",
    "belt_slack_tension",
    "belt_max_transmissible_force",
    "belt_centrifugal_tension",
    "belt_max_transmissible_force_at_speed",
    "belt_speed_for_max_power",
    "vee_belt_effective_friction",
    "nucleate_boiling_heat_flux",
    "nucleate_boiling_excess_temperature",
    "critical_heat_flux",
    "film_boiling_coefficient",
    "film_boiling_total_coefficient",
    "minimum_film_boiling_heat_flux",
    "laminar_boundary_layer_thickness",
    "laminar_displacement_thickness",
    "laminar_momentum_thickness",
    "turbulent_displacement_thickness",
    "turbulent_momentum_thickness",
    "boundary_layer_shape_factor",
    "laminar_skin_friction_coefficient",
    "laminar_plate_drag_coefficient",
    "seebeck_voltage",
    "peltier_cooling_rate",
    "thermoelectric_figure_of_merit",
    "thermoelectric_zt",
    "thermoelectric_max_cop",
    "thermoelectric_max_efficiency",
    "thermoelectric_max_temperature_difference",
    "gauge_strain_from_resistance",
    "wheatstone_bridge_output",
    "strain_from_bridge_output",
    "piezoelectric_charge",
    "piezoelectric_open_circuit_voltage",
    "piezoelectric_force_from_charge",
    "decay_constant_from_half_life",
    "specific_activity",
    "remaining_activity",
    "time_for_activity_decay",
    "first_order_half_life",
    "first_order_concentration",
    "first_order_time_for_conversion",
    "second_order_half_life",
    "second_order_concentration",
    "photon_momentum",
    "radiation_pressure_from_intensity",
    "radiation_force",
    "radiation_transmission_fraction",
    "half_value_layer",
    "shield_thickness_for_transmission",
    "rest_energy",
    "mass_from_energy",
    "binding_energy_per_nucleon",
    "schmidt_number",
    "sherwood_number",
    "lewis_number",
    "mass_peclet_number",
    "stanton_number",
    "colburn_j_factor",
    "chilton_colburn_mass_transfer_coefficient",
    "overall_mass_transfer_coefficient",
    "standard_uncertainty_of_mean",
    "combined_standard_uncertainty",
    "expanded_uncertainty",
    "reverse_osmosis_water_flux",
    "membrane_salt_flux",
    "membrane_permeate_concentration",
    "salt_rejection",
    "linear_momentum",
    "impulse",
    "angular_impulse",
    "average_impact_force",
    "coefficient_of_restitution_from_rebound",
    "rebound_height",
    "hull_speed",
    "hull_froude_number",
    "block_coefficient",
    "roll_period",
    "ittc_friction_coefficient",
    "compton_wavelength_shift",
    "compton_scattered_wavelength",
    "compton_electron_energy",
    "belt_length",
    "belt_wrap_angle",
    "crossed_belt_length",
    "crossed_belt_wrap_angle",
    "belt_transmitted_power",
    "belt_tight_tension_for_power",
    "belt_mean_tension",
    "chain_length_in_pitches",
    "chordal_speed_variation",
    "minimum_sprocket_teeth_for_chordal_variation",
    "sprocket_pitch_diameter",
    "chain_speed",
    "chain_working_tension",
    "sensible_heat",
    "latent_heat",
    "flash_steam_fraction",
    "mixing_equilibrium_temperature",
    "CamMotion",
    "cam_follower_motion",
    "cam_pressure_angle",
    "cam_base_circle_for_pressure_angle",
    "washburn_capillary_pressure",
    "washburn_penetration_length",
    "washburn_penetration_time",
    "casting_modulus",
    "chvorinov_solidification_time",
    "riser_modulus_for_feeding",
    "centrifugal_g_factor",
    "centrifugal_speed_for_g_factor",
    "centrifugal_wall_pressure",
    "centrifugal_sedimentation_velocity",
    "centrifuge_settling_time",
    "gating_fill_time",
    "gating_choke_area",
    "sprue_taper_ratio",
    "parabolic_cable_sag",
    "parabolic_cable_max_tension",
    "parabolic_cable_length",
    "catenary_sag",
    "catenary_arc_length",
    "catenary_max_tension",
    "geneva_index_angle",
    "geneva_crank_radius",
    "geneva_driven_radius",
    "geneva_advance_fraction",
    "geneva_dwell_fraction",
    "circular_equivalent_diameter",
    "fan_power",
    "fan_total_pressure",
    "cylinder_extend_force",
    "cylinder_retract_force",
    "cylinder_extend_speed",
    "cylinder_retract_speed",
    "cylinder_regen_extend_force",
    "cylinder_regen_extend_speed",
    "cylinder_rodside_intensified_pressure",
    "slider_crank_displacement",
    "slider_crank_velocity",
    "slider_crank_acceleration",
    "slider_crank_piston_side_thrust",
    "slider_crank_torque",
    "PermissibleStrainPoint",
    "PermissibleStrainRecord",
    "SnapFitStrainScreen",
    "snap_fit_permissible_deflection",
    "snap_fit_strain",
    "snap_fit_strain_screen",
    "snap_fit_deflection_force",
    "snap_fit_mating_force",
    "scotch_yoke_displacement",
    "scotch_yoke_velocity",
    "scotch_yoke_acceleration",
    "is_grashof",
    "fourbar_type",
    "fourbar_rocker_swing_angle",
    "fourbar_time_ratio",
    "fourbar_transmission_angle",
    "band_brake_torque",
    "band_brake_tight_tension_for_torque",
    "band_brake_max_lining_pressure",
    "differential_band_brake_actuation_force",
    "differential_band_brake_is_self_locking",
    "short_shoe_normal_force",
    "short_shoe_brake_torque",
    "short_shoe_is_self_locking",
    "broaching_teeth_in_cut",
    "broaching_cutting_force",
    "broaching_pull_capacity",
    "wind_velocity_pressure",
    "wind_design_pressure",
    "beverloo_discharge_rate",
    "beverloo_orifice_for_rate",
    "conical_stockpile_volume",
    "screw_conveyor_volumetric_capacity",
    "screw_conveyor_mass_capacity",
    "screw_conveyor_speed_for_capacity",
    "components_cladding_net_pressure",
    "seismic_response_coefficient",
    "seismic_response_coefficient_upper_limit",
    "approximate_fundamental_period",
    "seismic_base_shear",
    "seismic_vertical_force_distribution",
    "seismic_diaphragm_force",
    "seismic_torsional_amplification_factor",
    "seismic_accidental_torsional_moment",
    "seismic_design_story_drift",
    "allowable_story_drift",
    "seismic_stability_coefficient",
    "seismic_stability_coefficient_limit",
    "seismic_load_effect",
    "flat_roof_snow_load",
    "sloped_roof_snow_load",
    "snow_density",
    "leeward_snow_drift_height",
    "reduced_live_load",
    "rain_load",
    "CurvedBeamStress",
    "rectangular_curved_beam_stress",
    "trapezoidal_curved_beam_stress",
    "circular_curved_beam_stress",
    "composite_curved_beam_stress",
    "thin_ring_diametral_deflection",
    "thin_ring_max_moment",
    "thin_ring_buckling_pressure",
    "cyclone_cut_diameter",
    "cyclone_collection_efficiency",
    "cyclone_pressure_drop",
    "ColumnEnd",
    "euler_buckling_load",
    "euler_second_moment_for_load",
    "radius_of_gyration",
    "slenderness_ratio",
    "euler_critical_stress",
    "aisc_flexural_buckling_stress",
    "aisc_plastic_bracing_limit",
    "aisc_beam_column_interaction",
    "aisc_effective_length_factor_braced",
    "aisc_effective_length_factor_sway",
    "aisc_moment_amplifier_b1",
    "aisc_moment_amplifier_b2",
    "aisc_effective_radius_of_gyration",
    "aisc_elastic_ltb_stress",
    "aisc_inelastic_ltb_limit",
    "aisc_inelastic_ltb_moment",
    "aisc_flange_local_buckling_moment",
    "aisc_slender_flange_moment",
    "transition_slenderness",
    "stoichiometric_air_fuel_ratio",
    "excess_air_from_flue_oxygen",
    "actual_air_fuel_ratio",
    "equivalence_ratio",
    "equivalence_ratio_from_excess_air",
    "siegert_dry_flue_gas_loss",
    "combustion_efficiency",
    "wobbe_index",
    "lower_heating_value",
    "adiabatic_flame_temperature",
    "rittinger_comminution_energy",
    "kick_comminution_energy",
    "bond_comminution_work",
    "johnson_critical_stress",
    "secant_column_max_stress",
    "perry_robertson_stress",
    "lateral_torsional_buckling_moment",
    "rankine_gordon_stress",
    "UNIFORM_WEAR",
    "UNIFORM_PRESSURE",
    "disc_clutch_torque",
    "disc_clutch_force_for_torque",
    "cone_clutch_torque",
    "clutch_engagement_energy",
    "brake_absorbed_energy",
    "centrifugal_clutch_torque",
    "centrifugal_clutch_engagement_speed",
    "coating_dry_film_thickness",
    "coating_wet_film_thickness",
    "coating_theoretical_coverage",
    "STANDARD_GRAVITY",
    "natural_frequency",
    "natural_frequency_from_deflection",
    "cantilever_tip_mass_frequency",
    "simply_supported_center_mass_frequency",
    "fixed_fixed_center_mass_frequency",
    "string_natural_frequency",
    "damped_natural_frequency",
    "step_response_percent_overshoot",
    "step_response_settling_time",
    "step_response_peak_time",
    "logarithmic_decrement",
    "damping_ratio_from_log_decrement",
    "quality_factor",
    "quality_factor_from_half_power_bandwidth",
    "damping_ratio_from_half_power_bandwidth",
    "critical_damping_coefficient",
    "transmissibility",
    "ShockRegime",
    "half_sine_shock_amplification",
    "half_sine_shock_regime",
    "half_sine_shock_scorecard",
    "isolation_scorecard",
    "isolator_frequency_ratio_for_transmissibility",
    "isolator_natural_frequency_for_transmissibility",
    "isolator_selection_scorecard",
    "isolator_static_deflection_for_transmissibility",
    "dynamic_magnification_factor",
    "resonance_phase_angle",
    "base_excitation_relative_transmissibility",
    "floor_vibration_peak_acceleration_ratio",
    "simple_pendulum_period",
    "physical_pendulum_period",
    "conical_pendulum_period",
    "conical_pendulum_speed",
    "tuned_mass_damper_optimal_frequency_ratio",
    "tuned_mass_damper_optimal_damping",
    "dunkerley_fundamental_frequency",
    "cantilever_fundamental_frequency",
    "simply_supported_fundamental_frequency",
    "fixed_fixed_fundamental_frequency",
    "fixed_pinned_fundamental_frequency",
    "simply_supported_plate_fundamental_frequency",
    "clamped_plate_fundamental_frequency",
    "simply_supported_circular_plate_fundamental_frequency",
    "clamped_circular_plate_fundamental_frequency",
    "simply_supported_annular_plate_fundamental_frequency",
    "clamped_annular_plate_fundamental_frequency",
    "plate_fundamental_frequency_derivation",
    "torsional_natural_frequency",
    "two_rotor_torsional_natural_frequency",
    "ecm_material_removal_rate",
    "ecm_feed_rate",
    "ecm_equilibrium_gap",
    "edm_discharge_energy",
    "edm_duty_factor",
    "edm_material_removal_rate",
    "bulk_modulus_from_youngs_poisson",
    "lame_first_parameter",
    "shear_modulus_from_youngs_poisson",
    "youngs_modulus_from_bulk_shear",
    "bar_wave_speed",
    "rayleigh_wave_speed",
    "shear_wave_speed",
    "bulk_longitudinal_wave_speed",
    "angular_acceleration_from_torque",
    "solid_disc_polar_mass_moment",
    "annular_disc_polar_mass_moment",
    "parallel_axis_mass_moment",
    "frequency_scorecard",
    "NUT_FACTOR_AS_RECEIVED",
    "bolt_preload_from_torque",
    "torque_for_preload",
    "bearing_stress",
    "bolt_shear_stress",
    "bolt_diameter_for_shear",
    "bolt_tensile_stress_area",
    "bolt_axial_stress",
    "bolt_proof_load",
    "recommended_bolt_preload",
    "thread_stripping_shear_area",
    "thread_stripping_stress",
    "thread_engagement_for_load",
    "bolt_axial_stiffness",
    "bolt_bearing_strength",
    "bolt_shear_strength",
    "member_stiffness_frustum",
    "joint_stiffness_factor",
    "bolt_load_in_joint",
    "member_clamp_load_in_joint",
    "joint_separation_load",
    "preloaded_bolt_cyclic_stress",
    "eccentric_shear_group_peak_force",
    "slip_critical_resistance",
    "block_shear_strength",
    "aisc_tension_member_design_strength",
    "shear_lag_factor",
    "net_width_staggered_holes",
    "goodman_safety_factor",
    "goodman_scorecard",
    "smith_watson_topper_stress",
    "goodman_equivalent_reversed_stress",
    "morrow_equivalent_reversed_stress",
    "soderberg_safety_factor",
    "soderberg_scorecard",
    "gerber_safety_factor",
    "gerber_scorecard",
    "miner_cumulative_damage",
    "miner_spectrum_repeats_to_failure",
    "basquin_cycles_to_failure",
    "basquin_stress_for_life",
    "coffin_manson_reversals",
    "strain_life_total_amplitude",
    "weld_constant_amplitude_fatigue_limit",
    "weld_cutoff_limit",
    "weld_detail_endurance_cycles",
    "weld_detail_allowable_stress_range",
    "weld_size_effect_factor",
    "weld_size_corrected_detail_category",
    "weld_mean_stress_factor",
    "weld_effective_stress_range",
    "weld_fatigue_scorecard",
    "weld_nominal_stress_range_limit",
    "CyclicStress",
    "cyclic_stress_components",
    "estimated_endurance_limit",
    "marin_endurance_limit",
    "fatigue_notch_factor",
    "neuber_notch_sensitivity",
    "peterson_notch_sensitivity",
    "coefficient_of_fluctuation",
    "flywheel_stored_energy",
    "flywheel_energy_fluctuation",
    "flywheel_inertia_for_fluctuation",
    "rim_flywheel_mass",
    "rotating_rim_hoop_stress",
    "rotating_rim_burst_speed",
    "rotating_rim_radial_growth",
    "rotating_solid_disc_max_stress",
    "rotating_solid_disc_radial_stress",
    "rotating_solid_disc_tangential_stress",
    "rotating_annular_disc_bore_stress",
    "rotating_annular_disc_radial_stress",
    "rotating_annular_disc_tangential_stress",
    "forging_true_strain",
    "flow_stress_power_law",
    "open_die_forging_load",
    "point_source_illuminance",
    "diffuse_surface_luminance",
    "illuminance_for_target_luminance",
    "lumen_method_illuminance",
    "lumen_method_luminaire_count",
    "ergun_pressure_drop",
    "minimum_fluidization_velocity",
    "packed_bed_void_fraction",
    "specific_surface_area",
    "photodiode_responsivity",
    "photodiode_current",
    "shot_noise_current",
    "noise_equivalent_power",
    "specific_detectivity",
    "room_cavity_ratio",
    "lighting_power_density",
    "luminous_efficacy",
    "luminous_flux_from_power",
    "luminous_efficiency",
    "telescope_angular_magnification",
    "magnifier_angular_magnification",
    "microscope_magnification",
    "double_slit_fringe_spacing",
    "double_slit_fringe_angle",
    "single_slit_minimum_angle",
    "wavelength_from_fringe_spacing",
    "thin_lens_image_distance",
    "lens_transverse_magnification",
    "diffraction_limited_angular_resolution",
    "lens_f_number",
    "diffraction_limited_spot_diameter",
    "hyperfocal_distance",
    "depth_of_field_near_limit",
    "depth_of_field_far_limit",
    "snell_refraction_angle",
    "critical_angle",
    "fiber_numerical_aperture",
    "abbe_number",
    "lensmaker_focal_length",
    "lens_power",
    "combined_thin_lens_focal_length",
    "depth_of_focus",
    "thermal_focal_shift",
    "athermal_defocus",
    "athermal_focus_scorecard",
    "miles_random_vibration_grms",
    "retention_preload",
    "stress_birefringence_retardance",
    "marechal_strehl_ratio",
    "wavefront_budget_scorecard",
    "internal_condensation_scorecard",
    "mount_decenter",
    "decenter_line_of_sight",
    "mirror_tilt_line_of_sight",
    "tilted_plate_image_shift",
    "tilted_plate_focus_shift",
    "ThermalConditionKind",
    "ThermalCondition",
    "dynamic_clearance_scorecard",
    "athermal_bond_thickness",
    "seal_gland_extremes_scorecard",
    "OutsideValidRange",
    "RangedProperty",
    "OpticalMaterial",
    "N_BK7",
    "boresight_scorecard",
    "enclosure_rise_scorecard",
    "ShockPulse",
    "ShockEnvironment",
    "SurfaceDeformation",
    "Prescription",
    "preload_temperature_scorecard",
    "glass_contact_stress_scorecard",
    "BreathingMitigation",
    "seal_breathing_scorecard",
    "window_pressure_opd",
    "window_pressure_focus_shift",
    "window_pressure_budget_contributors",
    "pressure_window_scorecard",
    "HarnessCrossing",
    "harness_load_scorecard",
    "optical_material_from_refractiveindex",
    "BeamEnvelope",
    "ApertureStation",
    "obscuration_scorecard",
    "cycling_retention_scorecard",
    "SurfaceTreatment",
    "SurfaceLimits",
    "surface_limits_scorecard",
    "OutgassingRecord",
    "outgassing_census_scorecard",
    "iso_cleanroom_concentration",
    "CleanlinessRequirement",
    "cleanliness_scorecard",
    "AdjustmentMechanism",
    "adjustment_scorecard",
    "adjustment_budget_contributors",
    "chromatic_dispersion_broadening",
    "modal_dispersion_broadening",
    "dispersion_limited_bit_rate",
    "dispersion_limited_distance",
    "fiber_mode_count",
    "fiber_single_mode_cutoff_wavelength",
    "fiber_v_number",
    "sprinkler_discharge",
    "sprinkler_pressure_for_flow",
    "hydrant_flow_test",
    "photon_energy",
    "photon_wavelength_from_energy",
    "photon_flux",
    "absorbance",
    "transmittance_from_absorbance",
    "concentration_from_absorbance",
    "photoelectric_max_kinetic_energy",
    "photoelectric_threshold_frequency",
    "de_broglie_wavelength",
    "minimum_momentum_uncertainty",
    "minimum_position_uncertainty",
    "minimum_energy_uncertainty",
    "particle_in_box_energy",
    "particle_in_box_transition_wavelength",
    "lorentz_factor",
    "time_dilation",
    "relativistic_kinetic_energy",
    "length_contraction",
    "relativistic_momentum",
    "relativistic_doppler_frequency",
    "relativistic_velocity_addition",
    "weibull_reliability",
    "weibull_life_for_reliability",
    "weibull_hazard_rate",
    "weibull_mean_life",
    "steady_state_availability",
    "series_system_reliability",
    "parallel_system_reliability",
    "k_out_of_n_reliability",
    "parallel_system_mtbf",
    "series_system_mtbf",
    "radar_doppler_shift",
    "radial_velocity_from_doppler",
    "max_unambiguous_velocity",
    "max_unambiguous_range",
    "radar_received_power",
    "radar_max_range",
    "radar_range_resolution",
    "radar_average_power",
    "SUDDENLY_APPLIED_FACTOR",
    "impact_factor",
    "impact_stress",
    "horizontal_impact_force",
    "injection_clamp_force",
    "max_projected_area_for_clamp",
    "injection_cooling_time",
    "gear_tangential_load",
    "gear_radial_load",
    "gear_normal_load",
    "bevel_pitch_cone_angle",
    "bevel_gear_radial_load",
    "bevel_gear_axial_load",
    "helical_gear_axial_thrust",
    "helical_gear_radial_load",
    "helical_virtual_teeth",
    "pitch_line_velocity",
    "barth_velocity_factor",
    "lewis_bending_stress",
    "lewis_module_for_bending_stress",
    "agma_bending_stress",
    "agma_contact_stress",
    "agma_module_for_bending_stress",
    "gear_contact_stress",
    "helical_face_contact_ratio",
    "spur_gear_contact_ratio",
    "minimum_teeth_to_avoid_undercut",
    "involute_function",
    "involute_angle",
    "base_tangent_length",
    "gear_tooth_thickness_at_radius",
    "gear_pitch_diameter",
    "gear_outside_diameter",
    "gear_root_diameter",
    "gear_center_distance",
    "gear_module_for_center_distance",
    "operating_pressure_angle",
    "profile_shift_sum_for_center_distance",
    "gear_train_value",
    "gear_train_efficiency",
    "grinding_specific_removal_rate",
    "grinding_equivalent_chip_thickness",
    "grinding_specific_energy",
    "gyroscopic_spin_angular_momentum",
    "gyroscopic_precession_rate",
    "gyroscopic_reaction_moment",
    "reverted_train_is_coaxial",
    "planetary_planet_teeth",
    "planetary_can_assemble",
    "planetary_speed",
    "PlanetaryTorques",
    "planetary_torques",
    "gear_mesh_frequency",
    "gear_tooth_repeat_frequency",
    "key_tangential_force",
    "key_shear_stress",
    "key_bearing_stress",
    "KeyLengthRequirement",
    "key_length_for_torque",
    "spline_torque_capacity",
    "laser_specific_removal_energy",
    "laser_cutting_speed",
    "laser_max_cut_thickness",
    "load_factor_from_bank_angle",
    "bank_angle_for_load_factor",
    "turn_radius",
    "turn_rate",
    "accelerated_stall_speed",
    "bank_angle_for_turn_rate",
    "linear_regulator_dissipation",
    "linear_regulator_efficiency",
    "living_hinge_fold_strain",
    "living_hinge_web_length_for_strain",
    "asce7_lrfd_factored_load",
    "asce7_asd_factored_load",
    "cutting_speed",
    "spindle_speed_for_cutting_speed",
    "material_removal_rate",
    "cutting_power",
    "taylor_tool_life",
    "theoretical_surface_roughness",
    "peak_to_valley_roughness",
    "feed_for_surface_roughness",
    "solenoid_magnetic_field",
    "magnetic_pressure",
    "electromagnet_holding_force",
    "magnetomotive_force",
    "magnetic_reluctance",
    "magnetic_flux",
    "coil_inductance",
    "hall_voltage",
    "hall_flux_density_from_voltage",
    "hall_carrier_density",
    "hall_petch_yield_strength",
    "hall_petch_grain_diameter_for_yield",
    "LoadDuration",
    "nds_load_duration_factor",
    "nds_adjusted_design_value",
    "nds_bending_scorecard",
    "nds_beam_slenderness_ratio",
    "nds_beam_stability_factor",
    "nds_bending_buckling_stress",
    "nds_euler_buckling_stress",
    "nds_column_stability_factor",
    "nds_combined_bending_compression",
    "nds_shear_stress",
    "nds_shear_scorecard",
    "nds_bearing_area_factor",
    "nds_bearing_stress",
    "nds_bearing_scorecard",
    "nds_compression_scorecard",
    "nds_group_action_factor",
    "nds_geometry_factor",
    "o_ring_squeeze_fraction",
    "o_ring_gland_fill_fraction",
    "o_ring_stretch_fraction",
    "SealCondition",
    "SealScreen",
    "o_ring_seal_screen",
    "polar_second_moment_solid",
    "polar_second_moment_hollow",
    "shaft_torsional_stress",
    "shaft_von_mises_stress",
    "shaft_diameter_for_torque",
    "shaft_diameter_for_bending_torsion",
    "shaft_diameter_de_goodman",
    "shaft_diameter_de_gerber",
    "hollow_shaft_diameter_for_bending_torsion",
    "hollow_shaft_torsional_stress",
    "torque_from_power",
    "power_from_torque",
    "shaft_twist_angle",
    "hollow_shaft_twist_angle",
    "shaft_torsional_stiffness",
    "rectangular_tube_enclosed_area",
    "rectangular_tube_torsional_stress",
    "rectangular_tube_twist_angle",
    "thin_open_strip_torsion_constant",
    "open_section_torsion_constant",
    "thin_open_strip_torsional_stress",
    "thin_open_strip_twist_angle",
    "rectangular_bar_torsion_constant",
    "rectangular_bar_torsional_stress",
    "rectangular_bar_twist_angle",
    "elliptical_bar_torsional_stress",
    "elliptical_bar_twist_angle",
    "triangular_bar_torsional_stress",
    "triangular_bar_twist_angle",
    "rolling_resistance_force",
    "ackermann_steer_angle",
    "grade_resistance_force",
    "tractive_power",
    "static_stability_factor",
    "rollover_threshold_speed",
    "lateral_load_transfer",
    "understeer_gradient",
    "vehicle_characteristic_speed",
    "thin_closed_tube_torsional_stress",
    "PlateBendingResult",
    "simply_supported_plate_uniform_load",
    "simply_supported_plate_center_patch_load",
    "clamped_plate_uniform_load",
    "simply_supported_circular_plate_uniform_load",
    "clamped_circular_plate_uniform_load",
    "simply_supported_circular_plate_center_load_deflection",
    "clamped_circular_plate_center_load_deflection",
    "simply_supported_annular_plate_uniform_load",
    "clamped_annular_plate_uniform_load",
    "clamped_circular_plate_thickness_for_pressure",
    "base_plate_thickness_for_bearing",
    "plate_buckling_stress",
    "plate_shear_buckling_coefficient",
    "plate_compression_buckling_coefficient",
    "otto_cycle_efficiency",
    "diesel_cycle_efficiency",
    "brayton_cycle_efficiency",
    "carnot_efficiency",
    "heat_engine_second_law_efficiency",
    "mean_effective_pressure",
    "brake_specific_fuel_consumption",
    "brake_thermal_efficiency",
    "lead_angle",
    "power_screw_raise_torque",
    "power_screw_raise_load",
    "power_screw_lower_torque",
    "power_screw_efficiency",
    "power_screw_is_self_locking",
    "power_screw_collar_torque",
    "prestress_balanced_load",
    "prestress_bottom_fiber_stress",
    "prestress_cracking_moment",
    "prestress_top_fiber_stress",
    "process_capability_index",
    "process_capability_ratio",
    "expected_defect_rate_ppm",
    "projectile_range",
    "projectile_max_height",
    "projectile_time_of_flight",
    "projectile_launch_angle_for_range",
    "projectile_range_from_height",
    "worm_gear_ratio",
    "worm_lead_angle",
    "worm_gear_efficiency",
    "worm_output_torque",
    "worm_is_self_locking",
    "worm_tangential_force",
    "worm_separating_force",
    "ThinWallStress",
    "ThickWallStress",
    "ThickWallSphereStress",
    "thin_wall_cylinder",
    "thin_wall_cylinder_diametral_growth",
    "thin_wall_thickness_for_pressure",
    "asme_cylinder_thickness",
    "asme_ellipsoidal_head_thickness",
    "asme_torispherical_head_thickness",
    "asme_ellipsoidal_head_mawp",
    "asme_torispherical_head_mawp",
    "asme_spherical_shell_thickness",
    "asme_spherical_shell_mawp",
    "asme_conical_head_thickness",
    "asme_conical_head_mawp",
    "NozzleReinforcement",
    "FlangeGasketGeometry",
    "asme_ug37_nozzle_reinforcement",
    "asme_ug37_reinforcement_scorecard",
    "asme_appendix_2_gasket_geometry",
    "asme_appendix_2_required_bolt_area",
    "FlangeShapeFactors",
    "FlangeMoments",
    "LooseRingFlangeStress",
    "asme_appendix_2_shape_factors",
    "asme_appendix_2_flange_moments",
    "asme_appendix_2_ring_flange_stress",
    "asme_appendix_2_flange_stress_scorecard",
    "asme_cylinder_mawp",
    "AllowableStress",
    "asme_b313_miter_bend_pressure",
    "asme_b313_pipe_wall_thickness",
    "asme_b313_pressure_scorecard",
    "asme_b313_pipe_pressure",
    "asme_b313_minimum_ordered_wall",
    "BranchReinforcement",
    "asme_b313_branch_reinforcement",
    "asme_b313_branch_reinforcement_scorecard",
    "asme_b313_branch_required_reinforcement_area",
    "asme_b313_allowable_displacement_stress_range",
    "asme_b313_bend_stress_intensification",
    "asme_b313_displacement_stress",
    "thick_wall_cylinder",
    "thick_wall_cylinder_stress_at_radius",
    "thin_wall_sphere_stress",
    "thin_wall_sphere_diametral_growth",
    "thick_wall_sphere",
    "cylinder_external_pressure_buckling",
    "sphere_external_pressure_buckling",
    "cylinder_axial_buckling_stress",
    "InterferenceFit",
    "interference_fit",
    "interference_for_contact_pressure",
    "interference_axial_capacity",
    "interference_torque_capacity",
    "shrink_fit_temperature_rise",
    "compressor_isentropic_efficiency",
    "turbine_isentropic_efficiency",
    "compressor_actual_discharge_temperature",
    "turbine_actual_discharge_temperature",
    "isentropic_expansion_temperature",
    "turbine_polytropic_efficiency",
    "compressor_polytropic_efficiency",
    "compressor_isentropic_from_polytropic",
    "turbine_isentropic_from_polytropic",
    "petroff_friction_torque",
    "petroff_friction_power",
    "journal_bearing_unit_load",
    "sommerfeld_number",
    "journal_bearing_minimum_film_thickness",
    "petroff_friction_coefficient",
    "specific_film_ratio",
    "hertz_effective_modulus",
    "aisi_plate_slenderness",
    "aisi_effective_width",
    "DSMLimitState",
    "DSMStrength",
    "ElasticBuckling",
    "PREQUALIFIED_LIPPED_CHANNEL",
    "PrequalifiedLimits",
    "dsm_compression_strength",
    "dsm_flexural_strength",
    "dsm_scorecard",
    "HertzContact",
    "hertz_sphere_contact",
    "hertz_sphere_approach",
    "HertzLineContact",
    "hertz_cylinder_contact",
    "valve_flow_rate",
    "required_flow_coefficient",
    "valve_authority",
    "flange_coupling_torque",
    "flange_coupling_bolt_force",
    "flange_coupling_bolt_count",
    "corrosion_penetration_rate",
    "faraday_corrosion_rate",
    "remaining_wall_life",
    "tafel_overpotential",
    "stern_geary_corrosion_current",
    "pitting_resistance_equivalent",
    "sacrificial_anode_life",
    "nernst_potential",
    "nernst_slope",
    "nernst_reaction_quotient",
    "osmotic_pressure",
    "freezing_point_depression",
    "boiling_point_elevation",
    "LARSON_MILLER_CONSTANT",
    "larson_miller_parameter",
    "larson_miller_rupture_life",
    "larson_miller_temperature_limit",
    "creep_life_fraction_damage",
    "spring_index",
    "wahl_factor",
    "spring_shear_stress",
    "helical_spring_rate",
    "helical_spring_active_coils_for_rate",
    "helical_spring_solid_length",
    "SPRING_END_PARALLEL_PLATES",
    "SPRING_END_FIXED_HINGED",
    "SPRING_END_HINGED_HINGED",
    "SPRING_END_CLAMPED_FREE",
    "SpringBucklingResult",
    "helical_spring_buckling",
    "spring_stored_energy",
    "springs_in_series",
    "springs_in_parallel",
    "BELLEVILLE_PLATEAU_RATIO",
    "belleville_washer_force",
    "belleville_flat_load",
    "spiral_spring_rate",
    "spiral_spring_stress",
    "helical_torsion_spring_rate",
    "helical_torsion_spring_stress",
    "leaf_spring_stress",
    "leaf_spring_rate",
    "spring_surge_frequency",
    "rotating_unbalance_force",
    "balance_correction_mass",
    "balance_quality_permissible_eccentricity",
    "von_mises_plane_stress",
    "von_mises_bending_torsion",
    "von_mises_principal",
    "octahedral_shear_stress",
    "principal_stresses_plane",
    "principal_angle_plane",
    "max_shear_stress_plane",
    "plane_stress_at_angle",
    "principal_stresses_3d",
    "tresca_equivalent_stress",
    "tresca_principal",
    "yield_safety_factor",
    "strength_scorecard",
    "CombinedNormalStress",
    "combine_axial_bending",
    "concentrated_stress",
    "elliptical_hole_stress_concentration",
    "stress_intensity_factor",
    "SurfaceFlaw",
    "FADAssessment",
    "newman_raju_surface_flaw_sif",
    "surface_flaw_reference_stress",
    "fad_limit_load_ratio",
    "fad_option1_curve",
    "charpy_toughness_estimate",
    "fad_assessment",
    "fad_scorecard",
    "critical_crack_length",
    "critical_fracture_stress",
    "griffith_fracture_stress",
    "strain_energy_release_rate",
    "crack_tip_opening_displacement",
    "paris_law_crack_growth_rate",
    "paris_law_cycles_to_failure",
    "crack_tip_plastic_zone_size",
    "plane_strain_thickness_requirement",
    "gasket_seating_load",
    "gasket_operating_load",
    "governing_gasket_bolt_load",
    "rayleigh_range",
    "beam_radius_at_distance",
    "beam_divergence_half_angle",
    "beam_waist_for_divergence",
    "focused_spot_radius",
    "gaussian_beam_peak_intensity",
    "confined_liquid_thermal_pressure",
    "constrained_thermal_stress",
    "thermal_shock_stress",
    "thermal_shock_temperature_limit",
    "triaxial_constrained_thermal_stress",
    "through_wall_gradient_thermal_stress",
    "thermal_buckling_temperature_rise",
    "free_thermal_expansion",
    "guided_cantilever_leg_length",
    "shrink_fit_assembly_temperature",
    "DifferentialThermalStress",
    "differential_thermal_stress",
    "bimetallic_strip_curvature",
    "bimetallic_strip_tip_deflection",
    "conduction_thermal_resistance",
    "cylindrical_conduction_resistance",
    "critical_insulation_radius",
    "convection_thermal_resistance",
    "degree_day_heating_energy",
    "degree_day_cooling_energy",
    "series_thermal_resistance",
    "parallel_thermal_resistance",
    "temperature_rise",
    "heatsink_thermal_resistance_required",
    "fin_efficiency",
    "fin_effectiveness",
    "fin_thermal_resistance",
    "junction_temperature_scorecard",
    "dittus_boelter_convection_coefficient",
    "laminar_tube_convection_coefficient",
    "flat_plate_forced_convection_coefficient",
    "flat_plate_turbulent_convection_coefficient",
    "cylinder_crossflow_convection_coefficient",
    "sphere_crossflow_convection_coefficient",
    "grashof_number",
    "marangoni_number",
    "rayleigh_number",
    "richardson_number",
    "vertical_plate_natural_convection_coefficient",
    "horizontal_cylinder_natural_convection_coefficient",
    "horizontal_plate_natural_convection_coefficient",
    "circular_source_spreading_resistance",
    "fin_array_thermal_resistance",
    "fin_array_count_for_resistance",
    "overall_heat_transfer_coefficient",
    "fouling_factor_from_coefficients",
    "cleanliness_factor",
    "log_mean_temperature_difference",
    "shell_and_tube_lmtd_correction_factor",
    "heat_exchanger_area_for_duty",
    "heat_exchanger_duty",
    "heat_exchanger_ntu",
    "counterflow_effectiveness",
    "heat_exchanger_effectiveness_from_temperatures",
    "parallel_flow_effectiveness",
    "crossflow_both_unmixed_effectiveness",
    "counterflow_ntu_for_effectiveness",
    "parallel_flow_ntu_for_effectiveness",
    "shell_and_tube_effectiveness",
    "shell_and_tube_ntu_for_effectiveness",
    "crossflow_cmax_mixed_effectiveness",
    "biot_number",
    "fourier_number",
    "thermal_diffusivity",
    "peclet_number",
    "brinkman_number",
    "lumped_capacitance_time_constant",
    "lumped_capacitance_cooling_time",
    "lumped_capacitance_excess_temperature",
    "semi_infinite_solid_temperature_rise",
    "semi_infinite_solid_surface_flux",
    "radiation_heat_transfer",
    "radiation_two_surface_exchange",
    "radiation_heat_transfer_coefficient",
    "crossed_strings_view_factor",
    "view_factor_reciprocity",
    "radiation_shield_reduction_factor",
    "wien_peak_wavelength",
    "wien_temperature_from_peak",
    "planetary_equilibrium_temperature",
    "thermoforming_areal_draw_ratio",
    "thermoforming_average_wall_thickness",
    "thermoforming_sheet_gauge_for_wall",
    "archard_wear_volume",
    "archard_wear_depth",
    "sliding_distance_for_wear_depth",
    "sliding_contact_pv",
    "breathing_zone_outdoor_airflow",
    "air_changes_per_hour",
    "airflow_for_air_changes",
    "dilution_airflow",
    "vortex_shedding_frequency",
    "lock_in_velocity",
    "reduced_velocity",
    "scruton_number",
    "wave_speed",
    "wavelength_from_frequency",
    "frequency_from_wavelength",
    "FILLET_THROAT_FACTOR",
    "fillet_weld_throat_stress",
    "fillet_weld_leg_for_load",
    "fillet_weld_design_strength",
    "fillet_weld_directional_strength",
    "weld_base_metal_shear_strength",
    "eccentric_weld_group_peak_stress",
    "carbon_equivalent_iiw",
    "weld_arc_power",
    "weld_heat_input",
    "weld_travel_speed_for_heat_input",
    "wire_rope_bending_stress",
    "minimum_sheave_diameter_for_bending_stress",
    "wire_rope_equivalent_bending_load",
    "wire_rope_sheave_pressure",
    "kinetic_energy",
    "gravitational_potential_energy",
    "mechanical_power",
    "work_done",
    "drum_working_radius",
    "drum_line_pull",
    "drum_rope_capacity",
    "BETZ_LIMIT",
    "wind_power_density",
    "wind_shear_speed",
    "actuator_disc_power_coefficient",
    "actuator_disc_thrust_coefficient",
    "wind_turbine_power",
    "wind_turbine_rotor_thrust",
    "wind_turbine_tip_speed_ratio",
    "capacity_factor",
    "lift_force",
    "lift_coefficient_required",
    "induced_drag_coefficient",
    "stall_speed",
    "lift_to_drag_ratio",
    "finite_wing_lift_curve_slope",
    "glide_range",
    "wing_loading",
    "wire_drawing_stress",
    "wire_drawing_force",
    "wire_drawing_max_reduction",
]

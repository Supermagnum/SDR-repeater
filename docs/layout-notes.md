# RF module layout notes (`layout-v1`)

Branch: `layout-v1` (from `design-c-dual-pa`).  
KiCad project: `PCB/sdr-repeater/`.

**Phase status:** RF_50 **option (b)** confirmed. Routing **reset** after can reassignment (see §Placement / §Routing); do not treat prior Phase 2 copper as current.

## Tools / versions

| Tool | Version / path |
|------|----------------|
| `kicad-cli` | 10.0.8 |
| pcbnew | `/usr/bin/pcbnew` (KiCad 10) |
| `kicad-python` (`kipy`) | 0.9.3 (installed for this work; IPC not required for Phase 1 file edits) |
| via-fence plugin | present under `~/.local/share/kicad/10.0/3rdparty/.../via_fence_generator` (Phase 2) |

Schematics were **not** edited. Footprints were **moved/rotated only** (UUID / hierarchical `path` unchanged). Locked: SH1–SH4, J1, J2, J3, **FB4–FB9**, board outline.

## Corrections (post–manual FB edit)

1. Reloaded PCB from disk; committed `manual: ferrite bead placement`; **FB4–FB9 locked** (not moved again).
2. JP1 placed next to U13 (WP jumper); C47–C52 placed near the FB/+rail area (not on JP1).
3. Shield footprints SH1–SH4: removed closed **F.CrtYd** rectangles so parts inside cans are not flagged as courtyard-overlapping the can (cans remain locked).
4. Part–part courtyard overlaps cleared by re-spacing (PA cans, SH1/SH2 blocks).
5. SH1: unfiltered switches (U8/U6/U7) on the **left**; filters + coupler (FL1, L11–L13, U3) on the **right** toward J1; **GND via row** on the centre line between them.
6. U1/U2: thermal via array upgraded to **3×3** (9× drill 0.2 mm, filled/capped per fab note); ring of GND vias around each QFN; B.Cu heatsink mask opening enlarged to **12×12 mm**.

### DRC (courtyard gate)

| Check | Result |
|-------|--------|
| `courtyards_overlap` | **0** |
| Other errors (pre-routing) | clearance / silk / unconnected expected until Phase 2; 499 unconnected |
| Report | `kicad-cli pcb drc` after placement fixes |

Updated F.Cu plot: [docs/img/layout/placement_FCu.svg](img/layout/placement_FCu.svg) / [placement_FCu.pdf](img/layout/placement_FCu.pdf).

## Thermal (U1 / U2, 4 W dissipation each)

Sources: GRF5604DS — θjc Stage1 **80 °C/W**, Stage2 **20 °C/W**; Tj,max **190 °C** (MTTF note). User load: **4 W** continuous dissipation per PA.

| Path element | Estimate |
|--------------|----------|
| θjc (Stage2, governs at high Pout) | **20 °C/W** |
| 3×3 filled Cu vias, drill 0.2 mm, h=1.6 mm | ≈ **14 °C/W** (9 in parallel; plated-only ≈28 °C/W) |
| B.Cu pad 12×12 mm → heatsink (TIM) | needs specified TIM / sink (order **1–5 °C/W**) |
| Heatsink to ambient | application-dependent |

**Junction:** \(T_j = T_\mathrm{case} + P\cdot\theta_{jc}\). At 4 W and θjc=20 °C/W, junction is **80 °C above case**.

| Case / sink | Tj at P=4 W | vs 190 °C |
|-------------|-------------|-----------|
| Tcase = 85 °C (hot board, weak sink) | **165 °C** | ~25 °C margin |
| Tcase = 60 °C (adequate sink on 12×12) | **140 °C** | ~50 °C margin |
| Tcase = 110 °C (no useful sink) | **190 °C** | **0 margin — fail** |

**Verdict:** On-board via array + 12×12 B.Cu contact is **necessary but not sufficient** alone. A heatsink (or chassis contact) on the B.Cu opening that holds package-base/case ≲ **70–85 °C** at 4 W is required for comfortable margin. If that cannot be met: more vias (does little once filled 3×3 saturates), larger B.Cu pad, or lower dissipation / duty cycle.

Fab notes (unchanged intent): **ENIG**; **filled/capped** thermal vias; controlled impedance on RF_50 after stackup choice.

### PA NTC sense table (TH1 / TH2 → U9 ADS1118)

Parts: Murata **NCU15XH103F60RC** (10 kΩ @25 °C, B25/50 = **3380 K** ±1%); pull-up **10 kΩ** to **+3V3**; sense node = NTC to GND.  
\(R(T)=R_{25}\exp\!\big[B(1/T-1/T_{25})\big]\) with \(T\) in kelvin (Murata short sheet only tabulates 20–30 °C; B-equation used for −20…+120 °C).  
\(V_\mathrm{sense}=3.3\cdot R/(10\,\mathrm{k}\Omega+R)\).  

**PGA:** ADS1118 **±4.096 V** (PGA[2:0]=001). Single-ended vs GND: code \(=\mathrm{round}(V/4.096\cdot 32768)\). PGA ±2.048 V would clip below ~0 °C (\(V_{-20}\approx 2.91\,\mathrm{V}\)).

| T (°C) | R (Ω) | V_sense (V) | ADS1118 code |
|--------|------:|------------:|-------------:|
| −20 | 75022 | 2.9119 | 23295 |
| −15 | 57926 | 2.8142 | 22513 |
| −10 | 45168 | 2.7018 | 21615 |
| −5 | 35548 | 2.5755 | 20604 |
| 0 | 28224 | 2.4367 | 19493 |
| 5 | 22595 | 2.2876 | 18301 |
| 10 | 18231 | 2.1311 | 17049 |
| 15 | 14821 | 1.9705 | 15764 |
| 20 | 12133 | 1.8090 | 14472 |
| 25 | 10000 | 1.6500 | 13200 |
| 30 | 8295 | 1.4962 | 11970 |
| 35 | 6922 | 1.3499 | 10799 |
| 40 | 5810 | 1.2127 | 9702 |
| 45 | 4903 | 1.0857 | 8686 |
| 50 | 4160 | 0.9695 | 7756 |
| 55 | 3547 | 0.8641 | 6913 |
| 60 | 3039 | 0.7692 | 6153 |
| 65 | 2616 | 0.6842 | 5474 |
| 70 | 2261 | 0.6086 | 4869 |
| 75 | 1963 | 0.5415 | 4332 |
| 80 | 1711 | 0.4821 | 3857 |
| 85 | 1497 | 0.4297 | 3437 |
| 90 | 1315 | 0.3834 | 3067 |
| 95 | 1158 | 0.3426 | 2741 |
| 100 | 1024 | 0.3066 | 2453 |
| 105 | 909 | 0.2749 | 2199 |
| 110 | 809 | 0.2469 | 1975 |
| 115 | 722 | 0.2222 | 1777 |
| 120 | 646 | 0.2003 | 1602 |

**Firmware thresholds** (board temperature near the PA; calibrate vs case temperature on hardware):

| Event | T (°C) | ≈ V_sense | ≈ code (±4.096 V) |
|-------|--------|-----------|-------------------|
| Warning / power reduction | **70** | 0.609 V | 4869 |
| TX stop | **85** | 0.430 V | 3437 |
| Restart allowed below | **60** | 0.769 V | 6153 |

Channels: `PA_TEMP_UHF` → AIN1 (TH1 in SH2); `PA_TEMP_VHF` → AIN2 (TH2 in SH4). Lower voltage / code = hotter.

## Schematic ↔ PCB pre-check

| Check | Result |
|-------|--------|
| Netlist refs vs PCB refs | **159 / 159** match; **0** missing; **0** orphans (incl. PA temp TH1/TH2 + R37–R40, C58–C61) |
| Design C actives present | U1/U2 GRF5604; U5 IN_sel; U6 T/R; U7 band; U8 OUT_comb; U4 GALI-6+; U10/U11 PE4312; U12 Heimdall; U3 coupler; FL1; Y1 |

**Note on reference designators:** the live schematic uses **U5–U8** for the four PE42820s, **U4** for GALI-6+, **U12** for Heimdall (not the U4/U11/U13 numbering in older Design C prose). Placement and this note use the **netlist** refs.

---

## Stackup

Read from Board Setup (`sdr-repeater.kicad_pcb`):

| Layer | Type | Thickness | Notes |
|-------|------|-----------|-------|
| F.Cu | copper | 0.035 mm | RF + components |
| dielectric 1 | prepreg FR4 | **0.1 mm**, εr **4.5**, tanδ 0.02 | RF reference height |
| In1.Cu | copper | 0.035 mm | **solid GND** (RF reference) |
| dielectric 2 | core FR4 | 0.535 mm, εr 4.5 | |
| In2.Cu | copper | 0.035 mm | control / digital |
| dielectric 3 | prepreg FR4 | 0.1 mm, εr 4.5 | |
| In3.Cu | copper | 0.035 mm | power |
| dielectric 4 | core FR4 | 0.535 mm, εr 4.5 | |
| In4.Cu | copper | 0.035 mm | GND |
| dielectric 5 | prepreg FR4 | 0.1 mm, εr 4.5 | |
| B.Cu | copper | 0.035 mm | GND + thermal |
| Board | | **1.6 mm** | |

Copper finish in file was `None` → fab note requests **ENIG**. εr/thickness are present in the board file (not assumed).

**Layer use (target):** F.Cu RF+parts; In1 GND (no cuts under RF except documented pad relief); In2 control; In3 power; In4 GND; B.Cu GND + heatsink (stitched).

---

## Net classes / stackup — option (b) confirmed

Custom rules: `PCB/sdr-repeater/sdr-repeater.kicad_dru`.  
**Fab stackup unchanged.** RF reference under RF_50 runs is **In2** (In1 copper cleared).

### Layer rules (option b)

| Layer | Rule |
|-------|------|
| **In1** | Solid GND everywhere **except** keepout under every RF_50 run. Keepout width = track + both coplanar gaps + 0.25 mm each side = **1.20 + 2×0.6 + 2×0.25 = 2.90 mm**. Keep In1 solid under PA_MATCH and under IC footprints; start In1 cut-out where the vendor layout ends. |
| **In2** | Solid **GND pour inside SH1–SH4 can areas only**. No other nets on In2 inside cans. Control/digital may use In2 **outside** cans only. |
| **In3** | Power + control that must enter a can (between In2 and In4 GND). |
| **In4 / B.Cu** | GND (+ thermal on B.Cu). |

### DC / high-power

| Net / rail | Current | Width | Clearance |
|------------|---------|-------|-----------|
| PA VCC feeds | 2.05 A | ≥ **0.65 mm** | 0.6 mm |

### PA_MATCH

| Rule | Value |
|------|-------|
| Width | **≥ 0.72 mm**, short as possible |
| Clearance | **0.6 mm** |
| 50 Ω | **No** |
| In1 | Remains solid under these nets |

### RF_50 (option b)

| Rule | Value |
|------|-------|
| Reference | F.Cu over **In2** (In1 cleared), εr=4.5, h_eff≈**0.635 mm** |
| Width | **1.20 mm** (calculated W50≈1.20 mm; Z≈50 Ω) |
| Coplanar gap | **0.6 mm** |
| Current floor | ≥ 0.21 mm by 0.3 mm/A @ 0.7 A — **1.20 mm satisfies** |
| Transitions | Taper 1.20 mm → pad width, as short as possible; vendor layouts under PE42820 / PE4312 / LFCN-490+ / RDC / GRF5604 |
| Stitching | Fence vias along In1 cut-out edge: F.Cu coplanar GND ↔ In1 cut edge ↔ In2 ↔ all GND; pitch **≤ 3 mm** |

---

## Placement

### Can assignment

Cans are Würth **36907406S**, **44.37 × 44.37 × 9.75 mm** (locked positions).

**Reassignment (post-`c781f16`):** SH2 ↔ SH3 block swap so both PA outputs can face **SH1** on short shared-wall paths; RFIC/driver leave the top-left can.

| Can | Centre (mm) | Block | Major refs |
|-----|-------------|-------|------------|
| **SH2** | 94.32, 51.92 | UHF PA + match + bias/enable + TH1/C58 | U1, L1–L4, C1–C14, Q1–Q3, TH1, C58 |
| **SH3** | 95.07, 104.68 | RFIC + RX DSA + TX driver + IN_sel | U12, Y1, U10, U11, U4, U5, R24–R36, L14–L16, FB3 |
| **SH4** | 141.20, 104.68 | VHF PA + match (**unchanged** block) | U2, L5–L10, C15–C27, Q4–Q6, TH2, C60 |
| **SH1** | 141.07, 51.92 | Filters + coupler + T/R + band + OUT_comb + SWR (**unchanged**) | U8, U6, U7, FL1, L11–L13, U3, U9, D1/D2 |

**Why:** Keep high-power PAs out of the RFIC/DSA can; put UHF PA in **SH2** so its RF out (+X) faces the shared wall with **SH1**; leave VHF PA in **SH4** (east of SH1 column) with existing match layout. ADS1118 sense passives R37–R40 / C59 / C61 stay near U9 (outside PA cans).

**Orientation:** U1 (UHF) at ~**(98.3, 50.9)**, rot **0°** — RF out toward SH1, shifted east toward the shared wall. U2 (VHF) remains rot **0°** in SH4 (block unchanged). Inductor **90°** pairs preserved. GRF5604 EP **3×3** thermal vias move with each PA footprint; **12×12 / 5×5** `B.Mask` heatsink openings moved with U1 and restored with U2.

**Rules check:** PAs (SH2/SH4) do **not** share a can with RX attenuators/RFIC (SH3). Filters + coupler share **SH1** with the high-power switches (signal-flow order into J1).

| Can | Approx. courtyard occupancy | Can footprint area | Usable (1 mm wall) |
|-----|----------------------------|--------------------|--------------------|
| each | see plots | 44.37² ≈ **1969 mm²** | 42.37² ≈ **1795 mm²** |
| SH1 | densest (~40 parts) | OK with 0402/0603 | tight; verify courtyard DRC after unlock |
| SH2 | ~28 parts (UHF PA) | OK | air-core L3 lid clearance |
| SH3 | ~32 parts (RFIC) | OK | |
| SH4 | ~28 parts (VHF PA) | OK | air-cores L6/L7 lid clearance |

Bus ferrites **FB4–FB9** placed within **≤ 5 mm** of J2/J3 pin areas (outside cans). EEPROM U13 and bulk caps near bus, away from RF cans.

### Signal-flow order

- **TX:** U12 → R30 bypass / U4 driver → U5 IN_sel → U1/U2 → U8 OUT_comb → U6 T/R → U7 band → FL1 / VHF LPF → U3 → J1  
- **RX:** J1 → U3 → filters → U7 → U6 → U10 → U11 → U12  

### Inductor pairs (axes)

| Pair | Types | Handling |
|------|-------|----------|
| L3 (0908SQ / AC2218 air-core, horizontal) & L4 (LQW wirewound, horizontal) | horizontal | **90°** rotation (L4 at 90°) |
| L6 & L7 (WE-CAIR air-core, horizontal) | horizontal | **90°** (L7 at 90°) |
| L9 & L10 (chip inductors) | multilayer (vertical axis) | rotation ineffective → **spacing** + L10 at 90° for courtyard |
| L11 & L12 (VHF filter) | chip / wirewound small | L12 at **90°**; L13 spaced |
| L15 & L16 (RX / driver bias) | chip | L16 at **90°** |
| L1 & L2 (UHF input) | chip | L2 at **90°** + separation |

### GRF5604 cooling

- Footprint `QFN-16-1EP_…_ThermalVias` provides **4×** thru-hole thermal vias on EP, drill **0.2 mm** (~8 mil) — matches DS “multiple 8-mil vias beneath package”.
- Fab note on `Cmts.User`: **ENIG**; **filled/capped** vias under PA EPs; **50 Ω ±10%** controlled impedance on RF.
- `B.Mask` filled 5×5 mm rects under U1/U2 centres mark **heatsink copper exposure** on B.Cu; no components placed on B.Cu under PAs.

### Part height vs can (9.75 mm)

| Part | Typical height | vs 9.75 mm can |
|------|----------------|----------------|
| GRF5604 QFN | ~0.9 mm | OK |
| PE42820 QFN | ~0.9 mm | OK |
| WE-CAIR 4248 (L6/L7) | ~2 mm class | OK; keep off lid |
| 0908SQ / AC2218 (L3) | ~3 mm class air-core | OK; keep away from lid / wall |
| GALI-6+ SOT-89 | ~1.6 mm | OK |

### TCXO Y1

Placed in **SH3** next to U12 with short path (harmonics 5×32=160 MHz, 14×32=448 MHz in-band).

### Footprint audit (ICs / RF)

Audited pad size / orientation / pitch vs land pattern for **U1–U12, FL1, Y1, L1–L16, J1** (PCB instances). Goal: catch “pad rotated onto its pitch” (same class of bug as L3 / U2).

| Part | Result |
|------|--------|
| L3 `0908SQ-23N` | Already fixed earlier: pad **270°** removed; **0.64×2.8** at ±0.95 |
| U1 GRF5604 QFN-16 | Land matches library: LR **0.825×0.25**, TB **0.25×0.825**, no per-pad rotation |
| U2 GRF5604 QFN-16 | Board instance keeps equivalent land (pad `@90` with swapped size); same as prior DRC-clean fix — **not** long-axis-on-pitch at rot 0° |
| U4 GALI-6+ | Replaced KiCad `SOT-89-3` (tab shorted RF pads) with **`SDR-lib:GALI-6+_DF782_PL019`** per Mini-Circuits DF782 / PL-019 (RF pads cleared from GND tab/EP). DNP kept. |
| U3 RDC-20-52 | Pad 5 is **ISOLATE (DO NOT USE)** — not grounded. Footprint: shortened pad 5 / pulled center PTH / trimmed vertical GND pour so NC clears GND copper. |
| U5–U12, FL1, Y1, L1–L2, L4–L16, J1 | No pad-on-pitch defects found |

After can reassignment + zone refill: **`courtyards_overlap` = 0**. Residual **`shorting_items` = 2** are the same footprint-local pairs as on `c781f16` (U3 NC–GND, U4 SOT-89 pad1–pad2), not placement shorts. Unconnected nets expected (routing ripped).

---

## Routing

RF_50 **option (b)** confirmed. Prior Phase 2 copper was **ripped** on can reassignment (all tracks/vias except can-wall and board-edge **GND stitch**; zones kept and refilled). Re-route with gated script `scripts/route_gated_v1.py` (per-net width/via/length/DRC gates).

### Stage 1 — PA_MATCH (done)

| Item | Result |
|------|--------|
| Nets | `Net-(C3-Pad2)`, `Net-(C1-Pad2)`, `Net-(C6-Pad2)`, `Net-(C10-Pad2)`, `Net-(C17-Pad2)`, `Net-(C15-Pad2)` — **6/6 gates passed** |
| Width | **0.72 mm** trunk; ≤2 mm pad tapers; **0 vias** |
| Placement | UHF out match (C6/C7/L3/L4/C10/C13/TH1) nudged for courtyard-clean escape; L4 @270°, C6/C7 @90° (KiCad Y-down pad math) |
| Courtyard | **0** overlaps after placement |
| Note | VHF out match nets `Net-(C20/C24/C26-Pad2)` are not yet in the PA_MATCH netclass list — add + route before treating Stage 1 as board-complete |

### Stage 2 — RF_50_LONG / RF_LOCAL (done)

| Item | Result |
|------|--------|
| Cleanup | Removed **191** orphan In1 keepouts left from the ripped prior Phase 2 (they false-failed RF gates) |
| Pad math | KiCad **Y-down** CCW rotation in `pad_world` (was Y-up; swapped L4 pad1/pad2) |
| QFN entry | LONG trunk **1.20 mm**; LOCAL TX **0.50 mm**; LOCAL RX **0.30 mm**; last **≤2 mm** neck **0.18–0.20 mm** where required |
| Gates passed | **15 / 15** |
| Gates failed / left unrouted | None |
| Gate fixes | KiCad display alias `VHF/UHF-OUT` is matched to sexpr name `VHF{slash}UHF-OUT`; copper rip now removes every segment after KiCad reformat |
| Placement | SH1 switch stack rebuilt: U7 above U6, U8 east, RFC vertical LOCAL corridor, RF2 west corridor and RF1 inter-switch LONG corridor; filter/coupler and bias parts moved off those corridors; SH3 remains U10 → U11 → L16/L15 → U12 |
| Courtyard | **0** overlaps |
| Script | `scripts/route_gated_v1.py --stage 2` |

#### RF route inventory (post RF-reroute)

Length gate: routed length ≤ **1.3 ×** straight pad-to-pad. All rows below use the primary trunk run.

| RF net | Class | Length (mm) | Straight (mm) | Ratio | Gate |
|--------|-------|------------:|--------------:|------:|------|
| `PA_UHF_OUT` | RF_50_LONG | 23.98 | 23.01 | 1.042 | Pass |
| `PA_VHF_OUT` | RF_50_LONG | 33.41 | 28.32 | 1.180 | Pass |
| `PA_UHF_IN` | RF_50_LONG | 71.85 | 61.97 | 1.159 | Pass |
| `PA_VHF_IN` | RF_50_LONG | 26.76 | 24.75 | 1.081 | Pass |
| `RF1` | RF_50_LONG | 7.85 | 7.85 | 1.000 | Pass |
| `RFC` | RF_LOCAL TX | 3.41 | 3.41 | 1.000 | Pass |
| `RF2` | RF_50_LONG | 8.12 | 7.55 | 1.076 | Pass |
| `UHF` | RF_50_LONG | 8.93 | 8.31 | 1.075 | Pass |
| `VHF` | RF_50_LONG | 3.42 | 3.16 | 1.082 | Pass |
| `VHF{slash}UHF-OUT` | RF_50_LONG | 21.12 | 19.75 | 1.069 | Pass |
| `RF-antenna` | RF_50_LONG | 16.02 | 15.64 | 1.024 | Pass |
| `RF_IN` | RF_50_LONG | 50.38 | 43.83 | 1.149 | Pass |
| `/Attunators/att-rf` | RF_LOCAL RX | 3.12 | 3.12 | 1.000 | Pass |
| `RF_IN_ATT` | RF_LOCAL RX | 3.08 | 3.08 | 1.000 | Pass |
| `/RFIC/rf` | RF_LOCAL RX | 2.04 | 1.89 | 1.082 | Pass |

**RF_IN path (SH1 → SH3, F.Cu):** C12 lives in **SH1** (not SH2). Route: C12 → south through SH1 south pad-gap (~x=123.1) → horizontal alley **y=78.5** (between can pad rows y=74.0 and y=82.6) → west to **x=117.5** (west of SH4) → 45° into SH3 U10. Does **not** enter SH2 or SH4 courtyards. Via fence along the alley trunk. Min centerline distance to PA copper: **RF_IN↔PA_UHF_OUT ≈ 16.0 mm**, **RF_IN↔PA_VHF_OUT ≈ 17.3 mm** (requirement ≥10 mm).

**SH1 cluster:** U8/U6/U7/FL1/C12 and OUT_comb moved next to PA_UHF_OUT / PA_VHF_OUT entries; PA_VHF_OUT crosses the SH4→SH1 pad-gap at **x=141.2** then jogs west inside SH1.

LOCAL classification is per component-to-component run. In1 keepouts are generated only for LONG routes. Can F.Cu plots: `docs/img/layout/can_SH{1,2,3,4}_FCu.png` (green RF, orange PA_MATCH, blue ctrl, red pwr).

### Stages 3–6

| Stage | Result |
|-------|--------|
| 3 — power | `+12V_PA` kept (33.794 mm @ 0.65 mm). `+5V` finished as **In3.Cu zone pour** (board polygon, connect_pads solid, clearance 0.6 mm via high-power netclass) plus F.Cu stubs/vias: **U1 = 4**, **U2 = 4**, **other loads = 18**, **≥26 vias**; J2.A3 tied with a 0.25 mm In3 neck west of DIN column A → south apron → east to x=46 (past TR_SW/CLK) → FB4 via (0.65/0.6 cannot fit the 2.54 mm DIN pitch). **0** `+5V` shorts / unconnected after refill. Residual clearance hits are QFN/0402 pad-adjacent (class 0.6 vs 0.5 mm pitch). |
| 4 — PA_TEMP/control | **12 / 12**. `RF_ATT_DATA` routed on **In3.Cu** (In2 is GND pour inside SH3) with default digital clearance 0.20 mm; F.Cu stubs west from U10.3 / U11.3 to vias at (84.4, 96.68) / (91.4, 96.68), then In3 to J2.B24. **0** shorts / unconnected on the net; residual RF_50 clearance vs adjacent RF pads/stubs is geometric at 0.5 mm QFN pitch (same class of hit as other PE4312 control fanouts). |
| 5 — fences/stitching | Prior RF fence vias retained; Stage 5 re-pass added no further candidates after +5V via clearance (fence-to-via pitch uses diameter/2 + 0.90 mm). **0** fence shorts. |
| 6 — refill/final DRC | Zones refilled via `kicad-cli pcb drc --refill-zones --save-board`. **0 courtyard overlaps**. Latest cleanup (below): **828** violations, **3** shorts, **225** unconnected. Not 0/0 — see residual table. |

### DRC cleanup pass (post-`9d21ddb`)

Before (at `9d21ddb`): **831** violations, **11** shorts, **0** courtyards, **461** unconnected.  
After `b422b0f`: **826** / **4** / **0** / **228**.  
After this pass: **828** / **3** / **0** / **225**.

| Fix kept | Effect |
|----------|--------|
| Deleted GND vias shorting **SPI_CLK** (U9) and **U11 PUP** | Shorts 11→6 |
| Offset **VHF** C28 stub to x=117.3 + neck into pad (clear SH1 can pad) | Shorts 6→5 |
| Removed erroneous **Net-(C26-Pad2)** stub across C27 | Cleared C26/PA_VHF_OUT short |
| **U3 pad5 NC**: copper removed (`Dwgs.User` only, size 0.3 mm) | RF-antenna no longer shorts NC |
| Board **F.Cu GND** zone (connect_pads yes) | Unconnected 461→228 (GND 280→53) |
| Stage 4 control re-pass | Partial; several long control nets still clearance-blocked |
| **C33** rot −90° @ (149.0, 60.20); neck stub from trunk to signal pad; **C34** south 0.4 mm; **L13** north −2.0 mm (courtyard) | Cleared VHF/UHF-OUT↔C33 short (4→3) |
| **RF1** middle segment necked 1.20→0.20 mm (same centerline) | Unconnected 227→225; EP short remains (path still over EP) |

RF_IN alley (y=78.5) and RF_50_LONG ≤1.3× primary trunks **preserved** (RF_IN ratio still ~1.15). Full RF reroutes / L16 corridor nudges / PA_UHF_IN jogs that tried to clear the residual three each raised short count (In1 RF keepout refill side-effects) and were reverted.

### RF reroute DRC residual (honest)

| Metric | Count | Notes |
|--------|------:|-------|
| Violations (all) | 828 | clearance / solder_mask_bridge / track_width dominate |
| `shorting_items` | **3** | See exact list below |
| `courtyards_overlap` | **0** | |
| `unconnected_items` | **225** | GND islands; +3V3; local match/QFN pours; control nets |

**Remaining shorts:**

| # | Nets | Where / why |
|---|------|-------------|
| 1 | `RF_IN` ↔ `RF_IN_ATT` | RF_IN trunk at y=96.18 clips L16.pad1; L16 nudges collide with diagonal / U12 / R24 and raise other shorts after zone refill |
| 2 | `RF1` ↔ U8.pad33 GND (EP) | Path still crosses PE42820 EP even at 0.20 mm neck; east-around rewrite raised short count |
| 3 | `PA_UHF_IN` ↔ U1.pad5 GND | Vertical at x=97 overlaps GRF5604 south GND pad; west jogs hit vias/+5V/R-ladder and refill collateral |

**Remaining unconnected (major):** GND islands inside In1 keepouts / starved thermals; **+3V3** distribution; PE4312 C1 pad groups; VHF PA_MATCH nets; control (`BAND_SEL`, SPI_*, TR_SW, …).

**Why not 0/0:** RF_50 geometry vs 0.5 mm-pitch QFN EP/0402; RF_IN SH3 entry shares attenuator row with L16; In1 RF_50 keepouts reshape on any RF copper change and can inflate short count. Prefer footprint/local neck keep-if-better over trunk rewrites.

**Router notes:** `PCB/sdr-repeater/scripts/route_gated_v1.py` — `+5V` uses `route_plus5v_zone`; Stage 4 `--net` / open-net skip; `scripts/fix_drc_shorts_v1.py` / `fix_drc_shorts_nudge_v1.py` are keep-if-better helpers.

### Phase 2 status (option b) — superseded by routing reset

| Metric | Result |
|--------|--------|
| Copper | Stage 1 PA_MATCH segments present; stitch GND vias retained |
| Zones | Kept; refilled via `kicad-cli pcb drc --refill-zones --save-board` |
| Courtyard DRC | **0** overlaps |
| Shorts | Footprint-local (U3/U4) only; **0** PA_MATCH routing shorts |
| Unconnected | Expected until RF_50 / power / control stages |

### DRC clean-up pass (post-2b3a3fe)

Zones refilled with `kicad-cli pcb drc --refill-zones --save-board` (KiCad 10.0.8).

| Severity / type | Count (latest filled-zone DRC) | Notes |
|-----------------|--------------------------------|-------|
| Errors total | ~1300 | Dominated by RF density rules |
| `clearance` | 499 | RF_50 / PA_MATCH **0.6 mm** vs skinny autoroute |
| `track_width` | 199 | RF_50 min **1.20 mm**, PA_MATCH min **0.72 mm** |
| `solder_mask_bridge` | 199 | Via/pad density |
| `shorting_items` | ~27 | Down from **199**; L3 pad short **cleared** |
| `unconnected_items` | ~4 | Mostly GND island taps / +5V F–In3 |
| Courtyard overlaps | **0** | |

**Footprint fixes (PCB instance; library updated where applicable):**

| Part | Issue | Fix |
|------|-------|-----|
| L3 `parts:0908SQ-23N` (MPN AC2218SQ-23NG / Coilcraft 0908SQ land) | Pads had erroneous **270°** rotation → size 0.64×2.8 aligned with pitch → **pad overlap short** (+5V to match) | Removed pad rotation; land matches Bourns/Coilcraft (**M2=1.9 mm**, pad **0.64×2.8**). Also cleared +5V F.Cu that ran through pad 2 after orientation fix. |
| U2 QFN-16 (GRF5604) | Left/right pads `0.825×0.25@90` put long axis on pitch → pad–pad shorts | Left/right `0.25×0.825@90`; top/bottom `0.825×0.25@90` |
| L6/L7 WE-CAIR 744912156 | Land **centers 5.16 mm**, pad **2.62×1.48** | Matches Würth recommended pattern — OK |
| C6 ATC 100A 0505 | Pads ±0.85, **0.9×1.2** | Between ATC HD and Normal horizontal — OK (no short) |
| 744912122 | Not on this PCB | — |
| ATC 100B / 1111 | Not on this PCB | — |

**Net classes:** local PA match nets `Net-(C1/C3/C6/C10/C15/C17-Pad2)` moved from `RF_50` to **`PA_MATCH`** (0.72 mm / 0.6 mm).

**RF_50 / PA_MATCH F.Cu sections narrower than class width** (contiguous runs): **35** runs; **29** longer than **3 mm** (must be widened or re-routed in GUI — in-place widen shorts against SH pads / neighbours). Longest examples: `PA_UHF_OUT` ~70 mm, `PA_VHF_OUT` ~67 mm, `PA_UHF_IN` ~58 mm, `RF_IN` ~50 mm at **0.0889 mm**. Short neckdowns ≤3 mm: keep as pad tapers.

**Open / residual (GUI preferred):**

| Item | Location / why headless blocked |
|------|----------------------------------|
| RF_50 → 1.20 mm | Dense cans; autoroute used 0.0889 mm; force 1.2 mm overlaps SH wall pads and parallel RF |
| Remaining shorts (~27) | C35 vs vias/GND; U4 SOT-89 pad1–pad2 (~0.11 mm gap); U3 NC–GND; +1V8 In3 vs J2 C5 |
| GND / +5V unconnected | Island taps after stitch-via purge; F–In3 +5V near L3 after clearing pad-2 copper |
| Stitch vias | Many removed to clear shorts; rebuild at ≥1.5 mm from RF_50 centerlines after widen |

**Option (b) copper plan:** In1 GND with RF_50 keepouts; In2 GND inside SH1–SH4 only; In4/B.Cu GND; control/PA_TEMP into cans on In3.

### PA temperature sense lines (Phase 2 plan)

| Item | Plan |
|------|------|
| Nets | `PA_TEMP_UHF` (AIN1), `PA_TEMP_VHF` (AIN2) |
| Inside SH2 / SH4 | Short F.Cu stubs only from TH*/C10n to a can-wall via; no RF_50 / PA_MATCH adjacency |
| Can transit | Drop to **In3** between In2/In4 GND planes; exit at the can wall |
| Outside cans | Keep off RF_50 / PA_MATCH corridors; fan-out to U9 area |
| Filtering | 10 nF already at NTC (inside can); 1 kΩ + 100 nF at ADC (R38/C59, R40/C61) |

### PA temp placement (Part B)

| Ref | Role | Location |
|-----|------|----------|
| TH1, C58 | UHF NTC + 10 nF | F.Cu inside **SH2**, next to U1 GND pour (~101.8–103.8, 47.7) |
| TH2, C60 | VHF NTC + 10 nF | F.Cu inside **SH4**, next to U2 GND pour (~134.7–136.7, 100.5) |
| R37, R38, C59 | UHF 10 k / 1 k / 100 n | Outside PA cans, left of U9 (~112–114, 34.5–36.5) |
| R39, R40, C61 | VHF 10 k / 1 k / 100 n | Outside PA cans, left of U9 (~112–114, 38.5–40.5) |

Not on B.Cu; not in U1/U2 heatsink openings. Courtyard overlaps after placement: **0**.

---

## Recommendations

1. Confirm **RF_50 option (a) or (b)** before routing.  
2. Specify **heatsink / chassis TIM** for the 12×12 mm B.Cu pads under U1/U2 (required for 4 W continuous).  
3. Can-wall **feed-through filtering** for DC/control: not in schematic — add if EMC requires.  
4. **Add SH5** if SH1 remains too dense after routing.  
5. Map silk/assembly **physical can → block** (sheet SH* refs vs locked can positions).  
6. No components on B.Cu under PA heatsink openings.

---

## Plots

Generated with `kicad-cli` after placement:

| File | Content |
|------|---------|
| [docs/img/layout/placement_FCu.svg](img/layout/placement_FCu.svg) | F.Cu + silk + courtyards |
| [docs/img/layout/placement_FCu.pdf](img/layout/placement_FCu.pdf) | F.Cu plot PDF |
| [docs/img/layout/placement_In1.svg](img/layout/placement_In1.svg) | In1.Cu (RF_50 keepouts) |
| [docs/img/layout/placement_In2.svg](img/layout/placement_In2.svg) | In2.Cu (can GND pours) |
| [docs/img/layout/placement_BCu.svg](img/layout/placement_BCu.svg) | B.Cu + mask/fab (mirrored) |
| [docs/img/layout/placement_3d_top.png](img/layout/placement_3d_top.png) | 3D top render |

---

## Shorts cleared (layout-v1 continuation from e04525f)

Three remaining F.Cu shorts were cleared; related latent shorts that appeared after zone refill were fixed in the same pass. **Final `shorting_items` = 0.**

### Per-net routing

| Net | Approach | Layers / vias | Length / straight | Ratio |
|-----|----------|---------------|-------------------|------:|
| **RF1** | Avoid U8 EP: In3 under package; enter pad28 from outside | F stubs + vias (131.20, 64.50) / (133.55, 57.20); In3 w=0.20 | 9.12 / 7.85 mm | **1.16** |
| **RF_IN** | Wall gap at x≈113 (SH3 north pads); F.Cu to U10.pad2 from west/outside; stay out of SH2/SH4 | F.Cu only (1.20 / 0.25 necks); no RF vias on this final path | 56.25 / 43.83 mm | **1.28** |
| **PA_UHF_IN** | Immediate drop south of SH3 entry (avoid Y1/U11); In3 around U1; enter C1 from west | F→via (97.0, 111.5) → In3 w=**0.21** → via (91.5, 50.92) → F to C1; GND stitches near both RF vias | 79.69 / 61.97 mm | **1.29** |

`RF_50_LONG` gate **≤1.3×** met for all three. No vias on `PA_UHF_OUT` / `PA_VHF_OUT`.

### In3 stripline width (PA_UHF_IN)

Stackup option (b): In3 between In2 and In4 GND. Dielectric In2→In3 = **0.1 mm** prepreg; In3→In4 = **0.535 mm** core; **b = h1+h2 = 0.635 mm**; εr=4.5; t=0.035 mm.

IPC-2141 symmetric stripline approx: Z = 60/sqrt(εr) * ln(1.9*b/(0.8W+t)).

| W (mm) | Z (Ω) |
|-------:|------:|
| 0.20 | ≈51.6 |
| **0.21** | **≈50.4** |
| 0.22 | ≈49.3 |

**Used W50_In3 = 0.21 mm** on PA_UHF_IN.

### Collateral clears (same DRC pass)

- `PA_VHF_OUT`: enter U8.pad2 from the **east** (not down the GND pad column).
- `VHF`→C29: jog so the vertical does not cross the capacitor pad2.
- C28 moved inside SH1 to (123.4, 59.5, −90°), clear of `PA_UHF_OUT`.
- C39 moved south (y=64.5) clear of `VHF/UHF-OUT`.
- GND vias near L16 / RF_IN diagonal nudged off RF copper.
- RF_IN_ATT flattened on y=96.18 (U11.pad14 → L16.pad1).

### DRC after shorts fix

| Type | Count |
|------|------:|
| **shorting_items** | **0** |
| unconnected_items | 212 |
| clearance | 242 |
| solder_mask_bridge | 199 |
| track_width | 129 |
| silk_over_copper | 98 |
| other | (remainder) |

Unconnected are mostly GND island / zone taps and a few control stubs — left for further cleanup without undoing the short fixes. Can plots regenerated: `docs/img/layout/can_SH{1,2,3,4}_FCu.png`.

---

## DRC cleanup (post–`c211d26` shorts=0)

Continuation on `layout-v1` without undoing RF1 / RF_IN / PA_UHF_IN or length gates.

### Before → after (this pass)

| Type | Before (`c211d26`) | After |
|------|-------------------:|------:|
| **shorting_items** | **0** | **0** |
| unconnected_items | 212 | 212 |
| **tracks_crossing** | **2** | **0** |
| clearance | 242 | 294 |
| solder_mask_bridge | 199 | 199 |
| track_width | 129 | 131 |
| silk_over_copper | 98 | 39 |
| silk_overlap | 58 | 33 |

### Fixed

1. **tracks_crossing (2→0)** — `VHF` and `UHF` no longer cross `PA_UHF_OUT` on F.Cu.
   - **VHF:** F.Cu stubs + vias at (123.4, 55.85) / (124.5, 50.70); In3 underpass (W=0.21) to C29; no vias on `PA_UHF_OUT`.
   - **UHF:** vias at (131.0, 62.5) / (132.2, 55.4); In3 underpass clear of `PA_TEMP_VHF` and FL1 GND; rejoin F.Cu to FL1 approach.
2. **silk_over_copper (98→39)** — hide ref silk on R/C/L/FB/TH; nudge U/J/SH/FL refs outward.

### Gates preserved

| Net | Ratio | Vias |
|-----|------:|-----:|
| RF1 | 1.16 | 2 |
| RF_IN | 1.28 | 0 (still outside SH2/SH4) |
| PA_UHF_IN | 1.29 | 3 |
| PA_UHF_OUT / PA_VHF_OUT | — | **0** |

### Irreducible / deferred residuals

| Item | Why left |
|------|----------|
| GND unconnected (~39) | PE42820 perimeter GND pads sit 0.5 mm from RF pads; stitching / solid pour bridges create shorts. Extra GND links also re-triggered RF_IN↔SH3 / RF_IN_ATT crossings via island connectivity — deferred. |
| +3V3 unconnected (~37) | No +3V3 pour (In3 is +5V board-wide); needs dedicated routing. |
| clearance 294 | Mostly RF_50 0.6 mm vs GND vias/pours; nudge/delete of those vias reintroduced shorts. |
| solder_mask_bridge 199 | Dense QFN/J2 mask openings; fab/mask-margin or pad edits. |
| track_width 131 | RF_50 necks + unrouted/+5V thin runs; widen blocked by can density. |
| starved_thermal 25 | U1/U2 EP vs inner thermals; F.Cu FULL + refill risks RF shorts — leave until planned pour pass. |

Script: `PCB/sdr-repeater/scripts/fix_drc_cleanup_v1.py` (restore `.kicad_pro` after pcbnew save; DRC without `--refill-zones`). Can plots: `docs/img/layout/can_SH{1,2,3,4}_FCu.png`.

---

## +3V3 In3 zones + GND vias (from `610033d`)

Goal: pour +3V3 on In3 where loads sit (priority 10 over board-wide +5V pri 0), via each +3V3 pad into that pour (or short F.Cu track 0.3 mm if under +5V only); stitch GND islands with one via per pad (no GND tracks); keep **shorts = 0**.

### Before → after

| Type | Before (`610033d`) | After |
|------|-------------------:|------:|
| **shorting_items** | **0** | **0** |
| unconnected_items | 212 | 202 |
| tracks_crossing | 0 | 0 |
| clearance | 294 | 246 |
| solder_mask_bridge | 199 | 199 |
| track_width | 131 | 131 |
| silk_over_copper | 39 | 39 |

Unconnected pads (approx.): **+3V3 26**, **GND 39** (was ~37 / ~40).

### What landed

1. **+3V3 In3 zones** (pri 10, outside RF_50 corridors): PWR_LEFT, SH3_CORE, SH3_RPACK, TOP_TEMP, TOP_ADC, R2, SH1_U6/U7/U8, R7. KiCad 10 needs `ZONE.SetNet()` (not `SetNetCode` alone). Refill before vias so through-vias land in +3V3 copper, not +5V.
2. **+3V3 vias:** 13 kept (one-by-one place → refill → DRC; snapshot rollback on short/clearance). 24 dropped (dense neighbors / no safe site). **C45.1 skipped** — RF_IN overlaps the pad (real conflict).
3. **GND vias:** 2 kept (C46.2, U7.12); 38 dropped — PE42820 / PA GND pads fail clearance next to RF pads; no GND tracks per brief.

### Clearance / mask / track_width classification (rules unchanged)

| Class | Count | Verdict |
|-------|------:|---------|
| clearance same-footprint pad–pad (fine pitch) | 106 | **artefact** |
| clearance RF/coplanar or PA-match stub vs GND pad | ~58 | **design / artefact** (do not nudge RF_50) |
| clearance other (SPI, +5V, via–track, …) | ~82 | **real** — attempted SPI_MISO / +5V-near-U1 nudges **reintroduced shorts**; reverted; left for a dedicated pass |
| solder_mask_bridge | 199 | mostly dense QFN/J2 mask openings (**artefact** / fab margin); track–pad mask hits mixed |
| track_width | 131 | ~52 neck-down / pad tapers (**artefact**); rest thin +5V / RF necks (**real**, widen blocked by density) |

No design-rule edits.

### Script / plots

`PCB/sdr-repeater/scripts/fix_3v3_gnd_vias_v1.py`. Can F.Cu: `docs/img/layout/can_SH{1,2,3,4}_FCu.png`.

---

## In2 RF reference + unconnected signals (from `b82999f`)

Goal: solid **In2 GND** under RF outside cans (option b); **In4 GND** under `PA_UHF_IN` In3 stripline; route remaining signal/RF unconnected (excl. GND/+3V3); widen thin SH1 RF below coupler; add SH1 via fences. **Shorts must stay 0** (revert any step that raises shorts).

### In2 / In4

| Item | Result |
|------|--------|
| Corridor width | **≥ 2.9 mm** (= In1 RF keepout; also ≥ W_In3+1.2 for `PA_UHF_IN` 0.21→1.41) |
| `RF_IN` outside cans | In2 GND zones `IN2_RFREF_RF_IN_{H,V_E,V_W}` along alley ~y=78.5 and vertical stubs |
| `PA_UHF_IN` outside + strip | In2 `IN2_RFREF_PA_UHF_IN_{GAP,STRIP}`; In4 priority strips `IN4_PA_UHF_IN_{STRIP,JOG}` |
| Control off In2 strip | **8** `SPI_MISO` segments moved In2→In3 in corridors; layer-transition vias at (128.50, 69.80) and (111.00, 76.80). **0** remaining In2 control in those corridors |
| Can In2 GND pours | Unchanged (pri 1 inside SH1–SH4) |

### Before → after

| Type | Before (`b82999f`) | After |
|------|-------------------:|------:|
| **shorting_items** | **0** | **0** |
| unconnected_items | 202 | 198 |
| clearance | 246 | 254 |
| track_width | 131 | 127 |
| solder_mask_bridge | 199 | 199 |
| tracks_crossing | 0 | 0 |

### What landed

1. **In2/In4 RF reference** as above (keep-if-better; shorts stayed 0).
2. **`RF-antenna` widened to 1.20 mm** (U3.6 → J1; necks ≤2 mm at pads). Was 0.20–0.25 mm leaving SH1 bottom-right below coupler.
3. **SH1 GND fence vias:** +5 kept one-by-one along 1.20 mm RF trunks (pitch target ≤3 mm, offset ~1.6–1.75 mm); many candidates reverted on shorts. SH1 GND via count **90 → 95**.
4. **Local QFN ties:** `Net-(U10-C1)` pad pair, `Net-(U10-PUP_{1})`, `Net-(U11-PUP_{1})` short F.Cu links.
5. **Partial SH4 PA_MATCH:** `Net-(C20-Pad2)` U2→C20 trunk and `Net-(C24-Pad2)` L8→L9 west corridor kept; further hops to C21/L7/L10/C24 reverted (GND pad / PA_VHF_IN / match collisions).

### Unconnected by net (excl. GND / +3V3)

| Count | Net |
|------:|-----|
| 6 | `Net-(U11-C1)` |
| 5 | `Net-(U10-C1)` |
| 4 | `Net-(C31-Pad2)` |
| 4 | `Net-(C20-Pad2)` |
| 4 | `Net-(C29-Pad2)` |
| 3 | `BAND_SEL` |
| 3 | `RF_PA_ENABLE_VHF` |
| 3 | `Net-(D1-K)` |
| 3 | `Net-(D2-K)` |
| 2 | `Net-(R11-Pad2)`, `RF_OUT`, `Net-(U1-V_{EN1})`, `Net-(JP1-B)`, `Net-(Q2-D)`, `Net-(Q3-D)`, `Net-(Q5-D)`, `Net-(Q6-D)`, `Net-(U5-RFC)`, `Net-(C37-Pad1)`, `Net-(U9-AIN2)`, `Net-(C35-Pad1)`, `Net-(C24-Pad2)`, `Net-(U9-AIN1)`, `VHF/UHF-OUT`, `Net-(Q1-D)`, `RF_ATT_DATA`, `Net-(D2-A)`, `Net-(U1-V_{EN2})`, `Net-(U2-V_{EN1})`, `Net-(Q4-D)`, `+1V8`, `RF_PA_ENABLE_UHF`, `Net-(U2-V_{EN2})`, `Net-(D1-A)`, `SPI_MOSI` |
| 1 | (remainder: bus/control/`+5V`/SWR/RFIC stubs — see DRC JSON) |

GND unconnected **37**; +3V3 **28** (excluded from table intent).

### Attempted / reverted (shorts raised)

| Attempt | Why reverted |
|---------|----------------|
| SH1 VHF LPF `Net-(C29/C31-Pad2)` F.Cu @ y≈55 / In3 underpass | Hits `UHF` / `VHF/UHF-OUT` / GND vias / C31 adjacent pad |
| `VHF/UHF-OUT` L13→C34 east stub @ 1.20 | C34 GND pad / SH1 wall |
| Full `Net-(C20-Pad2)` to C21/L7/L8 | C21 GND pad1; L7 body |
| Full `Net-(C24-Pad2)` to L10/C24 | Crosses `PA_VHF_IN` / C15–C17 match / +5V vias |
| Bulk SH1 fence batch | RF_IN / VHF clearance shorts |

### Gates preserved

| Check | Status |
|-------|--------|
| shorting_items | **0** |
| RF_IN out of SH2/SH4 | yes |
| `PA_UHF_OUT` / `PA_VHF_OUT` vias | **0** |
| RF_50_LONG ≤1.3× primary trunks | unchanged |

Scripts: `PCB/sdr-repeater/scripts/fix_in2_unconnected_v1.py` (In2/In4 + widen), `fix_in2_unconnected_v2.py` / `v3.py` (incremental keep-if-better). Plots: `docs/img/layout/can_SH{1,2,3,4}_FCu.png`.

## SH1/SH4 re-place + route (from `7af9d26`)

Goal: re-place SH4 VHF PA match tight around U2 (mirror SH2 UHF), SH1 VHF LPF + FL1 as
straight chains, clear RF corridors, route PA_VHF_OUT north (no vias), then remaining
signal stubs. **Shorts must stay 0** (revert any step that raises shorts).

### Placement

| Can | Change |
|-----|--------|
| **SH4** | Out match C20/C21/L8/C24/L9/L10/C26/C27 north of U2; L6/L7 choke south; bias/Q/R/NTC to edges |
| **SH1** | VHF LPF C28–L11–C29/C30–L12–C31/C32–L13–C33/C34 chain; FL1 north of ladder |

Inductor **90°**: L6@0/L7@90, L8@90/L9@0/L10@90, L11@0/L12@90/L13@0.

### PA_MATCH ≤ 5 mm (U2 RF → first hop)

| Check | Value |
|-------|------:|
| Max first-hop | **4.87 mm** |
| U2 → C20 | 1.89 mm |
| U2 → C21 | 4.34 mm |
| U2 → L8 | 2.57 mm |
| U2 → L7 | 4.87 mm |

### Before → after

| Type | Before (`7af9d26`) | After |
|------|-------------------:|------:|
| shorting_items | 0 | 0 |
| unconnected_items | 198 | 199 |
| courtyards_overlap | 1 | 0 |
| clearance | 254 | 239 |
| track_width | 127 | 109 |
| solder_mask_bridge | 199 | 199 |
| tracks_crossing | 0 | 0 |

### Routes kept

- `SH4 place`
- `SH1 place`
- `rip`
- `PA_MATCH C20/C21/L7/C24/C26/L6`
- `PA_VHF_OUT`
- `PA_UHF_OUT`
- `Net-(D2-K) partial`

### Unconnected by net (excl. GND / +3V3)

| Count | Net |
|------:|-----|
| 7 | `+5V` |
| 6 | `Net-(U11-C1)` |
| 5 | `Net-(U10-C1)` |
| 4 | `Net-(C31-Pad2)` |
| 4 | `VHF/UHF-OUT` |
| 4 | `Net-(C29-Pad2)` |
| 3 | `BAND_SEL` |
| 3 | `VHF` |
| 3 | `RF_PA_ENABLE_VHF` |
| 3 | `Net-(D1-K)` |
| 2 | `Net-(R11-Pad2)` |
| 2 | `RF_OUT` |
| 2 | `Net-(U1-V_{EN1})` |
| 2 | `Net-(JP1-B)` |
| 2 | `Net-(Q2-D)` |
| 2 | `Net-(Q3-D)` |
| 2 | `Net-(Q5-D)` |
| 2 | `Net-(Q6-D)` |
| 2 | `Net-(U5-RFC)` |
| 2 | `Net-(C37-Pad1)` |
| 2 | `Net-(U9-AIN2)` |
| 2 | `Net-(C35-Pad1)` |
| 2 | `Net-(U9-AIN1)` |
| 2 | `Net-(Q1-D)` |
| 2 | `RF_ATT_DATA` |
| 2 | `Net-(D2-A)` |
| 2 | `Net-(U1-V_{EN2})` |
| 2 | `Net-(U2-V_{EN1})` |
| 2 | `Net-(Q4-D)` |
| 2 | `+1V8` |
| 2 | `RF_PA_ENABLE_UHF` |
| 2 | `Net-(U2-V_{EN2})` |
| 2 | `Net-(D1-A)` |
| 2 | `Net-(D2-K)` |
| 2 | `SPI_MOSI` |
| 2 | `PA_TEMP_VHF` |
| 1 | (46 nets — see DRC JSON) |

GND unconnected **31**; +3V3 **28**.

### Gates

| Check | Status |
|-------|--------|
| shorting_items | **0** |
| courtyards_overlap | **0** |
| PA_VHF_OUT / PA_UHF_OUT vias | **0** (policy) |
| PA_MATCH first hop ≤5 mm | yes |

Script: `PCB/sdr-repeater/scripts/fix_sh1_sh4_replace_route_v1.py`.
Plots: `docs/img/layout/can_SH{1,2,3,4}_FCu.png`.

## SH1 ladder + stubs (from `f2ef1dd`)

Finish SH1 VHF LPF / FL1 copper and high-count signal stubs after SH1/SH4 re-place.
Shunt stubs at signal-pad Y; U10/U11 C1 islands split around pad18; R22/C42 micro-nudges for D1.
Keep-if-better with refill confirmation; shorts stayed 0.

### Before → after

| Type | Before (`f2ef1dd`) | After |
|------|-------------------:|------:|
| shorting_items | 0 | 0 |
| unconnected_items | 199 | 171 |
| courtyards_overlap | 0 | 0 |
| clearance | 239 | 254 |
| track_width | 0 | 129 |
| tracks_crossing | 0 | 6 |

### Routes kept

- `ladder C29/C31/C33/C30/C32`
- `VHF/UHF-OUT+FL1+C34`
- `UHF`
- `VHF+C28`
- `D1-FB1-R22`
- `D2-R23-C43`
- `U10/U11 islands`
- `U11-R29`
- `R22_rot0`
- `C42_rot180`
- `D1-C42`
- `U10-R26`

### Unconnected by net (excl. GND / +3V3)

| Count | Net |
|------:|-----|
| 7 | `+5V` |
| 3 | `BAND_SEL` |
| 3 | `RF_PA_ENABLE_VHF` |
| 2 | `Net-(R11-Pad2)` |
| 2 | `RF_OUT` |
| 2 | `Net-(U1-V_{EN1})` |
| 2 | `Net-(JP1-B)` |
| 2 | `Net-(Q2-D)` |
| 2 | `Net-(Q3-D)` |
| 2 | `Net-(Q5-D)` |
| 2 | `Net-(Q6-D)` |
| 2 | `Net-(U5-RFC)` |
| 2 | `Net-(C37-Pad1)` |
| 2 | `Net-(U9-AIN2)` |
| 2 | `Net-(C35-Pad1)` |
| 2 | `Net-(U9-AIN1)` |
| 2 | `Net-(Q1-D)` |
| 2 | `RF_ATT_DATA` |
| 2 | `Net-(D2-A)` |
| 2 | `Net-(U1-V_{EN2})` |
| 2 | `Net-(U2-V_{EN1})` |
| 2 | `Net-(Q4-D)` |
| 2 | `+1V8` |
| 2 | `RF_PA_ENABLE_UHF` |
| 2 | `Net-(U2-V_{EN2})` |
| 2 | `Net-(D1-A)` |
| 2 | `SPI_MOSI` |
| 2 | `PA_TEMP_VHF` |
| 1 | (47 nets) |

GND **33**; +3V3 **28**.

Scripts: `fix_sh1_ladder_stubs_v{1,2,3}.py` (+ follow-up passes).
Plots: `docs/img/layout/can_SH{1,2,3,4}_FCu.png`.

## TX path + stubs (from `f01f9f1`)

SH4 VHF PA match was already tight around U2; L7 micro-nudged north so **all** PA-pin first hops ≤5 mm.
PA_MATCH max first-hop **4.69 mm**.

### PA_MATCH hops

| Hop | mm |
|-----|---:|
| `U2.p9-C20.p2` | 1.89 |
| `U2.p10-C20.p2` | 1.99 |
| `U2.p10-L8.p1` | 2.57 |
| `U2.p9-L8.p1` | 2.93 |
| `U2.p9-L7.p2` | 4.23 |
| `U2.p9-C21.p2` | 4.34 |
| `U2.p10-C21.p2` | 4.38 |
| `U2.p10-L7.p2` | 4.69 |

Net-(U5-RFC) local dogleg + RF_OUT local; +5V/EN/AIN stubs; 11 GND vias + 18 +3V3 vias (one-per-pad, drop on short).
Long RF_OUT / U5-RFC trunk still open (dense can/via fence).

### Before → after

| Type | Before (`f01f9f1`) | After |
|------|-------------------:|------:|
| shorting_items | 0 | 0 |
| unconnected_items | 171 | 143 |
| courtyards_overlap | 0 | 0 |
| clearance | 254 | 284 |
| track_width | 0 | 133 |
| tracks_crossing | 0 | 7 |

### Routes kept

- `L7 nudge north`
- `SH4_PA_MATCH_ok(max=4.69mm)`
- `U5-RFC R16-R17`
- `+5V Q6-C22`
- `+5V FB4`
- `Net-(U1-V_{EN2})`
- `Net-(U2-V_{EN1})`
- `U9-AIN1 local`
- `GND via U5.1`
- `GND via U5.22`
- `GND via U7.1`
- `GND via U7.3`
- `GND via U7.22`
- `GND via U7.24`
- `GND via U6.1`
- `GND via U8.21`
- `GND via U8.22`
- `GND via C28.2`
- `GND via U8.3`
- `+3V3 via FB5.1`
- `+3V3 via FB5.2`
- `+3V3 via FB7.2`
- `+3V3 via FB7.1`
- `+3V3 via U13.8`
- `+3V3 via U10.6`
- `+3V3 via C45.1`
- `+3V3 via C55.1`
- `+3V3 via C53.1`
- `+3V3 via C56.1`
- `+3V3 via C57.2`
- `+3V3 via C54.1`
- `+3V3 via R36.2`
- `+3V3 via U5.16`
- `+3V3 via R7.2`
- `+3V3 via U6.16`
- `+3V3 via R29.1`
- `+3V3 via U9.8`
- `RF_PA_ENABLE_UHF Q1-Q2`
- `U5-RFC R16-R17 dogleg`

### Unconnected by net (excl. GND / +3V3)

| Count | Net |
|------:|-----|
| 6 | `+5V` |
| 3 | `BAND_SEL` |
| 3 | `RF_PA_ENABLE_VHF` |
| 2 | `Net-(R11-Pad2)` |
| 2 | `RF_OUT` |
| 2 | `Net-(U1-V_{EN1})` |
| 2 | `Net-(JP1-B)` |
| 2 | `Net-(Q2-D)` |
| 2 | `Net-(Q3-D)` |
| 2 | `Net-(Q5-D)` |
| 2 | `Net-(Q6-D)` |
| 2 | `Net-(C37-Pad1)` |
| 2 | `Net-(U9-AIN2)` |
| 2 | `Net-(C35-Pad1)` |
| 2 | `Net-(Q1-D)` |
| 2 | `RF_ATT_DATA` |
| 2 | `Net-(D2-A)` |
| 2 | `Net-(Q4-D)` |
| 2 | `+1V8` |
| 2 | `Net-(U2-V_{EN2})` |
| 2 | `Net-(D1-A)` |
| 2 | `SPI_MOSI` |
| 2 | `PA_TEMP_VHF` |
| 1 | (50 nets) |

GND **24**; +3V3 **17**.

Script: `PCB/sdr-repeater/scripts/fix_tx_path_stubs_v1.py`.
Plots: `docs/img/layout/can_SH{1,2,3,4}_FCu.png`.

## U5-RFC + stubs (from `91604ed`)

Route `Net-(U5-RFC)` U5.p28 → R16 cluster on **In3.Cu** (W=0.21 mm stripline, x=172 east apron) with F.Cu stubs/vias at (105.32,115.50) / (144.01,35.00) and keep-if-better GND stitches.
Then remaining stubs and one-via-per-pad GND/+3V3. **Shorts stay 0**. DRU changes proposed only (not applied).

### Before → after

| Type | Before (`91604ed`) | After |
|------|-------------------:|------:|
| shorting_items | 0 | 0 |
| unconnected_items | 143 | 122 |
| courtyards_overlap | 0 | 0 |
| clearance | 284 | 309 |
| track_width | 133 | 135 |
| solder_mask_bridge | 199 | 199 |
| tracks_crossing | 7 | 10 |

### Routes kept

- `U5-RFC In3 east apron x=172`
- `U5-RFC GND stitch rfc_stitch_0`
- `5v_c25`
- `5v_fb4_via`
- `paen_vhf_q`
- `paen_vhf_r6`
- `q2d_q3`
- `q5d_q6`
- `q5d_r8`
- `q6d_q`
- `q4d_u2`
- `ain2_local`
- `GND via C46.2`
- `GND via U1.2`
- `GND via U6.24`
- `GND via U6.22`
- `GND via U8.25`
- `GND via U8.24`
- `GND via U2.2`
- `GND via U8.1`
- `+3V3 via C45.1`
- `+3V3 via U10.9`
- `+3V3 via U11.6`
- `+3V3 via Y1.4`
- `+3V3 via R39.1`
- `+3V3 via U6.16`

### Violation classification (no DRU applied)

| Type | Rule | Location / cause | Count | Proposed DRU |
|------|------|------------------|------:|--------------|
| `clearance` | `RF_50_LONG_clearance` | RF/HP clearance on QFN pins | 53 | Add pad-local exception: RF_50/_LONG clearance 0.30 mm within 1.0 mm of same-footprint pads; keep 0.60 mm on open coplanar. |
| `clearance` | `RF_50_clearance` | RF/HP clearance on QFN pins | 38 | Add pad-local exception: RF_50/_LONG clearance 0.30 mm within 1.0 mm of same-footprint pads; keep 0.60 mm on open coplanar. |
| `clearance` | `RF_50_LONG_clearance` | RF/HP clearance vs discrete pad | 30 | Add pad-local exception: RF_50/_LONG clearance 0.30 mm within 1.0 mm of same-footprint pads; keep 0.60 mm on open coplanar. |
| `clearance` | `high_power_clearance_0p6` | RF/HP clearance vs discrete pad | 29 | Relax high-power clearance to 0.35 mm at QFN/0402 pitch; keep 0.60 mm on long trunks / zone edges. |
| `clearance` | `RF_50_clearance` | RF/HP clearance vs discrete pad | 22 | Add pad-local exception: RF_50/_LONG clearance 0.30 mm within 1.0 mm of same-footprint pads; keep 0.60 mm on open coplanar. |
| `clearance` | `high_power_clearance_0p6` | RF/HP clearance on QFN pins | 22 | Relax high-power clearance to 0.35 mm at QFN/0402 pitch; keep 0.60 mm on long trunks / zone edges. |
| `clearance` | `RF_50_LONG_clearance` | RF clearance vs GND/power via | 18 | Add pad-local exception: RF_50/_LONG clearance 0.30 mm within 1.0 mm of same-footprint pads; keep 0.60 mm on open coplanar. |
| `clearance` | `RF_LOCAL_clearance` | RF/HP clearance on QFN pins | 18 | Review rule threshold vs local geometry; prefer location-scoped DRU exception. |
| `clearance` | `RF_50_LONG_clearance` | general copper clearance | 13 | Add pad-local exception: RF_50/_LONG clearance 0.30 mm within 1.0 mm of same-footprint pads; keep 0.60 mm on open coplanar. |
| `clearance` | `clearance` | RF/HP clearance on QFN pins | 10 | Review rule threshold vs local geometry; prefer location-scoped DRU exception. |
| `clearance` | `PA_MATCH_clearance` | RF/HP clearance on QFN pins | 9 | PA_MATCH local clearance 0.30 mm at PA pin fanout; 0.60 mm elsewhere. |
| `clearance` | `RF_50_clearance` | RF clearance vs GND/power via | 7 | Add pad-local exception: RF_50/_LONG clearance 0.30 mm within 1.0 mm of same-footprint pads; keep 0.60 mm on open coplanar. |
| `clearance` | `RF_50_clearance` | general copper clearance | 7 | Add pad-local exception: RF_50/_LONG clearance 0.30 mm within 1.0 mm of same-footprint pads; keep 0.60 mm on open coplanar. |
| `clearance` | `clearance` | RF/HP clearance vs discrete pad | 7 | Review rule threshold vs local geometry; prefer location-scoped DRU exception. |
| `clearance` | `PA_MATCH_clearance` | RF/HP clearance vs discrete pad | 5 | PA_MATCH local clearance 0.30 mm at PA pin fanout; 0.60 mm elsewhere. |
| `clearance` | `RF_50_LONG_clearance` | track-track clearance | 5 | Add pad-local exception: RF_50/_LONG clearance 0.30 mm within 1.0 mm of same-footprint pads; keep 0.60 mm on open coplanar. |
| `clearance` | `high_power_clearance_0p6` | RF clearance vs GND/power via | 5 | Relax high-power clearance to 0.35 mm at QFN/0402 pitch; keep 0.60 mm on long trunks / zone edges. |
| `clearance` | `high_power_clearance_0p6` | track-track clearance | 4 | Relax high-power clearance to 0.35 mm at QFN/0402 pitch; keep 0.60 mm on long trunks / zone edges. |
| `clearance` | `RF_LOCAL_clearance` | track-track clearance | 2 | Review rule threshold vs local geometry; prefer location-scoped DRU exception. |
| `clearance` | `clearance` | RF clearance vs GND/power via | 2 | Review rule threshold vs local geometry; prefer location-scoped DRU exception. |
| `clearance` | `RF_50_clearance` | track-track clearance | 1 | Add pad-local exception: RF_50/_LONG clearance 0.30 mm within 1.0 mm of same-footprint pads; keep 0.60 mm on open coplanar. |
| `clearance` | `clearance` | track-track clearance | 1 | Review rule threshold vs local geometry; prefer location-scoped DRU exception. |
| `clearance` | `high_power_clearance_0p6` | general copper clearance | 1 | Relax high-power clearance to 0.35 mm at QFN/0402 pitch; keep 0.60 mm on long trunks / zone edges. |
| `solder_mask_bridge` | `solder_mask_bridge` | B.Mask via/pad bridge | 118 | Do not treat solder_mask_bridge as hard error for ≤0.5 mm QFN pitch / via tents; or increase mask expansion only on RF trunks (not pad-local). |
| `solder_mask_bridge` | `solder_mask_bridge` | F.Mask general bridge | 51 | Do not treat solder_mask_bridge as hard error for ≤0.5 mm QFN pitch / via tents; or increase mask expansion only on RF trunks (not pad-local). |
| `solder_mask_bridge` | `solder_mask_bridge` | F.Mask QFN pitch bridge | 16 | Do not treat solder_mask_bridge as hard error for ≤0.5 mm QFN pitch / via tents; or increase mask expansion only on RF trunks (not pad-local). |
| `solder_mask_bridge` | `solder_mask_bridge` | F.Mask discrete pad bridge | 14 | Do not treat solder_mask_bridge as hard error for ≤0.5 mm QFN pitch / via tents; or increase mask expansion only on RF trunks (not pad-local). |
| `track_width` | `RF_50_width_option_b` | neck-down at pad / short taper | 53 | RF_50/_LONG: allow min 0.25–0.40 mm for ≤3 mm pad neck-downs; require 1.20 mm only for runs >3 mm (or class those necks RF_LOCAL). |
| `track_width` | `RF_50_LONG_width` | neck-down at pad / short taper | 32 | RF_50/_LONG: allow min 0.25–0.40 mm for ≤3 mm pad neck-downs; require 1.20 mm only for runs >3 mm (or class those necks RF_LOCAL). |
| `track_width` | `high_power_track_width_PA_VCC` | neck-down at pad / short taper | 24 | high-power: allow 0.25–0.40 mm neck ≤2 mm into vias/pads; keep 0.65 mm opt on trunks. |
| `track_width` | `RF_50_LONG_width` | long trunk below class width | 10 | RF_50/_LONG: allow min 0.25–0.40 mm for ≤3 mm pad neck-downs; require 1.20 mm only for runs >3 mm (or class those necks RF_LOCAL). |
| `track_width` | `high_power_track_width_PA_VCC` | long trunk below class width | 5 | high-power: allow 0.25–0.40 mm neck ≤2 mm into vias/pads; keep 0.65 mm opt on trunks. |
| `track_width` | `RF_LOCAL_width_min` | long trunk below class width | 4 | RF_LOCAL min width 0.20 mm to match 0402 fanout (opt stay 0.30). |
| `track_width` | `RF_LOCAL_width_min` | neck-down at pad / short taper | 4 | RF_LOCAL min width 0.20 mm to match 0402 fanout (opt stay 0.30). |
| `track_width` | `PA_MATCH_width` | neck-down at pad / short taper | 2 | Review rule threshold vs local geometry; prefer location-scoped DRU exception. |
| `track_width` | `RF_50_width_option_b` | long trunk below class width | 1 | RF_50/_LONG: allow min 0.25–0.40 mm for ≤3 mm pad neck-downs; require 1.20 mm only for runs >3 mm (or class those necks RF_LOCAL). |

### Unconnected by net (excl. GND / +3V3)

| Count | Net |
|------:|-----|
| 5 | `+5V` |
| 3 | `BAND_SEL` |
| 2 | `Net-(R11-Pad2)` |
| 2 | `RF_OUT` |
| 2 | `Net-(U1-V_{EN1})` |
| 2 | `Net-(JP1-B)` |
| 2 | `Net-(Q3-D)` |
| 2 | `Net-(C37-Pad1)` |
| 2 | `Net-(C35-Pad1)` |
| 2 | `Net-(Q1-D)` |
| 2 | `RF_ATT_DATA` |
| 2 | `Net-(D2-A)` |
| 2 | `+1V8` |
| 2 | `Net-(U2-V_{EN2})` |
| 2 | `Net-(D1-A)` |
| 2 | `SPI_MOSI` |
| 2 | `PA_TEMP_VHF` |
| 1 | (54 nets) |

GND **17**; +3V3 **13**.

Script: `PCB/sdr-repeater/scripts/fix_u5rfc_stubs_v1.py`.
Plots: `docs/img/layout/can_SH{1,2,3,4}_FCu.png`.

## Residual cleanup (post-`530c8cd`)

Keep-if-better local MST stubs on remaining open nets (skip power pours / long RF / long control). Only four nets improved without raising shorts:

| Kept | Length (mm) | Notes |
|------|------------:|-------|
| `Net-(U11-PUP_{1})` | 6.52 | local PE4312 pull-up |
| `Net-(U5-GND-Pad14)` | 0.50 | QFN pad14–15 bridge |
| `Net-(U6-GND-Pad14)` | 0.50 | QFN pad14–15 bridge |
| `Net-(U7-GND-Pad14)` | 0.50 | QFN pad14–15 bridge |

A Stage 4 re-pass on `BAND_SEL` / `RF_ATT_DATA` / `SPI_MOSI` / `PA_TEMP_VHF` was **reverted** (introduced 5 shorts).

### DRC snapshot

| Metric | Count |
|--------|------:|
| `shorting_items` | **0** |
| `courtyards_overlap` | **0** |
| `unconnected_items` | **118** |
| `clearance` | ~309 |
| `track_width` | ~135 |
| `solder_mask_bridge` | ~199 |

**Not 0/0.** Remaining unconnected are mostly GND/+3V3 zone islands, `+5V` necks, long control (`SPI_*`, `PA_TEMP_*`, `RF_ATT_*`), and dense local enable/ladder nets that short when forced at class width/clearance. Layer plots refreshed: `docs/img/layout/layout_{F,In1,In2,In3,B}_Cu.svg` plus can zooms.

### Stages 1–6 status (summary)

| Stage | Status |
|-------|--------|
| 1 PA_MATCH | Done (6/6 gated) at `72f61df` |
| 2 RF_50 | Done (15/15) — see inventory above |
| 3 Power | Done (`+12V_PA`, `+5V` In3 zone) |
| 4 Control | Mostly done; residual long nets above |
| 5 Fences | Done (prior RF fences retained) |
| 6 Final | Zones refilled; **0** courtyards / **0** shorts; **118** unconnected remain |

## DRU + RF_OUT + stubs (from `530c8cd`)

DRU: 0.20 mm clearance inside `U*` courtyards (class rules exclude U* pairs; courtyard rule applies).
Neck width floor only inside `U*`; trunks outside require class width. No RF-via clearance exception.
QFN footprints: `allow_soldermask_bridges` (board per-footprint enable, not global demotion).
Vias tented both sides. Long thin trunks widened where keep-if-better.
RF_OUT: In3 corridors blocked by RF_IN_ATT / `/RFIC/rf` / SH1 pad row / via field without shorts;
left unconnected. SH1 3.6 mm / GND fence blocked by U7 (residual centerline dy≈1.58 mm).

### Before → after

| Type | Before (`530c8cd`) | After |
|------|-------------------:|------:|
| shorting_items | 0 | 0 |
| unconnected_items | 122 | 126 |
| courtyards_overlap | 0 | 0 |
| clearance | 309 | 175 |
| track_width | 135 | 92 |
| solder_mask_bridge | 199 | 199 |
| tracks_crossing | 10 | 14 |

### Routes / fixes kept

- `QFN allow_soldermask_bridges + via tenting`
- `via move (104.381,87.2)->(103.28,87.20)`
- `via move (91.5,49.85)->(91.50,48.75)`
- `via move (85.131,94.169)->(85.13,95.27)`
- `via move (162.611,78.187)->(162.61,79.29)`
- `via move (146.912,44.25)->(145.81,44.25)`
- `via move (135.104,50.4)->(135.10,49.30)`
- `via move (98.05,110.75)->(99.15,110.75)`
- `via move (132.5,48.775)->(132.50,47.67)`
- `via move (154.67,71.5)->(154.67,72.60)`
- `via move (90.45,50.2)->(90.45,49.10)`
- `via move (91.5,50.92)->(91.50,52.02)`
- `via move (92.55,50.2)->(92.55,51.30)`
- `via move (97.0,110.55)->(97.00,111.65)`
- `widen VHF/UHF-OUT`
- `widen RF_IN_ATT`
- `Net-(U2-V_{EN2})`
- `Net-(Q1-D)`
- `Net-(D1-A)`
- `widen RF-antenna`

### Unconnected by net (excl. GND / +3V3)

| Count | Net |
|------:|-----|
| 5 | `+5V` |
| 3 | `BAND_SEL` |
| 2 | `Net-(R11-Pad2)` |
| 2 | `RF_OUT` |
| 2 | `Net-(U1-V_{EN1})` |
| 2 | `Net-(JP1-B)` |
| 2 | `Net-(Q3-D)` |
| 2 | `Net-(C37-Pad1)` |
| 2 | `Net-(C35-Pad1)` |
| 2 | `RF_ATT_DATA` |
| 2 | `Net-(D2-A)` |
| 2 | `+1V8` |
| 2 | `SPI_MOSI` |
| 2 | `PA_TEMP_VHF` |
| 1 | (57 nets) |

GND **24**; +3V3 **13**.

Scripts: `PCB/sdr-repeater/scripts/fix_dru_rfout_stubs_v1.py`, `fix_dru_rfout_stubs_v2.py`.
Plots: `docs/img/layout/can_SH{1,2,3,4}_FCu.png`.

## Crossings + RF_OUT (from `4fafdb8`)

Goal: `tracks_crossing` **0**, restore **PA_MATCH** (orange in plots), `RF_OUT` In3 W50,
SH1 parallel RF **`VHF`** / **`UHF`** with ≥3.6 mm center-to-center on the parallel trunks.

### Crossings fixed (14 → 0)

Final blockers cleared after intermediate keep-if-better steps (PA_VHF_IN In3 underpass,
C_narrow on PA_UHF_OUT, Q6-D jog, etc.):

| # | Nets | Layer | Approx xy | Fix |
|--:|------|-------|-----------|-----|
| 1 | `Net-(U2-V_{EN2})` × `+5V` | F.Cu | ~(133.02,115) | `+5V` In2 hop under EN2 (vias at 132.45/134.025, y=115) |
| 2–3 | `Net-(U2-V_{EN1})` × `Net-(Q5-D)` (×2) | F.Cu | ~(126.01,99) | EN1 In2 underpass: via near U2.16, In2 at x=131.2 to R9 (clears Q5-D column and Q4-D) |
| — | latent `UHF` × `PA_UHF_OUT` | F.Cu | ~(131,58.75) | UHF In3 underpass x=131.15 (y=59.55→46) so PA stub can stay on F.Cu |
| — | latent `VHF` × U7 GND pads | F.Cu | ~(126.25,55.7) | narrow VHF under U7 to w=0.35 mm |

Earlier of the original 14 (Q1-D, U10/U11 C1 stubs, RF_IN_ATT, PA_VHF_IN×EN/Q5/Q6, D1, …)
were cleared in prior keep-if-better steps on this branch before the final three.

### Netclass audit

Restored assignments to **PA_MATCH**: `Net-(C1-Pad2)`, `Net-(C3-Pad2)`, `Net-(C6-Pad2)`,
`Net-(C10-Pad2)`, `Net-(C15-Pad2)`, `Net-(C17-Pad2)`, `Net-(C20-Pad2)`, `Net-(C24-Pad2)`,
`Net-(C26-Pad2)`.
SH1 ladder `Net-(C29/C31-Pad2)` remain Default (not PA_MATCH).
`UHF` / `VHF` / PA RF trunks remain **RF_50**.
Plot colouring: green RF, **orange PA_MATCH**, blue ctrl, red pwr.

**SH2 thin track:** `Net-(Q1-D)` (Q1 drain → U1.p1). Control/bias — **kept** (not PA match).
Re-routed earlier north of the UHF input match (y≈44.5); not removed.

### RF_OUT (real net — not `Net-(U5-RFC)`)

`Net-(U5-RFC)` is the R16/R17.2 side trunk (left alone). **RF_OUT** is U12.30 → R15.2 / R17.1.

- F.Cu stub U12.30 (100.75,97.95) → via **(100.75,97.25)** just outside the package
- In3 stripline W=**0.21 mm** (b=0.635 mm, εr=4.5 → Z≈50 Ω): west to x=99, north to y=90, east to x=141.51, north to y=32.8, east to x=145.49
- F.Cu stubs via **(141.51,32.8)** → R15.2 and via **(145.49,32.8)** → R17.1
- GND stitches at transitions: **(98.4,98.4)**, **(142.8,31.5)** (2–4 requested)
- Length ≈ **115.8 mm** copper; RF_OUT unconnected **0**
- Collateral to keep 0/0: C19 +1.2 mm (clear EN2), C41 +1.0 mm, C23 → (131.5,117.5) so Q6-D can run on pad-x 131.037; PAEN In2 hop; Q6-D re-route; RF-antenna SH1 exit via In3 under the can wall

### SH1 parallel RF

- Nets: **`VHF`** and **`UHF`**
- Parallel trunks: VHF near C28 at y≈47.225; UHF F.Cu trunk moved to **y=42.4** (via still at 131.15,46 with In3 riser)
- Center-to-center spacing: **≈4.83 mm** (≥3.6 mm)

### Before → after

| Type | Before (`4fafdb8`) | After |
|------|-------------------:|------:|
| shorting_items | 0 | **0** |
| tracks_crossing | 14 | **0** |
| unconnected_items | 126 | 128 |
| courtyards_overlap | 0 | **0** |
| clearance | 178 | (see latest DRC) |
| track_width | 92 | (see latest DRC) |
| solder_mask_bridge | 199 | 199 |

### Routes / fixes kept

- PA_VHF_IN In3 underpass; east via at x=130.5
- PA_UHF_OUT C_narrow (horiz w=0.15 / approach w=0.2)
- EN2 left on F.Cu; +5V In2 hop at y=115; C19 nudged east
- EN1 fully on In2 between U2 and R9
- UHF In3 underpass under PA_UHF_OUT; UHF F.Cu trunk at y=42.4
- VHF narrowed under U7 (w=0.35)
- RF_OUT In3 W50 U12.30 → R15/R17; Q6-D on x=131.037; C23 south; RF-antenna In3 can exit

### Unconnected by net (excl. GND / +3V3)

| Count | Net |
|------:|-----|
| 4 | `+5V` |
| 3 | `BAND_SEL` |
| 2 | `Net-(R11-Pad2)` |
| 2 | `Net-(U1-V_{EN1})` |
| 2 | `Net-(JP1-B)` |
| 2 | `Net-(Q3-D)` |
| 2 | `Net-(C37-Pad1)` |
| 2 | `Net-(C35-Pad1)` |
| 2 | `Net-(U10-C1)` |
| 2 | `RF_ATT_DATA` |
| 2 | `Net-(D2-A)` |
| 2 | `Net-(Q4-D)` |
| 2 | `+1V8` |
| 2 | `SPI_MOSI` |
| 2 | `PA_TEMP_VHF` |
| 2 | `Net-(U11-C1)` |
| 1 | (remaining signal nets) |

`RF_OUT` unconnected: **0**. GND / +3V3 island taps remain in the unconnected total.

Scripts: ad-hoc keep-if-better under `/tmp/sdr-rfout*`; `PCB/sdr-repeater/scripts/fix_crossings_rfout_v2.py` (plot helper).
Plots: `docs/img/layout/can_SH{1,2,3,4}_FCu.png`.

## RF_OUT in-SH3 + freerouting stubs (from `733bbdc`)

Goal: `RF_OUT` entirely inside **SH3**, length ≤1.3× straight; SH1 netclass audit;
lock RF copper; Freerouting on non-RF stubs; shorts/`tracks_crossing` stay **0**.

### RF_OUT

Schematic: U12.30 `RF_OUT` → R17 (0R series) → `Net-(U5-RFC)` → U5.28; R15 is DNP
alternate to `Net-(R11-Pad2)`. U12 and U5 already sit in SH3; R17 was outside at y≈34.

- Moved **R17** into SH3 at **(100.75, 105.60)** orient **270°** (pad1 north / pad2 south)
- Endpoints: U12.30 (100.749999, 97.9489) → R17.1 (100.75, 105.09)
- F.Cu tap → via (100.749999, 97.2) → In3 W=**0.21 mm** → via (100.75, 104.54) → F.Cu to R17.1
- `Net-(U5-RFC)`: R17.2 → F.Cu south/east to existing U5 south via/node (R16 long trunk kept)
- R15 (DNP) left outside; RF_OUT copper stays in-can (R15 may remain unconnected)
- Length **8.639 mm** / straight **7.141 mm** / ratio **1.210**
  (PASS ≤1.3×)

### Netclass audit (SH1 / filter / PA)

- Restored `.kicad_pro` **assignments** from stale `RF_50` → **`RF_50_LONG`** for
  `VHF`, `UHF`, `VHF{slash}UHF-OUT`, `RF1`/`RF2`, `RF-antenna`, `RF_IN`/`RF_OUT`,
  `PA_*`, `Net-(U5-RFC)`, `Net-(L14-Pad2)`, …
- **`RF_LOCAL`**: `/RFIC/rf`, `RF_IN_ATT`, `/Attunators/att-rf`, `RFC`
- **`PA_MATCH`** (orange plots): `Net-(C1/C3/C6/C10/C15/C17/C20/C24/C26-Pad2)`
- FL1 pads are on `UHF` / `VHF{slash}UHF-OUT` (already RF_50_LONG); ladder
  `Net-(C29/C31-Pad2)` remain Default
- Plot colours: green RF, **orange PA_MATCH**, blue ctrl, red pwr

### Freerouting

- Binary: `/home/haaken/.local/share/kicad/9.0/3rdparty/plugins/app_freerouting_kicad-plugin/jar/freerouting-2.4.1.jar` via Java 25 `/home/haaken/.cursor/extensions/redhat.java-1.58.0-linux-x64/jre/25.0.4.1-linux-x86_64/bin/java`
- Locked RF tracks/vias/zones before DSN export: (320, 34, 5)
- Result: {'ok': False, 'reason': 'timeout mp=3'}
- Fallback stubs (if any): ['Net-(U10-C1)', 'Net-(U11-C1)', 'Net-(Q2-D)', 'Net-(U5-GND-Pad14)', 'Net-(U9-AIN2)']
- Layer policy after import: keep F.Cu + In3; In2 only outside cans; scrub others

### Power vias kept: GND=15 +3V3=13

### DRC (refill-zones --save-board)

| Type | Before | After |
|------|-------:|------:|
| shorting_items | 0 | 0 |
| tracks_crossing | 0 | 0 |
| unconnected_items | 128 | 119 |
| courtyards_overlap | 0 | 0 |
| clearance | 192 | 199 |
| track_width | 98 | 98 |
| solder_mask_bridge | 199 | 199 |

### Unconnected by net (excl. GND / +3V3)

| Count | Net |
|------:|-----|
| 4 | `+5V` |
| 3 | `BAND_SEL` |
| 2 | `Net-(R11-Pad2)` |
| 2 | `Net-(U1-V_{EN1})` |
| 2 | `Net-(JP1-B)` |
| 2 | `Net-(Q3-D)` |
| 2 | `Net-(C37-Pad1)` |
| 2 | `Net-(C35-Pad1)` |
| 2 | `Net-(U10-C1)` |
| 2 | `RF_ATT_DATA` |
| 2 | `Net-(D2-A)` |
| 2 | `Net-(Q4-D)` |
| 2 | `+1V8` |
| 2 | `SPI_MOSI` |
| 2 | `PA_TEMP_VHF` |
| 2 | `Net-(U11-C1)` |
| 1 | (57 nets) |

GND **17**; +3V3 **10**.

Script: `PCB/sdr-repeater/scripts/fix_rfout_freeroute_v1.py`.
Plots: `docs/img/layout/can_SH1_FCu.png`, `docs/img/layout/can_SH2_FCu.png`, `docs/img/layout/can_SH3_FCu.png`, `docs/img/layout/can_SH4_FCu.png`.

## Freerouting stubs (from `aae8ca3`)

Goal: SH1 ladder netclass + plot colours; lock RF/fence/zones; real Freerouting
`-mp 30` (nohup, no kill); GND/+3V3 out of autoroute; shorts/`tracks_crossing` stay **0**.

### SH1 netclass table

| Net | Board class | `.kicad_pro` |
|-----|-------------|--------------|
| `Net-(C29-Pad2)` | **RF_50_LONG** | RF_50_LONG |
| `Net-(C31-Pad2)` | **RF_50_LONG** | RF_50_LONG |
| `RF-antenna` | **RF_50_LONG** | RF_50_LONG |
| `RF1` | **RF_50_LONG** | RF_50_LONG |
| `RF2` | **RF_50_LONG** | RF_50_LONG |
| `UHF` | **RF_50_LONG** | RF_50_LONG |
| `VHF` | **RF_50_LONG** | RF_50_LONG |
| `VHF{slash}UHF-OUT` | **RF_50_LONG** | RF_50_LONG |

- Restored **`Net-(C29-Pad2)`** / **`Net-(C31-Pad2)`** (VHF LPF ladder) → **RF_50_LONG**
  (were Default → blue in plots).
- `VHF{slash}UHF-OUT`, `UHF`, `VHF`, FL1 RF pads already **RF_50_LONG**.
- Plot colouring now prefers **netclass**: RF_50*/RF_LOCAL **green**, PA_MATCH **orange**,
  ctrl blue, pwr red (name fallback retained).

### Freerouting

- Jar: `/home/haaken/.local/share/kicad/9.0/3rdparty/plugins/app_freerouting_kicad-plugin/jar/freerouting-2.4.1.jar`
- Java: `/home/haaken/.cursor/extensions/redhat.java-1.58.0-linux-x64/jre/25.0.4.1-linux-x86_64/bin/java`
  (system `java` 21 cannot load classfile 69)
- Locked: RF tracks=336, RF/fence vias=81 (fence~47), zones=65, GND/+3V3 copper also locked
- DSN: RF copper + fence vias + all zones fixed; **GND/+3V3 pins stripped** from network
- Ran for real: `nohup … -mp 30` → COMPLETED in **3290 s** (~54m 43s), SES **84857** bytes
  (`/tmp/sdr-freeroute/board.ses`); stopped early after pass 18 (no score improvement since #8;
  67 items still unconnected inside Freerouting)
- Import: tracks 1054 → 1470 (scrubbed 209 forbidden-layer segs) → DRC **shorting_items=3**
  → **reverted** SES copper (shorts must stay 0). Final board = pre-SES + power vias.
- Layer policy after import (before revert): keep F.Cu + In3; In2 only outside cans
- Log: `/tmp/sdr-freeroute/freeroute.log`

### Power vias kept: GND=25 +3V3=1

### DRC (refill-zones --save-board)

| Type | Before | After |
|------|-------:|------:|
| shorting_items | 0 | 0 |
| tracks_crossing | 0 | 0 |
| unconnected_items | 119 | 120 |
| courtyards_overlap | 0 | 0 |
| clearance | 199 | 207 |
| track_width | 98 | 110 |
| solder_mask_bridge | 199 | 199 |

### Unconnected by net (excl. GND / +3V3)

| Count | Net |
|------:|-----|
| 4 | `+5V` |
| 3 | `BAND_SEL` |
| 2 | `Net-(R11-Pad2)` |
| 2 | `Net-(U1-V_{EN1})` |
| 2 | `Net-(JP1-B)` |
| 2 | `Net-(Q3-D)` |
| 2 | `Net-(C37-Pad1)` |
| 2 | `Net-(C35-Pad1)` |
| 2 | `Net-(U10-C1)` |
| 2 | `RF_ATT_DATA` |
| 2 | `Net-(D2-A)` |
| 2 | `Net-(Q4-D)` |
| 2 | `+1V8` |
| 2 | `SPI_MOSI` |
| 2 | `PA_TEMP_VHF` |
| 2 | `Net-(U11-C1)` |
| 1 | (57 nets) |

GND **18**; +3V3 **10**.

Script: `PCB/sdr-repeater/scripts/fix_freeroute_stubs_v2.py`.
Plots: `docs/img/layout/can_SH1_FCu.png`, `docs/img/layout/can_SH2_FCu.png`, `docs/img/layout/can_SH3_FCu.png`, `docs/img/layout/can_SH4_FCu.png`.

## Freerouting SES salvage (from `6bab0ab`)

Salvage of `/tmp/sdr-freeroute/board.ses` (prior `-mp 30`, ~55 min). Full
`ImportSpecctraSES` was unsafe (re-imported `(type protect)` duplicates → 3 shorts,
and replace-style import wiped nets). This pass **merges** new SES copper only.

### Prior shorts (reverted import)

1. `+5V` C25.1 @ (134.025, 116) × `Net-(U2-V_{EN2})` F.Cu @ x=133.55 — duplicate protect stub
2–3. `UHF` via/track @ ~(131.15, 59.5) × `VHF` F.Cu @ x=131.25 — SES replace side-effect

### Method

- Mode: **merge-new-copper** (pcbnew merge; skip protect items; skip RF/GND/+3V3)
- SES nets kept (improved unconnected, no shorts): **26**
- Rejected: **27**
- Kept: `+1V8`, `Net-(C35-Pad1)`, `Net-(Q3-D)`, `I2C_SCL`, `I2C_SDA`, `I2S_DOUT`, `I2S_LRCLK`, `NSS`, `Net-(C35-Pad2)`, `Net-(C40-Pad2)`, `Net-(D1-A)`, `Net-(U10-PUP_{1})`, `Net-(U12-MOSI)`, `Net-(U2-V_{EN2})`, `Net-(U6-GND-Pad14)`, `Net-(U7-GND-Pad14)`, `Net-(U8-GND-Pad14)`, `RESET`, `Reverse_vswr`, `SPI_CLK`, `SPI_SCK`, `TCXO_CLK`, `VR_ANA1`, `VR_DIG`, `Net-(L6-Pad2)`, `Net-(U2-V_{EN1})`

### Power vias kept: GND=17 +3V3=2

### DRC

| Type | Before | After |
|------|-------:|------:|
| shorting_items | 0 | 0 |
| tracks_crossing | 0 | 0 |
| unconnected_items | 120 | 107 |
| courtyards_overlap | 0 | 0 |
| clearance | 207 | 236 |
| track_width | 110 | 110 |
| solder_mask_bridge | 199 | 199 |

### Unconnected by net (excl. GND / +3V3)

| Count | Net |
|------:|-----|
| 4 | `+5V` |
| 3 | `BAND_SEL` |
| 2 | `Net-(R11-Pad2)` |
| 2 | `Net-(U1-V_{EN1})` |
| 2 | `Net-(JP1-B)` |
| 2 | `Net-(C37-Pad1)` |
| 2 | `Net-(U10-C1)` |
| 2 | `RF_ATT_DATA` |
| 2 | `Net-(D2-A)` |
| 2 | `Net-(Q4-D)` |
| 2 | `SPI_MOSI` |
| 2 | `PA_TEMP_VHF` |
| 2 | `Net-(U11-C1)` |
| 1 | (50 nets) |

GND **18**; +3V3 **10**.

Script: `PCB/sdr-repeater/scripts/fix_freeroute_ses_salvage_v1.py`.
Plots: `docs/img/layout/can_SH1_FCu.png`, `docs/img/layout/can_SH2_FCu.png`, `docs/img/layout/can_SH3_FCu.png`, `docs/img/layout/can_SH4_FCu.png`.

## Freerouting pass 2 (from `60f0d36`)

Second Freerouting pass with **all existing copper fixed** (incl. 26 salvaged nets),
fence vias, and all zones locked. GND/+3V3 excluded from autoroute network.
Allowed layers: **F.Cu**, **In3**, **In2 outside cans**. SES merged new-only
(skip protect/fix duplicates); shorts cleared by deleting only offending new copper.

### Freerouting

- Jar: `/home/haaken/.local/share/kicad/9.0/3rdparty/plugins/app_freerouting_kicad-plugin/jar/freerouting-2.4.1.jar`
- Java: `/home/haaken/.cursor/extensions/redhat.java-1.58.0-linux-x64/jre/25.0.4.1-linux-x86_64/bin/java`
- Locked: {'tracks': 708, 'vias': 562, 'fence': 52, 'zones': 65}
- Runtime: **3936.8 s** (~65.6 min)
- SES size: 38838
- Nets kept (new copper): **13**
- Rejected: **28**
- Kept: `Net-(D2-A)`, `Net-(Q4-D)`, `Forward_vswr`, `I2S_BCLK`, `Net-(C41-Pad2)`, `Net-(Q1-D)`, `Net-(Q2-D)`, `Net-(Q6-D)`, `Net-(U12-CLK_OUT)`, `Net-(U12-DIO2)`, `Net-(U12-SCK)`, `Net-(U9-AIN2)`, `SPI_CLK`
- Shorts fixed: {'removed_items': 0, 'nets_partial': [], 'nets_full_reject': []}

### Power: GND via=38 track=2; +3V3 via=0 track=0

### DRC (refill-zones --save-board)

| Type | Before | After |
|------|-------:|------:|
| shorting_items | 0 | 0 |
| tracks_crossing | 0 | 0 |
| unconnected_items | 107 | 103 |
| courtyards_overlap | 0 | 0 |
| clearance | 236 | 251 |
| track_width | 110 | 110 |
| solder_mask_bridge | 199 | 199 |

### Unconnected by net (excl. GND / +3V3)

| Count | Net |
|------:|-----|
| 4 | `+5V` |
| 3 | `BAND_SEL` |
| 2 | `Net-(R11-Pad2)` |
| 2 | `Net-(U1-V_{EN1})` |
| 2 | `Net-(JP1-B)` |
| 2 | `Net-(C37-Pad1)` |
| 2 | `Net-(U10-C1)` |
| 2 | `RF_ATT_DATA` |
| 2 | `Net-(D2-A)` |
| 2 | `Net-(Q4-D)` |
| 2 | `SPI_MOSI` |
| 2 | `PA_TEMP_VHF` |
| 2 | `Net-(U11-C1)` |
| 1 | (47 nets) |

GND **15**; +3V3 **12**.

### Remaining unconnected (net + blocker)

- Net-(R11-Pad2): Pad 2 [Net-(R11-Pad2)] av R11 på F.Cu | Pad 1 [Net-(R11-Pad2)] av R15 på F.Cu
- Net-(R11-Pad2): Pad 1 [Net-(R11-Pad2)] av R13 på F.Cu | Pad 2 [Net-(R11-Pad2)] av R11 på F.Cu
- RF_OUT: Pad 2 [RF_OUT] av R15 på F.Cu | Spor [RF_OUT] på In3.Cu, lengde 7,3400 mm
- Net-(U1-V_{EN1}): Pad 2 [Net-(U1-V_{EN1})] av R4 på F.Cu | Pad 16 [Net-(U1-V_{EN1})] av U1 på F.Cu
- Net-(U1-V_{EN1}): Pad 16 [Net-(U1-V_{EN1})] av U1 på F.Cu | Pad 1 [Net-(U1-V_{EN1})] av C2 på F.Cu
- GND: Via [GND] på F.Cu - B.Cu | Pad 2 [GND] av C45 på F.Cu
- GND: Sone [GND] på F.Cu, prioritet 0 | Pad 11 [GND] av U1 på F.Cu
- GND: Sone [GND] på F.Cu, prioritet 0 | Sone [GND] på F.Cu, prioritet 0
- GND: Pad 3 [GND] av U5 på F.Cu | Sone [GND] på F.Cu, prioritet 0
- GND: Pad 24 [GND] av U5 på F.Cu | Sone [GND] på F.Cu, prioritet 0
- GND: Sone [GND] på F.Cu, prioritet 0 | Pad 3 [GND] av U6 på F.Cu
- GND: Pad 24 [GND] av U8 på F.Cu | Sone [GND] på F.Cu, prioritet 0
- GND: Pad 21 [GND] av U8 på F.Cu | Pad 22 [GND] av U8 på F.Cu
- GND: Sone [GND] på F.Cu, prioritet 0 | Pad 27 [GND] av U8 på F.Cu
- GND: Sone [GND] på F.Cu, prioritet 0 | Pad 29 [GND] av U8 på F.Cu
- GND: Pad 14 [GND] av U2 på F.Cu | Sone [GND] på F.Cu, prioritet 0
- GND: Pad 11 [GND] av U2 på F.Cu | Sone [GND] på F.Cu, prioritet 0
- GND: Sone [GND] på F.Cu, prioritet 0 | Sone [GND] på In1.Cu, prioritet 0
- GND: Sone [GND] på F.Cu, prioritet 0 | Sone [GND] på In1.Cu, prioritet 0
- GND: Via [GND] på F.Cu - B.Cu | Via [GND] på F.Cu - B.Cu
- Net-(JP1-B): Pad 2 [Net-(JP1-B)] av JP1 på F.Cu | Pad 7 [Net-(JP1-B)] av U13 på F.Cu
- Net-(JP1-B): Pad 7 [Net-(JP1-B)] av U13 på F.Cu | Pad 1 [Net-(JP1-B)] av R36 på F.Cu
- +5V: Spor [+5V] på In3.Cu, lengde 4,2000 mm | Spor [+5V] på F.Cu, lengde 0,4000 mm
- +5V: Pad 1 [+5V] av R8 på F.Cu | Spor [+5V] på F.Cu, lengde 1,1825 mm
- +5V: Spor [+5V] på F.Cu, lengde 17,0500 mm | Via [+5V] på F.Cu - B.Cu
- +5V: Via [+5V] på F.Cu - B.Cu | Pad 2 [+5V] av C19 på F.Cu
- Net-(Q2-D): Spor [Net-(Q2-D)] på F.Cu, lengde 2,1700 mm | Via [Net-(Q2-D)] på F.Cu - B.Cu
- Net-(Q3-D): Spor [Net-(Q3-D)] på F.Cu, lengde 0,6358 mm | Spor [Net-(Q3-D)] på F.Cu, lengde 0,4636 mm
- PA_UHF_IN: Spor [PA_UHF_IN] på F.Cu, lengde 0,4200 mm | Spor [PA_UHF_IN] på In3.Cu, lengde 3,5000 mm
- BAND_SEL: PTH-pad C11 [BAND_SEL] av J2 | Pad 13 [BAND_SEL] av U5 på F.Cu
- BAND_SEL: Pad 13 [BAND_SEL] av U5 på F.Cu | Pad 13 [BAND_SEL] av U8 på F.Cu
- BAND_SEL: Pad 13 [BAND_SEL] av U8 på F.Cu | Pad 13 [BAND_SEL] av U7 på F.Cu
- +3V3: Pad 1 [+3V3] av FB5 på F.Cu | PTH-pad A4 [+3V3] av J2
- +3V3: Spor [+3V3] på F.Cu, lengde 0,9000 mm | Via [+3V3] på F.Cu - B.Cu
- +3V3: Spor [+3V3] på F.Cu, lengde 0,7000 mm | Via [+3V3] på F.Cu - B.Cu
- +3V3: Via [+3V3] på F.Cu - B.Cu | Spor [+3V3] på F.Cu, lengde 1,0607 mm
- +3V3: Pad 1 [+3V3] av C45 på F.Cu | Via [+3V3] på F.Cu - B.Cu
- +3V3: Via [+3V3] på F.Cu - B.Cu | Via [+3V3] på F.Cu - B.Cu
- +3V3: Via [+3V3] på F.Cu - B.Cu | Pad 2 [+3V3] av R7 på F.Cu
- +3V3: Sone '+3V3_SH1_U6' [+3V3] på In3.Cu, prioritet 10 | Sone '+3V3_SH3_RPACK' [+3V3] på In3.Cu, prioritet 10
- +3V3: Via [+3V3] på F.Cu - B.Cu | Via [+3V3] på F.Cu - B.Cu
- +3V3: Sone '+3V3_SH1_U7' [+3V3] på In3.Cu, prioritet 10 | Sone '+3V3_TOP_TEMP' [+3V3] på In3.Cu, prioritet 10
- +3V3: Via [+3V3] på F.Cu - B.Cu | Spor [+3V3] på F.Cu, lengde 0,9000 mm
- +3V3: Via [+3V3] på F.Cu - B.Cu | Via [+3V3] på F.Cu - B.Cu
- Net-(U5-RFC): Spor [Net-(U5-RFC)] på In3.Cu, lengde 27,9900 mm | Pad 2 [Net-(U5-RFC)] av R16 på F.Cu
- Net-(C37-Pad1): Pad 1 [Net-(C37-Pad1)] av L14 på F.Cu | Pad 1 [Net-(C37-Pad1)] av C37 på F.Cu
- Net-(C37-Pad1): Pad 1 [Net-(C37-Pad1)] av C37 på F.Cu | Pad 2 [Net-(C37-Pad1)] av R14 på F.Cu
- Net-(C36-Pad2): Pad 2 [Net-(C36-Pad2)] av C36 på F.Cu | Pad 1 [Net-(C36-Pad2)] av R16 på F.Cu
- Net-(U9-AIN2): Spor [Net-(U9-AIN2)] på F.Cu, lengde 0,2887 mm | Via [Net-(U9-AIN2)] på F.Cu - B.Cu
- Net-(U10-P/S): Pad 13 [Net-(U10-P/S)] av U10 på F.Cu | Pad 2 [Net-(U10-P/S)] av R24 på F.Cu
- Net-(U9-AIN1): Pad 5 [Net-(U9-AIN1)] av U9 på F.Cu | Spor [Net-(U9-AIN1)] på F.Cu, lengde 2,4800 mm
- RF_PA_ENABLE_VHF: PTH-pad C12 [RF_PA_ENABLE_VHF] av J2 | Spor [RF_PA_ENABLE_VHF] på F.Cu, lengde 1,2500 mm
- Net-(C20-Pad2): Pad 2 [Net-(C20-Pad2)] av L7 på F.Cu | Spor [Net-(C20-Pad2)] på F.Cu, lengde 2,4500 mm
- Net-(Q1-D): Spor [Net-(Q1-D)] på F.Cu, lengde 5,6700 mm | Spor [Net-(Q1-D)] på F.Cu, lengde 0,6497 mm
- Net-(U10-C1): Spor [Net-(U10-C1)] på F.Cu, lengde 0,5000 mm | Spor [Net-(U10-C1)] på F.Cu, lengde 0,5000 mm
- Net-(U10-C1): Spor [Net-(U10-C1)] på F.Cu, lengde 0,9375 mm | Pad 2 [Net-(U10-C1)] av R26 på F.Cu
- RF_ATT_DATA: PTH-pad B24 [RF_ATT_DATA] av J2 | Pad 3 [RF_ATT_DATA] av U10 på F.Cu
- RF_ATT_DATA: Pad 3 [RF_ATT_DATA] av U10 på F.Cu | Pad 3 [RF_ATT_DATA] av U11 på F.Cu
- Net-(U10-PUP_{1}): Spor [Net-(U10-PUP_{1})] på F.Cu, lengde 0,4728 mm | Spor [Net-(U10-PUP_{1})] på F.Cu, lengde 2,6095 mm
- PA_UHF_OUT: Spor [PA_UHF_OUT] på F.Cu, lengde 11,8100 mm | Spor [PA_UHF_OUT] på F.Cu, lengde 4,9690 mm
- … (20 more)

Script: `PCB/sdr-repeater/scripts/fix_freeroute_pass2_v1.py`.
Plots: `docs/img/layout/can_SH1_FCu.png`, `docs/img/layout/can_SH2_FCu.png`, `docs/img/layout/can_SH3_FCu.png`, `docs/img/layout/can_SH4_FCu.png`.

## Freerouting pass 3 (from `12cd0be`)

TX pi-pad (R15/R11/R13) moved into **SH3** next to R17; In2 track keepouts in all
four cans so Freerouting respects “In2 outside cans only”; In1 RF keepouts set to
tracks=not_allowed so they export into the DSN. Pass 3 autoroute on remaining
non-GND/+3V3 nets; +3V3 In3 0.3 mm fallback; GND/+5V island stitches.

### Placement / RF_OUT

- R15 → `(99.2, 105.7, 0.0)`; R11 → `(98.7, 107.1, 0.0)`; R13 → `(107.2, 106.68, 0.0)`
- Routed: ['RF_OUT R17-R15', 'Net-(R11-Pad2) R15-R11-R13', 'Net-(C35-Pad1) R13-C35', 'GND via@R11']

### Keepouts / DSN

- In2 can track keepouts: SH1–SH4 (inset 0.8 mm)
- DSN keepout report: KiCad export omits zone rule-areas; injected **4** In2 can polygons + **37** In1 RF polygons into `board.dsn` before Freerouting (verified `IN2_CAN_TRACK_KEEPOUT_*` / `IN1_RF_KEEPOUT_*` present).

### Freerouting

- Runtime: **2709.5 s**
- SES size: 27595
- Locked: {'tracks': 771, 'vias': 621, 'zones': 69}
- Nets kept: **12** — `BAND_SEL`, `Net-(C35-Pad1)`, `Net-(C37-Pad1)`, `Net-(JP1-B)`, `Net-(Q4-D)`, `Net-(U11-C1)`, `SPI_MOSI`, `Net-(C20-Pad2)`, `Net-(U12-CLK_OUT)`, `SPI_CS_ADC_N`, `TR_SW`, `Net-(D1-K)`
- Rejected: **20**
- Shorts fixed: {'removed_items': 0, 'nets_partial': [], 'nets_full_reject': []}

### Power: {'+3V3_in3': 0, 'GND_stitch': 7, '+5V_stitch': 0}

### DRC (refill-zones --save-board)

| Type | Before | After |
|------|-------:|------:|
| shorting_items | 0 | 0 |
| tracks_crossing | 0 | 0 |
| unconnected_items | 107 | 100 |
| courtyards_overlap | 0 | 0 |
| clearance | 257 | 270 |
| track_width | 114 | 114 |
| solder_mask_bridge | 199 | 199 |

### Unconnected by net (excl. GND / +3V3)

| Count | Net |
|------:|-----|
| 4 | `+5V` |
| 2 | `Net-(U1-V_{EN1})` |
| 2 | `BAND_SEL` |
| 2 | `Net-(U5-RFC)` |
| 2 | `Net-(U10-C1)` |
| 2 | `RF_ATT_DATA` |
| 2 | `Net-(D2-A)` |
| 2 | `Net-(Q4-D)` |
| 2 | `SPI_MOSI` |
| 2 | `PA_TEMP_VHF` |
| 1 | (50 nets) |

GND **15**; +3V3 **13**.

### Remaining unconnected (net + blocker)

- RF_IN: Spor [RF_IN] på F.Cu, lengde 1,8000 mm | Spor [RF_IN] på F.Cu, lengde 4,1800 mm
- Net-(U1-V_{EN1}): Pad 2 [Net-(U1-V_{EN1})] av R4 på F.Cu | Pad 16 [Net-(U1-V_{EN1})] av U1 på F.Cu
- Net-(U1-V_{EN1}): Pad 16 [Net-(U1-V_{EN1})] av U1 på F.Cu | Pad 1 [Net-(U1-V_{EN1})] av C2 på F.Cu
- GND: Pad 6 [GND] av U1 på F.Cu | Pad 5 [GND] av U1 på F.Cu
- GND: Sone [GND] på F.Cu, prioritet 0 | Pad 11 [GND] av U1 på F.Cu
- GND: Sone [GND] på F.Cu, prioritet 0 | Sone [GND] på F.Cu, prioritet 0
- GND: Pad 3 [GND] av U5 på F.Cu | Sone [GND] på F.Cu, prioritet 0
- GND: Pad 24 [GND] av U5 på F.Cu | Sone [GND] på F.Cu, prioritet 0
- GND: Sone [GND] på F.Cu, prioritet 0 | Pad 3 [GND] av U6 på F.Cu
- GND: Sone [GND] på F.Cu, prioritet 0 | Pad 24 [GND] av U8 på F.Cu
- GND: Pad 22 [GND] av U8 på F.Cu | Sone [GND] på F.Cu, prioritet 0
- GND: Sone [GND] på F.Cu, prioritet 0 | Pad 27 [GND] av U8 på F.Cu
- GND: Pad 29 [GND] av U8 på F.Cu | Sone [GND] på F.Cu, prioritet 0
- GND: Sone [GND] på F.Cu, prioritet 0 | Pad 14 [GND] av U2 på F.Cu
- GND: Sone [GND] på In1.Cu, prioritet 0 | Sone [GND] på F.Cu, prioritet 0
- GND: Pad 11 [GND] av U2 på F.Cu | Sone [GND] på F.Cu, prioritet 0
- GND: Sone [GND] på F.Cu, prioritet 0 | Sone [GND] på In1.Cu, prioritet 0
- GND: Via [GND] på F.Cu - B.Cu | Via [GND] på F.Cu - B.Cu
- +5V: Spor [+5V] på In3.Cu, lengde 4,2000 mm | Spor [+5V] på F.Cu, lengde 0,4000 mm
- +5V: Pad 1 [+5V] av R8 på F.Cu | Spor [+5V] på F.Cu, lengde 1,1825 mm
- +5V: Spor [+5V] på F.Cu, lengde 1,1825 mm | Via [+5V] på F.Cu - B.Cu
- +5V: Via [+5V] på F.Cu - B.Cu | Pad 2 [+5V] av C19 på F.Cu
- Net-(Q2-D): Spor [Net-(Q2-D)] på F.Cu, lengde 2,1700 mm | Spor [Net-(Q2-D)] på F.Cu, lengde 0,2086 mm
- Net-(Q3-D): Spor [Net-(Q3-D)] på F.Cu, lengde 1,9796 mm | Spor [Net-(Q3-D)] på F.Cu, lengde 0,4636 mm
- PA_UHF_IN: Spor [PA_UHF_IN] på In3.Cu, lengde 3,5000 mm | Spor [PA_UHF_IN] på F.Cu, lengde 0,4200 mm
- BAND_SEL: Spor [BAND_SEL] på In2.Cu, lengde 16,9140 mm | Pad 13 [BAND_SEL] av U5 på F.Cu
- BAND_SEL: Spor [BAND_SEL] på F.Cu, lengde 0,2712 mm | Spor [BAND_SEL] på F.Cu, lengde 10,3321 mm
- +3V3: Sone '+3V3_PWR_LEFT' [+3V3] på In3.Cu, prioritet 10 | Sone '+3V3_PWR_LEFT' [+3V3] på In3.Cu, prioritet 10
- +3V3: Via [+3V3] på F.Cu - B.Cu | Spor [+3V3] på F.Cu, lengde 0,9000 mm
- +3V3: Via [+3V3] på F.Cu - B.Cu | Pad 8 [+3V3] av U13 på F.Cu
- +3V3: Via [+3V3] på F.Cu - B.Cu | Via [+3V3] på F.Cu - B.Cu
- +3V3: Pad 1 [+3V3] av C45 på F.Cu | Via [+3V3] på F.Cu - B.Cu
- +3V3: Via [+3V3] på F.Cu - B.Cu | Via [+3V3] på F.Cu - B.Cu
- +3V3: Spor [+3V3] på F.Cu, lengde 1,1000 mm | Via [+3V3] på F.Cu - B.Cu
- +3V3: Via [+3V3] på F.Cu - B.Cu | Via [+3V3] på F.Cu - B.Cu
- +3V3: Sone '+3V3_SH1_U6' [+3V3] på In3.Cu, prioritet 10 | Sone '+3V3_SH3_RPACK' [+3V3] på In3.Cu, prioritet 10
- +3V3: Via [+3V3] på F.Cu - B.Cu | Via [+3V3] på F.Cu - B.Cu
- +3V3: Spor [+3V3] på F.Cu, lengde 0,9000 mm | Via [+3V3] på F.Cu - B.Cu
- +3V3: Via [+3V3] på F.Cu - B.Cu | Via [+3V3] på F.Cu - B.Cu
- +3V3: Via [+3V3] på F.Cu - B.Cu | Via [+3V3] på F.Cu - B.Cu
- Net-(U5-RFC): Pad 2 [Net-(U5-RFC)] av R17 på F.Cu | Spor [Net-(U5-RFC)] på In3.Cu, lengde 7,3400 mm
- Net-(U5-RFC): Spor [Net-(U5-RFC)] på In3.Cu, lengde 27,9900 mm | Pad 2 [Net-(U5-RFC)] av R16 på F.Cu
- Net-(C37-Pad1): Spor [Net-(C37-Pad1)] på F.Cu, lengde 5,5825 mm | Pad 1 [Net-(C37-Pad1)] av L14 på F.Cu
- Net-(C36-Pad2): Pad 2 [Net-(C36-Pad2)] av C36 på F.Cu | Pad 1 [Net-(C36-Pad2)] av R16 på F.Cu
- Net-(U9-AIN2): Spor [Net-(U9-AIN2)] på F.Cu, lengde 0,2887 mm | Spor [Net-(U9-AIN2)] på F.Cu, lengde 7,4710 mm
- Net-(C35-Pad1): Spor [Net-(C35-Pad1)] på F.Cu, lengde 0,5763 mm | Spor [Net-(C35-Pad1)] på F.Cu, lengde 0,8800 mm
- VHF: Spor [VHF] på F.Cu, lengde 0,8500 mm | Spor [VHF] på F.Cu, lengde 1,9500 mm
- UHF: Spor [UHF] på In3.Cu, lengde 13,5500 mm | Spor [UHF] på F.Cu, lengde 0,6875 mm
- Net-(U10-P/S): Pad 13 [Net-(U10-P/S)] av U10 på F.Cu | Pad 2 [Net-(U10-P/S)] av R24 på F.Cu
- Net-(U9-AIN1): Pad 5 [Net-(U9-AIN1)] av U9 på F.Cu | Pad 2 [Net-(U9-AIN1)] av C59 på F.Cu
- RF_PA_ENABLE_VHF: PTH-pad C12 [RF_PA_ENABLE_VHF] av J2 | Spor [RF_PA_ENABLE_VHF] på F.Cu, lengde 1,2500 mm
- Net-(Q1-D): Spor [Net-(Q1-D)] på F.Cu, lengde 5,6700 mm | Spor [Net-(Q1-D)] på F.Cu, lengde 0,6497 mm
- Net-(U10-C1): Spor [Net-(U10-C1)] på F.Cu, lengde 0,5000 mm | Spor [Net-(U10-C1)] på F.Cu, lengde 0,5000 mm
- Net-(U10-C1): Spor [Net-(U10-C1)] på F.Cu, lengde 0,9375 mm | Pad 2 [Net-(U10-C1)] av R26 på F.Cu
- RF_ATT_DATA: PTH-pad B24 [RF_ATT_DATA] av J2 | Pad 3 [RF_ATT_DATA] av U10 på F.Cu
- RF_ATT_DATA: Pad 3 [RF_ATT_DATA] av U10 på F.Cu | Pad 3 [RF_ATT_DATA] av U11 på F.Cu
- Net-(U10-PUP_{1}): Spor [Net-(U10-PUP_{1})] på F.Cu, lengde 0,4728 mm | Via [Net-(U10-PUP_{1})] på F.Cu - B.Cu
- PA_UHF_OUT: Spor [PA_UHF_OUT] på F.Cu, lengde 11,8100 mm | Spor [PA_UHF_OUT] på F.Cu, lengde 4,9690 mm
- VR_DIG: Via [VR_DIG] på F.Cu - B.Cu | Via [VR_DIG] på F.Cu - B.Cu
- VR_ANA1: Spor [VR_ANA1] på F.Cu, lengde 0,3996 mm | Via [VR_ANA1] på F.Cu - B.Cu
- … (40 more)

Script: `PCB/sdr-repeater/scripts/fix_freeroute_pass3_v1.py`.
Plots: `docs/img/layout/can_SH1_FCu.png`, `docs/img/layout/can_SH2_FCu.png`, `docs/img/layout/can_SH3_FCu.png`, `docs/img/layout/can_SH4_FCu.png`.

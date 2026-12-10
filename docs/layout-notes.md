# RF module layout notes (`layout-v1`)

Branch: `layout-v1` (from `design-c-dual-pa`).  
KiCad project: `PCB/sdr-repeater/`.

**Phase status:** Placement complete. **Routing not started** — waiting for approval.

## Tools / versions

| Tool | Version / path |
|------|----------------|
| `kicad-cli` | 10.0.8 |
| pcbnew | `/usr/bin/pcbnew` (KiCad 10) |
| `kicad-python` (`kipy`) | 0.9.3 (installed for this work; IPC not required for Phase 1 file edits) |
| via-fence plugin | present under `~/.local/share/kicad/10.0/3rdparty/.../via_fence_generator` (Phase 2) |

Schematics were **not** edited. Footprints were **moved/rotated only** (UUID / hierarchical `path` unchanged). Locked: SH1–SH4, J1, J2, J3, board outline.

## Schematic ↔ PCB pre-check

| Check | Result |
|-------|--------|
| Netlist refs vs PCB refs | **149 / 149** match; **0** missing; **0** orphans |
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

## Net-class table

Custom rules: `PCB/sdr-repeater/sdr-repeater.kicad_dru`. Project class widths updated to match.

### DC / high-power currents (from docs / DS)

| Net / rail | Current used | Width @ 0.3 mm/A on 35 µm outer | Clearance |
|------------|--------------|----------------------------------|-----------|
| PA VCC2 feeds (each GRF5604) | **2.05 A** DC (`pa-match-and-parts` Corrections) | **≥ 0.65 mm** | 0.6 mm |
| Other high-power class nets | treat ≥ 1 A until measured | ≥ 0.3 mm | 0.6 mm |
| +5V driver bias (GALI, if fitted) | ~70 mA | Default OK | — |

Inner copper is also 35 µm in this stackup, so the same mm/A applies on In3 for now.

### RF

| Item | Value |
|------|-------|
| Geometry | Grounded coplanar on **F.Cu** over **In1**, coplanar gap **0.6 mm** |
| 50 Ω width (Hammerstad microstrip ≈ GCPW here because gap ≫ h) | **W ≈ 0.19 mm** (h=0.1 mm, εr=4.5, t=0.035 mm) |
| Current width (2.4 A rms × 0.3 mm/A) | **W ≥ 0.72 mm** |
| Clearance | **0.6 mm** |
| Class setting used | **0.72 mm** track, 0.6 mm clearance |

**Conflict:** 0.72 mm on this stackup is about **~19 Ω**, not 50 Ω. Not silently ignored.

**Proposed solutions (choose in Phase 2):**

1. Keep **0.19 mm** 50 Ω GCPW for the RF path and carry RF current in a **parallel wide pour / flooded coplanar** tied at pad ends (match networks already transform Z); or  
2. Use **0.72 mm** trace with **In1 cut-outs / taper** under the run to restore ~50 Ω (calculate per segment); or  
3. Ask fab for a **thicker RF prepreg** (larger h → wider 50 Ω line that can also meet current).

Recommendation for Phase 2: (1) for short PA-to-switch runs inside cans, with explicit 50 Ω launches at PE42820 / coupler pads.

---

## Placement

### Can assignment

Cans are Würth **36907406S**, **44.37 × 44.37 × 9.75 mm** (locked positions).

| Can | Centre (mm) | Block | Major refs |
|-----|-------------|-------|------------|
| **SH2** | 94.32, 51.92 | RFIC + RX DSA + TX driver + IN_sel | U12, Y1, U10, U11, U4, U5, R30–R36, L14–L16 |
| **SH3** | 95.07, 104.68 | UHF PA + match | U1, L1–L4, C1–C14, Q1–Q3 |
| **SH4** | 141.20, 104.68 | VHF PA + match | U2, L5–L10, C15–C27, Q4–Q6 |
| **SH1** | 141.07, 51.92 | Filters + coupler + T/R + band + OUT_comb + SWR | U8, U6, U7, FL1, L11–L13, U3, U9, D1/D2 |

**Rules check:** PAs (SH3/SH4) do **not** share a can with RX attenuators/RFIC (SH2). Filters + coupler share **SH1** with the high-power switches (signal-flow order into J1).

| Can | Approx. courtyard occupancy | Can footprint area | Usable (1 mm wall) |
|-----|----------------------------|--------------------|--------------------|
| each | see plots | 44.37² ≈ **1969 mm²** | 42.37² ≈ **1795 mm²** |
| SH1 | densest (~40 parts) | OK with 0402/0603 | tight; verify courtyard DRC after unlock |
| SH2 | ~32 parts | OK | |
| SH3 / SH4 | ~28 parts | OK | air-cores L3/L6/L7 need lid clearance |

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

Placed in **SH2** next to U12 with short path (harmonics 5×32=160 MHz, 14×32=448 MHz in-band).

---

## Routing

*Not started — awaiting approval after Phase 1.*

---

## Recommendations

1. **Add SH5** (or larger can) for RF switches if SH1 courtyard DRC fails — change log sized SH5 for IN_sel+OUT_comb; only four cans are on the board.  
2. **Fitting SH* sheet symbols** to physical cans: schematic SH1 is on the UHF sheet but the locked footprint sits at the filter location — silk/assembly docs should map **physical can → block** as in the table above.  
3. Can-wall **feed-through filtering** for DC/control: not in schematic — add beads/caps at can entries if EMC requires.  
4. Resolve **RF width vs 50 Ω** using one of the three options in the net-class section before pouring RF.  
5. Confirm **no B.Cu components** under heatsink areas after any future bottom-side placement.  
6. `kicad-python` IPC was not used for placement (batch s-expr edit); optional for Phase 2 interactive via-fence.  
7. Re-run courtyard/clearance DRC after opening in pcbnew (Phase 1 does not claim 0 DRC).

---

## Plots

Generated with `kicad-cli` after placement:

| File | Content |
|------|---------|
| [docs/img/layout/placement_FCu.svg](img/layout/placement_FCu.svg) | F.Cu + silk + courtyards |
| [docs/img/layout/placement_FCu.pdf](img/layout/placement_FCu.pdf) | F.Cu plot PDF |
| [docs/img/layout/placement_BCu.svg](img/layout/placement_BCu.svg) | B.Cu + mask/fab (mirrored) |
| [docs/img/layout/placement_3d_top.png](img/layout/placement_3d_top.png) | 3D top render |

# SDR-repeater RF module (Design C)

KiCad project: `PCB/sdr-repeater/`. Schematic Design C (dual GRF5604).

**Status (incomplete):**

- **Routing is not done.** The board has placement and partial copper (including GND planes), but routing of the module is unfinished; RF trunks and other nets still have opens. Not fabrication-ready.
- **Thermal analysis is not done.** No completed, signed-off thermal study of the PAs, B.Cu heatsink plane, or TH1/TH2 sensors.
- **RF analysis is not done.** No completed, signed-off openEMS (or equivalent) RF analysis of the current layout.

Sources: schematics + netlist; [docs/rf-filter-emc-analysis.md](../docs/rf-filter-emc-analysis.md) (Rev3); [docs/pa-match-and-parts.md](../docs/pa-match-and-parts.md) (Design C + Corrections); [docs/schematic-change-log.md](../docs/schematic-change-log.md); [PCB/analysis/results/swr_thresholds_v3.h](analysis/results/swr_thresholds_v3.h); datasheets under `docs/`.

**Netlist pre-check (TX drive):** `RF_OUT` (Heimdall U11 pin 30) → **R30** (0 Ω bypass, fitted) → **U4** RFC (IN_sel). That path does **not** go to the band/filter switch **U6**.

---

## 1. Overview

This board is the **3U Eurocard RF module** for the SDR multiband repeater. Each module covers one band at a time and is either transmitting or receiving — not both at once on the same chain.

| Item | Value |
|------|--------|
| RFIC | **Heimdall X1** (U11) — open RFIC, pin-compatible with Semtech SX1255; **not in production** |
| RF coverage (RFIC) | 130–175 MHz and 400–480 MHz |
| TX power | 5 W at the antenna (design target) |
| PAs | Two **GRF5604**: U1 UHF, U2 VHF (Design C) |
| Antenna | N connector **J1** |

---

## 2. Block diagram

```mermaid
flowchart LR
  subgraph TX["TX path"]
    U11TX["U11 Heimdall TX<br/>RF_OUT"] --> R30["R30 bypass<br/>(driver DNP)"]
    R30 --> U4["U4 IN_sel<br/>PE42820"]
    U4 -->|PA_UHF_IN| U1["U1 GRF5604 UHF<br/>+ EVB match"]
    U4 -->|PA_VHF_IN| U2["U2 GRF5604 VHF<br/>+ VHF match"]
    U1 -->|PA_UHF_OUT| U7["U7 OUT_comb<br/>PE42820"]
    U2 -->|PA_VHF_OUT| U7
  end

  subgraph ANT["Antenna / filters"]
    U7 --> U5["U5 T/R<br/>PE42820"]
    U5 --> U6["U6 band<br/>PE42820"]
    U6 -->|VHF| LPF["VHF LPF<br/>L11–L13, C28–C34"]
    U6 -->|UHF| FL1["FL1 LFCN-490+"]
    LPF --> U3["U3 RDC-20-52-10W+<br/>coupler"]
    FL1 --> U3
    U3 --> J1["J1 N connector"]
  end

  subgraph RX["RX path"]
    U5 -->|RF2| DSA["U9 + U10 PE4312<br/>step attenuators"]
    DSA --> U11RX["U11 Heimdall RX"]
  end

  subgraph SWR["SWR"]
    U3 -->|Fwd / Rev| DET["D1 / D2 BAT15<br/>detectors"]
    DET --> U8["U8 ADS1118<br/>SPI"]
  end
```

Hot-switch rules for the PE42820 devices are in [§6](#6-software-sequencing).

---

## 3. RF paths in detail

### 3.1 TX path

| Stage | Refs | Function |
|-------|------|----------|
| RFIC TX | U11 `RF_OUT` | Heimdall TX output |
| Optional driver | R30 fitted; R31–R36, C53–C57, L16, U13 DNP | Default: 0 Ω bypass. Fit driver only if TX at IN_sel is low — [§7](#7-optional-tx-driver) |
| IN_sel | **U4** PE42820 | Steers low-power TX to UHF or VHF PA (`BAND_SEL`) |
| UHF PA | **U1** GRF5604 | Output match from **450–470 MHz** EVB tune (GRF5604DS): L3 23 nH feed; C6 33 pF ∥ C7 2.0 pF; L4 2.2 nH; C10 27 pF; series C13; C14 1.8 pF shunt → `PA_UHF_OUT` |
| VHF PA | **U2** GRF5604 | Output match for VHF (Design C ladder). Input match start point: Guerrilla RF **146–166 MHz** custom tune (not the full 130–175 MHz module span) |
| OUT_comb | **U7** PE42820 | Combines the selected PA at ~50 Ω into the T/R switch |
| T/R | **U5** PE42820 | TX: RFC↔RF1 (`TR_SW` high) |
| Band / filter | **U6** PE42820 | VHF LPF or UHF LFCN-490+ |
| Coupler | **U3** RDC-20-52-10W+ | Through path to antenna; coupled ports for SWR |
| Antenna | **J1** | N connector |

**PA tune bands (from sources, not full module RFIC span):**

- **VHF (U2):** Guerrilla RF custom tunes (146–166 MHz Rev1 / 156–162 MHz). Starting input network annotation ~150 nH / 12 pF / 39 nH / 47 pF. Covers centre VHF; **144–146 MHz amateur** sits at the low edge of the 146–166 tune — expect retune if that band is required.
- **UHF (U1):** GRF5604DS EVB **450–470 MHz** match BOM (Design C).

Only one PA is enabled at a time (`PA_EN` / `PA_EN_VHF`).

### 3.2 RX path

| Stage | Refs | Function |
|-------|------|----------|
| Antenna | J1 → U3 | Through coupler |
| Band filter | U6 → VHF LPF **or** FL1 | Same band switch as TX |
| T/R | U5 RF2 | RX when `TR_SW` low (RFC↔RF2) |
| DC block | C12 | Between U5 RF2 and first DSA |
| Step attenuators | **U9**, **U10** PE4312 | Two cascaded DSAs (SPI); max 31.5 dB each |
| To RFIC | L15 → L14 → U11 RF_IN | Heimdall RX input |

### 3.3 Filters

| Path | Type | Refs / part |
|------|------|-------------|
| VHF | Discrete low-pass (harmonic filter) | L11 36 nH, L12 22 nH, L13 24 nH; C28–C34 (33 / 2.7 / 75 / 12 / 68 / 15 / 27 pF) |
| UHF | Mini-Circuits low-pass | **FL1** LFCN-490+ |

### 3.4 SWR sense path

U3 forward / reverse coupled ports → DC blocks C35 / C36 → resistive tap R11+R13 (fwd) / R12+R14 (rev) (33 Ω + 18 Ω) → **D1** / **D2** BAT1503W → R15 / R16 10 kΩ ‖ C37 / C38 10 nF → FB1 / FB2 → U8 ADS1118 AIN0 / AIN3.

(Topology matches Rev3 §5; schematic refs above supersede older C22/R6/… names in that report.)

---

## 4. Control signals

PE42820 rule (datasheet / change log): **CTRL high → RFC–RF1**; CTRL low → RFC–RF2.

| Signal | Source | Controls | Polarity / notes |
|--------|--------|----------|------------------|
| `TR_SW` | J2 **C3** → U5 pin 13 | T/R switch U5 | **High** = TX (RFC–RF1 toward U7). **Low** = RX (RFC–RF2 toward U9) |
| `BAND_SEL` | J2 **C11** → U4, U6, U7 pin 13 | IN_sel, filter band, OUT_comb | **High** = RF1. Port map: **U6/U7** VHF on RF1, UHF on RF2; **U4** PA_UHF_IN on RF1, PA_VHF_IN on RF2 ([schematic-change-log](../docs/schematic-change-log.md) Control section) |
| `PA_EN` | J2 **C4** → Q1/Q2 gates | U1 VSHDN via BSS138 Q1; also bias path Q2/Q3 | **High** enables UHF PA **U1** (Q1 pulls U1 pin 1 / VSHDN **low**; R2 pull-up to +3V3). Active-low shutdown at the GRF5604 |
| `PA_EN_VHF` | J2 **C12** → Q4/Q5 | U2 VSHDN via Q4 | **High** enables VHF PA **U2** (VSHDN low). Backplane slot nets remain `RF_PA_ENABLE_VHF_S*` |
| `ATT_DATA` | J2 **B24** → U9/U10 SDI | DSA serial data | Shared by both PE4312. Backplane/FPGA still `RF_ATT_DATA` |
| `ATT_CLK` | J2 **B25** → U9/U10 SCL | DSA serial clock | Shared. Backplane/FPGA still `RF_ATT_CLK` |
| `ATT_LE1` | J2 **B27** → U10 LE | Latch enable U10 (closer to RFIC) | Per PE4312 datasheet LE. Backplane `RF_ATT_LE1`…`LE8` per slot |
| `ATT_LE2` | J2 **B26** → U9 LE | Latch enable U9 (closer to T/R) | Per PE4312 datasheet LE |
| `SPI_CLK` | J2 **B1** → U8 | ADS1118 SCLK | |
| `SPI_MOSI` | J2 **B2** → U8 | ADS1118 DIN | |
| `SPI_MISO` | J2 **B3** → U8 | ADS1118 DOUT | |
| `SPI_CS_ADC_N` | J2 **B5** → U8 CS | ADS1118 chip select | Active **low** |
| `SPI_CS_N` | J2 **B4** | Reserved / unused on this module netlist | — |

---

## 5. SWR monitoring

### Detector and ADC

- Schottky peak detectors **D1/D2** (BAT15) with τ = 10 kΩ · 10 nF = **100 µs**; use ≥ **500 µs** (5τ) for settled SWR (Rev3 §5 / §11).
- **U8** ADS1118, VDD = 3.3 V (abs max input 3.6 V). Worst simulated DC ~0.765 V @ 6 W open → PGA full-scale **1.024 V** (`kSwrPgaFsr` in `swr_thresholds_v3.h`).

### Thresholds and policy

From `PCB/analysis/results/swr_thresholds_v3.h` (Rev3 detector sim):

| Case | VSWR intent | Notes |
|------|-------------|--------|
| Normal | **1.2:1** | Expect codes in `kSwrExpect_5W_v3[*][0]` |
| Warning | **2:1** | Hysteresis: assert ≥ 2.0, clear &lt; 1.9 |
| Halt | **3:1** | Assert ≥ 3.0, clear &lt; 2.8; blank PA before any switch change — [§6](#6-software-sequencing) |
| Open / short | \|\Γ\| = 1 | Same forward/reverse code pairs in the header (open and short **not** distinguished) |
| No-forward fault | — | Forward code &lt; **5% of FSR** while PTT → treat as PA/switch fault |
| Invalid SWR | — | Do not compute SWR if forward coupled power &lt; **0 dBm** |

### Limits

- Open vs short are **indistinguishable** in the threshold table (identical codes).
- Coupler **directivity ~20 dB** makes **1.2:1** accuracy **MARGINAL** (Rev3 summary).
- Reverse voltage at 1.2:1 is only ~1–5 mV as drawn — also MARGINAL for the BAT15 chain.
- **Per-band calibration** of forward/reverse codes against known loads is required before relying on warning/halt in the field.

---

## 6. Software sequencing

PE42820 **must not** change state while TX RF is present. Datasheet hot-switch rating is about **+30 dBm**; module TX is about **+35.4 dBm** at the **3.5 W** firmware max (≈ +37 dBm at a theoretical 5 W). CW power rating is fine (~45.5 dBm); hot-switch is not (Rev3 §1 / §11).

Minimum delays below are from Rev3 **§11** (datasheet numbers). Refs in that report still say U3 for T/R and U6/U7 for DSAs; on Design C those are **U5** (T/R) and **U9/U10** (DSAs).

### Datasheet timing (Rev3 §11)

| Event | Spec |
|-------|------|
| PE42820 switching | typ 15 µs, max **25 µs** |
| PE42820 settling | typ 30 µs, max **45 µs** |
| PE4312 switching | typ 500 ns, max **800 ns** |
| GRF5604 VSHDN rise | **3300 ns** |
| GRF5604 VSHDN fall | **32 ns** |
| Detector video settle | ≥ **500 µs** (5τ); prefer **1–3 ms** with ADS1118 filtering |

### TX start

1. Set **U9/U10** to max attenuation (31.5 dB) — wait ≥ **1 µs**.
2. Set **`TR_SW`** to TX — wait ≥ **45 µs**.
3. Enable the active PA (`PA_EN` high for UHF **U1**, or `PA_EN_VHF` high for VHF **U2** → VSHDN low) — wait ≥ **3.3 µs**.
4. Start SWR monitoring after ≥ **500 µs** from RF present; prefer **1–3 ms** (*ADS1118 + firmware filter latency: measure on hardware*).

### TX end

1. Disable PA first (`PA_EN` / `PA_EN_VHF` low) — wait ≥ **10 µs** (fall 32 ns + margin).
2. Set **`TR_SW`** to RX — wait ≥ **45 µs**.
3. Restore DSA attenuation as needed.

### Band change

1. Ensure both PAs are **off** (`PA_EN` and `PA_EN_VHF` low) — wait ≥ **10 µs** after disable.
2. Change **`BAND_SEL`** (and assert only the matching enable: `PA_EN` on J2.C4 for UHF **U1**, or `PA_EN_VHF` on J2.C12 for VHF **U2**) — wait ≥ **45 µs**.
3. Then run **TX start** if transmitting.

Never toggle `TR_SW` or `BAND_SEL` with `PA_EN` or `PA_EN_VHF` asserted at high power.

### SWR trip

| Step | Time |
|------|------|
| Video settle / ADC sample | ~0.5–3 ms (*measure*) |
| Firmware decide (warn/halt) | application |
| PA disable → RF off | ≤ **10 µs** class |
| Then `TR_SW` / `BAND_SEL` safe | after PA off + **45 µs** |

Halt on VSWR ≥ 3 or open/short: PA off **before** any switch change. No-forward while PTT: treat as PA/switch fault.

### Pseudo-code

```text
tx_start(band):
    dsa_set_max()                    # U9/U10
    wait_us(1)
    TR_SW = TX
    wait_us(45)
    # only one: PA_EN (J2.C4) for UHF U1, or PA_EN_VHF (J2.C12) for VHF U2
    pa_enable(band)
    wait_us(4)
    wait_us(500)                     # min SWR settle; prefer 1000–3000 on HW
    swr_monitor_enable()

tx_end():
    PA_EN = 0; PA_EN_VHF = 0
    wait_us(10)
    TR_SW = RX
    wait_us(45)

band_change(new_band):
    PA_EN = 0; PA_EN_VHF = 0
    wait_us(10)
    BAND_SEL = select(new_band)      # respect U4 vs U6/U7 RF1 map
    wait_us(45)

on_swr_halt():
    PA_EN = 0; PA_EN_VHF = 0   # first
    wait_us(10)
    # only then change TR_SW / BAND_SEL if needed
```

---

## 7. Optional TX driver

Default build: **R30 = 0 Ω** fitted so `RF_OUT` → U4 RFC is a wire-equivalent bypass. The gain-block path is entirely **DNP**.

**Fit the driver** only if measured Heimdall X1 TX at IN_sel is **&lt; +2 dBm**. Remove **R30** when fitting; fit R31 and R35 (0 Ω selects), π-pad R32/R33/R34, C53/C54, **U13 GALI-6+**, L16, R36, C55–C57.

Full pad table, π values for +6 dB / +8 dB net gain, and verification notes: [docs/schematic-change-log.md — Optional DNP TX driver](../docs/schematic-change-log.md#optional-dnp-tx-driver-before-in_sel).

**Note:** Gain-block supply/bias (R36 / L16 from +5V toward Vd ≈ 4.8 V @ ~70 mA) is **under review**.

---

## 8. Thermal protection

| Item | Detail |
|------|--------|
| Sensors | Murata NCU15XH103F60RC NTC (10 kΩ @25 °C, B25/50=3380 K), one per PA can |
| Channels | `PA_TEMP_UHF` → **U9** ADS1118 **AIN1** (TH1 in SH3 next to U1); `PA_TEMP_VHF` → **AIN2** (TH2 in SH4 next to U2) |
| Circuit | 10 kΩ pull-up to +3V3; 10 nF at NTC; 1 kΩ + 100 nF at ADC |
| ADC range | PGA **±4.096 V** (covers −20…+120 °C; see [docs/layout-notes.md](../docs/layout-notes.md) sense table) |
| Warning / power reduction | **70 °C** board temp near PA |
| TX stop | **85 °C** |
| Restart | below **60 °C** after a stop |

Calibrate NTC readings against measured PA case / heatsink temperature on first hardware; the table is board-copper temperature, not junction.

---

## 9. Status and open items

From the change log, pa-match doc, and Rev3:

| Item | Status |
|------|--------|
| PCB layout / copper | **Pending** — schematic only; run Update PCB from Schematic locally |
| Inductor current rating | **L6, L7** (and related match/filter parts) flagged Irms vs 5 W / 3:1 stress — Value + TODO in places; confirm before fab |
| Footprints | ATC **100A330JW150XT** (C6), Würth **744912156** WE-CAIR, Bourns **AC2218SQ** stand-in — confirm on first PCB plot |
| PA optimum load | Confirm Ropt / load-line with **Guerrilla RF** (DS Note 2) |
| VHF tune vs 2 m amateur | Guerrilla **146–166 MHz** tune does not centre on **144–146 MHz**; retune if that band is required |
| Heimdall X1 (U11) | Not in production |
| Optional TX driver | Leave DNP until TX level at IN_sel is measured; bias/supply under review |
| Hot-switch | Firmware must blank PA before `TR_SW` / `BAND_SEL` changes ([§6](#6-software-sequencing)) |

Related: [docs/schematic-change-log.md](../docs/schematic-change-log.md) · [docs/pa-match-and-parts.md](../docs/pa-match-and-parts.md) · [docs/bom.md](../docs/bom.md) · [docs/img/design-c-schematic.pdf](../docs/img/design-c-schematic.pdf).

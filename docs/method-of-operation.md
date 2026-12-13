# SDR Repeater — Method of Operation

How the 3U backplane and RF modules are meant to be used. Schematic references below match the live Design C module project (`PCB/sdr-repeater/`).

If you are new to radio, read [radio-repeaters-for-dummies.md](radio-repeaters-for-dummies.md) first, then §2 below for services inside 130–175 MHz and 400–480 MHz.

---

## 1. System overview

### Backplane

The 3U backplane (`PCB/sdr-repeater/backplane-3U/4-HP-backplane.kicad_sch`) accepts up to four RF modules in Harting **09032966825** DIN 41612 slots:

| Slot | Module |
|------|--------|
| **J1** | Module 1 |
| **J4** | Module 2 |
| **J8** | Module 3 |
| **J9** | Module 4 |

Module 1 is `PCB/sdr-repeater/`. Modules 2–4 (`PCB/module-2/`, `PCB/module-3/`, `PCB/module-4/`) are copies that differ in attenuator latch-enable pinout at the edge connector and in the module/slot silkscreen.

The backplane FPGA **U1** (Lattice **LFE5UM-25F**, sheet `fpga-pcie-power`) talks to the host over PCIe through OCuLink connector **J11**.

### Power

- **J5** is the **12 V** power input.
- J5 has **no** ferrite beads on the input.
- Each module feed (**J2**, **J3**, **J6**, **J7**) has its own ferrite beads (**FB1–FB8**).
- Recommendation: fit a ferrite core on the external cable into **J5**, with several turns of the supply lead wound through the core (common-mode choke).

---

## 2. Radio bands and services

Each RF module tunes one of two hardware ranges at a time:

| Hardware range | Common name | Project default channels |
|----------------|-------------|--------------------------|
| **130–175 MHz** | VHF | Amateur **2 metre** (about **144–146 MHz** in ITU Region 1) |
| **400–480 MHz** | UHF | Amateur **70 cm** (about **432–438 MHz** in this design’s Norway-oriented plan; wider amateur 70 cm exists elsewhere) |

A **repeater** receives on one frequency and retransmits on another so handhelds and mobiles that cannot hear each other directly can still talk through a hilltop or tall site. Which exact channels are legal depends on the country; the lists below are the usual **services that live inside these two spans**, written for readers who are not radio specialists.

**Important:** most of these services need a licence or an assigned channel. The hardware can tune the range; the operator must stay inside the local rules. Allocations also vary by ITU region and national plan.

### 130–175 MHz (VHF)

| Approx. slice | Service | What it is used for |
|---------------|---------|---------------------|
| ~138–144 MHz | Land mobile / government (varies by country) | Business, utility, and some public-service voice and data |
| **144–146 MHz** (Region 1; 144–148 MHz in Regions 2/3) | **Amateur radio (2 m)** | Hobby and emergency-volunteer voice, digital voice, packet/data; many **amateur voice repeaters** sit here |
| ~146–156 MHz | Land mobile / PMR | Company radios, site security, industrial fleets |
| **156–162 MHz** | **Maritime VHF** | Ship-to-ship and ship-to-shore; distress/calling (e.g. channel 16); harbour and coastal traffic |
| ~161.975 / 162.025 MHz | **AIS** | Automatic vessel identity and position broadcasts |
| ~162–174 MHz | Land mobile | More private and public land-mobile channels (country-specific) |

This design’s **default VHF use** is the amateur **2 m** repeater band. The wider **130–175 MHz** RFIC span also covers marine VHF and many VHF land-mobile assignments where the site is licensed for them.

### 400–480 MHz (UHF)

| Approx. slice | Service | What it is used for |
|---------------|---------|---------------------|
| ~400–430 MHz | Land mobile / fixed / radiolocation (mix) | Professional mobile radio and related services; exact use is national |
| **430–440 MHz** (Region 1; wider in Regions 2/3) | **Amateur radio (70 cm)** | Same roles as 2 m, often for city and portable coverage; many **amateur UHF repeaters** |
| **446.0–446.2 MHz** (Europe / Region 1) | **PMR446** | Short-range licence-exempt “walkie-talkie” style radios (low power, no individual licence) |
| **450–470 MHz** | Land mobile / business radio | Commercial fleets, utilities, municipal and industrial radio |
| Parts of ~380–470 MHz | Public safety / TETRA-class systems (national) | Police, fire, ambulance digital trunked radio in many European plans (often licensed and encrypted) |

This design’s **default UHF use** is the amateur **70 cm** repeater band. The wider **400–480 MHz** span also reaches **PMR446** and common **450–470 MHz** business / land-mobile channels where permitted.

### How this repeater fits those services

- **Primary target in this project:** amateur **2 m** and **70 cm** voice and digital repeaters (and linked networks), as in the main [README](../README.md).
- **Same hardware ranges** can support other narrowband voice/data modes in VHF/UHF land mobile or PMR446-style operation if the software, filters, power, and **licence** match the service.
- Modes the software stack is aimed at (FM, M17, DMR, and related digital voice) are listed in the README software sections; the RF module only provides the tunable front end and PA in these two bands.
- **23 cm** (~1.2 GHz) is a separate module and is outside these two ranges. Open RFIC (HT13G-S) is deferred; interim commercial transceiver is **AD9363** ([RF-modules.md](RF-modules.md) §6).

---

## 3. Slot / module mapping

| Module project | Backplane slot | Attenuator LE pins | Backplane nets |
|----------------|----------------|--------------------|----------------|
| `PCB/sdr-repeater/` (module 1) | J1 | **B32**, **B31** | `RF_ATT_LE1`, `RF_ATT_LE2` |
| `PCB/module-2/` | J4 | **B30**, **B29** | `RF_ATT_LE3`, `RF_ATT_LE4` |
| `PCB/module-3/` | J8 | **B28**, **B27** | `RF_ATT_LE5`, `RF_ATT_LE6` |
| `PCB/module-4/` | J9 | **B26**, **B23** | `RF_ATT_LE7`, `RF_ATT_LE8` |

On every module board the two local nets remain `RF_ATT_LE1` and `RF_ATT_LE2` (one LE per PE4312). Only which DIN **B** pins those nets land on changes per slot. Unused LE pins on that module’s connector are left unconnected.

---

## 4. RX step attenuators (PE4312)

Each module has **two PE4312** digital step attenuators in the **RX** path only (incoming signal). They are **not** in the TX path.

### Serial control (shared)

From the FPGA, shared by all slots:

| Net | DIN pin | Function |
|-----|---------|----------|
| `RF_ATT_DATA` | **B24** | Serial data (SDI) |
| `RF_ATT_CLK` | **B25** | Serial clock (CLK) |

### Per-slot latch enables

| Slot | Module | LE nets | Pins |
|------|--------|---------|------|
| J1 | 1 | `RF_ATT_LE1`, `RF_ATT_LE2` | B32, B31 |
| J4 | 2 | `RF_ATT_LE3`, `RF_ATT_LE4` | B30, B29 |
| J8 | 3 | `RF_ATT_LE5`, `RF_ATT_LE6` | B28, B27 |
| J9 | 4 | `RF_ATT_LE7`, `RF_ATT_LE8` | B26, B23 |

On module 1 the chips are **U10** and **U11** (sheet `attu`). Program one attenuator at a time: shift the word on DATA/CLK, then pulse that chip’s LE.

### PE4312 attenuation truth table

Parallel/serial bit weights (P/S = 0 for serial mode as used here):

| P/S | C16 | C8 | C4 | C2 | C1 | C0.5 | Attenuation state |
|-----|-----|----|----|----|----|------|-------------------|
| 0 | 0 | 0 | 0 | 0 | 0 | 0 | Reference loss |
| 0 | 0 | 0 | 0 | 0 | 0 | 1 | 0.5 dB |
| 0 | 0 | 0 | 0 | 0 | 1 | 0 | 1 dB |
| 0 | 0 | 0 | 0 | 1 | 0 | 0 | 2 dB |
| 0 | 0 | 0 | 1 | 0 | 0 | 0 | 4 dB |
| 0 | 0 | 1 | 0 | 0 | 0 | 0 | 8 dB |
| 0 | 1 | 0 | 0 | 0 | 0 | 0 | 16 dB |
| 0 | 1 | 1 | 1 | 1 | 1 | 1 | 31.5 dB |

Bits may be combined for any step from 0.5 dB to 31.5 dB in 0.5 dB increments. Two cascaded chips give up to 63 dB of adjustable attenuation plus reference loss.

### Safe attenuation changes with RF present

The PE4312 datasheet specifies safe attenuation state transitions: with RF input power applied, internal timing control prevents positive output power spikes during attenuation state changes. The RX attenuators **may be stepped while RF is present**.

---

## 5. TX / RX chain and band switching (module 1)

Design C uses four **PE42820** SPDT switches (**U5–U8**), dual **GRF5604** PAs (**U1** UHF, **U2** VHF), and Heimdall **U12**. Optional GALI-6+ driver is **U4** (DNP by default; TX uses the R30 bypass into the PA-select switch).

PE42820 rule: **CTRL high → RFC–RF1**; **CTRL low → RFC–RF2**.

### Bus control nets

| Net | Role on the module |
|-----|--------------------|
| `TR_SW` | T/R switch (**U6**) |
| `BAND_SEL` | Band path: PA select (**U5**), band/filter (**U7**), PA output combine (**U8**) |
| `ANT_SW` | Present on the DIN bus (legacy / alternate band control); live Design C band steering uses `BAND_SEL` |
| `PA_EN` | Present on the DIN bus (PA enable / gate related) |
| `RF_PA_ENABLE_VHF` | Enables VHF PA **U2** (active-high into the VSHDN gate chain) |
| `RF_PA_ENABLE_UHF` | Enables UHF PA **U1** (on-module; same sense) |
| `PTT` | Push-to-talk / TX request from the host side |

Only one PA must be enabled at a time.

### RX chain

Antenna **J1** → coupler → band/filter switch **U7** (VHF discrete LPF or UHF FL1 LFCN-490+) → T/R switch **U6** (RX when `TR_SW` low, RFC–RF2) → PE4312 **U10** / **U11** → Heimdall **U12** RF_IN.

### TX chain

Heimdall **U12** RF_OUT → R30 bypass (or optional U4 driver) → PA-select **U5** (`BAND_SEL`: UHF → `PA_UHF_IN` / VHF → `PA_VHF_IN`) → **U1** or **U2** GRF5604 → output combine **U8** → T/R **U6** (TX when `TR_SW` high, RFC–RF1) → band/filter **U7** → coupler → antenna **J1**.

### Band switching

`BAND_SEL` steers:

1. **U5** — which PA input receives the low-level TX drive  
2. **U8** — which PA output feeds the T/R switch  
3. **U7** — VHF LPF vs UHF low-pass filter toward the antenna  

Enable the matching `RF_PA_ENABLE_*` line for the selected band only.

---

## 6. No hot switching (RF switches)

The PE42820 devices must **never** change state while TX RF is present. Module TX is about **+37 dBm** (5 W); the PE42820 hot-switch rating is far below that. CW power handling is fine; hot-switching is not.

This applies to **TX→RX**, **RX→TX**, and **band change** (`TR_SW` and `BAND_SEL`, and any other PE42820 control tied to those paths).

### Required sequence

1. **Disable the PA** (`RF_PA_ENABLE_*` off) **and** the RFIC TX.  
2. **Wait** for the RF to decay.  
3. **Change the switches** (`TR_SW`, `BAND_SEL`, and related PE42820 controls).  
4. **Wait** the PE42820 switching / settling time.  
5. **Re-enable** (PA and/or RFIC TX as required).

Typical datasheet-order waits used elsewhere in this repo: PA off margin on the order of **10 µs**, PE42820 settle about **45 µs**. Prefer conservative margins in firmware.

RX PE4312 attenuation changes are exempt from this blanking rule (see §4).

---

## 7. SWR and output power detection

Sheet `swrfilters` / `swr-volts`. Coupler annotation on the filters sheet: **19 dB**.

### Coupler and detectors

| Stage | Ref | Part / value |
|-------|-----|----------------|
| Directional coupler | **U3** | Mini-Circuits **RDC-20-52-10W+** (through path to antenna **J1**) |
| Coupled nets | — | `Forward_vswr`, `Reverse_vswr` |
| DC block | **C40** (fwd), **C41** (rev) | 10 nF |
| Resistive tap | **R18**+**R20** (fwd), **R19**+**R21** (rev) | 33 Ω + 18 Ω |
| Peak detector | **D1** (fwd), **D2** (rev) | **BAT1503WE6327HTSA1** |
| Video filter | **R22**‖**C42** (fwd), **R23**‖**C43** (rev) | 10 kΩ ‖ 10 nF (τ = 100 µs) |
| Ferrite into ADC | **FB1** (fwd), **FB2** (rev) | Ferrite bead |
| Local nets after FB | — | `Forward DC`, `reverse DC` |

### ADC

| Item | Value |
|------|--------|
| Converter | **U9** **ADS1118IDGS** (SPI, sheet text “ADC for SWR”) |
| Supply | **+3V3** |
| Chip select | `SPI_CS_ADC_N` (module **J2** pin **B5**) |
| SPI | `SPI_CLK`, `SPI_MOSI`, `SPI_MISO` (shared module SPI with `SPI_CS_ADC_N` selecting U9) |

Analog channel mapping as wired on `swr-volts`:

| ADS1118 input | Net |
|---------------|-----|
| **AIN0** | `Reverse_vswr` / reverse detector (`reverse DC`) |
| **AIN1** | `PA_TEMP_VHF` (via **R40** 1 kΩ, **C61** 100 nF) |
| **AIN2** | `PA_TEMP_UHF` (via **R38** 1 kΩ, **C59** 100 nF) |
| **AIN3** | `Forward_vswr` / forward detector (`Forward DC`) |

### Calculating SWR and output power

The host (or `ht-module-daemon`) reads the forward and reverse detector codes from U9 during TX.

1. Convert each ADC code to a detector voltage (U9 internal reference / selected PGA full-scale).  
2. Map **forward** and **reflected** voltages to power (`P_fwd`, `P_ref`) with the module’s factory calibration (stored in the module EEPROM).  
3. Form the voltage reflection coefficient and SWR:

```text
Gamma = V_ref / V_fwd
SWR   = (1 + Gamma) / (1 - Gamma)
```

`P_fwd` is the reported forward / output power estimate; `P_ref` is reflected power. Do not compute SWR when forward coupled power is below the valid floor used in the detector tables (analysis uses **&lt; 0 dBm** forward as invalid). Policy thresholds used with this detector chain (warning / halt VSWR, no-forward while PTT) are in `PCB/analysis/results/swr_thresholds_v3.h` and [PCB/README.md](../PCB/README.md) §5.

Allow ≥ **500 µs** (5τ) after RF is present before trusting a sample; prefer 1–3 ms with ADS1118 filtering.

---

## 8. Temperature detection

Sheet `swr-volts`, same ADS1118 **U9**.

| Sensor | Part | Placement (schematic text) | Net | ADC input |
|--------|------|----------------------------|-----|-----------|
| **TH1** | Murata **NCU15XH103F60RC** (value “10k NTC”, B25/50 = 3380 K) | “place inside SH3 next to U1” (UHF PA) | `PA_TEMP_UHF` | **AIN2** |
| **TH2** | same | “place inside SH4 next to U2” (VHF PA) | `PA_TEMP_VHF` | **AIN1** |

Per sensor: NTC to GND, **10 kΩ** pull-up to **+3V3** (**R37** / **R39**), **10 nF** at the NTC (**C58** / **C60**), then **1 kΩ** + **100 nF** into the ADC (**R38**/**C59**, **R40**/**C61**).

Read-out: SPI transaction to U9 with `SPI_CS_ADC_N` asserted; select AIN1 or AIN2. Lower sense voltage means higher temperature (NTC).

---

## 9. Bus formats

Pin numbers below are from the module edge connector **J2** nets as laid out on `PCB/sdr-repeater`. Voltage is the rail that powers that bus’s on-module device, or the labelled connector rail for GPIOs.

### Module edge (DIN 41612 **J2**)

| Bus | Nets / pins | Format | Direction (host/FPGA ↔ module) | Master | Level |
|-----|-------------|--------|--------------------------------|--------|-------|
| **SPI** (shared) | `SPI_CLK` B1, `SPI_MOSI` B2, `SPI_MISO` B3, `SPI_CS_N` B4, `SPI_CS_ADC_N` B5 | SPI mode as required by the selected slave | CLK/MOSI/CS: host → module; MISO: module → host | Host / backplane FPGA | **+3V3** (U9 VDD; RFIC SPI also on this connector family via `SPI_SCK` B18 / `NSS` B17) |
| **I2S** | `I2S_BCLK` B14, `I2S_LRCLK` B15, `I2S_DOUT` C9, `I2S_DIN` C10 | I2S IQ clocks/data | Wired on sheet `rfic` to Heimdall **U12** (`I2S_BCLK`, `I2S_LRCLK`, `I2S_DOUT`; `I2S_DIN` on the bus) | Host FPGA and RFIC share this link over the backplane | Module digital rails present on **J2** (**+3V3**, **+1V8**) |
| **I2C** | `I2C_SCL` A10, `I2C_SDA` A11 | I²C | SCL: host → module; SDA: bidirectional | Host / backplane FPGA | **+3V3** (EEPROM **U13** VCC) |
| **Serial attenuator** | `RF_ATT_DATA` B24, `RF_ATT_CLK` B25, plus per-slot LE (see §3) | PE4312 serial (DATA/CLK + LE) | Host → module | Host / backplane FPGA | Same digital rail as other 3.3 V controls |
| **Control GPIO** | `PTT` C2, `TR_SW` C3, `PA_EN` C4, `ANT_SW` C5, `BAND_SEL` C11, `RF_PA_ENABLE_VHF` C12, `RFIC_IRQ_N` C1, `RFIC_RESET_N` B7, `MOD_*` C6–C8, etc. | CMOS GPIO | Mostly host → module; `RFIC_IRQ_N` / `MOD_*` are module → host | Host / FPGA drives outputs; module drives presence/ID/IRQ | Connector rails **+3V3** / **+1V8** as applicable to each net’s drivers |

### Backplane host link

| Bus | Where | Format | Direction | Master | Level / notes |
|-----|-------|--------|-----------|--------|----------------|
| **PCIe / OCuLink** | **J11** Amphenol **G14A422216121HR** on `fpga-pcie-power` | PCIe (REFCLK ±, TX/RX lanes 0–1, `PCIE_PERST_N`) | Host ↔ backplane FPGA **U1** | Host root complex | Differential PCIe; connector also carries **+3V3_FPGA** and chassis grounds as labelled |

Power pins on the module connector (for context): **+5V** A3, **+3V3** A4/A6, **+1V8** A5, **+12V_PA** on the PA feed path, plus GND returns.

---

## 10. Module EEPROM and slot identity

### EEPROM

| Item | Schematic / PCB |
|------|-----------------|
| Ref | **U13** |
| Part | **24LC024-I/SN** (I²C serial EEPROM, SOIC-8) |
| Supply | **+3V3** |
| Bus | `I2C_SDA`, `I2C_SCL` (J2 **A11** / **A10**) |
| Address straps | **A0 = A1 = A2 = GND** on the PCB → 7-bit address **0x50** (device code `1010` + `000`) |
| Write protect | **WP** via **JP1** (`Jumper_2_Bridged`); sheet text **“Open when programmed”** |

The host programs and reads the EEPROM over the shared backplane **I2C** bus (same `I2C_SCL` / `I2C_SDA` to every slot). With A0–A2 grounded on each module copy, address **0x50** is the on-module device address; only one such EEPROM should be active on the bus at a time unless address straps are changed per slot in a future board variant.

Contents used for operation (identity and bring-up):

- Module number  
- Slot  
- Band  
- Hardware revision  
- Serial number  

(Calibration and PA-variant fields are also stored in this EEPROM for SWR/power conversion; see [RF-modules.md](RF-modules.md) §9.5 for the byte map used by software.)

### `MOD_PRESENT`, `MOD_ID0`, `MOD_ID1`

| Net | Module J2 pin | Use |
|-----|---------------|-----|
| `MOD_PRESENT` | **C6** | Module presence: tells the host the slot is occupied |
| `MOD_ID0` | **C7** | Module type ID bit 0 |
| `MOD_ID1` | **C8** | Module type ID bit 1 |

At boot the host samples `MOD_PRESENT` per slot, reads `MOD_ID[1:0]` for a coarse type code, then reads the EEPROM over I2C for module number, slot, band, hardware revision, serial number, and calibration data.

### EEPROM programming

Program each module with only that module fitted in the backplane. Remove the others so a single **U13** is on the shared `I2C_SDA` / `I2C_SCL` bus.

1. Fit the module alone in its intended slot (**J1** / **J4** / **J8** / **J9**).  
2. Ensure **WP** is open for programming (**JP1** open; sheet text “Open when programmed”).  
3. Write identity (and any calibration) over I²C at 7-bit address **0x50**. Required identity fields:

   - Module number  
   - Slot (**J1** / **J4** / **J8** / **J9**)  
   - Band  
   - Hardware revision  
   - Serial number  

   Byte layout used by software is in [RF-modules.md](RF-modules.md) §9.5.  
4. Optionally verify by reading the EEPROM back while the module is still alone.  
5. Restore write protect (**JP1**) when programming is complete.

#### No software-set I²C address

The **24LC024-I/SN** (Microchip DS20001210) has no software-programmable slave address. The 7-bit client address is fixed by the hardware straps **A0**, **A1**, and **A2** only (control code `1010` plus those three Chip Select bits). There is no register that can assign a unique bus address per module.

On this PCB, **A0 = A1 = A2 = GND** on every module, so every copy answers at **0x50**. Modules 2–4 are copies of module 1, so they share that address. `MOD_ID0` / `MOD_ID1` are likewise shared across slots and do not disambiguate which EEPROM is on the bus.

Consequence with more than one module fitted: the EEPROMs collide on **0x50** and cannot be addressed individually. The host must read (and program) each EEPROM while that module is fitted alone, and store the result keyed by slot / module number for later use. Changing address straps per board (or a future board variant) would be required for concurrent multi-module EEPROM access.

---

## 11. Related documents

- [radio-repeaters-for-dummies.md](radio-repeaters-for-dummies.md) — beginner intro to repeaters  
- [PCB/README.md](../PCB/README.md) — module block diagram and longer control tables  
- [docs/schematic-change-log.md](schematic-change-log.md) — Design C history  
- [docs/layout-notes.md](layout-notes.md) — layout and reference designator notes  
- [docs/RF-modules.md](RF-modules.md) — EEPROM map and interface notes  

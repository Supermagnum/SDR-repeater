# SDR Multiband Repeater System Design

Note: Please read the GitHub issues for this repo.

**Revision:** 1.9.5  
**Date:** December 2026  
**Architecture:** Open Silicon · Linux · Modular Eurocard  

> **Revision 1.9.5 changes:** Documented RF-module status: **PCB routing is not finished**, and **thermal analysis** and **openEMS RF analysis** are **not done** (see note below and [PCB/README.md](PCB/README.md)).  

> **Revision 1.9.4 changes:** README aligned with [repeater-control](https://github.com/Supermagnum/repeater-control) `main`: TX firmware max **3.5 W**, §8.2 adds `plugins/battery` and OOT list, §9 documents shipped Unix-socket control vs planned OTA auth, power section notes Mean Well **DRS**-240-24 Modbus telemetry. Module `PCB/README.md` net names synced (`ATT_*`, `PA_EN_VHF`).  

> **Revision 1.9.3 changes:** 3U 4 HP backplane PCB (`PCB/sdr-repeater/backplane-3U/`) is fully routed. 3D views linked in [Section 4](#4-backplane-architecture). The RF module board remains incomplete.  

> **Revision 1.9.2 changes:** Module schematic Design C (dual GRF5604) documented with Digi-Key BOM, PA/filter simulation links, and Heimdall RFIC status (not in production; [heimdall](https://github.com/Supermagnum/heimdall) repo).  

> **Revision 1.9.1 changes:** Backplane signal summary aligned to module connector **J2** in KiCad: on-module PE4312 attenuators U6/U7 use `RF_ATT_DATA` / `RF_ATT_CLK` / `RF_ATT_LE1` / `RF_ATT_LE2`; J2 pins left unconnected are reserved for future modules. Full pin table in [docs/RF-modules.md](docs/RF-modules.md) §9.5 (r0.4.3).

> **Revision 1.9 changes:** Open RFIC status added (Section 2): one single-chain die covering 130–175 MHz and 400–480 MHz, LinHT drop-in for the SX1255 (pin-compatible), −5 dBm TX output into the module PA, attenuator-default receive front end, DC-offset and IQ calibration moved to the host, 32/36 MHz reference. Links added to the RF front-end spec, the derived limits and the phase-noise validation. Module table, §6.5 and §12 updated to match.  

> **Revision 1.8 changes:** Primary compute platform changed from Milk-V Titan to Milk-V Megrez (ESWIN EIC7700X, 19.95 TOPS NPU); SpacemiT K3 Pico-ITX designated secondary platform; full compute board comparison table added; computational overhead estimate updated for Megrez 4-core SiFive P550 with NPU offload; 5-slot operation confirmed within compute budget.  

---

## Table of Contents

1. [System Overview](#1-system-overview)
   - [Inter-rack and inter-site communication](#inter-rack-and-inter-site-communication)
2. [Radio Modules](#2-radio-modules)
3. [UHF PA output power limits](#3-uhf-pa-output-power-limits)
   - [Background](#background)
   - [Limits](#limits)
4. [Backplane Architecture](#4-backplane-architecture)
5. [Compute Module](#5-compute-module)
   - [Computational overhead estimate](#computational-overhead-estimate)
6. [Storage](#6-storage)
7. [GNSS Timing and Frequency Reference](#7-gnss-timing-and-frequency-reference)
8. [Software Stack](#8-software-stack)
   - [8.1 Operating system and host](#81-operating-system-and-host)
   - [8.2 repeater-control](#82-repeater-control)
   - [8.3 User-friendly frontends](#83-user-friendly-frontends-gnu-radio-based-or-gnu-radio-compatible)
   - [8.4 gr-ident — radio mode identification](#84-gr-ident--radio-mode-identification)
   - [8.5 ZeroMQ IPC](#85-zeromq-ipc)
9. [Authenticated Remote Control](#9-authenticated-remote-control)
10. [Power Architecture](#10-power-architecture)
11. [Optional Solar Power](#11-optional-solar-power)
12. [Commercial and Licensed Private Network Applications](#12-commercial-and-licensed-private-network-applications)
13. [System Integration Summary](#13-system-integration-summary)
14. [ZeroMQ transport security (general reference)](docs/ZMQ_TRANSPORT_SECURITY.md)
15. [Method of operation](docs/method-of-operation.md)
16. [Radio repeaters for dummies](docs/radio-repeaters-for-dummies.md)

**Wire formats:** [docs/zeromq-messages.md](docs/zeromq-messages.md) — canonical ZeroMQ message reference (repeater IQ/control, gr-ident, LinHT).

**RF hardware:** [docs/RF-modules.md](docs/RF-modules.md) — RFIC, module PCB, backplane, daemon integration.

**Method of operation:** [docs/method-of-operation.md](docs/method-of-operation.md) — what the 130–175 MHz and 400–480 MHz bands are used for, backplane slots, attenuators, TX/RX sequencing, SWR and temperature sense, buses, EEPROM programming, and J5 supply ferrite.

**Radio repeaters for dummies:** [docs/radio-repeaters-for-dummies.md](docs/radio-repeaters-for-dummies.md) — plain-language intro (what a repeater is, duplex/offset, 2 m / 70 cm, who uses them).

**Module schematic (Design C):** [docs/schematic-change-log.md](docs/schematic-change-log.md) · PDF [docs/img/design-c-schematic.pdf](docs/img/design-c-schematic.pdf) · KiCad `PCB/sdr-repeater/`. Digi-Key / engineering BOM: [docs/bom.md](docs/bom.md).

**RF module README:** [PCB/README.md](PCB/README.md) — RF paths, controls, SWR monitoring, and TX/RX sequencing.

**Note — RF/PA monitor (MSPM0L1304):** A TI **MSPM0L1304** is planned as the RF/PA monitor, identical in the handheld and the SDR repeater module (same circuit, firmware, and register map). It replaces the **ADS1118** on the repeater sheet `PCB/sdr-repeater/swr-volts.kicad_sch`.

- It reads forward and reverse power (Schottky detectors on the RDC-20-52 coupler outputs `Forward_vswr` / `Reverse_vswr`) and the UHF and VHF PA temperatures (NTC thermistors), as in `swr-volts.kicad_sch`.
- Its comparator (32 ns, threshold from the internal 8-bit DAC) trips on high reverse power and disables the GRF5604 PAs via **VSHDN** in hardware, independent of the SoC.
- Host interface: SPI plus an **ALERT** line (i.MX 93 in the handheld, FPGA on the repeater backplane).

These pad values keep the detector diode below its 4 V reverse rating at full power, give about 1.4 V DC at the ADC, and keep the input matched to the coupler's 50 Ω:

| Board / max power | R18 / R19 (series) | R20 / R21 (shunt) | Detector peak | DC to ADC | Diode reverse | Size (R18/R19) |
|-------------------|-------------------:|------------------:|--------------:|----------:|--------------:|:--------------:|
| Handheld, 5 W | 20 Ω | 30 Ω | 1.59 V | ~1.4 V | ~3.0 V | 0603 |
| Repeater, 10 W | 27 Ω | 22 Ω | 1.60 V | ~1.4 V | ~3.0 V | 0805 |
| Repeater, 20 W | 36 Ω | 15 Ω | 1.56 V | ~1.4 V | ~3.0 V | 1206 |

**Note — PCB layout and analysis (RF module):** The **3U 4 HP backplane** is **fully routed** (KiCad `PCB/sdr-repeater/backplane-3U/`; 3D views in [Section 4](#4-backplane-architecture)). The **RF module** in `PCB/sdr-repeater/` is **not** finished:

- **Routing is not done.** Placement and partial copper exist; many nets (including RF trunks) remain open. Do not treat the module PCB as fabrication-ready.
- **Thermal analysis is not done.** No signed-off thermal result for the GRF5604 PAs, B.Cu heatsink, or TH1/TH2 NTCs.
- **RF analysis (openEMS) is not done.** No signed-off S-parameter / isolation / leakage campaign for the current board.

Details and working notes: [PCB/README.md](PCB/README.md).

**Note — attenuator latch pins (per module):** PE4312 latch-enable pins are **slot-specific**. Module 1 uses `RF_ATT_LE1` / `RF_ATT_LE2` on DIN **B32** / **B31**; modules 2–4 use different B-row pins (`RF_ATT_LE3`…`RF_ATT_LE8`). To build another slot, **copy the relevant module schematics** (`PCB/sdr-repeater/` → `PCB/module-2/` …) and **rewire the LE nets to that slot’s pins** — see [docs/method-of-operation.md](docs/method-of-operation.md) §3–§4. Shared `RF_ATT_DATA` / `RF_ATT_CLK` stay the same; only the latch enables change.

**PA match and parts:** [docs/pa-match-and-parts.md](docs/pa-match-and-parts.md) — Designs A/B/C, Digi-Key picks. Simulation JSON: [PCB/analysis/results/](PCB/analysis/results/) (`pa_match_*.json`, `pa_parts_*.json`, `proposed_parts.csv`). Plots: [docs/img/pa_match_*.png](docs/img/).

**Filter / EMC / detector analysis:** [docs/rf-filter-emc-analysis.md](docs/rf-filter-emc-analysis.md) (rev 3). How to re-run: [PCB/analysis/README.md](PCB/analysis/README.md). Results: [PCB/analysis/results/](PCB/analysis/results/) (`detectors_v3.json`, `filter_il_breakdown_v3.json`, `pa_load_stress_v3.json`, `swr_thresholds_v3.h`, …). Plots: [docs/img/](docs/img/) (`*_v3.png`, filter S-parameter figures).

**Note — GRF5604 VHF input match (PA RFIN):** The main datasheet EVB is 450–470 MHz only. Guerrilla RF publishes custom tunes on the [GRF5604 product page](https://www.guerrilla-rf.com/products/detail/sku/GRF5604), including [146–166 MHz Rev1](https://www.guerrilla-rf.com/includes/prodFiles/5604/GRF5604%20146-166%20MHz%20Rev1.pdf) and [156–162 MHz](https://www.guerrilla-rf.com/includes/prodFiles/5604/GRF5604%20156-162%20MHz.pdf). The 146–166 MHz tune annotates an input network around **150 nH (LQG15HS) / 12 pF / 39 nH (LQG15HS) / 47 pF**. That covers amateur/land-mobile VHF centre bands, not the full module 130–175 MHz span. Drive into the PA is low (−5 dBm class), so this input match is less critical than the VHF output match; use the custom-tune values as the starting point and retune if a wider band is required. 

**Heimdall X1 (open RFIC):** **Not in production** (no tape-out / no catalog part). Source and chip work: [https://github.com/Supermagnum/heimdall](https://github.com/Supermagnum/heimdall). Repeater-side status: [docs/HANDOFF.md](docs/HANDOFF.md). Parts-list note: [docs/bom.md](docs/bom.md#heimdall-x1-u11-on-rfic-sheet).

**RFIC design status and handoff:** [docs/HANDOFF.md](docs/HANDOFF.md) — current state of the open RFIC on IHP SG13G2, how to reproduce all results, verified sign-off numbers, open items and lessons learned.

**RFIC requirements:** [spec/rf-frontend.md](spec/rf-frontend.md) — RF requirements for the analogue part (RX, TX, LO, power, pin map, board work, verification). [spec/derived-limits.md](spec/derived-limits.md) — limits derived from the Norwegian repeater offsets (600 kHz on 2 m, 2 MHz on 70 cm). [analog/pn-validation/](analog/pn-validation/README.md) — validation of the open-source phase-noise simulation used for the VCO.

**Note — LinHT:**
The same RFIC is a drop-in replacement for the SX1255 in the [LinHT](https://linux-radio.eu/) handheld (M17 Foundation): same pins, same SPI frame, same I2S pins, 32 MHz reference, 500 kSa/s 16-bit IQ (0.5 MHz of RF spectrum), same −5 dBm drive into the existing GRF5604 PA and PE4312 attenuators. The LinHT board still needs a VHF harmonic filter and VHF matching to use 2 m; see [spec/rf-frontend.md](spec/rf-frontend.md) §8.

**Repeater software and firmware:** [https://github.com/Supermagnum/repeater-control](https://github.com/Supermagnum/repeater-control) — Rust control daemon, plugins, GNU Radio flowgraphs, and ECP5 attenuator gateware (see [Section 8](#8-software-stack) and [Section 9](#9-authenticated-remote-control)). This hardware repo does not carry that stack.

**Developer documentation:** [docs/CONTRIBUTING.md](docs/CONTRIBUTING.md) · [docs/repo-map.md](docs/repo-map.md) · [docs/runtime/](docs/runtime/README.md) (per-repo specs) · [docs/roadmap.md](docs/roadmap.md) · [docs/dev-environment.md](docs/dev-environment.md) · [docs/repeater-logic.md](docs/repeater-logic.md) · [docs/ota-remote-control.md](docs/ota-remote-control.md) · [docs/release-integrity.md](docs/release-integrity.md) · [docs/implementation-language.md](docs/implementation-language.md) · [ADR 001: I2S + ZMQ](docs/adr/001-iq-transport-i2s-zmq.md)

---

## 1. System Overview

### What is a repeater?

A radio repeater receives a signal on one frequency and simultaneously retransmits it on another, typically from an elevated location such as a hilltop or tall building. This extends the usable range of radio communications far beyond what a handheld or mobile radio could achieve on its own — a portable radio may reach a few kilometres directly, but through a well-sited repeater it can cover tens or hundreds of kilometres.

New to radio? Start with **[Radio repeaters for dummies](docs/radio-repeaters-for-dummies.md)**.

### What is a repeater network?

A repeater network links multiple repeater sites together, so that a transmission into any one site is relayed across all of them simultaneously. This extends coverage across large geographic areas — across a county, a mountain range, or an entire country — while allowing users anywhere on the network to communicate with each other.

### Inter-rack and inter-site communication

Each 3U Eurocard rack unit is a self-contained repeater chassis: RF modules in slots A–E connect to the local compute host only through the **internal DIN 41612 backplane** and **ECP5 PCIe interface card**. That backplane does **not** extend between rack units — it is not a site-to-site link.

**Rack unit to rack unit** communication uses standard **IP networking**:

| Link scope | Transport | Purpose |
|------------|-----------|---------|
| Within one rack unit | DIN 41612 backplane + ECP5 card | I2S IQ, SPI, I²C, GPIO between RF modules and local host |
| Between rack units / sites | **GbE RJ45** (primary) | Inter-site audio linking, ZeroMQ IQ/control over TCP, EchoLink/AllStar/VoIP, simulcast coordination, remote management, NTP |
| Between rack units / sites | **Fiber** (optional) | Long cable runs, tower-to-shack links, or electrically isolated paths where copper is impractical |

The Milk-V Megrez provides **two GbE RJ45 ports**. Typical site wiring:

- **Port 1** — local site LAN (management, SSH, OpenWebRX+, operator access)
- **Port 2** — dedicated inter-site link to another repeater rack, a hub switch, or a WAN router

For fiber, use a **managed switch with SFP/SFP+ uplinks** between buildings or compounds, **fiber media converters** on an existing copper run, or a **PCIe fiber NIC** in the host where direct attachment is preferred. Fiber is optional — most linked repeater networks operate entirely over copper GbE within a few hundred metres, or over GbE to an IP router for wider-area links.

Software transport on the LAN includes:

- **ZeroMQ** `tcp://` bindings for IQ streaming and control between sites (same frame format as local IPC; see [Section 8.5](#85-zeromq-ipc))
- **QRadioLink / EchoLink / AllStar** and similar ROIP stacks for voice linking
- **Authenticated remote control** ([Section 9](#9-authenticated-remote-control)) — shipped Unix-socket admin CLI today; signed OTA across linked sites is the planned design
- **GNSS time discipline** ([Section 7](#7-gnss-timing-and-frequency-reference)) — common UTC reference at each site independent of network latency; required for simulcast and coordinated transmit scheduling

No proprietary inter-rack bus is defined. Any two rack units that can reach each other on IP — copper GbE or fiber — can participate in the same repeater network.

### Who uses repeaters?

Repeaters are used across a wide range of applications:

- **Amateur radio** — operators use repeater networks for local communication, emergency coordination, and as infrastructure for digital modes and weak-signal work
- **Public safety** — police, fire, and ambulance services depend on repeater networks for reliable coverage across their operational areas
- **Hospitals and healthcare** — on-site and regional repeater systems support staff communications and emergency response coordination
- **Utilities and infrastructure** — electricity networks, water authorities, and other utilities use private repeater networks for operational communications across large and often remote service areas
- **Forestry and hunting** — repeaters provide communication in remote terrain where direct radio contact is impossible; specialised radios used in these environments include a dedicated emergency button that transmits an alert with a GPS position, allowing search and rescue to locate a person in distress
- **County and municipal services** — local government services use repeater infrastructure for coordination across their areas
- **VoIP and telephone integration** — repeaters are commonly linked to Voice over IP systems and telephone networks, allowing radio users to make and receive telephone calls, and enabling remote sites to be connected over the internet; systems such as EchoLink and AllStar are widely used for this purpose

This document describes a modular, Linux-based, software-defined radio (SDR) repeater system capable of simultaneous operation across the 2 metre, 70 cm, and 23 cm amateur radio bands. The system is designed around open standards throughout: open silicon CPU, open backplane standards, and open-source software. It runs from AC mains with seamless battery backup, and optionally from solar power. No generator is used or required.

> **This is a design concept.** The specifications in this document represent a practical starting point, not fixed constraints. The modular architecture is deliberately chosen so that the system can be adapted: additional RF modules beyond the three described here may fit depending on backplane slot count and power budget; mains voltage and power supply selection can be adjusted for local grid standards; battery bank capacity can be scaled from small to very large depending on site autonomy requirements; and RF output power levels can be varied within the measured PA and firmware caps — **3.5 W continuous** is the [repeater-control](https://github.com/Supermagnum/repeater-control) hard maximum per module (see [Section 3](#3-uhf-pa-output-power-limits)). The guiding principle is open standards all the way from DC or AC power input to software: all circuit diagrams, PCB layouts, and enclosure designs are to be produced in **KiCad** and published openly, so that any operator with appropriate soldering equipment, test gear, and RF experience can build, maintain, and service the system without dependency on any vendor or proprietary toolchain.

### Design principles

- All hardware uses open or openly-documented standards (RISC-V ISA, IEC 60297 Eurocard, DIN 41612 / IEC 60603-2)
- All software is free and open source (Linux, GNU Radio ecosystem)
- All schematics, PCB layouts, and enclosure designs produced in KiCad and publicly available
- Pluggable modular architecture — radio modules are field-replaceable
- Single DC bus throughout — no AC/DC inversion on the load side
- Battery backup is zero-switchover (DC UPS topology)
- Power sources: AC mains + optional solar — no generator
- Temperature and battery state monitored in Linux userspace via standard kernel interfaces
- SWR (Standing Wave Ratio) monitored per module and reported via ZeroMQ status messages
- System time disciplined by GNSS (GPS/GLONASS/Galileo/BeiDou) — no internet dependency
- Optional GNSS-disciplined frequency reference for SDR oscillator correction
- IQ data between hardware drivers and signal processing over **ZeroMQ** IPC (see [Section 8.5](#85-zeromq-ipc))

### System architecture

```
Milk-V Megrez (Mini-ITX)
├── ESWIN EIC7700X SoC
│   ├── 4× SiFive P550 CPU cores
│   └── 19.95 TOPS NPU (AI-assisted squelch / interference detection)
├── 32 GB LPDDR5 RAM (soldered)
├── NVMe SSD (M.2 M-Key)
├── PCIe Gen3 ×4 slot
│   └── ECP5-25F PCIe backplane interface card
│       └── DIN 41612 backplane (ribbon cable / header)
│           ├── Slot A — RF module (2 m)
│           ├── Slot B — RF module (70 cm)
│           ├── Slot C — RF module (23 cm)
│           ├── Slot D — spare / expansion
│           └── Slot E — spare / expansion
├── 2× GbE — site LAN + inter-rack / inter-site link (optional fiber via switch or media converter)
├── Wi-Fi 6 / BT — optional wireless management
└── USB — peripheral / debug
```

The **Milk-V Megrez** Mini-ITX host runs Linux and all repeater application software. All backplane signal interfacing (I2S, SPI, I²C, GPIO, PWM) is handled by the **ECP5-25F PCIe interface card** in the Megrez PCIe Gen3 ×4 slot — the Megrez motherboard does not route these signals directly.

---

## 2. Radio Modules

The system supports up to five pluggable radio modules on the backplane. Three bands are defined by default; remaining slots are spare or expansion. Full RFIC, PCB, and backplane detail is in **[docs/RF-modules.md](docs/RF-modules.md)**.

### Module specifications

| Module | Band | Frequency Range | IQ Bandwidth | TX Power | Antenna |
|--------|------|-----------------|--------------|----------|---------|
| 2 metre | VHF | 144–146 MHz (RFIC: 130–175 MHz) | 500 kHz max | ≤ 3.5 W | RP-SMA (front panel) |
| 70 cm | UHF | 432–438 MHz (RFIC: 400–480 MHz) | 500 kHz max | ≤ 3.5 W | RP-SMA (front panel) |
| 23 cm | UHF/SHF | 1240–1258 MHz (RFIC deferred) | 500 kHz max | ≤ 3.5 W | RP-SMA (front panel) |
| Expansion | — | User-defined | — | — | RP-SMA (front panel) |

**Transmit power levels** (per mode on the RF module; FM SET / M17 SET / TETRA SET, or * in SSB): FM and M17 — 0.1, 0.2, 0.5, 1, 2, **3.5 W** (firmware hard max in [repeater-control](https://github.com/Supermagnum/repeater-control); UHF continuous carrier); TETRA — 0.1, 0.2, 0.5, 1, 1.2 W average (ACP −53 to −56 dBc); SSB — 0.2, 0.4, 1, 2, 2.5 W PEP. Measured UHF caps and mode limits: [Section 3](#3-uhf-pa-output-power-limits). Full table: [docs/RF-modules.md](docs/RF-modules.md#transmit-power-levels-by-mode).

Sample rates of 25 / 50 / 100 / 200 / 500 kHz are selectable per module via SPI register. At the maximum 500 kHz IQ bandwidth, the I2S bit clock is about 16 MHz (500 kHz × 2 channels × 16 bits). The RFIC is the I2S master; slot width per reference clock is defined in [spec/i2s-clocking.md](spec/i2s-clocking.md).

### The open RFIC

The 2 m and 70 cm modules use an open RFIC designed on the IHP SG13G2 process. Status, sign-off numbers and open items are in [docs/HANDOFF.md](docs/HANDOFF.md); the RF requirements are in [spec/rf-frontend.md](spec/rf-frontend.md).

- **One chip, both bands:** a single receive/transmit chain covers **130–175 MHz** and **400–480 MHz**, so the same die serves 2 m, 70 cm, VHF/UHF land mobile and PMR446. The band is chosen per module. 23 cm needs a separate chip (deferred).
- **Repeater use:** RX and TX share the antenna through an external cavity duplexer; a full-duplex repeater module uses one RFIC for RX and one for TX. The limits that the Norwegian duplex offsets impose on the chip are in [spec/derived-limits.md](spec/derived-limits.md).
- **Reference clock:** 32 MHz or 36 MHz TCXO. The host picks the clock per channel so that no clock harmonic lands on the channel (32 MHz for 2 m and 70 cm; 36 MHz for PMR446 and near 160, 416 and 448 MHz).
- **TX output:** −5 dBm, the same as the SX1255, so the same external PA (GRF5604) and attenuators (PE4312) can be used on the repeater module and in the LinHT.
- **Receive front end:** the default is the simplest one — step attenuators ahead of the RFIC (system noise figure about 8 dB). A module designer can fit an external LNA instead (about 5 dB); the chip's limits are given for both cases.
- **Calibration on the host:** DC-offset and IQ-imbalance correction are not done on the chip; the host software does them on the IQ stream (planned under `host/gr4/`). This kept the digital area at the 0.34 mm² target.
- **Reset:** active-high, as on the SX1255, with an on-chip power-on reset.
- **Status:** the digital part (Phase 1) is signed off. The analogue part (LNA/mixer, VCO/PLL, ADC/DAC, TX driver) is specified but not yet designed; the open-source phase-noise simulation has been validated for it ([analog/pn-validation/](analog/pn-validation/README.md)). The chip has **not** been submitted for fabrication; it needs review by an RF engineer first.

### Module interface

Each module connects to the backplane via:

- **Backplane connector:** DIN 41612 Type C, 96-pin (Harting or equivalent), 2.54 mm pitch — standard Eurocard backplane interface replacing all former VITA 46 edgecard references
- **IQ data:** **I2S** at up to about 16 MHz bit clock (500 kHz IQ bandwidth maximum) over DIN 41612 signal contacts — well within the connector's signal bandwidth capability; see [ADR 001](docs/adr/001-iq-transport-i2s-zmq.md)
- **Configuration:** SPI at 10 MHz, I²C utility bus, GPIO control signals — all carried on standard DIN 41612 signal contacts
- **Power:** +12 V PA rail via dedicated **har-bus 64** high-current power contacts (6–15 A per slot); logic rails (+3.3 V, +5 V, +1.8 V) on standard 2 A signal contacts
- **Temperature monitoring:** I²C on the shared backplane bus (per-slot sensor readable by the chassis manager and Linux `hwmon`)
- **RF antenna port:** RP-SMA on the module front panel for the antenna connection. IQ data is transported digitally over the DIN 41612 backplane; the RP-SMA is the antenna interface only, not a backplane RF path.
- **Userspace IQ:** The **`ht-module-daemon`** (Rust; specified, see [docs/repo-map.md](docs/repo-map.md)) on the Linux host publishes per-band RX IQ and accepts TX IQ over **ZeroMQ** sockets (see [Section 8.5](#85-zeromq-ipc))

The DIN 41612 architecture is sized for the actual signal requirements of this repeater. Module interconnect is carried on DIN 41612 signal and power contacts; the host connects to the backplane only through the **ECP5-25F PCIe interface card** (see [Section 5](#5-compute-module)). High-speed differential fabric or PCIe on the module backplane itself is not used.

> **Note on analog RF through the backplane:** RF is digitised at each module; analog RF exits only through the front-panel RP-SMA (or optional Type-N) connector. At 130–480 MHz (and 1240–1300 MHz for the deferred 23 cm chip) with up to 500 kHz IQ bandwidth, digital I2S transport over DIN 41612 is the preferred and simpler approach.

### Module PCB design standards

Mandatory layout standards apply to all module PCBs. Full detail is in **[docs/RF-modules.md](docs/RF-modules.md)** Sections 8.3 and 8.5; summary:

- **Via fences:** All RF paths and high-speed data lanes (I2S, SPI) are enclosed by continuous via fences for their full routed length; maximum via spacing 2–3 mm; fences stitch L2 and L5 ground planes at regular intervals; double-row via fence at RF zone perimeter
- **Ground planes:** All ground copper pours on all layers are interconnected via a regular thermal/ground via array (5 mm grid minimum) across the full board area; solid fill only in RF and PA zones — no thermal relief spokes
- **Thermal management:** Ground and power copper pours serve dual RF reference and heatspreading roles; thermal path is PA junction → L1 copper → thermal vias → inner planes → PCB edge → card guide → chassis wall; PA area uses minimum 3×3 high-density via array (0.4 mm drill, 1 mm pitch) beneath the package connecting L1 through L3
- **Shield cans:** Press-fit SMD shield cans (Würth or Laird) over the RF zone on all module variants; via fences complement but do not replace physical shielding
- **Impedance:** 50 Ω microstrip on L1 throughout RF zone; all RF routing rules from the RF Module Hardware Design Specification apply

---

## 3. UHF PA output power limits

Measured UHF PA performance (GRF5604 path) and the operating limits that follow from it. Firmware and operators must respect these caps.

### Background

UHF measurements at Vcc = 5 V (no VHF data yet):

- Saturation: 4.3–4.6 W at 433–435 MHz (datasheet Psat 6 W at the PA pin; ~1.25 dB lost in match/LPF/bridge/connector). 5 W is not reachable.
- Gain at fixed drive: 2.1 W @ 420 MHz, 3.2 W @ 442 MHz, 3.0 W @ 450 MHz → 1.8 dB spread. The match peaks near 442 MHz.
- Thermal sag: −0.7 dB within 5 min of continuous carrier → hot Psat ≈ 3.85 W.
- Harmonics @ 4.4 W: 2nd −72 dBc (≈ −35.6 dBm absolute), 3rd −78 dBc, 5th −80 dBc, the rest < −86 dBc.
- TETRA: ACP −53 to −56 dBc from 0.1 to 1.2 W avg. It does not change with power, so the PA is not compressing at 1.2 W.
- SSB: clean up to 2.5 W PEP.
- At Vcc = 3.6 V, Psat halves (−3 dB). All limits below scale with it.

### Limits

Constant-envelope modes: 3.5 W continuous, 4.0 W for short bursts.

| Mode | Max |
|------|----:|
| NBFM, WBFM | 3.5 W |
| AX.25 (1200 AFSK / 9600 G3RUH) | 3.5 W |
| 2FSK, 4FSK, 8FSK, GMSK | 3.5 W |
| POCSAG | 3.5 W |
| D-STAR | 3.5 W |
| YSF, dPMR, NXDN | 3.5 W |
| M17 | 3.5 W |
| CPM-4FSK, P25 Phase 1 C4FM | 3.5 W |
| SOQPSK-TG | 3.5 W |
| FreeDV 2400A/B, 800XA | 3.5 W |

Linear modes: peak ≤ 2.5 W PEP (34 dBm). Average = 34 dBm − PAPR.

| Mode | PAPR | Max average |
|------|------|------------:|
| SSB | — | 2.5 W PEP |
| AM | PEP = 4 × carrier | 0.6 W carrier |
| TETRA (π/4-DQPSK) | 3.5–4 dB | 1.0–1.2 W |
| P25 Phase 2 outbound (H-DQPSK) | 3.5–4 dB | 1.0 W |
| QPSK, RRC α = 0.35 | 3.5–4 dB | 1.0 W |
| BPSK, RRC | 4–5 dB | 0.8 W |
| FreeDV OFDM (700D/E, 1600) | ~6 dB clipped | 0.6 W |

---

## 4. Backplane Architecture

<img src="docs/img/backplane-4hp.png" alt="3U 4 HP backplane, front view" width="100%">

Front view of the routed 4 HP 3U backplane: Phoenix power inlet and rail LEDs, Lattice ECP5 / OCuLink PCIe, four DIN 41612 Type C slots.

<img src="docs/img/backplane-4hp-perspective.png" alt="3U 4 HP backplane, perspective" width="100%">

Perspective view of the same board. KiCad: `PCB/sdr-repeater/backplane-3U/`. Gerbers: [PCB/sdr-repeater/backplane-3U/gerbers/](PCB/sdr-repeater/backplane-3U/gerbers/).

### Standard: 3U Eurocard (IEC 60297)

The backplane uses a **3U Eurocard** modular architecture with **DIN 41612** connectors. Module slots **A–E** accept 100 × 160 mm PCBs per IEC 60297. Chassis and card guides are standard 3U Eurocard rack hardware (Schroff, Elma, Pico, or equivalent) — widely available and significantly cheaper than VPX chassis hardware.

Key characteristics:

- **Form factor:** 3U Eurocard (100 mm × 160 mm module PCB)
- **Module slots:** A–E — five pluggable radio module slots
- **Signal connector:** DIN 41612 Type C, 96-pin (Harting or equivalent), 2.54 mm pitch, 2 A per signal contact, gold over nickel mating surface
- **Power connector:** Harting har-bus 64 hybrid power contacts, 5.08 mm pitch, 6–15 A per contact for the +12 V PA rail; logic rails (+3.3 V, +5 V, +1.8 V) carried on standard signal contacts
- **Interconnect:** I2S (up to about 16 MHz bit clock), SPI (10 MHz), I²C utility bus, GPIO — all on DIN 41612 signal contacts, driven by the ECP5 interface card; **internal to one rack unit only** (see [Inter-rack and inter-site communication](#inter-rack-and-inter-site-communication))
- **Power distribution:** External PSU (Mean Well DRC series or equivalent) feeds a 24 V DC bus; backplane distributes +12 V PA (har-bus), +5 V, +3.3 V, and +1.8 V per slot
- **KiCad:** Project `PCB/sdr-repeater/backplane-3U/` (board `4-HP-backplane.kicad_pcb`). Standard library includes DIN 41612 footprints; the OCuLink host connector uses a project footprint.

### Routed PCB

The backplane layout is complete. Engineering / Digi-Key BOM: [docs/bom.md](docs/bom.md) (`bom-backplane-*.csv`). Fabrication gerbers, drills, and pick-and-place: [PCB/sdr-repeater/backplane-3U/gerbers/](PCB/sdr-repeater/backplane-3U/gerbers/).

### Backplane signal summary

**Serial buses (shared across all modules):**

- **SPI** — CLK, MOSI, MISO, plus individual CS lines per module (RFIC and SWR ADC)
- **I²C** — SCL, SDA (shared utility bus — temperature sensors, EEPROMs, ADS1015 ADC variant)

**Per-module I2S (one set per slot):**

- BCLK, LRCLK, DOUT, DIN — four lines per module, 20 lines total across five slots

**Per-module GPIO (one set per slot):**

- PTT, TR_SW, PA_EN, ATT_LE, RFIC_RESET_N — control outputs from ECP5 interface card
- RF_ATT_DATA, RF_ATT_CLK, RF_ATT_LE1, RF_ATT_LE2 — serial control of on-module PE4312 attenuators **U6** and **U7** (DATA/CLK shared; LE1→U6, LE2→U7)
- RFIC_IRQ_N, MOD_PRESENT, MOD_ID0, MOD_ID1 — status inputs to ECP5 interface card
- VCTCXO_TUNE — analog 0–1.8 V per module
- PPS_REF — optional 1PPS reference
- ANT_SW — VHF/UHF band-path select on dual-band modules (high = VHF, low = UHF); unused on fixed-band modules — see [docs/RF-modules.md](docs/RF-modules.md) Section 7.3
- Remaining unconnected J2 pins are **reserved for future modules** (do not ground or reassign on the backplane) — full map in [docs/RF-modules.md](docs/RF-modules.md) §9.5

**Power rails:**

- +12 V PA (high current, 6 A per slot)
- +5 V, +3.3 V, +1.8 V
- GND (multiple pins)

Rough total: well within the 96-pin DIN 41612 Type C budget; many columns are deliberately left free for future module control lines.

### Recommended chassis

Standard 3U Eurocard subracks from **Schroff**, **Elma**, **Pico**, or equivalent vendors, with card guides and a custom or off-the-shelf DIN 41612 backplane. These are widely stocked by industrial distributors at substantially lower cost than OpenVPX/VPX enclosures.

### Backplane interconnect summary

| Signal class | Transport | Detail |
|--------------|-----------|--------|
| IQ data | I2S over DIN 41612 | Up to about 16 MHz bit clock (500 kHz IQ × 2 channels × 16 bits) |
| Configuration | SPI @ 10 MHz | Shared bus, per-module chip select |
| Management | I²C @ 100 kHz | Temperature sensor, EEPROM, optional SWR ADC |
| Control | GPIO | PTT, T/R switch, PA enable, attenuator |
| Power (PA) | har-bus 64 contacts | +12 V, 6–15 A per slot |
| Power (logic) | DIN 41612 signal contacts | +3.3 V, +5 V, +1.8 V at 2 A per contact |

### Open hardware and connector sourcing

- DIN 41612 connectors conform to **IEC 60603-2** — a mature, widely sourced open standard with no licensing encumbrances
- **KiCad** standard libraries include DIN 41612 footprints; no proprietary or custom footprints are required for the backplane interface
- Compatible parts are available from Harting, TE Connectivity, Molex, Amphenol, and many other manufacturers — no single-source dependency

### Backplane standards reference

| Standard | Role |
|----------|------|
| IEC 60297 | 3U Eurocard mechanical dimensions and rack practice |
| DIN 41612 / IEC 60603-2 | 96-pin Type C backplane signal connector |
| DIN 41612 har-bus 64 | Hybrid high-current power contacts (+12 V PA rail) |

---

## 5. Compute Module

### Host board: Milk-V Megrez (Mini-ITX)

The main compute platform is the **Milk-V Megrez** Mini-ITX motherboard (170 × 170 mm), based on the **ESWIN EIC7700X** SoC. The Megrez provides PCIe, NVMe, dual GbE, Wi-Fi, and a 19.95 TOPS on-chip NPU suitable for AI-assisted squelch and signal classification at the repeater site without cloud dependency. Like other Mini-ITX RISC-V boards in this class, it does **not** expose I2S/SAI peripherals on standard external headers. All module backplane signalling is handled by the ECP5 PCIe interface card described below.

#### Processor and board specifications

| Parameter | Value |
|-----------|-------|
| SoC | ESWIN EIC7700X |
| CPU | 4× SiFive P550 cores, up to 1.8 GHz, RV64GCH, 13-stage out-of-order triple-issue pipeline |
| AI / NPU | 19.95 TOPS INT8 — on-chip neural processing unit; available for AI-assisted squelch, interference detection, and signal classification directly on the repeater without cloud dependency |
| GPU | Imagination AXM-8-256; OpenGL ES 3.2, OpenCL 1.2/2.1, Vulkan 1.2 |
| RAM | 16 GB or 32 GB LPDDR5-6400 — soldered, not user-upgradeable; **32 GB variant specified for production builds** |
| Storage | M.2 M-Key NVMe (PCIe 2.0 ×2); eMMC connector; microSD slot |
| PCIe | 1× PCIe Gen3 ×4 slot (tested with AMD Radeon RX 7900 XTX; adequate for ECP5-25F backplane interface card) |
| Networking | 2× GbE RJ45; onboard Wi-Fi and Bluetooth |
| USB | Multiple USB 3.0 and USB 2.0 ports |
| Power | ATX 24-pin or DC 12 V input |
| Form factor | Mini-ITX, 170 × 170 mm |
| OS | Debian 13 (trixie) preferred for [repeater-control](https://github.com/Supermagnum/repeater-control); Ubuntu/Fedora also usable on Megrez; mainline EIC7700X support in progress |
| Price | $199 (16 GB) / $269 (32 GB) |

The EIC7700X, like the UR-DP1000 on the Milk-V Titan, does not expose I2S/SAI on accessible headers. **All backplane signal interfacing remains via the ECP5-25F PCIe interface card.** The PCIe Gen3 ×4 slot provides far more bandwidth than the ECP5 IQ data rate requires — the interface is not a bottleneck.

### ECP5-25F PCIe backplane interface card

A custom PCIe card plugs into the Megrez PCIe Gen3 ×4 slot and provides all backplane signal interfacing between the Linux host and the DIN 41612 module backplane.

| Parameter | Value |
|-----------|-------|
| FPGA | Lattice ECP5-25F (~$15–25 in singles); open source toolchain — Yosys, nextpnr, Project Trellis |
| Host interface (primary) | PCIe Gen1 ×1 hard IP in ECP5 — plugs into Megrez PCIe Gen3 ×4 slot; ×1 card is electrically compatible |
| Host interface (fallback/debug) | USB 2.0 high-speed via LUNA gateware framework and external USB3343 PHY (~$2); connects to Megrez USB port; fully open source stack |
| Backplane connector | Ribbon cable or direct header to DIN 41612 backplane |
| Power | From PCIe slot (3.3 V and 12 V available on PCIe connector) |
| Gateware license | Apache 2.0 / open hardware, consistent with project licensing |
| Toolchain | Fully open source — no proprietary tools required |

**Backplane signals handled by ECP5 fabric:**

- **I2S × 5** (one per module slot) — BCLK, LRCLK, DOUT, DIN per slot
- **SPI** — CLK, MOSI, MISO, CS lines per module (RFIC and SWR ADC)
- **I²C** — SCL, SDA utility bus
- **GPIO** — PTT, TR_SW, PA_EN, ATT_LE, RFIC_RESET_N, RF_ATT_DATA/CLK/LE1/LE2, IRQ, MOD_PRESENT, MOD_ID per slot (plus reserved pins for future modules)
- **PWM** — VCTCXO_TUNE analog output (PWM + RC filter on module PCB) per slot

The ECP5-25F is chosen for cost, open toolchain, proven PCIe hard IP, and widespread use in open SDR and open hardware projects. PCIe Gen1 ×1 provides ~250 MB/s — five modules at 1 MHz IQ, 16-bit stereo is less than 2.5 MB/s total, so the interface is massively over-provisioned relative to actual data rate, which is intentional for low-risk implementation.

The Linux driver stack reads IQ samples from the ECP5 card over PCIe (or USB in debug mode) and feeds **`ht-module-daemon`**, which publishes ZeroMQ IQ streams to GNU Radio and other consumers (see [Section 8.5](#85-zeromq-ipc)).

### Computational overhead estimate

> **Note:** The figures below assume 1 MHz IQ per slot, twice the RFIC's 500 kHz maximum, and are therefore conservative upper bounds.

The following estimates cover **5-slot operation** with frame signing and optional encryption on the Milk-V Megrez (ESWIN EIC7700X, 4× SiFive P550 @ 1.8 GHz, 19.95 TOPS NPU).

#### IQ data throughput

- Per slot at 1 MHz IQ bandwidth: **32 Mbps** (1 MHz × 2 channels × 16 bits)
- 5 slots aggregate: **160 Mbps = 20 MB/s** total IQ throughput into the host via ECP5 PCIe interface card

#### GNU Radio / signal processing (CPU cores)

- Cross-band repeat path per slot (demodulate + re-encode): approximately **50–100 MFLOPS** on a modern RISC-V core
- 5 simultaneous slots: **~250–500 MFLOPS** total
- SiFive P550 at 1.8 GHz, triple-issue out-of-order: approximately **3–5 GFLOPS** sustained on general DSP workloads
- 4 cores total available: **~12–20 GFLOPS** aggregate capacity
- **Estimated CPU load for IQ processing:** well under 2 cores for all 5 slots

#### NPU — AI-assisted processing

- The EIC7700X **19.95 TOPS NPU** is available for signal classification, interference detection, and AI-assisted squelch entirely independently of the CPU cores
- NPU load for 5-slot monitoring at 1 MHz IQ bandwidth: **low** — the NPU is designed for INT8 neural network inference; signal classification models for amateur radio are small (well under 1M parameters) and run at a fraction of NPU capacity
- NPU and CPU operate concurrently — AI inference does not compete with GNU Radio processing for CPU resources
- **Estimated NPU utilisation** for signal classification across 5 slots: **less than 10% of 19.95 TOPS**

#### ZeroMQ IPC

- Sub-millisecond latency at localhost; negligible CPU at 20 MB/s aggregate
- **Estimated CPU load:** less than 0.5 core

#### Frame signing (Ed25519, mandatory)

- Ed25519 on RV64GCH RISC-V software (OpenSSL 3.x): **~50,000–100,000 signatures/second** per core
- At typical ZMQ frame rates (one frame per 10 ms per slot at 1 MHz IQ), signing cost is microseconds per frame
- **Estimated CPU load:** less than 0.1 core across all 5 slots

#### Optional encryption (AES-256-GCM)

- EIC7700X implements the RISC-V **Zkn** scalar cryptography extension (part of RVA22 / RV64GCH); OpenSSL on Linux uses Zkn instructions automatically for AES and SHA acceleration
- Software AES-256-GCM throughput on RV64GCH with Zkn: approximately **400–600 MB/s** per core
- 5 slots at 20 MB/s total IQ: well under 5% of one core for encryption
- **Estimated CPU load:** less than 0.5 core

#### Aggregate estimate — 5 slots, signing enabled, encryption enabled, AI classification enabled

| Task | Estimated load |
|------|----------------|
| IQ processing — GNU Radio, 5 slots | ~1–2 CPU cores |
| ZeroMQ IPC | < 0.5 CPU core |
| Ed25519 frame signing | < 0.1 CPU core |
| AES-256-GCM encryption (optional) | < 0.5 CPU core |
| ht-module-daemon, SWR monitoring, housekeeping | < 0.5 CPU core |
| AI signal classification / squelch (5 slots) | < 10% of 19.95 TOPS NPU |
| **Total CPU** | **~2–3 cores of 4** |
| **Total NPU** | **< 10% of 19.95 TOPS** |

The SiFive P550's 4 cores leave approximately **1–2 cores free** at full 5-slot operation with all security features and AI classification enabled. This headroom accommodates logging, remote SSH access, web management, and modest additional processing. Builds requiring more CPU headroom should consider the **K3 Pico-ITX** (8 cores, 60 TOPS) or **DC-ROMA** (8 cores, 50 TOPS) as compute platforms.

> **Note on Megrez RAM:** The **32 GB LPDDR5** variant is strongly recommended for production builds. At 5-slot operation with GNU Radio flowgraphs, ZMQ ring buffers, AI model loading, and OS overhead, 16 GB is workable but leaves little margin for logging or future expansion. 32 GB is comfortable.

### Compute board comparison

The following boards were seriously evaluated for the repeater host role:

| Board | SoC | CPU | AI / NPU | PCIe slot | RAM | Price | Form factor | Status |
|-------|-----|-----|----------|-----------|-----|-------|-------------|--------|
| Milk-V Megrez | ESWIN EIC7700X | 4× SiFive P550 @ 1.8 GHz | 19.95 TOPS | Gen3 ×4 | 16–32 GB LPDDR5 soldered | $199–$269 | Mini-ITX | **Primary — selected** |
| SpacemiT K3 Pico-ITX | SpacemiT K3 | 8× X100 @ 2.4 GHz | 60 TOPS | Gen3 ×4 (M.2) | Up to 32 GB LPDDR5 | $299–$399 | Pico-ITX Plus | Secondary — preferred if I2S access confirmed |
| Milk-V Titan | UltraRISC UR-DP1000 | 8× UR-CP100 @ 2.0 GHz | None | Gen4 ×16 | Up to 64 GB DDR4 ECC DIMM | $329 | Mini-ITX | Alternative — highest CPU performance; no NPU |
| DeepComputing DC-ROMA | ESWIN EIC7702X | 8× SiFive P550 @ 2.0 GHz | 50 TOPS | Framework mainboard | 32–64 GB LPDDR5 | $349 | Framework / Cooler Master | Noted — strongest NPU; non-standard chassis |

**Notes:**

- The **K3 Pico-ITX** remains the preferred secondary platform due to its 60 TOPS NPU and native I2S/SAI peripherals which could eliminate the need for the ECP5 PCIe interface card entirely. It is listed as secondary rather than primary because the SAI pin accessibility on the Pico-ITX board has not yet been confirmed from publicly available hardware documentation as of June 2026. If SpacemiT or Sipeed publish a full pinout confirming SAI is accessible on the RTI FPC connector, the K3 Pico-ITX should be re-evaluated as primary.
- The **Milk-V Titan** is retained as an alternative for builds prioritising raw CPU performance, ECC memory, and PCIe Gen4 bandwidth over NPU capability. It has no AI cores and is not recommended for builds where on-device signal classification is desired.
- The **DC-ROMA** is noted for completeness. Its Framework laptop chassis form factor is incompatible with a rack-mounted repeater enclosure without significant mechanical adaptation.
- All K3 Pico-ITX board variants (SpacemiT/Sipeed K3 Pico-ITX, Milk-V Jupiter 2, Banana Pi BPI-SM10) share the same SoC and are software-compatible with each other.

---

## 6. Storage

### Configuration: NVMe SSD on onboard M.2

The Megrez provides an **M.2 M-Key NVMe** slot (PCIe 2.0 ×2), plus eMMC and microSD connectors. A 240 GB or larger NVMe SSD is the primary system drive. Specify the **32 GB RAM** Megrez variant for production builds (see [Section 5](#5-compute-module)).

For sites requiring drive redundancy, options include:

- Scheduled backup to a USB-attached SSD or network storage
- microSD or eMMC as a secondary boot/recovery medium

Sustained NVMe throughput on PCIe 2.0 ×2 far exceeds any GNU Radio or repeater workload.

#### Optional RAID setup (two-drive configuration)

If a second NVMe drive is added (for example via USB enclosure or future PCIe storage adapter), Linux software RAID 1 remains supported:

```bash
mdadm --create /dev/md0 --level=1 --raid-devices=2 /dev/nvme0n1 /dev/nvme1n1
```

The kernel `mdadm` RAID 1 array appears as `/dev/md0` and is treated as a single block device. Status is readable via:

```bash
cat /proc/mdstat
mdadm --detail /dev/md0
```

Systemd monitors the array and alerts on drive failure.

---

## 7. GNSS Timing and Frequency Reference

A multi-constellation GNSS receiver serves two distinct roles in this system:

1. **System time discipline** — provides accurate UTC time at the repeater site without any internet connectivity, making the system fully self-contained for timekeeping
2. **Optional SDR frequency reference** — the GNSS 1PPS signal and/or 10 MHz output can discipline the SDR module local oscillators, correcting crystal frequency errors for accurate on-frequency operation

### 7.1 Why GNSS matters for a remote repeater

Remote repeater sites frequently have no reliable internet connection. NTP requires network access; GNSS does not. The system becomes a Stratum 1 time source using satellite signals directly, which is also important for time-stamped logging, digital mode operation (FT8 requires time accuracy to within 1 second), and any future network time serving to linked nodes.

The four supported constellations — GPS (USA), GLONASS (Russia), Galileo (Europe), BeiDou (China) — provide redundancy. At any location in the world, multiple constellations are simultaneously visible, so the receiver maintains lock even if one system has degraded availability.

### 7.2 Recommended GNSS receiver: two-tier selection

#### Tier 1 — Standard timing: u-blox NEO-M9N

The **u-blox NEO-M9N** is a 92-channel GNSS receiver supporting concurrent reception of GPS, GLONASS, Galileo, and BeiDou. It connects via USB, UART, I²C, or SPI, outputs standard NMEA sentences and u-blox UBX binary protocol, and provides a 1PPS (pulse-per-second) output pin.

| Parameter | Value |
|-----------|-------|
| Constellations | GPS, GLONASS, Galileo, BeiDou (concurrent) |
| Channels | 92 |
| Position accuracy | ~1.5 m CEP |
| Timing accuracy (1PPS) | ~30 ns RMS (surveyed/stationary mode) |
| Interfaces | USB, UART, I²C (address 0x42), SPI |
| PPS output | Yes — GPIO pin, configurable pulse width |
| Cold start TTFF | ~24 s |
| Hot start TTFF | ~2 s (battery-backed RTC) |
| Power | ~25 mA @ 3.3 V |
| Form factor | 12.2 × 16.0 mm module; breakout boards available (SparkFun, others) |

This is the practical choice for most deployments. It gives millisecond-class system time and tens-of-nanoseconds 1PPS accuracy in stationary mode — more than sufficient for NTP Stratum 1 service, FT8, APRS, and repeater logging.

#### Tier 2 — High-precision timing: u-blox ZED-F9T

The **u-blox ZED-F9T** is a multi-band (L1/L2/E5b) dedicated timing receiver supporting all four constellations. It is specifically designed for nanosecond-level time transfer and frequency discipline applications.

| Parameter | Value |
|-----------|-------|
| Constellations | GPS, GLONASS, Galileo, BeiDou (concurrent, multi-band) |
| Timing accuracy (1PPS) | 5 ns RMS (stationary, surveyed) |
| Interfaces | USB-C, UART, I²C, SPI |
| PPS outputs | 2 × dedicated SMA timing outputs |
| Multi-band | L1 + L2 + E5b — better ionospheric correction |
| Form factor | SparkFun ZED-F9T breakout with USB-C and dual SMA connectors |

The ZED-F9T is the right choice if SDR module oscillator discipline is a primary goal, or if the system will serve as a precision time reference for a network of nodes. Its 5 ns 1PPS accuracy is overkill for NTP but ideal for GNSS-disciplined oscillator (GPSDO) applications.

### 7.3 Antenna

Both receivers require an active GNSS antenna with a clear view of the sky. For a fixed repeater site, a roof- or mast-mounted **L1/L2 multi-band active patch antenna** with an SMA or TNC connector and LNA is appropriate. Cable runs up to ~10 m with RG-58 or LMR-195 are typical; longer runs require LMR-400 or an inline amplifier.

For the ZED-F9T with multi-band reception, a dual-band (L1 + L2) active antenna is required (e.g. u-blox ANN-MB series or equivalent).

### 7.4 Linux integration: gpsd + chrony

The standard Linux GNSS timekeeping stack is `gpsd` + `chrony`. This is well-established, mainline, and works with all u-blox receivers out of the box.

#### Software stack

```
GNSS receiver (USB or UART)
        │
        ▼
   gpsd daemon
   (parses NMEA/UBX, extracts time, exposes via shared memory)
        │
        ├──► /dev/pps0  (kernel PPS device from 1PPS GPIO)
        │
        ▼
   chrony
   (combines NMEA time from SHM + precise PPS edge)
        │
        ▼
   Linux system clock  (disciplined to GNSS UTC)
        │
        ▼
   NTP server (optional — serves time to local network)
```

#### chrony configuration for GNSS + PPS

```
# /etc/chrony/chrony.conf

# GPS NMEA via gpsd shared memory (coarse time — millisecond class)
refclock SHM 0 refid GPS offset 0.0 delay 0.2

# PPS pulse from GNSS receiver GPIO via kernel pps device (precise edge)
refclock PPS /dev/pps0 lock GPS refid PPS offset 0.0

# Allow local network to query this as NTP server
allow 192.168.0.0/16

# Step the clock if offset > 1 s on first three updates, then slew only
makestep 1 3
```

With a good antenna and stationary mode enabled on the receiver, chrony achieves PPS jitter below 400 ns and frequency stability below 200 ppb — qualifying the system as a Stratum 1 NTP server for the local network or linked repeater nodes.

#### gpsd setup

```bash
# Install
apt install gpsd gpsd-clients chrony

# Configure /etc/default/gpsd
DEVICES="/dev/ttyACM0"       # USB CDC ACM for u-blox USB
GPSD_OPTIONS="-n"            # No-wait — start without client
START_DAEMON="true"

# Enable PPS discipline (1PPS wired to GPIO — ECP5 card or USB GPIO adapter)
# Platform-specific device tree or pps-gpio overlay as required
```

#### Verifying GNSS lock and time quality

```bash
cgps              # Live satellite view and position
chronyc sources   # Show time sources and offsets
chronyc tracking  # System clock status vs reference
```

### 7.5 Optional: SDR frequency discipline

At VHF/UHF frequencies, the crystal oscillators in SDR modules introduce frequency errors. A typical TCXO has ±1–2 ppm error, translating to ±144 Hz at 144 MHz and ±432 Hz at 432 MHz — noticeable on narrow digital modes and problematic for precise frequency coordination between linked repeater sites.

Two approaches are available for GNSS-based frequency correction:

#### Approach A — Software correction via measured offset (recommended)

GNU Radio and SDRangel both support runtime frequency correction via a PPM offset parameter. The procedure is:

1. Receive a known-frequency reference signal (e.g. a beacon, WSPR transmission, or the GNSS receiver's own 1 Hz signal)
2. Measure the observed frequency error in GNU Radio's spectrum
3. Enter the PPM correction value into the SDR source block or SDRangel's device settings
4. The software applies the correction digitally at all times

This requires no hardware modification and is fully adequate for amateur radio repeater use.

#### Approach B — Hardware 10 MHz reference injection (advanced)

Some SDR modules (LimeSDR, USRP, PlutoSDR with modification) accept an external 10 MHz reference clock input. The GNSS receiver's 10 MHz output (where available, e.g. ZED-F9T with GPSDO option, or a standalone GPSDO unit) locks the SDR's internal PLL directly, providing true hardware frequency discipline at the parts-per-billion level.

This approach requires:

- A GNSS receiver or GPSDO with a stable 10 MHz CMOS/sinewave output
- SDR module hardware that accepts an external 10 MHz reference
- A short coaxial connection between the reference output and the SDR reference input

For most repeater deployments, Approach A (software PPM correction) is sufficient and simpler. Approach B is worth implementing if the system will be used for weak-signal work, EME, or precise frequency standard duties.

> **Note — open RFIC modules:** the open RFIC takes a **32 MHz or 36 MHz** reference, not 10 MHz, so a GNSS 10 MHz output cannot be connected to it directly. How the RFIC modules are disciplined (VCTCXO_TUNE, a synthesised reference, or correction in the PLL frequency word) is not decided yet.

### 7.6 GNSS receiver comparison summary

| | NEO-M9N | ZED-F9T |
|--|---------|---------|
| Constellations | GPS, GLONASS, Galileo, BeiDou | GPS, GLONASS, Galileo, BeiDou |
| Bands | L1 only | L1 + L2 + E5b |
| 1PPS accuracy | ~30 ns RMS | ~5 ns RMS |
| Interfaces | USB, UART, I²C, SPI | USB-C, UART, I²C, SPI |
| PPS outputs | 1 × GPIO | 2 × SMA |
| Linux support | gpsd (plug-and-play) | gpsd (plug-and-play) |
| Use case | NTP Stratum 1, time sync, software PPM | Precision timing, hardware GPSDO |
| Approx. cost (breakout) | ~$25–$50 | ~$150–$200 |

**Recommendation:** NEO-M9N is fine for development and many sites. Prefer a timing-class receiver (ZED-F9T or equivalent) when the site will advertise NTP/NTS to peers or needs tight RF discipline — matching [repeater-control](https://github.com/Supermagnum/repeater-control) guidance.

---

## 8. Software Stack

**All host software, plugins, simulation, and FPGA attenuator firmware for this design live in [Supermagnum/repeater-control](https://github.com/Supermagnum/repeater-control).** This repository (SDR-repeater) is the mechanical and electrical design (backplane, modules, pinout). Where older notes below mention alternative frontends or ZMQ wire formats, treat **repeater-control** as the control-plane and gateware source of truth.

### 8.1 Operating system and host

Supported install and CI base for the control stack is **Debian 13 (trixie)** — see [repeater-control `docs/debian-setup.md`](https://github.com/Supermagnum/repeater-control/blob/main/docs/debian-setup.md). The intended site computer remains the **Milk-V Megrez** (ESWIN EIC7700X, RV64GCH). Mainline Linux support for the EIC7700X is still in progress; use a vendor or distribution image until then. Dual **GbE** and onboard **Wi-Fi 6 / Bluetooth** cover site networking and optional wireless management. The `repeater-control` workspace also checks **riscv64** (`riscv64gc-unknown-linux-gnu`) in CI.

### 8.2 repeater-control

Repository: **[https://github.com/Supermagnum/repeater-control](https://github.com/Supermagnum/repeater-control)** (GPL-3.0-or-later).

Rust control core with plugins, Debian trixie simulation (no RF hardware required), GNU Radio flowgraph helpers, and Lattice ECP5 attenuator gateware for the 3U backplane described in this repo.

| Path | Role |
|------|------|
| `crates/core` | Engine, safety, sessions, plugin API, socket protocol |
| `crates/cli` | `repeater-control` daemon and client (`cargo` package `repeater-cli`) |
| `crates/sim` | Simulation harness and integration tests |
| `plugins/gnss`, `plugins/timeserver` | GNSS (gpsd) and chrony NTS/NTP time sources |
| `plugins/battery` | Mean Well **DRS-240-24** Modbus telemetry into SafetyMonitor |
| `plugins/gnuradio` | Flowgraph load/run and ZMQ relay helpers |
| `plugins/fpga` | RF attenuator control via Unix-socket bridge |
| `fpga/` | Attenuator RTL, Verilator bridge, Yosys/nextpnr build |
| `config/` | Default `config.toml` and `fpga_pins.toml` |
| `tests/flowgraphs/` | NFM / M17 test `.grc` files (ZMQ I/O) |

**Signal processing:** Debian ships **GNU Radio 3.10.x** (trixie, currently 3.10.12). Flowgraphs use that ABI. **[gr-m17](https://github.com/M17-Project/gr-m17)** must be built from branch **`main`** (GNU Radio 3.10); do not use the `3.8` branch. Test graphs and Docker/CI clone gr-m17 with `--branch main --recurse-submodules`. Supported Supermagnum OOTs (install via [`scripts/install-gr-oots.sh`](https://github.com/Supermagnum/repeater-control/blob/main/scripts/install-gr-oots.sh)): [gr-nacl](https://github.com/Supermagnum/gr-nacl), [gr-linux-crypto](https://github.com/Supermagnum/gr-linux-crypto), [gr-openssl](https://github.com/Supermagnum/gr-openssl), [gr-opus](https://github.com/Supermagnum/gr-opus), [gr-qradiolink](https://github.com/Supermagnum/gr-qradiolink), [gr-rake](https://github.com/Supermagnum/gr-rake). GNU Radio remains the DSP path for IQ ingest, filtering, demodulation, repeater logic, and re-modulation; operators who prefer a GUI frontend can still use the applications in [Section 8.3](#83-user-friendly-frontends-gnu-radio-based-or-gnu-radio-compatible).

**Safety (defaults in `config/config.toml`):** max RF power **3.5 W** per module (`MAX_POWER_W` in core); PA alarm at **45 °C**, TX shutdown at **50 °C**; after shutdown, TX stays off until admin `module <n> reset-tx`; time-source fallback GNSS → remote GNSS → timeserver; two modules cannot share the same TX frequency. `[modules] max` defaults to **2** (simulation); raise it for a 4-slot deployment that matches FPGA LE mapping. Threshold behaviour: [repeater-control `docs/thresholds.md`](https://github.com/Supermagnum/repeater-control/blob/main/docs/thresholds.md).

**FPGA gateware:** targets **LFE5UM-25F-6BG381** (schematic **U5**). Minimal bitstream drives `RF_ATT_DATA` / `RF_ATT_CLK` / `RF_ATT_LE1`…`LE8` (module 1→LE1/LE2 … module 4→LE7/LE8). Pin map: [`config/fpga_pins.toml`](https://github.com/Supermagnum/repeater-control/blob/main/config/fpga_pins.toml), constraints [`fpga/backplane.lpf`](https://github.com/Supermagnum/repeater-control/blob/main/fpga/backplane.lpf), programming notes [`docs/fpga-programming.md`](https://github.com/Supermagnum/repeater-control/blob/main/docs/fpga-programming.md). Build: `make -C fpga selftest` (Verilator), `make -C fpga bit` (yosys → nextpnr-ecp5 `--um-25k` → ecppack).

**Quick start (from the repeater-control tree):**

```bash
cargo test --workspace
cargo run -p repeater-cli -- --help
./scripts/run-docker-sim.sh   # full Debian trixie sim + FPGA selftest + docs/test-results.md
```

Further reading in that repo: [configuration.md](https://github.com/Supermagnum/repeater-control/blob/main/docs/configuration.md), [plugins.md](https://github.com/Supermagnum/repeater-control/blob/main/docs/plugins.md), [simulation.md](https://github.com/Supermagnum/repeater-control/blob/main/docs/simulation.md), [test-results.md](https://github.com/Supermagnum/repeater-control/blob/main/docs/test-results.md).

Optional automatic mode routing still uses **[gr-ident](https://github.com/Supermagnum/gr-ident)** — see [Section 8.4](#84-gr-ident--radio-mode-identification). IQ and control IPC use **[ZeroMQ](https://zeromq.org/)** — see [Section 8.5](#85-zeromq-ipc).

---

### 8.3 User-friendly frontends (GNU Radio-based or GNU Radio-compatible)

These applications sit on top of GNU Radio or share its ecosystem, offering conventional point-and-click interfaces instead of flowgraph programming.

#### GQRX

GQRX is a software-defined radio receiver built on top of GNU Radio and the Qt graphical toolkit. It provides a simple, familiar receiver interface — waterfall display, tuning dial, demodulator selector, audio output, bookmark manager, and TCP remote control. It is the most widely used GNU Radio-based frontend on Linux, reliable and lightweight. It does not support transmit.

- **Best for:** Monitoring, receive-only operations, scripting via its TCP control interface
- **Limitations:** No digital voice decoding built in; no transmit; limited plugin ecosystem

#### SDRangel (upstream fork base)

**Upstream for application forks:** [f4exb/sdrangel](https://github.com/f4exb/sdrangel) on GitHub. Among the maintained Linux SDR frontends compared here, it is the preferred base because it supports real **TX and RX** (including concurrent RX and TX on separate devices), ships a large built-in digital-mode suite, and is actively maintained (GPL-3.0).

SDRangel is a Qt5/OpenGL SDR frontend. It includes decoders and channel plugins for DMR, D-Star, NXDN, YSF, FT8, APRS, AIS, ADS-B, M17 (`modemm17`), and others. For a headless repeater site, the **server** build (`sdrsrv` / `appsrv`) plus the REST API (and optional [SDRangelcli](https://github.com/f4exb/sdrangelcli) web UI) fits better than the desktop GUI alone. Custom work for this project is expected as **device/sample-source plugins** (for example IQ from [ZeroMQ](#85-zeromq-ipc) via `ht-module-daemon`) and repeater-oriented channel presets, not a greenfield TX/RX application.

- **Best for:** Repeater TX/RX, digital voice, multi-mode monitoring, headless remote control
- **Limitations:** Steep learning curve; resource-intensive on lower-end hardware; no native ZMQ IQ path until a plugin or bridge is added
- **RISC-V status:** Confirmed running on Banana Pi BPI-F3 (SpacemiT K1, RISC-V)

#### QRadioLink and gr-qradiolink

QRadioLink is a multimode SDR transceiver application built directly on top of GNU Radio, specifically designed for Linux and repeater/VOIP bridging use cases. It supports radio-over-IP (ROIP) bridging using Internet protocols, making it useful for linking the repeater to EchoLink, AllStar, or similar networks. It supports analog and digital modes and uses a Qt5 UI.

**[gr-qradiolink](https://github.com/Supermagnum/gr-qradiolink)** is a companion GNU Radio out-of-tree (OOT) module that extracts the QRadioLink signal processing blocks into reusable GNU Radio components, making the full QRadioLink modulation and digital voice suite available in any GNU Radio flowgraph — including this repeater system — independently of the QRadioLink application itself.

The module provides a comprehensive set of validated blocks covering:

**Modulation/demodulation:** 2FSK, 4FSK, 8FSK, CPM-4FSK, GMSK, BPSK, QPSK, SOQPSK, AM, SSB (USB/LSB), NBFM, WBFM — all validated against the upstream QRadioLink source.

**Digital voice:** FreeDV, M17, DMR (Tier I/II/III), dPMR (ETSI TS 102 658, 6.25 kHz), NXDN (NXDN48 and NXDN96), and MMDVM-compatible protocols including POCSAG, D-STAR, YSF, and P25 Phase 1 C4FM.

**FEC:** Soft-decision LDPC encoder/decoder with configurable code rates (1/2, 2/3, 3/4) and block lengths (576, 1152, 2304 bits); HF burst interleaver.

The module has been fuzz-tested with over 104 million executions across all blocks with zero crashes or memory leaks. All C++ unit tests pass (100%), and 41 MMDVM protocol tests pass (100%).

For this repeater system, `gr-qradiolink` provides the signal processing blocks for any mode not covered by SDRangel's built-in plugins, and is a natural choice when building GNU Radio 3.10 flowgraphs (as used by [repeater-control](https://github.com/Supermagnum/repeater-control)) that need DMR, dPMR, NXDN, P25, or multimode digital voice operation.

- **Best for:** Repeater linking, radio-over-IP, multimode digital voice flowgraphs, spread-spectrum operation
- **Limitations:** Smaller community than GQRX or SDRangel; QRadioLink application UI less polished than SDRangel

#### SDR++ (SDRPlusPlus)

SDR++ is a modern, cross-platform, C++-based SDR receiver with a clean interface, low CPU overhead, and a plugin architecture. It is not built on GNU Radio internally but integrates with the same SoapySDR hardware abstraction layer and is part of the same ecosystem. It is widely regarded as the best general-purpose daily-driver SDR application for Linux in 2026.

- **Best for:** Spectrum monitoring, general receive, remote/network streaming
- **Limitations:** Receive only; no transmit capability

#### OpenWebRX+

OpenWebRX+ is a multi-user SDR receiver with a browser-based interface. Once running on the repeater system, any device on the local network (or the internet) can connect via a web browser to monitor the spectrum and listen to received audio — with no software installation required on the client. It includes built-in decoders for FT8, APRS, ADS-B, and other digital modes.

- **Best for:** Remote monitoring and management of the repeater site over the network
- **Limitations:** Receive only; primarily a monitoring and remote-access tool

#### Software comparison summary

| Application | TX | RX | GNU Radio | Digital modes | Remote access | Linux |
|-------------|----|----|-----------|--------------|---------------|-------|
| GNU Radio 3.10 (GRC) | ✓ | ✓ | Native | Via blocks | Via blocks | ✓ |
| GQRX | ✗ | ✓ | Built on GR | Limited | TCP server | ✓ |
| SDRangel | ✓ | ✓ | Compatible | Extensive built-in | REST API | ✓ |
| QRadioLink + gr-qradiolink | ✓ | ✓ | Built on GR / OOT blocks | Extensive (DMR, dPMR, NXDN, P25, M17, DSSS, GDSS) | ROIP/EchoLink | ✓ |
| SDR++ | ✗ | ✓ | SoapySDR | Via plugins | Network source | ✓ |
| OpenWebRX+ | ✗ | ✓ | Compatible | FT8, APRS, ADS-B | Browser-based | ✓ |

**Recommended combination for a repeater:** Run **[repeater-control](https://github.com/Supermagnum/repeater-control)** as the control daemon, safety layer, FPGA attenuator bridge, and GNU Radio 3.10 flowgraph host; optionally fork [f4exb/sdrangel](https://github.com/f4exb/sdrangel) for GUI TX/RX; use [gr-ident](#84-gr-ident--radio-mode-identification) and [gr-linux-crypto](#9-authenticated-remote-control) where needed; use **[gr-qradiolink](https://github.com/Supermagnum/gr-qradiolink)** for DMR, dPMR, NXDN, P25, and M17 blocks; run OpenWebRX+ for browser monitoring. Use the QRadioLink application only if ROIP/EchoLink-style linking is required.

---

### 8.4 gr-ident — radio mode identification

**[gr-ident](https://github.com/Supermagnum/gr-ident)** specifies a lightweight radio mode identification preamble for GNU Radio systems. When the repeater is configured to use it, the receiver can identify the incoming modulation type (analog or digital, and the specific mode such as narrowband FM versus C4FM) before committing to a demodulator, and automatically switch to the appropriate processing path.

The preamble is a Golay(24,12)-protected field transmitted at the start of each frame. The receiver reads the analog/digital flag and mode ID, routes the signal to the correct demodulator bank, and does not pass unrecognised or mismatched traffic to the audio output. For example, a receiver set for analog FM does not present digital C4FM as noise on the speaker.

The same identification approach applies to **Linht**, an open-source-hardware, Linux-based SDR handheld transceiver: If it also has gr-ident it can discriminate between modes on receive so the operator is not forced to listen to digital C4FM while the radio is configured for analog FM. Conventional analog-only transceivers do not offer this capability.

gr-ident is designed to work alongside **[gr-linux-crypto](https://github.com/Supermagnum/gr-linux-crypto)** (see [Section 9](#9-authenticated-remote-control)). The preamble includes an encrypted/open flag so a Linht or repeater implementation can identify the mode before attempting decryption, and can refuse to demodulate encrypted payloads for which no key is available.

---

### 8.5 ZeroMQ IPC

**[ZeroMQ](https://zeromq.org/)** (ZMQ) is the inter-process communication layer between the radio module hardware path and signal processing on the Linux host. Raw IQ from each band's RFIC is delivered over I2S on the DIN 41612 backplane (via the ECP5 PCIe interface card, up to about 16 MHz bit clock at 500 kHz IQ bandwidth) into **`ht-module-daemon`**, which publishes framed RX IQ on per-band PUB sockets. GNU Radio (`gr-ht13g`), SDRangel, and recorders connect as SUB clients. TX IQ and hardware control use separate sockets.

In **[repeater-control](https://github.com/Supermagnum/repeater-control)** itself, ZeroMQ is used for **GNU Radio flowgraph audio/payload relay** in simulation and integration tests (`plugins/gnuradio`). The IQ/`ctrl` catalog below is this hardware project's interface design; it is not a message catalog shipped inside the control repo.

| Plane | Sockets | Purpose |
|-------|---------|---------|
| IQ data | `iq_*` (PUB), `tx_*` (SUB) | Sample streams only; TX IQ does not key the PA by itself |
| Control | `ctrl` (REQ/REP) | Per-module PTT, frequency, squelch, TX timeout, gain, attenuator |
| Telemetry | `status` (PUB) | JSON: RSSI, PLL lock, temperature, SWR, alerts |

**Canonical wire formats, command tables, gr-ident preamble JSON, and LinHT compatibility** are documented in **[docs/zeromq-messages.md](docs/zeromq-messages.md)**.

When [gr-ident](https://github.com/Supermagnum/gr-ident) mode identification is enabled, a detect flowgraph publishes preamble decode JSON (for example `{"mode_id":20,"digital":false,...}`) so the repeater can route to the correct demodulator before audio is output — see [docs/zeromq-messages.md Section 6](docs/zeromq-messages.md#6-gr-ident-integration).

Local ZMQ `ctrl` command vocabulary for the hardware path is in [docs/zeromq-messages.md](docs/zeromq-messages.md). Design-level OTA command names map onto the shipped [repeater-control](https://github.com/Supermagnum/repeater-control) CLI as in [Section 9.2](#92-command-surface-design--shipped-cli).

Hardware daemon details: **[docs/RF-modules.md](docs/RF-modules.md)**, [Section 10](docs/RF-modules.md#10-software-interface-zeromq-ipc). Packages: **`libzmq3-dev`**, **`libzmq5`** on Ubuntu 26.04.

---

## 9. Authenticated Remote Control

**Software:** [https://github.com/Supermagnum/repeater-control](https://github.com/Supermagnum/repeater-control) (`repeater-control` daemon/CLI, plugins, FPGA bridge).

### Legal note (GnuPG / encryption on amateur radio)

Cleartext GnuPG / PGP **signatures** on amateur radio are generally acceptable because the signature itself is readable. **Encryption** of the payload is unlawful on amateur allocations in many countries. Operators are responsible for following local law. This stack can use authentication and integrity features from [gr-linux-crypto](https://github.com/Supermagnum/gr-linux-crypto); it does not enforce regulations. See also that project's [GnuPG integration](https://github.com/Supermagnum/gr-linux-crypto/blob/master/docs/gnupg_integration.md) legal section.

### 9.1 What is implemented in repeater-control today

Prefer this path for local and LAN admin automation:

- **Unix-socket control** (newline-delimited JSON): login, logout, command, map_identity, ping. Default path `/run/repeater-control/control.sock`. Details: [plugins.md](https://github.com/Supermagnum/repeater-control/blob/main/docs/plugins.md).
- **Roles:** `admin` may configure and reset TX; `user` may monitor.
- **CLI:** `repeater-control` daemon, one-shot client, and interactive shell (`crates/cli`, Cargo package `repeater-cli`).
- **Safety and telemetry:** PA thresholds, module power limit **3.5 W**, FPGA attenuator commands, `plugins/battery` (Mean Well DRS-240-24) → SafetyMonitor.

Upstream does **not** claim a separate shipped `repeater-authd` binary or fully wired OTA/Nitrokey path in-tree today. Older notes in [docs/runtime/repeater-control.md](docs/runtime/repeater-control.md) that describe `repeater-supervisord` / `repeater-authd` crates are **design specs** for this hardware repo; treat the [repeater-control README](https://github.com/Supermagnum/repeater-control/blob/main/README.md) as source of truth for what the software repo builds.

### 9.2 Command surface (design ↔ shipped CLI)

Design / ZMQ-style names from [docs/zeromq-messages.md](docs/zeromq-messages.md) and [docs/ota-remote-control.md](docs/ota-remote-control.md) map to the in-tree CLI as follows:

| Design command | In-tree / CLI equivalent | Notes |
|----------------|--------------------------|-------|
| `SET_PWR` | `module <n> power <watts>` | Hard max **3.5 W** (example: `module 1 power 3.5`) |
| `GET_TEMP` / PA temp | `module <n> pa-temp <c>` (sim inject) / `status` | Alarm 45 °C, shutdown 50 °C |
| `GET_BATTERY` | `battery status` | DRS-240-24 via `plugins/battery` |
| TX re-enable after thermal trip | `module <n> reset-tx` | Required after 50 °C shutdown |
| Attenuator | `module <n> atten <0-255>`, `fpga status` | Via FPGA plugin / bridge |
| Config reload | `reload` | Admin only |
| Time sources | `gnss status`, `timeserver status` | Fallback GNSS → remote GNSS → timeserver |

Useful admin lines (see [configuration.md](https://github.com/Supermagnum/repeater-control/blob/main/docs/configuration.md)):

```text
status
load <file.grc> module <n>
module <n> power <watts>
module <n> pa-temp <celsius>
module <n> reset-tx
module <n> atten <0-255>
battery status
fpga status
reload
```

### 9.3 Planned / related: signed OTA remote control

Signed over-the-air remote control (replacing DTMF), hardware tokens (e.g. Nitrokey), and long-term audit/key management via [gr-linux-crypto](https://github.com/Supermagnum/gr-linux-crypto) remain part of the **intended field design**. Frame format and policy drafts: [docs/ota-remote-control.md](docs/ota-remote-control.md), [docs/repeater-logic.md](docs/repeater-logic.md). They are **not** claimed as fully shipped features of repeater-control unless that repository's code and docs say otherwise.

Intended OTA behaviour (design only): each command frame carries target callsign, sender callsign, GNSS UTC timestamp, command text, and a detached GnuPG signature; frames are signed but not encrypted so linked sites can observe them; only the matching repeater acts. Operator keys would use callsign UIDs and Web of Trust / Nitrokey workflows documented in gr-linux-crypto.

### 9.4 gr-linux-crypto (related OOT)

**[gr-linux-crypto](https://github.com/Supermagnum/gr-linux-crypto)** provides kernel keyring integration, Nitrokey support, Brainpool signing blocks, `CallsignKeyStore`, and optional authenticated encryption for **licensed** allocations where encryption is legal. Install with the other OOTs via repeater-control `scripts/install-gr-oots.sh`. Use it where the deployment needs crypto primitives; do not assume every API is already wired into the `repeater-control` daemon.

---

## 10. Power Architecture

### Philosophy: DC UPS topology — no generator

The system uses a DC UPS topology rather than a traditional AC UPS or generator. The load runs from a DC bus at all times. When 230 V AC mains is present, an AC-DC converter simultaneously powers the bus and charges the battery. When mains fails, the battery takes over with zero switching delay — no relay, no inverter, no interruption. Generator backup is deliberately excluded; battery sizing and optional solar input provide the required autonomy.

### 10.1 AC-DC UPS module: Mean Well DRC series

The **Mean Well DRC-100B** (or DRC-240B for more headroom) is an all-in-one DIN-rail mounted unit providing AC-DC conversion, battery charging, and UPS function in a single package.

For software telemetry into [repeater-control](https://github.com/Supermagnum/repeater-control), the shipped battery plugin targets a Mean Well **DRS-240-24** over Modbus RTU (`plugins/battery`; see [configuration.md](https://github.com/Supermagnum/repeater-control/blob/main/docs/configuration.md)). A site may use DRC for the DC UPS rail and/or DRS where Modbus monitoring is required — they are different Mean Well families.

| Parameter | DRC-100B | DRC-240B |
|-----------|----------|----------|
| AC input | 90–264 VAC (universal, 230 V nominal) | 90–264 VAC |
| DC output voltage | 27.6 V (24 V nominal) | 27.6 V |
| Output current | 3.5 A continuous | 8.7 A continuous |
| Battery charge voltage | 27.6 V float | 27.6 V float |
| Battery charge current | 1.25 A | 2.5 A |
| UPS switchover | Zero — battery and load are on the same DC bus | Zero |
| Alarm signals | AC OK pin, Battery Low pin (TTL open-collector or relay contact) | Same |
| Mounting | DIN rail TS-35/7.5 or TS-35/15 | DIN rail |
| Certifications | UL, TÜV, CE | UL, TÜV, CE |

### 10.2 Battery: LiFePO4

**LiFePO4 (Lithium Iron Phosphate)** is the correct chemistry for a site repeater installation.

Advantages over lead-acid:

- Flat discharge curve — output voltage stays stable until ~90% depth of discharge
- Over 2,000 charge cycles at 80% DoD (versus 300–500 for lead-acid)
- Tolerates partial state of charge — no sulfation, no memory effect
- Operates across a wide temperature range (−20°C to +60°C)
- No off-gassing — safe in enclosed enclosures

**Recommended:** 24 V / 20–40 Ah LiFePO4 pack with integrated BMS (Battery Management System).

| Battery capacity | Energy | Runtime at 60 W avg load | Runtime at 80 W avg load |
|-----------------|--------|--------------------------|--------------------------|
| 20 Ah | 480 Wh | ~8 hours | ~6 hours |
| 30 Ah | 720 Wh | ~12 hours | ~9 hours |
| 40 Ah | 960 Wh | ~16 hours | ~12 hours |

The BMS inside the battery pack provides cell balancing, over-charge protection, over-discharge cutoff, and short-circuit protection. The DRC module's 27.6 V float voltage is compatible with an 8S LiFePO4 pack (8 × 3.2 V nominal = 25.6 V, fully charged at 8 × 3.65 V = 29.2 V — adjust DRC output trim to match).

### 10.3 Power budget estimate

| Component | Typical draw |
|-----------|-------------|
| Milk-V Megrez host + ECP5 interface card (idle–load) | 15–30 W |
| 5 × radio modules (RX only) | ~10 W |
| 5 × radio modules (1 active TX at 3.5 W RF) | ~15–20 W additional |
| GNSS receiver | ~0.1–0.3 W |
| Backplane, regulators, fans | ~5–10 W |
| **Total typical** | **~50–70 W** |
| **Total peak (all TX)** | **~90 W** |

The DRC-100B at 100 W provides comfortable headroom for typical operation. The DRC-240B is recommended if all five modules may transmit simultaneously or if a larger battery requires faster recharge.

### 10.4 Battery status monitoring in Linux

Battery state is exposed to Linux through two complementary paths.

#### Path 1 — DRC alarm GPIO signals

The DRC module's `AC OK` and `Battery Low` pins connect to GPIO inputs readable by the Linux host — via a USB GPIO adapter, or optional chassis-management GPIO on the ECP5 interface card. A systemd service monitors these signals:

- `AC OK` low → mains has failed, system is on battery
- `Battery Low` low → battery voltage below 22 V (24 V nominal system), initiate graceful shutdown

#### Path 2 — TI BQ27xxx fuel gauge (I²C)

A **TI BQ27427** or **BQ27441** fuel gauge IC on the battery pack connects to the Linux host over **I²C** (USB-I²C adapter or optional I²C on the ECP5 card). The Linux mainline driver `bq27xxx_battery_i2c` exposes the following to userspace via `/sys/class/power_supply/battery/`:

- `capacity` — state of charge in percent
- `voltage_now` — real-time battery terminal voltage
- `current_now` — charge or discharge current
- `time_to_empty_now` — estimated minutes remaining
- `temp` — battery temperature
- `status` — Charging / Discharging / Full / Not charging

Tools like `upower`, monitoring daemons, and SNMP agents read from this standard interface with no custom drivers or proprietary software.

---

## 11. Optional Solar Power

Solar input is an optional supplement to 230 V AC mains. There is no generator. The architecture is additive — the solar charge controller connects to the same 24 V battery bus as the DRC module, and both charge the battery simultaneously or independently depending on availability.

### 11.1 MPPT charge controller

A **Maximum Power Point Tracking (MPPT)** solar charge controller is required for LiFePO4 batteries. MPPT controllers achieve 97–99% tracking efficiency and include CC/CV (Constant Current / Constant Voltage) charging profiles correct for LiFePO4 chemistry.

**Recommended specification:**

| Parameter | Value |
|-----------|-------|
| Battery voltage | 24 V nominal (auto-detect 12/24 V) |
| Charge current | 20–30 A (depending on panel array size) |
| PV input voltage | Up to 100 V open-circuit |
| Battery type | LiFePO4 (dedicated profile or adjustable) |
| Communication | RS485 / Modbus (optional, for monitoring) |
| Mounting | Wall or DIN rail |

Suitable products: Victron SmartSolar MPPT 100/20 or 100/30 (Bluetooth + VE.Direct for monitoring), Bioenno Power SC-122430NE (LiFePO4-specific), or equivalent.

### 11.2 Panel sizing for Norway (latitude ~60–70°N)

Without a generator, battery capacity and panel sizing together determine winter survivability. Solar alone cannot sustain a Norwegian repeater through polar winter — AC mains is the essential primary source, and solar is a valuable summer supplement that reduces mains consumption and extends battery autonomy during grid outages.

| Season | Peak sun hours/day (estimate) | Panel output for coverage at 60 W load |
|--------|-------------------------------|----------------------------------------|
| Summer | 5–6 h | 2 × 100 W panels (~200 W array) |
| Equinox | 3–4 h | 3 × 100 W panels (~300 W array) |
| Winter | <1 h | Solar supplemental only — AC mains essential |

> **Note:** In winter at high northern latitudes, days may have fewer than 2 usable solar hours, and snow cover on panels reduces output further. The system must be designed to operate indefinitely from AC mains alone. Solar provides additional battery reserve and energy cost savings during the other eight months of the year.

### 11.3 Wiring topology

```
[230 V AC mains] ──► [Mean Well DRC-100B/240B] ──┐
                                                   ├──► [24 V DC bus] ──► [Backplane power distribution]
[solar panels] ──► [MPPT charge controller] ──────┘         │
                                                             │
                                               [24 V LiFePO4 battery + BMS]
                                                             │
                                               [BQ27xxx I²C fuel gauge] ──► [Linux host I²C]
                                               [DRC AC OK / Bat Low pins] ─► [Linux host GPIO]
                                               [GNSS receiver] ─────────────► [Megrez USB / UART]
                                               [GNSS 1PPS output] ──────────► [ECP5 or GPIO adapter]
```

The battery bus is always live. The DRC module and MPPT controller both float-charge the battery and power the bus simultaneously. Priority management is automatic — each unit regulates to its output voltage setpoint and the higher-voltage source contributes more current naturally.

---

## 12. Commercial and Licensed Private Network Applications

Although designed for amateur radio use, the hardware and software in this system are directly applicable to licensed commercial and private network deployments. The RFIC frequency ranges, the cryptographic infrastructure, and the open architecture make this a compelling platform for organisations requiring transparent, auditable, and cost-effective radio infrastructure.

### 12.1 Frequency coverage and commercial band overlap

The HT13G RFICs cover ranges that encompass the major VHF and UHF commercial land mobile allocations used worldwide:

| RFIC | Coverage | Commercial allocations included |
|------|----------|----------------------------------|
| HT13G-M (one band-switched chain) | 130–175 MHz | VHF high band PMR (150–174 MHz) |
| HT13G-M (same chain) | 400–480 MHz | UHF PMR (450–470 MHz), TETRA UHF, PMR446 |
| HT13G-S (deferred) | 1200–1300 MHz | L-band data links, TETRA 1.4 GHz |

The hardware does not distinguish between amateur and commercial allocations. A module configured for 144 MHz and a module configured for 460 MHz use identical hardware; only the firmware frequency word differs. For a licensed commercial operator, the same field-replaceable module PCB covers the relevant allocation with no hardware change. Licence-free PMR446 use requires type-approved equipment with an integral antenna; repeaters are not permitted on PMR446.

At repeater sites RX and TX share an antenna through an external cavity duplexer. A full-duplex repeater uses one RFIC for RX and one for TX; the same chip serves the LinHT handheld in simplex/half-duplex. The limits derived from the Norwegian repeater offsets (600 kHz on 2 m, 2 MHz on 70 cm) are in [`spec/derived-limits.md`](spec/derived-limits.md). Status and review hand-off: [`docs/HANDOFF.md`](docs/HANDOFF.md).

### 12.2 Encryption for licensed commercial use

Encryption of voice and data is legally permitted — and often required — on commercial and private PMR allocations in most jurisdictions. The cryptographic infrastructure already present in this system (see [Section 9.3](#93-gr-linux-crypto)) is fully capable of supporting encrypted operation:

- **AES-256-GCM** authenticated encryption via the Linux kernel crypto API
- **Brainpool P-256/P-384 ECC** for key exchange and digital signatures — chosen specifically to avoid algorithm monoculture and NSA-influenced curve parameters
- **Multi-recipient ECIES** allowing a single transmission to be decrypted by up to 25 independent key holders — useful for fleet or group communications
- **Nitrokey hardware token** support ensuring private keys never exist in software-accessible memory; removing the token immediately clears all cached key material
- **NIST CAVP-validated** cryptographic implementations with 268+ million fuzz-test executions and zero crashes or memory safety violations recorded

The same `gr-linux-crypto` module that handles amateur radio authentication handles commercial encrypted voice and data. No additional cryptographic software is required.

### 12.3 Comparison with proprietary commercial PMR systems

This system provides a fully open-source, open-silicon alternative to proprietary commercial PMR infrastructure:

| | This system | Motorola MOTOTRBO / Hytera DMR / Kenwood NEXEDGE |
|--|-------------|--------------------------------------------------|
| Hardware source | Open design, field-replaceable modules | Proprietary, vendor-specific |
| Firmware | Open source, fully auditable | Closed, vendor-controlled |
| Encryption implementation | Auditable open-source (gr-linux-crypto, kernel crypto API) | Proprietary, unauditable |
| Key management | Standard GnuPG Web of Trust, Nitrokey hardware tokens | Vendor key management systems |
| Vendor lock-in | None — standard interfaces throughout | High — proprietary protocols and accessories |
| Remote management | Cryptographically authenticated, tamper-evident audit log | Vendor management software |
| Cost at scale | Significantly lower — open hardware and software | High — per-unit licensing and support contracts |

For municipalities, utilities, transport operators, emergency services, and other organisations in jurisdictions where **open and independently auditable communications infrastructure** is required or preferred, this architecture offers capabilities unavailable in proprietary systems.

### 12.4 Simulcast capability

The GNSS-disciplined nanosecond timestamps embedded in every ZeroMQ IQ frame provide the foundation for simulcast operation across linked sites — a requirement in many commercial land mobile deployments covering large geographic areas.

The infrastructure already in place:

- All sites share a common GNSS time reference accurate to 5 ns RMS (ZED-F9T) or 30 ns RMS (NEO-M9N)
- Per-module VCTCXO discipline holds each band's carrier to sub-millihertz accuracy
- ZeroMQ IQ frames carry 64-bit nanosecond UTC timestamps from the point of reception
- The `ctrl` socket supports per-module frequency and timing control

What a simulcast implementation would add in software:

- A transmit scheduler in `ht-module-daemon` that holds IQ frames in a buffer and releases them at a specified future UTC timestamp, ensuring all sites transmit the same audio at the same moment regardless of network path delay
- An inter-site delay measurement and compensation coordinator
- A phase calibration procedure for the RF overlap zones

The hardware and transport infrastructure for this is already present. Simulcast is a natural software extension requiring no hardware changes.

### 12.5 Legal and regulatory notes

Operators deploying this system on commercial or private PMR allocations are responsible for ensuring compliance with all applicable regulations in their jurisdiction, including:

- Holding the appropriate radio licence for the frequencies used
- Complying with technical emission standards (bandwidth, power, spurious emissions)
- Complying with any local regulations governing the use of encryption on radio
- Ensuring type approval or equipment authorisation requirements are met where applicable

The open nature of the hardware and software stack facilitates regulatory compliance by making the complete technical specification of the system available for inspection. **This documentation does not constitute legal or regulatory advice.**

---

## 13. System Integration Summary

### Complete bill of materials overview

| Category | Component | Standard / Interface |
|----------|-----------|---------------------|
| Backplane | 3U Eurocard subrack with DIN 41612 backplane | IEC 60297; DIN 41612 Type C + har-bus 64 |
| Power supply | Mean Well DRC-100B or DRC-240B (DIN rail UPS); optional DRS-240-24 for Modbus telemetry | 24 V DC bus to backplane |
| Radio module ×3 | 2 m / 70 cm SDR TX/RX on the open RFIC (130–175 / 400–480 MHz); 23 cm when its RFIC exists | DIN 41612 Eurocard (100 × 160 mm), RP-SMA front panel |
| Expansion slots | Spare (slots D–E) | DIN 41612 Eurocard |
| Compute host | Milk-V Megrez Mini-ITX (ESWIN EIC7700X) | 32 GB LPDDR5 soldered; M.2 NVMe; 2× GbE; Wi-Fi 6 |
| Backplane interface | ECP5-25F PCIe card | PCIe Gen1 ×1 (in Megrez Gen3 ×4 slot); USB fallback |
| Module daemon | `ht-module-daemon` (Rust, libzmq) | ZMQ IPC under `/run/ht-module/` — see [docs/repo-map.md](docs/repo-map.md) |
| Repeater control | [repeater-control](https://github.com/Supermagnum/repeater-control): Rust daemon/CLI, plugins (incl. battery), FPGA attenuator gateware | Upstream README + [docs/runtime/repeater-control.md](docs/runtime/repeater-control.md) (design notes) |
| Storage | NVMe SSD (240 GB+), M.2 M-Key on Megrez | PCIe 2.0 ×2 |
| GNSS receiver | u-blox NEO-M9N (standard) or ZED-F9T (precision) | USB or UART to Megrez; 1PPS to ECP5 or GPIO adapter |
| GNSS antenna | Active multi-band patch, roof/mast mount | SMA / TNC coaxial |
| Battery | 24 V / 20–40 Ah LiFePO4 with BMS | 24 V DC bus |
| Battery monitor | TI BQ27427 / BQ27441 fuel gauge | I²C → Linux host (USB-I²C or ECP5) |
| AC alarm signals | DRC `AC OK` + `Battery Low` pins | GPIO → Linux host (USB GPIO or ECP5) |
| Solar (optional) | MPPT 24 V / 20–30 A controller + panel array | 24 V DC bus |

### Software stack summary

| Layer | Component |
|-------|-----------|
| OS | Debian 13 (trixie) for [repeater-control](https://github.com/Supermagnum/repeater-control); Milk-V Megrez (EIC7700X) |
| Control / firmware | [repeater-control](https://github.com/Supermagnum/repeater-control) (Rust core, plugins, ECP5 attenuator bitstream) |
| SDR framework | GNU Radio 3.10.x (Debian trixie) + gr-m17 (`main`); optional VOLK/RVV on RISC-V |
| AI / NPU | EIC7700X 19.95 TOPS INT8 — signal classification, AI squelch (optional) |
| IQ transport | [ZeroMQ](https://zeromq.org/) — see [docs/zeromq-messages.md](docs/zeromq-messages.md) |
| Mode identification | [gr-ident](https://github.com/Supermagnum/gr-ident) preamble (optional automatic mode switching) |
| Repeater application (fork upstream) | [f4exb/sdrangel](https://github.com/f4exb/sdrangel) — TX/RX, plugins, server/REST |
| Remote monitoring | OpenWebRX+ (browser-based, multi-user) |
| Supplementary SDR tools | GQRX, QRadioLink application (ROIP/linking), SDR++ |
| Digital voice blocks | [gr-qradiolink](https://github.com/Supermagnum/gr-qradiolink) — DMR, dPMR, NXDN, P25, M17, FreeDV, LDPC FEC as GNU Radio OOT blocks |
| GNSS daemon | gpsd (NMEA/UBX parsing, shared memory) |
| Time discipline | chrony (GNSS SHM + PPS → Stratum 1 NTP) |
| Frequency correction | Software PPM in GNU Radio / SDRangel (standard); hardware reference (optional, see §6.5 note) |
| RX calibration | DC-offset and IQ-imbalance correction for the open RFIC, on the host (planned in `host/gr4/`) |
| Remote control (shipped) | [repeater-control](https://github.com/Supermagnum/repeater-control) Unix socket + CLI (`/run/repeater-control/control.sock`) |
| Remote control (planned OTA) | Signed OTA + [gr-linux-crypto](https://github.com/Supermagnum/gr-linux-crypto) (Brainpool, CallsignKeyStore, Nitrokey) — see [Section 9](#9-authenticated-remote-control) |
| Crypto / OOTs | gr-m17, gr-nacl, gr-linux-crypto, gr-openssl, gr-opus, gr-qradiolink, gr-rake (`install-gr-oots.sh`) |
| Battery monitoring | DRS-240-24 Modbus via `plugins/battery`; optional fuel-gauge I²C (`bq27xxx`) |
| RAID | Optional mdadm RAID 1 if second NVMe added |
| UPS signalling | systemd service on DRC GPIO alarm pins |
| Inter-site linking | GbE RJ45 (primary); optional fiber — ZeroMQ TCP, ROIP, simulcast, remote control |
| Site management | Dual GbE; optional Wi-Fi 6 / SSH remote access |

### Key standards used

| Standard | Description |
|----------|-------------|
| RISC-V RV64GCH | Host CPU ISA (ESWIN EIC7700X, SiFive P550) |
| IEC 60297 | 3U Eurocard mechanical form factor |
| DIN 41612 / IEC 60603-2 | Backplane signal connector (96-pin Type C) |
| DIN 41612 har-bus 64 | High-current power contacts (+12 V PA rail) |
| NMEA 0183 | GNSS serial data protocol |
| UBX | u-blox binary GNSS protocol |
| RFC 5905 | NTP v4 (chrony implementation) |
| OpenPGP / RFC 4880 | GnuPG key format, Web of Trust, digital signatures |
| IEC 62619 | Battery safety standard for lithium systems |

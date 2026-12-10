# SDR-repeater RF analysis (schematic level)

Reproducible filter, stress, detector and BOM checks for the KiCad 10 project.
**Does not modify** any `.kicad_sch` / `.kicad_pcb` / library files.

Revision 3 scripts: `scripts/*_v3.py` (detector validation + 10 nF settle, PA Smith/physical stress, IL breakdown, detector options).
Revision 2: `scripts/*_v2.py`. Superseded outputs are marked in `results/` (`swr_thresholds_v3.h` current).

## Setup

```bash
cd PCB/analysis
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt
```

Detector SPICE requires **ngspice-41** (conda-forge), e.g.:

```bash
conda install -c conda-forge ngspice
ngspice -v   # expect ngspice-41
```

Infineon BAT15 model: `spice/BAT15_03W_infineon.lib` (from vendor pack under `models/vendor/BAT15-03W/`).

## Vendor models

```bash
# Unzip docs archive without modifying the zip
mkdir -p models/vendor/LFCN-490+
unzip -n ../../docs/LFCN-490+_S2P.zip -d models/vendor/LFCN-490+/
.venv/bin/python scripts/inventory_models.py
```

Zero-phase approximate Touchstones live under `models/superseded/` and must not be used in rev2 calculations.

## Refresh netlist / BOM from KiCad (read-only export)

```bash
kicad-cli sch export netlist --output PCB/analysis/sdr-repeater.net \
  PCB/sdr-repeater/sdr-repeater.kicad_sch
kicad-cli sch export bom --output PCB/analysis/bom.csv \
  PCB/sdr-repeater/sdr-repeater.kicad_sch
```

## Run Revision 3 analyses

```bash
cd PCB/analysis
.venv/bin/python scripts/inventory_models.py
.venv/bin/python scripts/sim_detectors_v3.py          # validation gate + 10 nF curves
.venv/bin/python scripts/sim_detector_options_v3.py
.venv/bin/python scripts/sim_filter_il_v3.py
.venv/bin/python scripts/sim_pa_load_v3.py
.venv/bin/python scripts/sim_filters_v2.py
.venv/bin/python scripts/sim_isolation_v2.py
.venv/bin/python scripts/sim_stress_v2.py             # forced-5W upper bound
```

Outputs:

| Path | Content |
|------|---------|
| `results/detector_validation_v3.json` | V1/V2 PASS gate |
| `results/detectors_v3.json` | Transfer + case table (10 nF) |
| `results/swr_thresholds_v3.h` | Firmware codes (current) |
| `results/detector_options_v3.json` | Options a/b/c |
| `results/pa_load_stress_v3.json` | Smith + physical stress |
| `results/filter_il_breakdown_v3.json` | IL split + retune |
| `results/stress_v2.json` | Forced-5W upper bound |
| `results/isolation_v2.json` | TX→RX BELOW TARGET |
| `../docs/img/*_v3.png` | Plots |

Report: `docs/rf-filter-emc-analysis.md` (Revision 3).

## PENDING LAYOUT reruns

The PCB has footprints placed but **zero** copper segments/vias/zones. After routing:

```bash
kicad-cli pcb export gerbers --output PCB/analysis/results/gerbers \
  PCB/sdr-repeater/sdr-repeater.kicad_pcb
kicad-cli pcb export drill --output PCB/analysis/results/gerbers \
  PCB/sdr-repeater/sdr-repeater.kicad_pcb
kicad-cli pcb drc --output PCB/analysis/results/drc.json --format json \
  PCB/sdr-repeater/sdr-repeater.kicad_pcb
```

EM isolation target: ≤ −60 dB end criteria; report isolation ≥ 50 dB.

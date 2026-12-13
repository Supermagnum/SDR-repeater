# Bill of materials

Generated from KiCad schematics under `PCB/sdr-repeater/` (Design C dual GRF5604).

| File | Use |
|------|-----|
| [bom-digikey.csv](bom-digikey.csv) | Digi-Key **BOM Manager / myLists** upload (RF module) |
| [bom-full.csv](bom-full.csv) | Engineering BOM (footprint, sheet, notes) — RF module |
| [bom-backplane-digikey.csv](bom-backplane-digikey.csv) | Digi-Key upload — 3U backplane (`backplane-3U/`) |
| [bom-backplane-full.csv](bom-backplane-full.csv) | Engineering BOM — 3U backplane |

Related: [schematic-change-log.md](schematic-change-log.md) · [pa-match-and-parts.md](pa-match-and-parts.md) · [PCB/analysis/results/proposed_parts.csv](../PCB/analysis/results/proposed_parts.csv)

## Digi-Key upload

1. Open [Digi-Key myLists / BOM Manager](https://www.digikey.com/en/mylists).
2. Upload `bom-digikey.csv`.
3. Map columns: **Quantity**, **Digi-Key Part Number**, **Manufacturer Part Number**, **Manufacturer**, **Description**, **Customer Reference**, **Reference Designator**.
4. Prefer matching on **Manufacturer Part Number** when a Digi-Key SKU cell is empty.

Quantities are **per assembled board**. Use `bom-*.csv` for one RF module and `bom-backplane-*.csv` for one 3U backplane. Multiply for panel / spare kits.

## Heimdall X1 (U12 on RFIC sheet)

**Not in production.** Heimdall is the open RFIC for this project; it has not been taped out or released as a buyable part.

- Schematic reference: **U12** (value `Heimdall X1`)
- Footprint: **`SDR:MLPQW-32_SEM`** (do not change). Confirmed against Semtech `docs/DS_SX1257_V1.2.book - DS_SX1257_V1.2.pdf`: ordering package **MLPQW-32**, body **5.00 mm** sq, **32** leads, pitch **0.50 mm** BSC (§7.1 / ordering table). Same MLPQ-W 5×5 mm 32-lead family as SX1255/SX1257.
- Repository: [https://github.com/Supermagnum/heimdall](https://github.com/Supermagnum/heimdall)
- Status and handoff in this repo: [HANDOFF.md](HANDOFF.md), [RF-modules.md](RF-modules.md)
- Digi-Key BOM lines leave the Digi-Key PN blank; do not treat Heimdall as an orderable catalog IC

## Notes

- Some LCSC-style resistor MPNs on the schematic are mapped to Digi-Key **YAGEO RC0402FR** equivalents for ordering; Customer Reference keeps the schematic MPN.
- `0402HP-20NXGRW` is ordered as Digi-Key stocked **0402DC-20NXGRW** (same value family).
- **GRF5604**, connectors, some shields/TCXO lines may lack a Digi-Key cut-tape SKU; see **Notes** in `bom-full.csv`.
- Confirm connector / shield / TCXO Digi-Key PNs before freezing the order.

## Simulation / analysis links

| Topic | Report / plots | Machine-readable results |
|-------|----------------|--------------------------|
| Filter / EMC / detectors (rev 3) | [rf-filter-emc-analysis.md](rf-filter-emc-analysis.md), [img/](img/) `*_v3.png` | [PCB/analysis/results/](../PCB/analysis/results/) (`detectors_v3.json`, `filter_il_breakdown_v3.json`, `pa_load_stress_v3.json`, …) |
| PA match Design A/B/C | [pa-match-and-parts.md](pa-match-and-parts.md), [img/pa_match_*.png](img/) | `pa_match_*.json`, `pa_parts_*.json`, [proposed_parts.csv](../PCB/analysis/results/proposed_parts.csv) |
| How to re-run | [PCB/analysis/README.md](../PCB/analysis/README.md) | — |
| RFIC phase-noise validation | [analog/pn-validation/](../analog/pn-validation/README.md) | under `analog/pn-validation/` |

# Battery market reference (Denmark)

`data/reference/battery_market.yaml` holds researched specs and indicative
Danish installed prices for home batteries commonly sold in Denmark.
`tools/catalog_from_market.py` turns selected models into a tenant battery
product list (`products:` in `api/tenants/<id>.yaml`, or the
`batteries.csv` layout used for tenant onboarding). The API and engine never
read the reference file; it is an installer/onboarding aid only.

Research date: **2026-12-07**. Every value carries a `source` (key into the
file's `sources:` with URL and access date) and a `verified` flag.

## Summary

`*` = not verified against the manufacturer's own document (third-party
figure, derived, or our estimate). kW is charge / discharge where they
differ. Price is the indicative installed range in **1,000 kr incl. moms**
per size option.

| Model | Usable kWh options | Continuous kW | Round-trip (AC, DC) | DoD | Warranty (years, cycles/throughput, end capacity) | Indicative DK price (k kr) |
|---|---|---|---|---|---|---|
| Huawei LUNA2000-S0 | 5 / 10 / 15 | 2.5* / 5* / 5* | 90 %* | 100 % | 10 y, end % – | 35–52 / 50–75 / 65–98 |
| BYD Battery-Box Premium HVS | 5.12 / 7.68 / 10.24 / 12.8 | 5.1* / 7.7* / 10.2* / 12.8* | 90 %* (DC 96 %) | 100 %* | 10 y, 15.41 / 23.12 / 30.82 / 38.53 MWh, 60 % | 35–53 / 43–65 / 51–76 / 58–88 |
| Sungrow SBR | 9.6* / 12.8* / 16* / 25.6* | 5.76* / 7.68* / 9.6* / 10* | 90 %* | 100 %* | 10 y, end % – | 49–73 / 58–88 / 68–102 / 97–145 |
| Tesla Powerwall 3 | 13.5* / 27* | 5 – 11.04 / 5 – 11.04* | 89 % | 100 %* | 10 y, unlimited cycles (self-consumption), 70 %* | 82–104 / 101–152 |
| Pylontech Force H3 | 9.73* / 14.59* / 19.46* | 10* / 10* / 10* | 90 %* (DC 96 %*) | 95 %* | 10 y*, end % – | 49–74 / 64–96 / 78–118 |
| Growatt ARK XH | 6.9* / 9.2* / 13.8* | 3.2* / 4.3* / 6.45* | 90 %* | 90 % | 10 y, end % – | 41–61 / 48–71 / 61–92 |
| SolarEdge Home Battery 48V | 4.6 / 9.2 / 13.8 | 2.8–4.1* / 5.65–8.19* / 8* | 90 %* (DC 95.4 %*) | 100 %* | 10 y, end % – | 34–51 / 48–71 / 61–92 |
| sonnenBatterie 10 performance | 10 / 20* | 7 / 7* | 90.6 %* (DC 95.9 %) | 90.9 % | 10 y, 10,000 cycles, end % – | 50–75 / 80–120 |
| Enphase IQ Battery 5P | 5 / 10* / 15* | 3.84* / 7.68* / 11.52* | 90 %* | 100 %* | 15 y, 6,000 cycles, 60 % (US terms) | 35–52 / 50–75 / 65–98 |

Notes per model (power limits set by the hybrid inverter, regional warranty
differences, discontinued variants) are in the YAML `note:` fields.

## How reliable is this?

**Specs — moderate.** Usable capacity and warranty years are mostly taken
from manufacturer datasheets/warranty letters. Continuous power for
DC-coupled modular batteries (BYD, Sungrow, Pylontech, Growatt) is derived
from max current × nominal voltage; in a real install the hybrid inverter
(typically 5–10 kW) is the limit, so these are marked unverified. Most AC
round-trip figures are estimates: manufacturers quote DC (battery-only)
efficiency, which we convert as DC × 0.97² for two inverter passes.
Research could only read search-engine extracts of the PDFs (direct fetch
was blocked in the research environment), so even `verified: true` values
should be spot-checked against the live document before quoting customers.

**Prices — low. Treat them as placeholders.** No brand-specific installed
price in Denmark was found for most models. Except for the Tesla Powerwall
3, every price is a *size-based* Danish market band:

    low  = 20,000 + 3,000 × usable kWh
    high = 30,000 + 4,500 × usable kWh      (kr incl. moms, rounded to 1,000)

calibrated to the 10 kWh band of 50–75k kr that Danish consumer guides
(smartsolar.dk, byggeli.dk, tomrerne.dk, solcellerapport.dk, varmeskiftet.dk;
2025–2026) report for an installed battery. Those guides themselves range
from ~38k (added to a new PV install) to ~95k kr for 10 kWh, and many quotes
do not say whether moms is included. Cross-checks recorded in the file:

- Huawei LUNA2000 10 kWh: NL €7,500–8,500 installed ≈ 56–63k kr (fits band).
- Sungrow SBR: 1KOMMA5° DK "fra 28–32k kr" (size and whether installation is
  included unclear — likely hardware-led, below band).
- Enphase IQ 5P: 1KOMMA5° DK "fra 32–40k kr" (same caveat).
- Tesla Powerwall 3: no DK price; DACH €11,000–14,000 installed ≈ 82–104k kr
  is used as-is.

The band does not model brand premiums (sonnen, Tesla, Enphase are usually
dearer per kWh) or extras (backup/EPS, three-phase hybrid inverter swap,
retrofit to an existing PV system). An installer should always replace these
with their own prices — that is what `--markup-*` / `--price-point` are for,
and the generated file prints which values are unverified.

## Generating a tenant product list

```bash
cd bess-calc
python tools/catalog_from_market.py --list
python tools/catalog_from_market.py \
    --models huawei-luna2000-s0:10,byd-hvs:10.24,tesla-powerwall-3 \
    --price-point mid --markup-pct 8 --markup-dkk 2500 -o /tmp/products.yaml
python tools/catalog_from_market.py --all --format csv -o batteries.csv
```

- `id` selects all size options; `id:kWh` one option (matches usable or nominal kWh).
- Price = price point (`low`/`mid`/`high` of the range) × (1 + markup-pct/100)
  + markup-dkk, rounded to `--round` (default 500 kr).
- Mapping to `BatterySpec`: `capacity_kwh` = nominal kWh, `depth_of_discharge`
  = usable / nominal, `power_kw` = min(charge, discharge) (the engine uses one
  symmetric limit), `roundtrip_efficiency` = AC figure, `cycle_life` =
  warranty cycles if published else 6000, other fields = BatterySpec defaults.
- Unverified inputs are listed on stderr and in the YAML header; `--strict`
  exits 1 if any were used. `--format json` includes per-product provenance.
- Output is validated against `BatterySpec`; the CSV uses the same columns as
  the tenant-onboarding `batteries.csv`. Nothing under `api/tenants/` is
  written unless you point `-o` there; paste the `products:` block into the
  tenant file yourself.

## Updating the data

Edit `data/reference/battery_market.yaml`, keep `source`/`verified` honest,
add new sources under `sources:` and bump `researched:`. Run
`PYTHONPATH=engine/src python -m pytest api/tests/test_catalog_from_market.py`
— it validates structure, source keys and that every option builds a valid
`BatterySpec`.

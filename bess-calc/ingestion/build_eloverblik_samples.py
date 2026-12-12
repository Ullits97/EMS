"""Generate SYNTHETIC sample files in the Eloverblik "Måledata" export format.

The files are test fixtures for the "Brug dit eget forbrug fra Eloverblik"
upload (widget unit tests, API tests and the Playwright e2e upload). The
values are made up (deterministic, seeded); the layout follows the real
export (docs/eloverblik.md): semicolon separated, decimal comma, local
Danish wall-clock time "DD-MM-YYYY HH:MM:SS", the 02:00 hour missing on the
spring DST day and repeated on the autumn DST day. Metering point ids are
fictitious.

Writes to data/samples/eloverblik/:
    eloverblik_forbrug_time.csv      one consumption point, hourly, with gaps
    eloverblik_solceller_time.csv    PV owner: consumption (net import) and
                                     production (export) points, hourly
    eloverblik_forbrug_time.xlsx     same data as the first CSV, as Meterdata.xlsx
                                     (dates as Excel serials, like the real file)

Usage:
    python ingestion/build_eloverblik_samples.py
"""

from __future__ import annotations

import math
import zipfile
from datetime import datetime, timedelta, timezone
from pathlib import Path
from xml.sax.saxutils import escape
from zoneinfo import ZoneInfo

import numpy as np

OUT = Path(__file__).resolve().parents[1] / "data" / "samples" / "eloverblik"
TZ = ZoneInfo("Europe/Copenhagen")
START = datetime(2025, 12, 1, tzinfo=TZ)  # local midnight
END = datetime(2026, 12, 1, tzinfo=TZ)
HEADER = "MålepunktsID;Fra_dato;Til_dato;Mængde;Måleenhed;Kvalitet;Type"
CONSUMPTION_ID = "571234500000000017"  # fictitious
PRODUCTION_ID = "571234500000000024"  # fictitious
SEED = 2026


def hours_utc() -> list[datetime]:
    """Every UTC hour from START to END (local midnights)."""
    t = START.astimezone(timezone.utc)
    end = END.astimezone(timezone.utc)
    out = []
    while t < end:
        out.append(t)
        t += timedelta(hours=1)
    return out


def household_load(hours: list[datetime], rng: np.random.Generator, annual: float) -> np.ndarray:
    """Plausible Danish house: night base, morning and evening peaks, winter higher."""
    vals = []
    for t in hours:
        loc = t.astimezone(TZ)
        h = loc.hour
        weekend = loc.weekday() >= 5
        doy = loc.timetuple().tm_yday
        season = 1.0 + 0.30 * math.cos(2 * math.pi * (doy - 15) / 365.0)
        morning = 0.35 * math.exp(-0.5 * ((h - (9.0 if weekend else 7.0)) / 1.3) ** 2)
        evening = 0.75 * math.exp(-0.5 * ((h - 18.5) / 1.8) ** 2)
        midday = (0.25 if weekend else 0.08) * math.exp(-0.5 * ((h - 13.0) / 2.5) ** 2)
        vals.append((0.22 + morning + evening + midday) * season)
    arr = np.asarray(vals) * rng.lognormal(0.0, 0.25, len(vals))
    return arr * (annual / arr.sum())


def pv_production(hours: list[datetime], rng: np.random.Generator, kwp: float) -> np.ndarray:
    """Simple sun-elevation model with daily cloudiness (kWh per hour)."""
    days = {}
    out = []
    for t in hours:
        loc = t.astimezone(TZ)
        doy = loc.timetuple().tm_yday
        if doy not in days:
            days[doy] = rng.uniform(0.15, 1.0)
        decl = 23.44 * math.sin(2 * math.pi * (284 + doy) / 365.0)
        solar_hour = t.hour + t.minute / 60 + 10.0 / 15.0 + 0.5  # mid-hour, 10°E
        ha = 15.0 * (solar_hour - 12.0)
        lat = math.radians(56.0)
        sin_el = math.sin(lat) * math.sin(math.radians(decl)) + math.cos(lat) * math.cos(
            math.radians(decl)
        ) * math.cos(math.radians(ha))
        out.append(max(sin_el, 0.0) ** 1.3 * kwp * 0.85 * days[doy])
    return np.asarray(out)


def wall_clock_rows(point: str, hours: list[datetime], values: np.ndarray, quality) -> list[str]:
    rows = []
    for i, (t, v) in enumerate(zip(hours, values)):
        if v is None:
            continue
        a = t.astimezone(TZ).replace(tzinfo=None)
        b = (t + timedelta(hours=1)).astimezone(TZ).replace(tzinfo=None)
        amount = f"{v:.3f}".replace(".", ",")
        rows.append(
            f"{point};{a:%d-%m-%Y %H:%M:%S};{b:%d-%m-%Y %H:%M:%S};{amount};KWH;{quality(i)};Tidsserie"
        )
    return rows


def _gaps(hours: list[datetime]) -> set[int]:
    """A missing day (10 June 2026) and three scattered missing hours."""
    missing = set()
    for i, t in enumerate(hours):
        loc = t.astimezone(TZ)
        if (loc.month, loc.day) == (6, 10):
            missing.add(i)
    missing.update({500, 3001, 7100})
    return missing


def write_csv(path: Path, rows: list[str]) -> None:
    path.write_text(HEADER + "\n" + "\n".join(rows) + "\n", encoding="utf-8")


def _cell_ref(col: int, row: int) -> str:
    return f"{'ABCDEFG'[col]}{row}"


def write_xlsx(path: Path, csv_rows: list[str]) -> None:
    """Minimal Meterdata.xlsx: shared strings for text, Excel serials for dates."""
    strings: dict[str, int] = {}

    def sst(text: str) -> int:
        return strings.setdefault(text, len(strings))

    epoch = datetime(1899, 12, 30)
    sheet_rows = []
    for r, line in enumerate([HEADER, *csv_rows], start=1):
        cells = line.split(";")
        xml_cells = []
        for c, value in enumerate(cells):
            ref = _cell_ref(c, r)
            if r > 1 and c in (1, 2):
                dt = datetime.strptime(value, "%d-%m-%Y %H:%M:%S")
                serial = (dt - epoch) / timedelta(days=1)
                xml_cells.append(f'<c r="{ref}" s="1"><v>{serial:.10f}</v></c>')
            elif r > 1 and c == 3:
                xml_cells.append(f'<c r="{ref}"><v>{value.replace(",", ".")}</v></c>')
            else:
                xml_cells.append(f'<c r="{ref}" t="s"><v>{sst(value)}</v></c>')
        sheet_rows.append(f'<row r="{r}">{"".join(xml_cells)}</row>')
    ns = 'xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main"'
    rel_ns = 'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships"'
    sheet = (
        f'<?xml version="1.0" encoding="UTF-8" standalone="yes"?><worksheet {ns}>'
        f'<sheetData>{"".join(sheet_rows)}</sheetData></worksheet>'
    )
    shared = (
        f'<?xml version="1.0" encoding="UTF-8" standalone="yes"?><sst {ns} count="{len(strings)}" '
        f'uniqueCount="{len(strings)}">'
        + "".join(f"<si><t>{escape(s)}</t></si>" for s in strings)
        + "</sst>"
    )
    styles = (
        f'<?xml version="1.0" encoding="UTF-8" standalone="yes"?><styleSheet {ns}>'
        '<numFmts count="1"><numFmt numFmtId="164" formatCode="dd\\-mm\\-yyyy\\ hh:mm:ss"/></numFmts>'
        '<fonts count="1"><font><sz val="11"/><name val="Calibri"/></font></fonts>'
        '<fills count="1"><fill><patternFill patternType="none"/></fill></fills>'
        '<borders count="1"><border/></borders>'
        '<cellStyleXfs count="1"><xf numFmtId="0" fontId="0" fillId="0" borderId="0"/></cellStyleXfs>'
        '<cellXfs count="2"><xf numFmtId="0" fontId="0" fillId="0" borderId="0" xfId="0"/>'
        '<xf numFmtId="164" fontId="0" fillId="0" borderId="0" xfId="0" applyNumberFormat="1"/>'
        "</cellXfs></styleSheet>"
    )
    workbook = (
        f'<?xml version="1.0" encoding="UTF-8" standalone="yes"?><workbook {ns} {rel_ns}>'
        '<sheets><sheet name="Meterdata" sheetId="1" r:id="rId1"/></sheets></workbook>'
    )
    rels_ns = 'xmlns="http://schemas.openxmlformats.org/package/2006/relationships"'
    od = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
    wb_rels = (
        f'<?xml version="1.0" encoding="UTF-8" standalone="yes"?><Relationships {rels_ns}>'
        f'<Relationship Id="rId1" Type="{od}/worksheet" Target="worksheets/sheet1.xml"/>'
        f'<Relationship Id="rId2" Type="{od}/sharedStrings" Target="sharedStrings.xml"/>'
        f'<Relationship Id="rId3" Type="{od}/styles" Target="styles.xml"/></Relationships>'
    )
    root_rels = (
        f'<?xml version="1.0" encoding="UTF-8" standalone="yes"?><Relationships {rels_ns}>'
        f'<Relationship Id="rId1" Type="{od}/officeDocument" Target="xl/workbook.xml"/>'
        "</Relationships>"
    )
    ct = "application/vnd.openxmlformats-officedocument.spreadsheetml"
    content_types = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
        '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
        '<Default Extension="xml" ContentType="application/xml"/>'
        f'<Override PartName="/xl/workbook.xml" ContentType="{ct}.sheet.main+xml"/>'
        f'<Override PartName="/xl/worksheets/sheet1.xml" ContentType="{ct}.worksheet+xml"/>'
        f'<Override PartName="/xl/sharedStrings.xml" ContentType="{ct}.sharedStrings+xml"/>'
        f'<Override PartName="/xl/styles.xml" ContentType="{ct}.styles+xml"/>'
        "</Types>"
    )
    fixed = (2026, 1, 1, 0, 0, 0)  # reproducible zip timestamps
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as zf:
        for name, text in (
            ("[Content_Types].xml", content_types),
            ("_rels/.rels", root_rels),
            ("xl/workbook.xml", workbook),
            ("xl/_rels/workbook.xml.rels", wb_rels),
            ("xl/styles.xml", styles),
            ("xl/sharedStrings.xml", shared),
            ("xl/worksheets/sheet1.xml", sheet),
        ):
            zf.writestr(zipfile.ZipInfo(name, fixed), text, compress_type=zipfile.ZIP_DEFLATED)


def main() -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    hours = hours_utc()
    rng = np.random.default_rng(SEED)

    # 1) Household without PV: ~4.700 kWh/year, one missing day + 3 hours.
    load = household_load(hours, rng, 4700.0)
    missing = _gaps(hours)
    values = np.array([None if i in missing else v for i, v in enumerate(load)], dtype=object)
    estimated = set(range(2000, 2006))
    rows = wall_clock_rows(
        CONSUMPTION_ID, hours, values, lambda i: "Estimeret" if i in estimated else "Målt"
    )
    write_csv(OUT / "eloverblik_forbrug_time.csv", rows)
    write_xlsx(OUT / "eloverblik_forbrug_time.xlsx", rows)

    # 2) PV owner (6 kWp): net import on the consumption point, export on the
    #    production point (what a net meter registers per hour).
    gross = household_load(hours, rng, 5200.0)
    pv = pv_production(hours, rng, 6.0)
    imp = np.maximum(gross - pv, 0.0)
    exp = np.maximum(pv - gross, 0.0)
    rows = wall_clock_rows(CONSUMPTION_ID, hours, imp, lambda i: "Målt")
    rows += wall_clock_rows(PRODUCTION_ID, hours, exp, lambda i: "Målt")
    write_csv(OUT / "eloverblik_solceller_time.csv", rows)
    print(
        f"wrote {OUT}: no-PV {load.sum():.0f} kWh; PV owner import {imp.sum():.0f} kWh, "
        f"export {exp.sum():.0f} kWh, production {pv.sum():.0f} kWh"
    )


if __name__ == "__main__":
    main()

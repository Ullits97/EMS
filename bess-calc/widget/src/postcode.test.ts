import { describe, expect, it } from "vitest";
import rawData from "./data/postcodes.json";
import { DICTS } from "./i18n";
import { DSOS, approximationTariff, lookupPostcode, mapPostcode, resolveSite } from "./postcode";

const data = rawData as unknown as {
  postcodes: Record<string, [string, string, string]>;
  dsos: Record<string, { name: string; tariff: string | null }>;
};

describe("lookupPostcode", () => {
  it.each([
    [1000, "København K", "DK2", "radius"],
    [1799, "København V", "DK2", "radius"],
    [1999, "Frederiksberg C", "DK2", "radius"],
    [2000, "Frederiksberg", "DK2", "radius"],
    [2640, "Hedehusene", "DK2", "radius"],
    [2670, "Greve", "DK2", "cerius"],
    [2690, "Karlslunde", "DK2", "cerius"],
    [3670, "Veksø Sjælland", "DK2", "radius"],
    [3700, "Rønne", "DK2", "el_net_oest"],
    [3790, "Hasle", "DK2", "el_net_oest"],
    [4000, "Roskilde", "DK2", "cerius"],
    [4050, "Skibby", "DK2", "radius"],
    [4220, "Korsør", "DK2", "cerius"],
    [4592, "Sejerø", "DK2", "cerius"],
    [4990, "Sakskøbing", "DK2", "cerius"],
    [5000, "Odense C", "DK1", "vores_elnet"],
    [5800, "Nyborg", "DK1", "vores_elnet"],
    [5985, "Søby Ærø", "DK1", "vores_elnet"],
    [6000, "Kolding", "DK1", "trefor"],
    [6400, "Sønderborg", "DK1", "n1"],
    [6950, "Ringkøbing", "DK1", "rah"],
    [7430, "Ikast", "DK1", "ikast"],
    [8000, "Aarhus C", "DK1", "konstant"],
    [8305, "Samsø", "DK1", "konstant"],
    [8450, "Hammel", "DK1", "hammel"],
    [8592, "Anholt", "DK1", "konstant"],
    [9000, "Aalborg", "DK1", "n1"],
    [9940, "Læsø", "DK1", "n1"],
    [9990, "Skagen", "DK1", "n1"],
  ])("%i -> %s, %s, %s", (code, town, area, dso) => {
    const info = lookupPostcode(code);
    expect(info).not.toBeNull();
    expect(info!.town).toBe(town);
    expect(info!.price_area).toBe(area);
    expect(info!.dso.id).toBe(dso);
  });

  it.each([0, 999, 2001, 3800, 3900, 3999, 4999, 9991, 10000, 8000.5, NaN])(
    "rejects %s",
    (code) => {
      expect(lookupPostcode(code)).toBeNull();
    },
  );

  it("puts every postcode east of the Great Belt in DK2 and the rest in DK1", () => {
    for (const [code, [, area]] of Object.entries(data.postcodes)) {
      expect(area, code).toBe(Number(code) < 5000 ? "DK2" : "DK1");
    }
  });

  it("references only known DSOs and covers every postcode region", () => {
    for (const [, , dso] of Object.values(data.postcodes)) {
      expect(data.dsos[dso], dso).toBeDefined();
    }
    const codes = Object.keys(data.postcodes);
    expect(codes.length).toBeGreaterThan(550);
    for (const first of ["2", "3", "4", "5", "6", "7", "8", "9"]) {
      expect(codes.some((c) => c.startsWith(first)), first).toBe(true);
    }
  });
});

describe("resolveSite", () => {
  it("uses the DSO's own tariffs when supported", () => {
    const site = resolveSite(2100)!;
    expect(site).toMatchObject({
      price_area: "DK2",
      dso: "radius",
      dsoName: "Radius Elnet",
      approximated: false,
    });
    expect(site.label).toBe("København Ø · DK2 · Radius Elnet");
  });

  it("approximates an unsupported DK1 DSO with N1 and says so", () => {
    const site = resolveSite(7100)!;
    expect(site.dso).toBe("n1");
    expect(site.dsoName).toBe("Trefor El-net");
    expect(site.tariffName).toBe("N1");
    expect(site.approximated).toBe(true);
    expect(DICTS.da.siteApproxNote(site.dsoName, site.tariffName)).toBe(
      "Dit netselskab (Trefor El-net) er ikke med i beregneren endnu – vi bruger " +
        "tarifferne for N1 som tilnærmelse.",
    );
    expect(DICTS.en.siteApproxNote(site.dsoName, site.tariffName)).toContain(
      "tariffs of N1",
    );
  });

  it("approximates an unsupported DK2 DSO (Bornholm) with Cerius", () => {
    const site = resolveSite(3730)!;
    expect(site).toMatchObject({ price_area: "DK2", dso: "cerius", dsoName: "El-net Øst" });
    expect(site).toMatchObject({ approximated: true, tariffName: "Cerius" });
  });

  it("honours a DSO override but keeps the postcode's price area", () => {
    expect(resolveSite(8000, "n1")).toMatchObject({
      price_area: "DK1",
      dso: "n1",
      approximated: false,
    });
    expect(resolveSite(2100, "dinel")).toMatchObject({
      price_area: "DK2",
      dso: "cerius",
      dsoName: "Dinel",
      approximated: true,
    });
  });

  it("ignores unknown overrides and unknown postcodes", () => {
    expect(resolveSite(8000, "nope")!.dsoName).toBe("Konstant");
    expect(resolveSite(8000, null)!.dsoName).toBe("Konstant");
    expect(resolveSite(3900)).toBeNull();
  });

  it("keeps mapPostcode as the default-DSO shorthand", () => {
    expect(mapPostcode(5000)).toEqual(resolveSite(5000));
  });
});

describe("DSO catalog", () => {
  it("lists every DSO once, sorted by Danish name", () => {
    const names = DSOS.map((d) => d.name);
    expect(new Set(names).size).toBe(names.length);
    expect([...names].sort((a, b) => a.localeCompare(b, "da"))).toEqual(names);
    expect(
      DSOS.filter((d) => d.tariff)
        .map((d) => d.id)
        .sort(),
    ).toEqual(["cerius", "n1", "radius"]);
  });

  it("approximates by price area", () => {
    expect(approximationTariff("DK1")).toBe("n1");
    expect(approximationTariff("DK2")).toBe("cerius");
  });
});

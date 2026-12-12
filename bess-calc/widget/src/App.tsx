import { useEffect, useMemo, useState } from "react";
import { ApiClient } from "./api";
import { InputStep, type InputValues } from "./components/InputStep";
import { InstallerArea, InstallerLink, useInstallerMode } from "./components/InstallerArea"; // advanced-mode hook
import { ResultStep } from "./components/ResultStep";
import type { OverviewDraft } from "./advanced/prefill"; // advanced-prefill hook
import { contractSite } from "./contract"; // electricity-contract hook
import { mapPostcode } from "./postcode";
import { usePriceScenarios } from "./priceScenarios"; // price-scenarios hook
import { overviewAncillary } from "./ancillary"; // ancillary hook
import type {
  BatterySpec,
  PVProduct,
  PVSpec,
  SimulationRequest,
  SimulationResult,
  TenantCatalog,
} from "./types";

interface Props {
  tenantId: string;
  apiBase: string;
}

type Alternative = { product: BatterySpec; result: SimulationResult };
type PvAlternative = { product: PVProduct; result: SimulationResult };

type Phase =
  | { step: "input" }
  | { step: "loading" }
  | {
      step: "result";
      result: SimulationResult;
      request: SimulationRequest; // the request behind `result` (with any Eloverblik series)
      battery: BatterySpec;
      alternatives: Alternative[] | null;
      pvAlternatives: PvAlternative[] | null;
    }
  | { step: "error"; message: string };

// `sweep`: a candidate in a size comparison. Those skip the optimal strategy C
// (it adds runtime and the ranking uses prisoptimeret styring); the winning
// combination is then requested once more with the default, which adds C
// when there is PV.
function buildRequest(
  values: InputValues,
  battery: BatterySpec,
  pv: PVSpec | null,
  sweep = false,
): SimulationRequest {
  const site = mapPostcode(values.postcode)!;
  return {
    battery,
    pv,
    consumption: { annual_kwh: values.annualKwh, profile: values.profile, ...values.customLoad }, // eloverblik hook
    site: { price_area: site.price_area, dso: site.dso, ...contractSite(values.contract, pv !== null) },
    scenario: sweep
      ? { tax_scenario: "low_2026_27", optimal_dispatch: false }
      : { tax_scenario: "low_2026_27" },
    // ancillary hook: size sweeps rank the battery alone; the final request adds it
    ...(values.ancillary && !sweep ? { ancillary: overviewAncillary(site.price_area) } : {}),
  };
}

interface PvCandidate {
  product: PVProduct | null;
  spec: PVSpec | null;
}

function batteryCandidates(values: InputValues, catalog: TenantCatalog): BatterySpec[] {
  if (values.batteryName === "auto") return catalog.products;
  const catalogBattery = catalog.products.find((p) => p.name === values.batteryName);
  if (!catalogBattery) throw new Error("Ukendt batterimodel");
  return [
    values.batteryPriceDkk != null
      ? { ...catalogBattery, price_dkk_installed: values.batteryPriceDkk }
      : catalogBattery,
  ];
}

// values.pvName is undefined in the free-form fallback mode (no PV catalog
// configured for this tenant), "auto" to sweep the whole PV catalog, or a
// specific catalog product name — mirrors batteryCandidates above.
function pvCandidates(values: InputValues, catalog: TenantCatalog): PvCandidate[] {
  if (!values.hasPv) return [{ product: null, spec: null }];

  if (values.pvName == null) {
    return [
      {
        product: null,
        spec: {
          kwp: values.pvKwp,
          orientation: values.pvOrientation,
          tilt_deg: 35,
          price_dkk_installed: values.pvPriceDkk ?? null,
          ownership: values.pvOwnership, // existing-solar hook (catalog paths = considering)
        },
      },
    ];
  }

  if (values.pvName === "auto") {
    return catalog.pv_products.map((product) => ({
      product,
      spec: {
        kwp: product.kwp,
        orientation: values.pvOrientation,
        tilt_deg: 35,
        price_dkk_installed: product.price_dkk_installed,
      },
    }));
  }

  const product = catalog.pv_products.find((p) => p.name === values.pvName);
  if (!product) throw new Error("Ukendt solcelleanlæg");
  return [
    {
      product,
      spec: {
        kwp: product.kwp,
        orientation: values.pvOrientation,
        tilt_deg: 35,
        price_dkk_installed: values.pvPriceDkk ?? product.price_dkk_installed,
      },
    },
  ];
}

// Ranks a combination by the combined PV+battery investment when a priced
// PV is part of it, else falls back to the battery-only NPV (unchanged
// behavior when there's no priced PV in the picture).
function metric(result: SimulationResult): number {
  return result.package_economics?.npv_dkk ?? result.strategies.price_optimized.npv_dkk;
}

export function App({ tenantId, apiBase }: Props) {
  const client = useMemo(() => new ApiClient(apiBase, tenantId), [apiBase, tenantId]);
  const [catalog, setCatalog] = useState<TenantCatalog | null>(null);
  const [catalogError, setCatalogError] = useState<string | null>(null);
  const [phase, setPhase] = useState<Phase>({ step: "input" });
  const installer = useInstallerMode(apiBase, tenantId); // advanced-mode hook
  const [draft, setDraft] = useState<OverviewDraft | null>(null); // advanced-prefill hook
  const scenarios = usePriceScenarios(client); // price-scenarios hook: fetched after first render

  useEffect(() => {
    client
      .catalog()
      .then(setCatalog)
      .catch((err: Error) => setCatalogError(err.message));
  }, [client]);

  const brandColor = catalog?.branding.primary_color ?? "#1d7a5f";

  async function onSubmit(values: InputValues): Promise<void> {
    if (!catalog) return;
    setPhase({ step: "loading" });
    scenarios.reset(); // price-scenarios hook
    try {
      const batteries = batteryCandidates(values, catalog);
      const pvs = pvCandidates(values, catalog);
      const combos = batteries.flatMap((battery) => pvs.map((pv) => ({ battery, pv })));

      if (combos.length === 1) {
        const { battery, pv } = combos[0];
        const request = buildRequest(values, battery, pv.spec);
        const result = await client.simulate(request);
        setPhase({ step: "result", result, request, battery, alternatives: null, pvAlternatives: null });
        scenarios.load(buildRequest(values, battery, pv.spec)); // price-scenarios hook
        return;
      }

      const runs = await Promise.all(
        combos.map(async (combo) => ({
          ...combo,
          result: await client.simulate(buildRequest(values, combo.battery, combo.pv.spec, true)),
        })),
      );
      const best = runs.reduce((a, b) => (metric(b.result) > metric(a.result) ? b : a));
      // A/B′ figures are unchanged by C, so the comparison tables keep the sweep runs.
      const request = buildRequest(values, best.battery, best.pv.spec);
      const full = await client.simulate(request);

      // Two separate 1D comparisons rather than a full N×M grid: each
      // dimension held at the overall winner's choice for the other.
      const alternatives =
        batteries.length > 1
          ? runs
              .filter((r) => r.pv.spec === best.pv.spec)
              .map((r) => ({ product: r.battery, result: r.result }))
          : null;
      const pvAlternatives =
        values.pvName === "auto"
          ? runs
              .filter((r) => r.battery === best.battery)
              .map((r) => ({ product: r.pv.product!, result: r.result }))
          : null;

      setPhase({
        step: "result",
        result: full,
        request,
        battery: best.battery,
        alternatives,
        pvAlternatives,
      });
      scenarios.load(buildRequest(values, best.battery, best.pv.spec)); // price-scenarios hook
    } catch (err) {
      setPhase({ step: "error", message: (err as Error).message });
    }
  }

  return (
    <div className="bc-root" style={{ ["--bc-primary" as string]: brandColor }}>
      <header className="bc-header">
        {catalog?.branding.logo_url ? (
          <img className="bc-logo" src={catalog.branding.logo_url} alt={catalog.branding.name} />
        ) : null}
        <div>
          <h2 className="bc-title">Batteriberegner</h2>
          <p className="bc-subtitle">
            {catalog ? catalog.branding.name : "Indlæser…"} · Beregn din besparelse med et
            hjemmebatteri
          </p>
        </div>
      </header>
      <InstallerArea installer={installer} catalog={catalog} draft={draft} /* advanced-mode hook */ />

      {catalogError ? (
        <p className="bc-error">Kunne ikke kontakte beregningstjenesten: {catalogError}</p>
      ) : null}

      {/* Kept mounted (hidden) while loading/showing the result, so "Ret
          indtastning" and "Prøv igen" return to the values just entered. */}
      {catalog ? (
        <div hidden={phase.step !== "input"}>
          <InputStep
            products={catalog.products}
            pvProducts={catalog.pv_products}
            onSubmit={onSubmit}
            onDraft={setDraft}
          />
        </div>
      ) : null}

      {phase.step === "loading" ? (
        <div className="bc-loading" role="status">
          <div className="bc-spinner" aria-hidden="true" />
          <p>Simulerer et helt år kvarter for kvarter…</p>
        </div>
      ) : null}

      {phase.step === "error" ? (
        <div>
          <p className="bc-error">{phase.message}</p>
          <button className="bc-button" onClick={() => setPhase({ step: "input" })}>
            Prøv igen
          </button>
        </div>
      ) : null}

      {phase.step === "result" && catalog ? (
        <ResultStep
          result={phase.result}
          battery={phase.battery}
          alternatives={phase.alternatives}
          pvAlternatives={phase.pvAlternatives}
          priceScenarios={scenarios.state}
          branding={catalog.branding}
          leadsEnabled={catalog.leads_enabled}
          onSubmitLead={async (contact) => {
            await client.submitLead(contact, phase.result.input_echo, phase.result);
          }}
          onBack={() => setPhase({ step: "input" })}
          // operation-chart hook: the full request, since input_echo drops Eloverblik series
          loadTimeseries={() => client.timeseries(phase.request)}
        />
      ) : null}
      <InstallerLink installer={installer} /* advanced-mode hook */ />
    </div>
  );
}

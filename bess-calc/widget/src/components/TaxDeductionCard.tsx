import type { SimulationResult } from "../types";
import type { GrossFigures, InvestmentAdjustment } from "../taxDeductionTypes";
import { dkk, paybackYearsText } from "../format";
import "../taxDeduction.css";

interface Props {
  result: SimulationResult;
  lifetimeYears: number;
}

function payback(low: number | null, high: number | null, lifetime: number): string {
  return paybackYearsText(low, high, `over ${lifetime} år`);
}

function Row({
  label,
  adj,
  gross,
  net,
  lifetime,
}: {
  label: string;
  adj: InvestmentAdjustment;
  gross: GrossFigures;
  net: GrossFigures;
  lifetime: number;
}) {
  return (
    <tr>
      <td>{label}</td>
      <td>{dkk(adj.gross_dkk)}</td>
      <td>{adj.deduction_value_dkk > 0 ? `−${dkk(adj.deduction_value_dkk)}` : "—"}</td>
      <td>{adj.subsidy_dkk > 0 ? `−${dkk(adj.subsidy_dkk)}` : "—"}</td>
      <td>
        <strong>{dkk(adj.net_dkk)}</strong>
      </td>
      <td>
        {payback(gross.payback_years_low, gross.payback_years_high, lifetime)} →{" "}
        <strong>{payback(net.payback_years_low, net.payback_years_high, lifetime)}</strong>
      </td>
    </tr>
  );
}

// Gross vs. net investment, shown only when result.tax_deduction is present.
export function TaxDeductionCard({ result, lifetimeYears }: Props) {
  const td = result.tax_deduction;
  if (!td) return null;
  const b = result.strategies.price_optimized;
  const pk = result.package_economics;

  return (
    <div className="bc-td-card">
      <div className="bc-table-wrap">
        <table className="bc-table">
          <thead>
            <tr>
              <th></th>
              <th>Pris</th>
              <th>Håndværkerfradrag</th>
              <th>Tilskud/rabat</th>
              <th>Nettoinvestering</th>
              <th>Tilbagebetalingstid (før → efter)</th>
            </tr>
          </thead>
          <tbody>
            <Row
              label="Batteri"
              adj={td.battery}
              gross={td.gross_strategies.price_optimized}
              net={b}
              lifetime={lifetimeYears}
            />
            {td.package && td.gross_package && pk ? (
              <Row
                label="Solceller + batteri"
                adj={td.package}
                gross={td.gross_package}
                net={pk}
                lifetime={lifetimeYears}
              />
            ) : null}
          </tbody>
        </table>
      </div>
      {td.haandvaerkerfradrag ? (
        <p className="bc-hint">
          Beregnet for {td.adults} {td.adults === 1 ? "voksen" : "voksne"} med en grænse på{" "}
          {dkk(td.parameters.cap_per_person_dkk)} arbejdsløn pr. person ({td.install_year}) og
          en skatteværdi på ca. {Math.round(td.parameters.tax_value_rate * 100)}%.
          {!td.battery_eligible ? " Batteriets arbejdsløn er ikke medregnet (ingen solceller)." : ""}
        </p>
      ) : null}
      <div className="bc-callout bc-callout--warning bc-td-callout">
        <span className="bc-callout-icon" aria-hidden="true">
          ⚠
        </span>
        <span>{td.disclaimer_da}</span>
      </div>
    </div>
  );
}

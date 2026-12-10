// Result-page notes for the customer's electricity contract (../contract.ts).
// Both render nothing for results without contract terms.

import { contractSummary, FIXED_PRICE_NOTE, type SiteContract } from "../contract";
import "./contract.css";

type Site = SiteContract & { contract?: string };

/** Plain statement under the headline when the customer has a fixed price. */
export function ContractNote({ site }: { site: Site }) {
  if (site.contract !== "fixed") return null;
  return (
    <p className="bc-contract-note" role="note">
      <strong>Du har fastpris.</strong> {FIXED_PRICE_NOTE} Beregningen bruger din faste pris i alle
      timer, så prisarbitrage giver ingen gevinst.
    </p>
  );
}

/** "Elaftale" row for "Dine indtastninger". */
export function ContractEcho({ site }: { site: Site }) {
  const summary = contractSummary(site);
  if (!summary) return null;
  return (
    <>
      <dt>Elaftale</dt>
      <dd>{summary}</dd>
    </>
  );
}

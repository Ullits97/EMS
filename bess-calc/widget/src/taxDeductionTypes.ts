// Optional tax-deduction feature; mirrors engine/src/besscalc/tax_deduction_models.py
// and api/tax_deduction_config.py.

export interface SubsidyLine {
  label_da: string;
  amount_dkk: number;
  pct_of_battery_price: number;
}

export interface TaxDeductionOffer {
  enabled: boolean;
  max_adults: number;
  labour_share_battery: number;
  labour_share_pv: number;
  cap_per_person_dkk: number;
  tax_value_rate: number;
  parameters_verified: boolean;
  battery_requires_pv: boolean;
  subsidies: SubsidyLine[];
}

// What the widget sends; labour shares/subsidies are injected server-side.
export interface TaxDeductionSpec {
  haandvaerkerfradrag: boolean;
  adults: number;
}

export interface TaxDeductionChoice {
  haandvaerkerfradrag: boolean;
  adults: number;
}

export interface InvestmentAdjustment {
  gross_dkk: number;
  labour_dkk: number;
  deductible_dkk: number;
  deduction_value_dkk: number;
  subsidy_dkk: number;
  net_dkk: number;
}

export interface GrossFigures {
  payback_years_low: number | null;
  payback_years_high: number | null;
  npv_dkk: number;
  npv_dkk_high: number;
}

export interface TaxDeductionResult {
  haandvaerkerfradrag: boolean;
  adults: number;
  install_year: number;
  parameters: {
    valid_from: string;
    cap_per_person_dkk: number;
    tax_value_rate: number;
    source: string;
    verified: boolean;
    battery_requires_pv: boolean;
    eligibility_verified: boolean;
  };
  labour_share_battery: number;
  labour_share_pv: number;
  battery_eligible: boolean;
  subsidies: { label_da: string; amount_dkk: number }[];
  battery: InvestmentAdjustment;
  pv: InvestmentAdjustment | null;
  package: InvestmentAdjustment | null;
  gross_strategies: Record<string, GrossFigures>;
  gross_package: GrossFigures | null;
  gross_pv: GrossFigures | null;
  notes_da: string[];
  disclaimer_da: string;
}

// Request field to spread into SimulationRequest (empty when not offered).
export function taxDeductionField(
  choice: TaxDeductionChoice | undefined,
): { tax_deduction?: TaxDeductionSpec } {
  return choice ? { tax_deduction: { ...choice } } : {};
}

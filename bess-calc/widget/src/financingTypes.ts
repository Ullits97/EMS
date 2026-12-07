// Optional financing view. Mirrors engine/src/besscalc/financing.py and
// api/financing_config.py.

export interface FinancingSpec {
  down_payment_dkk: number;
  term_years: number;
  annual_interest_rate: number; // fraction
  establishment_fee_dkk: number;
}

export interface FinancingOffer {
  offered: boolean;
  default_interest_rate_pct: number;
  terms_years: number[];
  default_term_years: number;
  default_down_payment_pct: number;
  establishment_fee_dkk: number;
  partner_name?: string | null;
  partner_text_da?: string | null;
  partner_text_en?: string | null;
}

export interface FinancingYear {
  year: number;
  loan_payments_dkk: number;
  interest_dkk: number;
  balance_end_dkk: number;
  savings_dkk_low: number;
  savings_dkk_high: number;
  net_dkk_low: number;
  net_dkk_high: number;
  cumulative_dkk_low: number;
  cumulative_dkk_high: number;
}

export interface FinancingResult {
  financed_price_dkk: number;
  includes_pv: boolean;
  down_payment_dkk: number;
  loan_amount_dkk: number;
  establishment_fee_dkk: number;
  term_years: number;
  term_months: number;
  annual_interest_rate: number;
  aaop: number;
  monthly_payment_dkk: number;
  total_interest_dkk: number;
  total_credit_cost_dkk: number;
  total_repayable_dkk: number;
  total_cost_incl_down_payment_dkk: number;
  monthly_savings_avg_dkk_low: number;
  monthly_savings_avg_dkk_high: number;
  monthly_savings_year1_dkk_low: number;
  monthly_savings_year1_dkk_high: number;
  net_monthly_year1_dkk_low: number;
  net_monthly_year1_dkk_high: number;
  break_even_year_low: number | null;
  break_even_year_high: number | null;
  npv_dkk: number;
  npv_dkk_high: number;
  years: FinancingYear[];
  notes_da: string[];
  notes?: string[]; // in the requested language (newer APIs)
}

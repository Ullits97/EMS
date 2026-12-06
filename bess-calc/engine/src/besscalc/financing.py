"""Optional financing view: loan / installer financing vs. expected savings.

Opt-in via `SimulationRequest.financing`; when absent nothing here runs and
the result has no `financing` key at all (byte-identical output).

Model:
- Financed price = battery price, plus the PV price when PV is priced (then
  the savings compared against are the PV+battery package savings vs. no
  system, i.e. the same basis as `package_economics`); otherwise the
  battery's price-optimized strategy savings (same as the headline).
- Loan amount = financed price - down payment. An optional establishment
  fee (stiftelsesomkostninger) is added to the loan principal and repaid
  over the term, which is how installer financing is usually set up.
- Fixed nominal annual interest rate, monthly compounding (r/12), monthly
  annuity payments over `term_years * 12` months.
- ÅOP (annual percentage rate of charge) is the effective annual rate at
  which the amount actually paid out (loan amount, excluding the financed
  fee) equals the present value of all payments: (1 + i_month)^12 - 1.
- Savings per year use the existing realism blend: `_low` = headline
  (realism-scaled), `_high` = unscaled upper bound, exactly like
  StrategyEconomics. Monthly savings are the yearly figure / 12.
- Cashflow years run to max(battery lifetime, loan term); beyond the battery
  lifetime savings are 0 (payments may continue).
- NPV with financing discounts the yearly net cashflow (savings - loan
  payments) at the scenario discount rate, with the down payment at t=0.

Illustrative example only, not a credit offer (see FinancingResult.notes_da).
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from pydantic import BaseModel, Field

if TYPE_CHECKING:  # avoid import cycles: models.py imports this module
    from .models import SimulationRequest
    from .simulate import LifetimeRaw, YearRun

# Danish rate cap (kreditaftaleloven § 7 a): ÅOP max 35 %, debitorrente max 25 %.
MAX_INTEREST_RATE = 0.25
MAX_AAOP = 0.35
MAX_TERM_YEARS = 25
MAX_ESTABLISHMENT_FEE_DKK = 50_000.0


class FinancingSpec(BaseModel):
    """Loan parameters supplied with a simulation request."""

    down_payment_dkk: float = Field(default=0.0, ge=0, description="Udbetaling [DKK]")
    term_years: int = Field(ge=1, le=MAX_TERM_YEARS, description="Loan term [years]")
    annual_interest_rate: float = Field(
        ge=0,
        le=MAX_INTEREST_RATE,
        description="Fixed nominal annual interest rate (debitorrente), fraction; "
        "monthly compounding",
    )
    establishment_fee_dkk: float = Field(
        default=0.0,
        ge=0,
        le=MAX_ESTABLISHMENT_FEE_DKK,
        description="One-off establishment fee, added to the loan principal [DKK]",
    )


class FinancingYear(BaseModel):
    year: int = Field(description="1-based year")
    loan_payments_dkk: float = Field(description="Sum of loan payments in the year")
    interest_dkk: float = Field(description="Interest part of the payments")
    balance_end_dkk: float = Field(description="Outstanding principal at year end")
    savings_dkk_low: float
    savings_dkk_high: float
    net_dkk_low: float = Field(description="savings_low - loan payments")
    net_dkk_high: float
    cumulative_dkk_low: float = Field(description="Cumulative net incl. down payment")
    cumulative_dkk_high: float


class FinancingResult(BaseModel):
    financed_price_dkk: float = Field(description="Battery (+ priced PV) price [DKK]")
    includes_pv: bool = Field(description="True if the priced PV is part of the financing")
    down_payment_dkk: float
    loan_amount_dkk: float = Field(description="Amount financed, excl. establishment fee")
    establishment_fee_dkk: float
    term_years: int
    term_months: int
    annual_interest_rate: float
    aaop: float = Field(description="ÅOP: effective annual cost of credit, fraction")
    monthly_payment_dkk: float
    total_interest_dkk: float
    total_credit_cost_dkk: float = Field(description="Interest + fees")
    total_repayable_dkk: float = Field(description="Sum of all loan payments")
    total_cost_incl_down_payment_dkk: float
    monthly_savings_avg_dkk_low: float = Field(
        description="Average monthly savings over the battery lifetime, headline"
    )
    monthly_savings_avg_dkk_high: float
    monthly_savings_year1_dkk_low: float
    monthly_savings_year1_dkk_high: float
    net_monthly_year1_dkk_low: float = Field(description="Year-1 monthly savings - payment")
    net_monthly_year1_dkk_high: float
    break_even_year_low: int | None = Field(
        description="Earliest year cumulative net (incl. down payment) >= 0 (upper savings); "
        "None if not reached"
    )
    break_even_year_high: int | None = Field(
        description="Latest break-even year (headline savings); None if not reached"
    )
    npv_dkk: float = Field(description="NPV with financing, headline savings")
    npv_dkk_high: float
    years: list[FinancingYear]
    notes_da: list[str] = Field(description="Danish caveats, rendered in UI")


def annuity_payment(principal: float, annual_rate: float, months: int) -> float:
    """Monthly annuity payment for a fixed nominal annual rate (monthly compounding)."""
    if months <= 0:
        raise ValueError("months must be positive")
    if principal <= 0:
        return 0.0
    r = annual_rate / 12.0
    if r == 0:
        return principal / months
    return principal * r / (1.0 - (1.0 + r) ** -months)


def aaop(amount_paid_out: float, payment: float, months: int) -> float:
    """Effective annual rate (ÅOP) equating the paid-out amount with the
    present value of `months` equal monthly payments (bisection)."""
    if amount_paid_out <= 0 or payment <= 0:
        return 0.0

    def pv(i: float) -> float:
        if i == 0:
            return payment * months
        return payment * (1.0 - (1.0 + i) ** -months) / i

    if pv(0.0) <= amount_paid_out:
        return 0.0
    lo, hi = 0.0, 1.0
    for _ in range(200):
        mid = (lo + hi) / 2
        if pv(mid) > amount_paid_out:
            lo = mid
        else:
            hi = mid
    return (1.0 + (lo + hi) / 2) ** 12 - 1.0


def financed_price(request: SimulationRequest) -> tuple[float, bool]:
    pv_price = request.pv.price_dkk_installed if request.pv is not None else None
    if pv_price:
        return request.battery.price_dkk_installed + pv_price, True
    return request.battery.price_dkk_installed, False


def validate_financing(request: SimulationRequest) -> None:
    """Cross-field checks (raise ValueError -> 422 at the API)."""
    spec = request.financing
    if spec is None:
        return
    price, _ = financed_price(request)
    if spec.down_payment_dkk >= price:
        raise ValueError("Udbetalingen skal være mindre end prisen på anlægget.")
    loan = price - spec.down_payment_dkk
    if spec.establishment_fee_dkk > loan:
        raise ValueError("Etableringsgebyret kan ikke overstige lånebeløbet.")
    months = spec.term_years * 12
    payment = annuity_payment(loan + spec.establishment_fee_dkk, spec.annual_interest_rate, months)
    if aaop(loan, payment, months) > MAX_AAOP:
        raise ValueError("ÅOP over 35 % er ikke tilladt for forbrugerkredit i Danmark.")


def _break_even(cumulative: list[float]) -> int | None:
    for i, value in enumerate(cumulative):
        if value >= 0:
            return i + 1
    return None


def _npv(down_payment: float, net: list[float], rate: float) -> float:
    return -down_payment + sum(v / (1.0 + rate) ** (y + 1) for y, v in enumerate(net))


def _da_number(value: float, decimals: int = 0) -> str:
    """Danish number formatting: '.' thousands separator, ',' decimal mark."""
    text = f"{value:,.{decimals}f}"
    return text.replace(",", "\x00").replace(".", ",").replace("\x00", ".")


def _notes_da(res: dict) -> list[str]:
    return [
        "Illustrativt eksempel — ikke et kredittilbud. Den endelige pris, rente og ÅOP "
        "afhænger af långivers kreditvurdering og vilkår.",
        f"Fast debitorrente {_da_number(res['annual_interest_rate'] * 100, 2)} % p.a. med "
        f"månedlige ydelser i {res['term_months']} måneder; etableringsgebyr "
        f"{_da_number(res['establishment_fee_dkk'])} kr. lægges til lånet.",
        "ÅOP er beregnet ud fra lånebeløb, rente og gebyrer i eksemplet; øvrige "
        "omkostninger (fx tinglysning eller forsikring) er ikke medregnet.",
        "Besparelsen er den samme beregnede (vejledende) besparelse som ovenfor og er ikke "
        "garanteret; ydelsen på lånet skal betales uanset den faktiske besparelse.",
    ]


def compute_financing(
    request: SimulationRequest,
    raw: LifetimeRaw,
    b_headline: list[YearRun],
    b_years: list[YearRun],
) -> FinancingResult | None:
    """Financing view for the price-optimized strategy (package when PV is priced)."""
    spec = request.financing
    if spec is None:
        return None

    price, includes_pv = financed_price(request)
    horizon = request.battery.lifetime_years
    rate = request.scenario.discount_rate

    if includes_pv:
        savings_low = [no - b.cost_dkk for no, b in zip(raw.no_pv_years, b_headline)]
        savings_high = [no - b.cost_dkk for no, b in zip(raw.no_pv_years, b_years)]
    else:
        savings_low = [b.savings_total_dkk for b in b_headline]
        savings_high = [b.savings_total_dkk for b in b_years]

    loan_amount = price - spec.down_payment_dkk
    principal = loan_amount + spec.establishment_fee_dkk
    months = spec.term_years * 12
    payment = annuity_payment(principal, spec.annual_interest_rate, months)
    r_month = spec.annual_interest_rate / 12.0

    n_years = max(horizon, spec.term_years)
    balance = principal
    rows: list[FinancingYear] = []
    cum_low = cum_high = -spec.down_payment_dkk
    total_interest = 0.0
    for y in range(n_years):
        paid = interest = 0.0
        for m in range(12):
            if y * 12 + m >= months:
                break
            i_m = balance * r_month
            pay = payment
            if y * 12 + m == months - 1:  # last payment clears rounding residue
                pay = balance + i_m
            balance = balance + i_m - pay
            paid += pay
            interest += i_m
        total_interest += interest
        s_low = savings_low[y] if y < horizon else 0.0
        s_high = savings_high[y] if y < horizon else 0.0
        cum_low += s_low - paid
        cum_high += s_high - paid
        rows.append(
            FinancingYear(
                year=y + 1,
                loan_payments_dkk=paid,
                interest_dkk=interest,
                balance_end_dkk=max(balance, 0.0),
                savings_dkk_low=s_low,
                savings_dkk_high=s_high,
                net_dkk_low=s_low - paid,
                net_dkk_high=s_high - paid,
                cumulative_dkk_low=cum_low,
                cumulative_dkk_high=cum_high,
            )
        )

    total_repayable = sum(r.loan_payments_dkk for r in rows)
    res = dict(
        financed_price_dkk=price,
        includes_pv=includes_pv,
        down_payment_dkk=spec.down_payment_dkk,
        loan_amount_dkk=loan_amount,
        establishment_fee_dkk=spec.establishment_fee_dkk,
        term_years=spec.term_years,
        term_months=months,
        annual_interest_rate=spec.annual_interest_rate,
        aaop=aaop(loan_amount, payment, months),
        monthly_payment_dkk=payment,
        total_interest_dkk=total_interest,
        total_credit_cost_dkk=total_repayable - loan_amount,
        total_repayable_dkk=total_repayable,
        total_cost_incl_down_payment_dkk=total_repayable + spec.down_payment_dkk,
        monthly_savings_avg_dkk_low=sum(savings_low) / horizon / 12.0,
        monthly_savings_avg_dkk_high=sum(savings_high) / horizon / 12.0,
        monthly_savings_year1_dkk_low=savings_low[0] / 12.0,
        monthly_savings_year1_dkk_high=savings_high[0] / 12.0,
        net_monthly_year1_dkk_low=savings_low[0] / 12.0 - payment,
        net_monthly_year1_dkk_high=savings_high[0] / 12.0 - payment,
        break_even_year_low=_break_even([r.cumulative_dkk_high for r in rows]),
        break_even_year_high=_break_even([r.cumulative_dkk_low for r in rows]),
        npv_dkk=_npv(spec.down_payment_dkk, [r.net_dkk_low for r in rows], rate),
        npv_dkk_high=_npv(spec.down_payment_dkk, [r.net_dkk_high for r in rows], rate),
        years=rows,
    )
    return FinancingResult(**res, notes_da=_notes_da(res))

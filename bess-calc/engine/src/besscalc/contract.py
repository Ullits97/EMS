"""The customer's electricity contract ("elaftale"), opt-in on `SiteSpec`.

A Danish household pays its supplier (elhandler) for the energy itself and
is paid by it for exported surplus; grid tariffs, Energinet tariffs and
elafgift are the same whatever the supplier. The contract therefore enters
the engine at exactly two places of the SPEC §6.6 price construction
(prices.build_prices):

* buy side, the energy share ``spot_component`` (ex VAT, then x (1 + VAT)
  like every other buy-side component):
    - ``contract="spot"`` (timepris): spot[t] + supplier_markup_dkk_kwh
    - ``contract="fixed"`` (fastpris): fixed_price_dkk_kwh, flat every hour.
      The supplier's own margin is part of the fixed price, so the spot
      markup is not added. A flat energy price means there is no spot-price
      spread for the battery to exploit; only the DSO tariff's time-of-use
      bands and self-consumption of PV remain.
* sell side (no VAT/elafgift for private sellers, taxes.yaml):
    - default: spot[t] - feed_in_fees
    - ``sell_fee_dkk_kwh``: spot[t] - (feed_in_fees + sell_fee)
    - ``sell_price_fixed_dkk_kwh``: fixed - feed_in_fees, flat every hour
  where ``feed_in_fees`` is the existing Energinet production tariff + the
  DSO's feed-in tariff (prices.feed_in_fees, verified in taxes.yaml /
  tariffs.yaml). Those grid fees are charged whatever the supplier pays, so
  they are deducted in every case and never duplicated here.

``subscription_dkk_month`` is echoed and named in the assumptions only: it
is paid with and without a battery, so it cannot change any saving.

With none of the new fields set (``contract="spot"``, all others None)
nothing changes: requests/results serialize byte-identically (the None
fields are omitted) and prices are computed with the same float operations
as before. This module must not import `.models` at import time.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Literal

import numpy as np

from .format_da import fmt_number

if TYPE_CHECKING:  # pragma: no cover
    from .models import SiteSpec

ContractType = Literal["spot", "fixed"]

# SiteSpec fields this module owns (all optional, omitted from JSON when None).
CONTRACT_FIELDS = (
    "fixed_price_dkk_kwh",
    "sell_fee_dkk_kwh",
    "sell_price_fixed_dkk_kwh",
    "subscription_dkk_month",
)
# Fields that can change prices (the subscription cannot).
_PRICE_FIELDS = ("contract", "fixed_price_dkk_kwh", "sell_fee_dkk_kwh", "sell_price_fixed_dkk_kwh")


def validate_contract(site: SiteSpec) -> None:
    """Cross-field rules; raises ValueError (pydantic turns it into a 422)."""
    if site.contract == "fixed" and site.fixed_price_dkk_kwh is None:
        raise ValueError("contract 'fixed' requires fixed_price_dkk_kwh")
    if site.contract != "fixed" and site.fixed_price_dkk_kwh is not None:
        raise ValueError("fixed_price_dkk_kwh is only allowed with contract 'fixed'")
    if site.sell_fee_dkk_kwh is not None and site.sell_price_fixed_dkk_kwh is not None:
        raise ValueError("give either sell_fee_dkk_kwh or sell_price_fixed_dkk_kwh, not both")


def has_price_terms(site: SiteSpec) -> bool:
    """True when the contract changes buy or sell prices vs. the default."""
    return (
        site.contract != "spot"
        or site.sell_fee_dkk_kwh is not None
        or site.sell_price_fixed_dkk_kwh is not None
    )


def has_terms(site: SiteSpec) -> bool:
    """True when any contract field beyond the plain spot markup is set."""
    return has_price_terms(site) or site.subscription_dkk_month is not None


def contract_fields(site: SiteSpec) -> dict:
    """The contract fields of `site`, for building a derived SiteSpec
    (advanced mode) without dropping them."""
    return {"contract": site.contract, **{name: getattr(site, name) for name in CONTRACT_FIELDS}}


def price_key(site: SiteSpec) -> float | tuple:
    """Cache-key element for the supplier terms of a site: the plain markup
    (exactly the previous key) unless the contract changes prices."""
    markup = float(site.supplier_markup_dkk_kwh)
    if not has_price_terms(site):
        return markup
    return (markup, *(getattr(site, name) for name in _PRICE_FIELDS))


def site_from_key(price_area: str, dso: str, key: float | tuple) -> SiteSpec:
    """Inverse of `price_key` (with price area and DSO)."""
    from .models import SiteSpec  # lazy: models imports this module

    if not isinstance(key, tuple):
        return SiteSpec(price_area=price_area, dso=dso, supplier_markup_dkk_kwh=key)
    markup, *terms = key
    return SiteSpec(
        price_area=price_area,
        dso=dso,
        supplier_markup_dkk_kwh=markup,
        **dict(zip(_PRICE_FIELDS, terms, strict=True)),
    )


def energy_price(spot: np.ndarray, site: SiteSpec) -> np.ndarray:
    """Energy share of the buy price [DKK/kWh ex VAT] per step."""
    if site.contract == "fixed":
        return np.full_like(spot, float(site.fixed_price_dkk_kwh))
    return spot + site.supplier_markup_dkk_kwh


def sell_price(spot: np.ndarray, site: SiteSpec, grid_fees: float) -> np.ndarray:
    """Payment per exported kWh [DKK/kWh] after the grid feed-in fees."""
    if site.sell_price_fixed_dkk_kwh is not None:
        return np.full_like(spot, float(site.sell_price_fixed_dkk_kwh) - grid_fees)
    if site.sell_fee_dkk_kwh is not None:
        return spot - (grid_fees + site.sell_fee_dkk_kwh)
    return spot - grid_fees


# B′ rule 1 ("no charging in the day's top-priced quartile") assumes spot
# prices that differ from slot to slot. Under a fixed price the buy price only
# takes the DSO's three band levels, so the 75 % quantile lands on the
# "high" band (06-17, 21-24) and the rule would forbid storing PV surplus all
# day. With a flat energy price, B′ only blocks charging in the day's dearest
# band (quantile 1.0: slots priced below the day's maximum may charge); grid
# charging stays behind the profitability gate (rule 3).
FIXED_PRICE_NO_CHARGE_QUANTILE = 1.0


def contract_strategies(strategies: list, site: SiteSpec) -> list:
    """Adapt strategy B′ to the contract (in place; returns the list)."""
    if site.contract == "fixed":
        for s in strategies:
            if hasattr(s, "no_charge_quantile"):
                s.no_charge_quantile = FIXED_PRICE_NO_CHARGE_QUANTILE
    return strategies


# --- Danish assumption lines ------------------------------------------------


def _ore(dkk: float) -> str:
    return fmt_number(dkk * 100, 1)


def contract_assumptions(
    assumptions: list[str], site: SiteSpec, vat: float, sell_note: str = ""
) -> list[str]:
    """Rewrite the generic "Elaftale:" / "Salg afregnes" lines for a site
    with contract terms; returns `assumptions` unchanged otherwise.
    `sell_note`: taxes.yaml sell_side_note_da, as on the generic line."""
    if not has_terms(site):
        return assumptions
    out = list(assumptions)
    pct = fmt_number((vat - 1) * 100)
    if site.contract == "fixed":
        price = site.fixed_price_dkk_kwh
        elaftale = [
            f"Elaftale: fastpris {_ore(price)} øre/kWh ekskl. moms ({_ore(price * vat)} øre "
            f"inkl. {pct} % moms) for selve elen; nettarif, Energinets tariffer og elafgift "
            "kommer oveni som for alle andre.",
            "Fastpris: elprisen er den samme hver time, så batteriet kan ikke tjene på at "
            "flytte forbrug fra dyre til billige spottimer (prisarbitrage giver ingen gevinst). "
            "Besparelsen kommer kun fra at bruge egen solstrøm og fra nettariffens billige og "
            "dyre timer (spidslast kl. 17–21).",
        ]
    else:
        markup = site.supplier_markup_dkk_kwh
        elaftale = [
            f"Elaftale: timepris (spotpris + {_ore(markup)} øre/kWh leverandørtillæg ekskl. "
            f"moms, {_ore(markup * vat)} øre inkl. {pct} % moms)."
        ]
    if site.subscription_dkk_month is not None:
        elaftale.append(
            f"Abonnement hos elselskabet ({fmt_number(site.subscription_dkk_month)} kr./md.) "
            "er ikke medregnet: det betales både med og uden batteri og ændrer ikke besparelsen."
        )
    out = _replace(out, "Elaftale:", elaftale)

    if site.sell_price_fixed_dkk_kwh is not None:
        sold = f"en fast pris på {_ore(site.sell_price_fixed_dkk_kwh)} øre/kWh"
    elif site.sell_fee_dkk_kwh is not None:
        sold = f"spot minus {_ore(site.sell_fee_dkk_kwh)} øre/kWh i gebyr til elhandleren"
    else:
        return out
    sell = (
        f"Salg afregnes som {sold}, minus Energinets og netselskabets indfødningstarif; "
        "ingen elafgift eller moms på salg for private under momsgrænsen (50.000 kr./år). "
        + sell_note
    )
    return _replace(out, "Salg afregnes", [sell])


def _replace(lines: list[str], prefix: str, new: list[str]) -> list[str]:
    for i, line in enumerate(lines):
        if line.startswith(prefix):
            return lines[:i] + new + lines[i + 1 :]
    return lines + new

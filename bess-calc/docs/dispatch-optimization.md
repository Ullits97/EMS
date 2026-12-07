# Optimised battery dispatch (strategy C) — research notes and design

Status: opt-in feature (`optimal_dispatch`), not part of the SPEC §2 MVP
("rule-based only"). Strategies A/B and all default outputs are unchanged.
Items marked **(unverified)** were not checked against a primary source
while writing this and must be verified before being quoted externally.

## 1. How home-battery EMS optimise in practice

| Approach | What it is | Used by / literature | Fit for this calculator |
|---|---|---|---|
| Rule-based | Thresholds on price rank, time windows, "charge from PV, discharge on load" | Most inverter defaults (= strategy A), simple "cheap-hours" apps (≈ strategy B) | Transparent, but leaves money on the table (B captures ~44% of the achievable gain over A in our benchmark, §4) |
| LP / MILP | Linear program over a 24–48 h horizon: variables charge/discharge/import/export per slot; binaries only if simultaneous charge/discharge or minimum power must be excluded explicitly | EMHASS (Home Assistant, LP via PuLP; CBC/GLPK/HiGHS) **(unverified: current default solver)**; many papers; solver HiGHS (Huangfu & Hall 2018, *Math. Prog. Comp.* 10:119–142), exposed as `scipy.optimize.linprog(method="highs")` | Exact and flexible, but needs scipy/HiGHS (not installed here) and one LP per day × years per request |
| Dynamic programming over SoC | Backward recursion of the cost-to-go V_t(SoC) on a SoC grid; a single state variable makes it cheap | Classical storage control (Bertsekas, *Dynamic Programming and Optimal Control*); for storage the optimal policy has a *target-level / base-stock* structure (Secomandi 2010, *Management Science* 56(3)) | **Chosen.** Pure numpy, exact for the discretised value function, gives a feedback policy usable with actual (not forecast) load |
| MPC / rolling horizon | Re-solve the deterministic problem whenever new information arrives (new day-ahead prices, new forecasts) and execute only the first part | Standard practice in commercial HEMS and EMHASS's "MPC" mode | **Chosen** as the information model: daily re-optimisation at 13:00 |
| Stochastic DP / scenario MPC | Optimise expected cost over forecast scenarios | Research (Powell, *Approximate Dynamic Programming*) | Small extra value for a ≤1-day battery with known prices; out of scope |

## 2. Information realistically available in Denmark

* **Spot prices**: the SDAC day-ahead auction (Nord Pool / EPEX) closes 12:00
  CET; results are published around 12:45–13:00 CET for the next delivery day.
  Since 1 Oct 2025 the day-ahead market uses 15-minute products
  **(unverified: go-live date)**. So at 13:00 on day *d* prices are known
  until 24:00 on day *d+1*: the planning horizon is **11–35 h** (shortest just
  before 13:00, longest right after). Before 13:00 the controller cannot see
  tomorrow. Source data: Energi Data Service datasets `Elspotprices` /
  `DayAheadPrices` (already used by `ingestion/fetch_spot.py`).
* **Tariffs and taxes** (DSO time-of-use bands, Energinet tariffs, elafgift,
  VAT) are published in advance → known with certainty.
* **PV**: day-ahead PV forecasts from weather models typically have hourly
  nRMSE of roughly 20–40% for a single site (review: Antonanzas et al. 2016,
  *Solar Energy* 136) **(unverified: exact ranges)**. Errors are largest on
  partly cloudy days.
* **Household load**: individual 15-min load is very noisy; day-ahead
  forecasts based on recent days ("seasonal naive", averages) are hard to
  beat at household level (review: Haben et al. 2021, *Applied Energy* 291)
  **(unverified: specific error figures)**. In operation the inverter follows
  the *actual* load second by second, so load forecast errors mainly affect
  how much is pre-charged from the grid, not whether peaks are covered.

## 3. Constraints and economics modelled

* SoC window `[(1−DoD)·cap, cap]`, symmetric power limit, √η losses per
  direction (as in `components/battery.py`).
* **No simultaneous charge and discharge**: the decision variable is a single
  storage change per 15-min step; MILP binaries are not needed. Where the
  stage cost would make "burning" energy attractive (negative buy price while
  there is residual load) the solver compares the charge-only and
  discharge-only optima explicitly.
* **No battery-to-grid export** (SPEC §7.2/§13): discharge ≤ residual load in
  the step. Export only happens from PV surplus.
* **Price asymmetry**: import costs the full buy price
  `(spot + tariffs + elafgift + markup) × 1.25`; export earns only
  `spot − feed-in fee` (no elafgift/VAT refund, SPEC §6.5). Storing PV
  therefore costs the lost export price, while grid charging costs the full
  buy price — the optimiser sees both slopes.
* Grid charging only after the PV surplus of the step is fully absorbed (no
  import and export in the same step).
* **Degradation penalty**: `wear_cost_dkk_kwh` (default 0.05 DKK per kWh
  discharged) is added to the objective only — it keeps the battery from
  cycling for spreads that barely cover losses (cf. cycle-ageing cost in
  Xu et al. 2018, *IEEE Trans. Power Systems* 33(3)). It is **not** booked as
  a cost in the economics (calendar + cycle aging is modelled separately, see
  "Lifetime" below). For reference,
  a fully cycle-limited battery would cost `price / (cycle_life × usable kWh)`
  ≈ 0.96 DKK/kWh for a 52 kDKK / 10 kWh / 6000-cycle product, but with ~300
  cycles/yr the demo batteries are calendar-limited, so the marginal wear cost
  is far lower **(assumption)**.

## 4. Algorithm (engine `dispatch/optimal.py`)

Per step the stage cost as a function of the storage change Δ is piecewise
linear with slopes `(buy − wear)·η` (discharge to cover load),
`sell/η` (store PV surplus) and `buy/η` (charge from grid). It is convex
whenever `sell ≤ buy` and `buy ≥ 0`, so the cost-to-go V_t is convex in SoC
and the optimal decision is a **target-level policy**: for each slope σ the
target `y = argmin_y σ·y + V_{t+1}(y)` (a grid node), and Δ clips the distance
to the targets into the segment bounds (power limit, residual load, PV
surplus). Consequences:

* exact for the piecewise-linear interpolated V (61 SoC nodes are within
  ~0.2% of 121 on the golden cases); actions are continuous, so a 0.1 kWh
  residual is covered exactly even on a coarse grid;
* each DP step is a few vectorised numpy operations over (problems × nodes);
* the policy is three SoC targets per step, so it can be executed against the
  **actual** PV/load (closed loop) — the realistic way a local controller works.

**C-realistic (MPC)**: one problem per day, solved at 13:00 with horizon to the
end of the next day; all 365 problems are independent and solved in one batched
backward pass. Forecasts: load = mean of the same slot 2–8 days earlier
(always observable at decision time); PV = actual PV × (1 + day error σ 30% +
hourly error σ 15%), seeded **(proxy for a weather-based forecast; tune against
real forecasts)**. Energy left at the horizon end is valued at the 25% quantile
of the horizon's buy prices × η (tuned: 0 loses ~1.3% of savings, 0.5 ~0.3%).
The targets are executed with the engine's `Battery` (SoC window incl. an
advanced-mode `max_soc`, per-direction efficiency, separate charge/discharge
power caps, PV/grid origin buckets) and booked by `simulate.account_year`, the
same cash-flow, self-consumption / arbitrage / tariff decomposition and
energy-balance checks as strategies A and B.

**C-perfect (reference)**: same machinery with actual PV/load and 2 extra
look-ahead days. A test checks it against the exact whole-period DP
(`solve_full_horizon`) within 1%; on the full year it matched to the DKK on the
golden cases.

**Lifetime**: C uses the engine's `LifetimeContext` (prices incl. escalation,
PV, household load incl. meter data / advanced overrides) and ages along its
own calendar + cycle path (`degradation.AgingPath`, like A and B; an
advanced-mode end-of-life threshold retires it). It is solved exactly for the
first and last year of each tax regime and interpolated linearly in between;
the far end of an interpolated stretch is solved at a projected state of health
(the near end's cycles repeated), and every year advances the aging path with
its own interpolated throughput. A test bounds the interpolation error at 0.5%
(savings) and 0.2 pp (end-of-life SoH).

Measured runtime (this machine, heavily shared, load average ≈ 7 on 4 cores,
min of 5 runs): C-realistic 0.27 s per simulated year (solve + settle),
C-perfect 0.47 s; a full A+B+C lifetime request 4.2 s vs 2.0 s for A+B.
Idle numbers should be ~2× lower **(not measured idle)**.

## 5. Estimating the gap between perfect foresight and realistic operation

1. Run the same optimiser twice: with forecasts (MPC, information as of 13:00)
   and with perfect information. The ratio
   `capture = (C_real − A) / (C_perfect − A)` is the share of the theoretically
   achievable extra saving that realistic operation obtains. (This is the
   "expected value of perfect information" in decision-analysis terms.)
2. Stress the forecast model: extra noise on the load the forecast cannot see
   (iid lognormal per 15-min step) — σ 0 / 0.4 / 0.8 gave mean capture
   0.89 / 0.88 / 0.85 (minimum 0.70) on 12 benchmark configs.
3. Validate against reality once metered data exists: replay real forecasts
   (e.g. archived DMI/Open-Meteo PV forecasts) and Eloverblik load.

### Benchmark (year 1, DKK; NPV over 15 years, headline)

`PYTHONPATH=engine/src python engine/tests/bench_optimal.py --alt-b <improve-dispatch engine/src>`
on the synthetic reference data. B = main (unscaled), B′ = improved rules on
`origin/claude/improve-dispatch` (unscaled, perfect PV/load knowledge in its
rules), cycles = full equivalent cycles.

| Case | A | B (main) | B′ (improve-dispatch) | C-realistic | C-perfect | C captures | Cycles A/B/C | NPV A | NPV B | NPV C |
|---|---:|---:|---:|---:|---:|---:|---|---:|---:|---:|
| a_no_pv_dk2_radius | 0 | 2518 | 3021 | 3047 | 3058 | 100% | 0/422/383 | -45,000 | -22,647 | -15,740 |
| b_pv_battery_dk1_n1 | 1941 | 2188 | 2485 | 2597 | 2754 | 81% | 223/348/305 | -7,700 | -7,080 | -2,551 |
| c_pv_only_sanity | 0 | 0 | 1 | 1 | 1 | – | – | -44,995 | -44,995 | -44,990 |
| rand00 | 1499 | 2095 | 2578 | 2661 | 2797 | 90% | 211/489/434 | -8,674 | -5,954 | 1,210 |
| rand01 | 8067 | 9569 | 10585 | 10157 | 10711 | 79% | 170/343/333 | 6,700 | 21,882 | 28,911 |
| rand02 | 1588 | 2484 | 3590 | 3613 | 3707 | 96% | 172/654/696 | -5,137 | 742 | 13,024 |
| rand03 | 3987 | 4880 | 5606 | 5524 | 5833 | 83% | 145/324/295 | -20,129 | -10,107 | -3,817 |
| rand04 | 1374 | 1782 | 2040 | 2222 | 2266 | 95% | 259/423/474 | -3,817 | -1,109 | 3,787 |
| rand05 | 1958 | 2592 | 3206 | 3229 | 3298 | 95% | 223/555/588 | 242 | 3,157 | 11,400 |
| rand06 | 709 | 3433 | 4230 | 4208 | 4393 | 95% | 27/273/262 | -67,909 | -43,507 | -34,020 |
| rand07 | 0 | 3217 | 4258 | 4243 | 4278 | 99% | 0/576/388 | -62,500 | -32,077 | -18,558 |
| rand08 | 3739 | 3994 | 4684 | 4860 | 5157 | 79% | 203/284/272 | -9,859 | -10,297 | -841 |
| rand09 | 1557 | 1354 | 1664 | 2035 | 2137 | 82% | 207/167/214 | -12,279 | -17,553 | -8,217 |
| **Sum (12 non-trivial)** | 26,419 | 40,106 | 47,946 | 48,394 | 50,389 | mean 89%, median 92% | | | | |

Share of the perfect-foresight gain over A: B (main) 44%, B′ 81% (with
perfect PV/load knowledge), C-realistic 89% (with forecasts). NPV columns for
B and C are headline values (B scaled by 0.90, C by 0.95).

Reading: C-realistic beats main B in every case and the improved B′ in 9 of
12; where B′ wins (rand01, rand03, rand06) it is because B′ uses perfect
PV/load knowledge that C-realistic does not have — C-perfect beats B′
everywhere. The gap to perfect foresight is driven mostly by PV forecast error
(perfect PV forecasts recover ~2% of total savings); with no PV the gap is
< 1% because prices are known and the synthetic load is smooth.

### Realism factor for C

B's realism factor (0.90) discounts a strategy that *assumes* perfect
information. C-realistic already models the information limits explicitly,
so its factor only needs to cover what the model omits: household load that
is spikier than the synthetic profiles (−1 to −5 pp of the achievable gain in
the noise test), PV forecast errors worse than the proxy, and real-world
control losses (communication outages, inverter ramping/standby, controller
not following the plan). **Proposal: realism factor 0.95 for C**, applied to
`C_real − A`; the interval shown is `[A + 0.95·(C_real − A), C_real]` and
C-perfect is reported only as a reference ("teoretisk maksimum"). Revisit
with real metered data (§5 step 3).

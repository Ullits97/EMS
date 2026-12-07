# Usability review: five personas (heuristic, December 2026)

A heuristic usability test of the widget as built on
`claude/improve-all-plus-features`. The real widget was driven in Chromium
with Playwright and every step was checked on screenshots at device scale 1.
Scope: flow, layout, interaction and comprehension. Danish wording is
reviewed separately (branch `claude/danish-copy-review`), so this review
does not rewrite any text. Where the fix for a finding would be a wording
change, it is listed as a recommendation.

**Setup.** Two tenants against a local `uvicorn api.main:app`:

- `demo`: the committed demo tenant (financing and size comparison on).
- `allfeat`: a realistic "everything on" installer
  (`widget/e2e/usability-tenants/allfeat.yaml`) with grid services,
  capacity-tariff scenario, meter upload, day view, flex alternatives,
  optimised dispatch, GDPR consent, analytics and advanced installer mode.

Reference data is the committed synthetic placeholder, so every result
shows the red "ADVARSEL om datagrundlaget" box. That is expected and is not
counted as a finding.

## Personas and walkthroughs

| # | Persona | Device | Tenant | Path |
|---|---|---|---|---|
| 1 | Homeowner, 68, no solar, unsure what kWh means | Phone 375×740, touch | demo + allfeat | empty submit → postcode → opens "Kender du dit præcise årsforbrug?" → gives up, keeps preset → result → scrolls to contact |
| 2 | Family with EV + heat pump | Laptop 1366×768 | allfeat | postcode → "Hus med elbil og varmepumpe" → smart night charging → own kWh "14.000" → result → back to input |
| 3 | Skeptic: does it pay off, are the assumptions sane? | Laptop 1280×860 | demo | picks 10 kWh and types a competitor price → result → "Hvorfor?" → assumptions link → opens every section → copies share link |
| 4 | Has solar, uploads Eloverblik data | Laptop 1100 + phone 375 | allfeat | ticks solar → picks PV product → uploads a 2-month file (rejected) → uploads 12-month file → result → back |
| 5 | Installer building a quote | Laptop 1440 | allfeat | "Installatør" link → wrong key → right key → Avanceret → quote builder → Beregn → Kundevisning → copy as text → export JSON |

What worked well: postcode validation and focus handling, the keyboard
tooltips, clear rejection of a short Eloverblik file, the meter summary with
monthly bars, keeping inputs on "Ret indtastning", the share link, no
horizontal overflow at 375 px, and the installer key prompt with a clear
"Forkert installatørnøgle." message. Export, copy as text and customer view
all worked on the first try.

## Findings by severity

Severity: **High** means a likely wrong conclusion or abandonment.
**Medium** means real friction or confusion. **Low** means polish.

### High

| ID | Persona | Finding | Status |
|---|---|---|---|
| H1 | 2, 4 | **Progress bar shows "N af N" for most of the wait.** After the sizing sweep the shown combination is re-run in detail (sensitivity, optimised dispatch, day samples, flex alternatives). On `allfeat` the bar was full at "9 af 9" after 17 s and the result came at 34 s. With a warm sweep cache it was full after 0.3 s, then 15 s more. A full bar that doesn't finish looks frozen. | **Fixed**: the bar's `max` counts the detailed run (total + 1), so it stays below 100 % until the result. Text unchanged. |
| H2 | 1, 3 | **"Over 15 år (batteriets levetid)" was shown in the brand colour,** the same green/orange as the savings. It reads as good news when it means the battery never pays back. The negative NPV next to it was already neutral. Same on the package card ("Samlet pakke-økonomi"), where a negative total NPV showed in brand colour. | **Fixed**: `src/statTone.ts`. Payback with no bound within the lifetime, and negative NPV, use the neutral style in the headline and package card. |
| H3 | 3, 1 | **Two different "per year" savings within one screen.** The headline "Besparelse med prisoptimeret styring 1.576–1.751 kr./år" is the 15-year average. Right below it, "= Besparelse år 1 2.079–2.310 kr.". Nothing in the headline said "average", so the skeptic reads this as an inconsistency. | **Fixed** without new text: the headline card now repeats the existing label "Gns. årlig besparelse (15 år)" under the figure. (A label change is left to the copy review.) |
| H4 | 4 | **Uploaded meter data silently overrode visible inputs.** After an upload, "Husstandstype", "Kender du dit præcise årsforbrug?" and "Opladning af elbil" stayed editable, but the engine ignores them once own data is sent. Users changed them and expected a different result. | **Fixed**: they are disabled while own meter data is loaded. The existing hint "Dit eget forbrug erstatter husstandstype og årsforbrug" now matches what the user sees. They are re-enabled on "Fjern fil". Validation of a stale custom kWh no longer blocks submit. |
| H5 | 4 | **"Jeg har (eller får) solceller" mixes owners and buyers.** An owner of an existing 6 kWp system must pick a catalog PV product *with a price*. The result then shows "Giver solceller alene mening?", "Samlet investering (solceller + batteri) 86.000 kr." and financing for solar + battery. The PV cost is sunk for this persona, so package payback and NPV are wrong for them. | Recommendation R1 |
| H6 | 5 | **The Avanceret tab does not inherit the customer's inputs.** It starts from catalog defaults (DK1 · N1, 4.500 kWh "base") whatever was entered in Overblik, and has no postcode field. An installer who first ran the customer through Overblik must re-enter everything, and a Zealand customer silently gets DK1 prices unless "Elområde" is changed. | Recommendation R2 |
| H7 | 3 | **Battery wear contradicts the headline.** For a no-solar home, price-optimised dispatch uses 119 % of the warranted cycles ("7.114 af 6.000 cyklusser — mere end producenten angiver") and ends at 54 % capacity. This is visible only inside the collapsed "Batteriets levetid" section, while the headline economics assume no replacement. | Recommendation R3 |

### Medium

| ID | Persona | Finding | Status |
|---|---|---|---|
| M1 | 5 | A quote error inside the collapsed "Tilbud/pris" section blocked "Beregn" with "Ret 1 felt før beregning." There was no badge on the section, so the installer could not see where the error was. The other sections already showed an error badge. | **Fixed**: the quote section shows the same error badge and opens itself when a quote field becomes invalid (never auto-closes). |
| M2 | 5 | The quote field "Installation" is in **hours** (unit shown to the right), but sits among kroner fields. Typing an amount ("1500") is the natural slip and gives "Skal være mellem 0 og 500 timer." | Recommendation (label → copy review) |
| M3 | 1 | Result page is very long: 5.300 px on a phone (demo) and 6.800 px (allfeat). The contact form and "Få et gratis tilbud" come after about 14 screens. "Forudsætninger" is open by default and makes up about 1.500 px of that. | Recommendation R4 |
| M4 | 1, 2, 3 | Without solar, "Standardstyring (egetforbrug)" is always about 0 kr. It still gets an empty bar in "Hvor kommer besparelsen fra?", a column in the strategy table and a card in "Batteriets levetid". That is noise for the persona who most needs a simple answer. | Recommendation R5 |
| M5 | 1 | No plain verdict. Whether the battery pays off has to be inferred from "over 15 år" plus a negative NPV. "Nutidsværdi" is jargon for this persona. | Recommendation R6 (new copy needed) |
| M6 | 2, 3 | Mixed signals on size: "Merværdi ved at opgradere" says "Merbesparelsen dækker merprisen" (nominal, undiscounted). The larger battery's NPV in the table directly above is worse (−16.410 vs −11.691 kr.). | Recommendation R7 |
| M7 | 2, 4 | When optimised dispatch is on, its A/B/C table ("Optimeret styring (avanceret)") appears below the collapsed "Dine indtastninger", far from the A/B table it repeats. | Recommendation R8 |
| M8 | 1 (allfeat) | On a phone the grid-services opt-in, with its 6-line explanation always visible, pushes "Beregn besparelse" below the fold. The capacity-tariff checkbox sits under the "Netydelser (valgfrit)" legend although it is unrelated. | Recommendation R9 |
| M9 | 2 | Detailed run with all features takes about 15 s (sweep cached) to 34 s (cold, with PV). The slow-message appears at 8 s. | Recommendation R10 |

### Low

| ID | Persona | Finding | Status |
|---|---|---|---|
| L1 | 1 | Tap targets under 32 px on a phone: info buttons 24×24, language toggle 36×22, native checkboxes 13×13 (the label is clickable, which mitigates). | Recommendation |
| L2 | 1 | Once "Kender du dit præcise årsforbrug?" is opened it cannot be closed (clearing the field works but is not obvious), and `autoFocus` opens the phone keyboard. | Recommendation |
| L3 | 3 | "Hvorfor?" opens the sensitivity section but focus lands on `<body>`. The link also writes `#bc-foelsomhed` into the host page URL, which can clash with hash routers on installer sites. | Recommendation |
| L4 | 4 | PV product option text is cut off on a phone ("54.000 kr. installe…"). | Recommendation |
| L5 | 5 | The advanced result still shows the tenant CTA "Få et gratis tilbud" (mailto). This is odd when the installer is presenting their own quote. The "Ændret i forhold til standard" rows under "Parametre brugt" are not aligned with the table. | Recommendation |
| L6 | 3, 5 | Decimal point instead of comma in some numbers ("Diskonteringsrente 6.0%", "4.0 øre", advanced field "4.5"). | For the copy/locale review |
| L7 | 3 | Comparing sizes after typing a competitor price for one size uses catalog prices for the neighbours. | Recommendation |

## What was fixed (this branch)

All fixes are widget-only, always on (they correct presentation, not results) and
marked with `// usability hook` comments:

1. **Progress bar** (H1): `App.tsx`, one line: `max={phase.total + 1}`.
2. **Neutral colour for bad outcomes** (H2): new `src/statTone.ts`
   (`paybackValueClass`, `npvValueClass`, unit-tested in
   `src/statTone.test.ts`). Used in `ResultStep.tsx` (headline payback) and
   `PackageEconomicsCard.tsx` (package payback and NPV).
3. **Average label on headline savings** (H3): `ResultStep.tsx`, one line
   reusing the existing `t.avgSavings(lifetime)` string (da and en).
4. **Meter data disables replaced inputs** (H4): `InputStep.tsx`
   (`meterActive` + `disabled` on household type, custom kWh, its toggle and
   EV charging) and new `src/usability.css` for the disabled look.
5. **Quote section errors visible** (M1): `AdvancedTab.tsx`, error badge and
   open-on-error for "Tilbud/pris".

No API/engine change; simulation requests and outputs are byte-identical.

**Tests**

- `cd widget && npm test`: 175 passed (includes the new `statTone.test.ts`).
  `npx tsc --noEmit` is clean.
- `PYTHONPATH=engine/src python -m pytest engine/tests api/tests -q`:
  778 passed, 3 skipped (no Python changes).
- New Playwright walkthrough `widget/e2e/usability-personas.e2e.cjs`
  (personas 1, 2, 4, 5; 15 checks). It needs the test tenant dir
  `widget/e2e/usability-tenants/`; how to start it is in the file header.

## Recommendations that need a decision

- **R1: Split "har" and "får" solceller** (H5). Ask "Har du solceller i
  dag?" and "Overvejer du solceller?" separately. For existing solar, take
  kWp/orientation without a price and hide PV-alone economics, package
  economics and PV financing. Needs product + copy decision and a small
  request change (PV without price is already supported).
- **R2: Seed the Avanceret tab from Overblik** (H6). Start from the last
  submitted Overblik inputs (postcode → price area/DSO, household, PV) and
  show where the values came from. Decide whether a later change in Overblik
  should overwrite advanced edits.
- **R3: Surface warranty overrun** (H7). When a strategy exceeds the cycle
  warranty or ends below, say, 60 % capacity, show a callout next to the
  headline. Possibly also cap cycling or include a replacement cost. This is
  an engine/economics decision.
- **R4: Shorten the phone result** (M3). Close "Forudsætninger" by default
  (the warning callout link already jumps to it; open it on that click).
  Also consider a short CTA right after the headline. "Open by default" was a
  deliberate transparency choice, so this needs the owner's call.
- **R5: Hide strategy A without solar** (M4). Without PV, standard
  self-consumption gives 0. Show only price-optimised control and a single
  sentence on why.
- **R6: One-line verdict** (M5), e.g. "Med disse forudsætninger tjener
  batteriet sig ikke hjem inden for 15 år". New copy, so the wording belongs
  with the copy review.
- **R7: One consistent size message** (M6). Base "Merværdi ved at
  opgradere" on NPV like the table, or explicitly say "før renter".
- **R8: Move the optimised-dispatch card** (M7) to replace or sit directly
  under the A/B strategy table.
- **R9: Compact opt-ins on phones** (M8). Collapse the grid-services
  explanation behind an info button. Give the capacity-tariff checkbox its own
  group, or put both under "Valgfrie scenarier".
- **R10: Speed up the detailed run** (M9). Run it in parallel with the sweep
  for the likely winner, or return the core result first and lazy-load the
  optional sections (sensitivity, optimised dispatch, day view, flex).
- **Copy review hand-off** (M2, L6): "Installation" → hours-explicit label,
  and locale-correct decimals in engine assumption texts and advanced fields.

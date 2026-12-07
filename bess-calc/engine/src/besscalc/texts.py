"""End-user text catalogue: disclaimer + assumption/warning strings per language.

Danish ("da") is the default and the source of truth; its templates must
render byte-identical to the historical hard-coded strings (the golden and
API tests pin the Danish output). English ("en") is a translation of the
same keys — a test asserts both catalogues have exactly the same keys and
placeholders.

Templates use `str.format` syntax; callers pass already-computed values.
Installer-facing texts (lead notification emails) are deliberately NOT here:
they stay Danish regardless of the end user's language.
"""

from __future__ import annotations

from typing import Literal

Language = Literal["da", "en"]
DEFAULT_LANGUAGE: Language = "da"
LANGUAGES: tuple[Language, ...] = ("da", "en")

TEXTS: dict[str, dict[str, str]] = {
    "da": {
        # Hard requirement (SPEC §10): fixed disclaimer, returned in every result.
        "disclaimer": (
            "Beregningen er vejledende og baseret på historiske priser og "
            "standardforudsætninger. Den udgør ikke finansiel, teknisk eller "
            "skattemæssig rådgivning. Faktiske besparelser afhænger af fremtidige "
            "elpriser, afgifter, tariffer, forbrugsmønster og batteriets faktiske "
            "ydelse og kan afvige væsentligt."
        ),
        "unknown_source": "ukendt kilde",
        "unknown_version": "ukendt",
        "reference_year": "Referenceår for priser og profiler: {year} ({source}).",
        # Consolidated data-quality line (provenance.data_quality_note).
        "dq_part_synthetic": "referencedata (spotpriser og solprofiler) er syntetiske pladsholdere",
        "dq_part_unverified": (
            "{unverified} af {used} anvendte tarif- og afgiftssatser er ikke "
            "verificeret mod officielle kilder"
        ),
        "dq_part_outside": (
            "{count} satser er ikke gyldige for simuleringsår {years} og er fremskrevet uændret"
        ),
        "dq_synthetic": (
            "ADVARSEL om datagrundlaget: {details}. Kør ingestion-scripts med rigtige data, "
            "før resultater vises eksternt."
        ),
        "dq_unverified": "Datagrundlag: {details}.",
        "dq_note": "Bemærk: {details}.",
        "dso": "Netselskab: {dso_name}, tarifversion {version}.",
        "tax_scenario": (
            "Afgiftsscenarie: {scenario} med årsindekseret elafgift; "
            "moms {vat_pct:.0f}% på hele købsprisen."
        ),
        "contract": "Elaftale: spotpris + {markup_ore:.1f} øre/kWh leverandørtillæg.",
        "dso_approximated": (
            "Netselskab: {actual_dso} er ikke med i beregneren endnu — tarifferne er "
            "tilnærmet med satserne for {dso_name}, tarifversion {version}."
        ),
        "consumption": (
            "Forbrugsprofil: '{profile}' ({annual_kwh} kWh/år), standardiseret "
            "syntetisk profil fordelt som {parts}."
        ),
        "consumption_part_base": "ca. {kwh} kWh husholdning",
        "consumption_part_ev": "{kwh} kWh elbil ({km} km/år × {per_km} kWh/km, {charging})",
        "consumption_part_hp": (
            "{kwh} kWh varmepumpe (luft/vand, styret af en syntetisk dansk "
            "udetemperatur med lavere COP i frostvejr; ca. 20% varmt brugsvand)"
        ),
        "consumption_scaled_down": (
            " Elbil/varmepumpe er nedskaleret, så husholdningen udgør mindst 30% af "
            "årsforbruget — angiv et højere årsforbrug, hvis det ikke passer."
        ),
        "ev_charging_evening": "opladning om aftenen ved hjemkomst, ca. kl. 17–22",
        "ev_charging_night": "smart natladning i billige nattetimer, ca. kl. 00–06",
        "sizing_power_low": (
            "Batteriets effekt ({power} kW) er lav i forhold til husstandens "
            "aftenspids (ca. {peak} kW på en travl aften kl. 17–22 i den simulerede "
            "profil). Batteriet kan derfor kun dække en del af spidsforbruget, når elprisen "
            "er højest"
        ),
        "sizing_power_low_ev_evening": (
            " — overvej et batteri med højere effekt eller smart natladning af elbilen."
        ),
        "sizing_power_low_default": " — overvej et batteri med højere effekt.",
        "pv": "Solceller: {kwp:.1f} kWp, orientering {orientation}, hældning {tilt}°.",
        "no_pv": "Ingen solceller medregnet.",
        "degradation": (
            "Batteridegradering: kalenderaldring {calendar_pct} %/år plus cyklusaldring, "
            "hvor {cycle_life} fulde ækvivalente cyklusser koster 20 % af kapaciteten "
            "({per_100} %-point pr. 100 cyklusser). Hvert år simuleres med kapaciteten efter "
            "forrige års aldring, og hver styring ældes efter sit eget antal cyklusser "
            "(afladet energi / brugbar kapacitet). Lineær model uden knæk; kapaciteten "
            "holdes på mindst {floor_pct:.0f} %, og batteriet antages ikke udskiftet i perioden."
        ),
        "degradation_strategy": (
            "{label}: ca. {efc_year1} cyklusser i år 1 og {efc_avg} i snit pr. år; "
            "restkapacitet efter {years} år {soh_pct} % ({eol})."
        ),
        "degradation_eol_reached": "når {eol_pct:.0f} % i år {year}",
        "degradation_eol_not_reached": "når ikke {eol_pct:.0f} % inden for {years} år",
        "strategy_self_consumption": "Standardstyring",
        "strategy_price_optimized": "Prisoptimeret styring",
        "realism": (
            "Prisoptimeret styring antager kendte day-ahead-priser; gevinsten er skaleret med "
            "realismefaktor {factor:.2f} (interval viser begge)."
        ),
        "no_export": (
            "Batteriet eksporterer ikke til nettet (kun solcelleoverskud sælges) — det holder "
            "afgiftsbehandlingen simpel."
        ),
        "sell_side": (
            "Salg afregnes som spot minus indfødningsgebyr; ingen elafgift eller moms på salg for "
            "private (regler ikke verificeret). {note}"
        ),
        "npv": "Nutidsværdi (NPV) beregnet med {rate_pct:.1f}% diskonteringsrente.",
        "escalation": (
            "Prisfremskrivning: referenceårets spotpriser ændres med "
            "{spot_pct:+.1f}%/år og net- og systemtariffer med "
            "{tariff_pct:+.1f}%/år fra år 2 (elafgift følger "
            "afgiftsscenariet). Fremskrivningen er nominel og bør ses sammen med "
            "diskonteringsrenten."
        ),
        # --- sensitivity analysis -------------------------------------------
        "tax_label_low_2026_27": "midlertidigt nedsat elafgift 2026-27",
        "tax_label_normalized_post_2027": "fuld elafgift i alle år",
        "sens_case_base": "Hovedberegning",
        "sens_case_spot_low": "Spotpriser -30%",
        "sens_case_spot_high": "Spotpriser +30%",
        "sens_case_tariffs_low": "Nettariffer -20%",
        "sens_case_tariffs_high": "Nettariffer +20%",
        "sens_case_tax_other": "Afgiftsscenarie: {tax}",
        "sens_case_discount": "Diskonteringsrente {rate_pct:.1f}%",
        "sens_driver_spot": "Spotpriser ±30%",
        "sens_driver_tariffs": "Nettariffer ±20%",
        "sens_driver_tax": "Afgiftsscenarie",
        "sens_driver_discount_rate": "Diskonteringsrente ±2 procentpoint",
        "sens_intro": (
            "Følsomhedsanalyse: hvert scenarie ændrer én forudsætning ad gangen; alt andet er "
            "som i hovedberegningen (samme referenceår, forbrug, solceller og batteri)."
        ),
        "sens_spot": (
            "Spotpriser -30%/+30%: alle spotpriser i referenceåret (køb og salg) ganges med "
            "0,7 hhv. 1,3, så også prisforskellen over døgnet ændres."
        ),
        "sens_tariffs": (
            "Nettariffer -20%/+20%: netselskabets og Energinets tariffer ganges med 0,8 hhv. "
            "1,2; elafgift og moms beregnes som i hovedberegningen."
        ),
        "sens_tax": "Afgiftsscenarie: beregnet med '{other}' i stedet for '{base}'.",
        "sens_discount": (
            "Diskonteringsrente ±2 procentpoint: ændrer kun nutidsværdien, ikke besparelsen."
        ),
        "sens_approximation": (
            "Pris- og afgiftsscenarierne er en tilnærmelse: første år og første år efter hvert "
            "skift i elafgiften simuleres fuldt, øvrige år følger hovedberegningens udvikling "
            "(degradering, fremskrivning). Afvigelsen fra en fuld simulering er under "
            "{max_error_pct:.0f}% af batteriprisen i nutidsværdi på testcases."
        ),
        "sens_envelope": (
            "Intervallet med prisusikkerhed går fra laveste realistiske værdi til højeste øvre "
            "grænse på tværs af pris-, tarif- og afgiftsscenarierne. Det er ikke et statistisk "
            "konfidensinterval, og fremtidige priser kan ligge uden for det."
        ),
        "pv_package_horizon": (
            "Solceller alene og den samlede pakke (solceller + batteri): tilbagebetalingstid "
            "og nutidsværdi beregnes over samme horisont ({years} år) "
            "og diskonteringsrente som batteriet, uden separat levetid for solcelleanlægget."
        ),
        # financing hook (besscalc/financing.py notes; also kept as notes_da)
        "fin_note_offer": (
            "Illustrativt eksempel — ikke et kredittilbud. Den endelige pris, rente og ÅOP "
            "afhænger af långivers kreditvurdering og vilkår."
        ),
        "fin_note_terms": (
            "Fast debitorrente {rate} % p.a. med månedlige ydelser i {months} måneder; "
            "etableringsgebyr {fee} kr. lægges til lånet."
        ),
        "fin_note_aaop": (
            "ÅOP er beregnet ud fra lånebeløb, rente og gebyrer i eksemplet; øvrige "
            "omkostninger (fx tinglysning eller forsikring) er ikke medregnet."
        ),
        "fin_note_savings": (
            "Besparelsen er den samme beregnede (vejledende) besparelse som ovenfor og er ikke "
            "garanteret; ydelsen på lånet skal betales uanset den faktiske besparelse."
        ),
        # grid-services hook (besscalc/grid_services.py, opt-in scenario)
        "gs_not_verified": " (ikke verificeret)",
        "gs_scenario": (
            "Netydelser via aggregator er et SCENARIE med stor usikkerhed: indtægten bygger på "
            "syntetiske kapacitetspriser{verified}, ikke på Energinets markedsdata. Priserne "
            "svinger kraftigt time for time og er faldet markant, efterhånden som flere batterier "
            "byder ind — de kan falde yderligere. Indtægten er ikke garanteret og indgår ikke i "
            "besparelse, tilbagebetalingstid eller nutidsværdi ovenfor."
        ),
        "gs_reservation": (
            "Netydelser – {label}: {reserved_kw} kW ({share_pct} % af batteriets "
            "effekt) og ladetilstanden {band_low}–{band_high} % reserveres "
            "i {hours} timer/døgn. Husstandens styring får resten "
            "({household_kw} kW, {household_kwh} kWh brugbar); den "
            "mistede besparelse er beregnet med en ekstra simulering af det reducerede batteri."
        ),
        "gs_prices": (
            "Netydelser: kapacitetspris {price_low}–{price_high} kr./MW/time, "
            "{availability_pct} % tilgængelighed, {owner_pct} % af indtægten "
            "udbetales til ejeren (resten beholder aggregatoren). Prisfald "
            "{decline_low_pct} %/år (lav) til {decline_high_pct} %/år (høj) over levetiden."
        ),
        "gs_wear": (
            "Netydelser: ekstra slid fra aktiveringer ({cycles} fulde "
            "cyklusser/år) er værdisat til ca. {wear} kr./år. Aggregatorens gebyrer, "
            "bindingsperiode, prækvalifikation, målerkrav og evt. skat af indtægten er ikke "
            "medregnet."
        ),
        "gs_linear": (
            "Netydelser: tabt husstandsbesparelse er skaleret lineært med andelen af "
            "reserverede timer (forenkling)."
        ),
        "gs_title": "Netydelser via aggregator (scenarie)",
        # capacity-tariff hook (besscalc/capacity_tariff.py, opt-in scenario)
        "ct_per_month": "pr. måned",
        "ct_per_year": "pr. år",
        "ct_avg_15": "kvarters",
        "ct_avg_60": "times",
        "ct_not_verified": " (ikke verificeret)",
        "ct_hypothetical": (
            "Effektbetaling er et HYPOTETISK fremtidigt scenarie: '{name}', "
            "{rate} kr./kW {per} ekskl. moms, målt som højeste {avg}gennemsnit. Ingen "
            "netselskaber opkræver i dag effektbetaling af almindelige husholdninger; design og "
            "sats er illustrative{verified}."
        ),
        "ct_overlay": (
            "Effektbetaling: batteriet holder en reserve klar til spidslastperioden og begrænser "
            "nettrækket til en grænse, der vælges pr. måned (pr. år ved årlig måling), så "
            "nettobesparelsen bliver størst. Forbruget antages kendt på forhånd; den lave ende "
            "af intervallet skalerer effektbesparelsen med realismefaktor {realism}."
        ),
        "ct_year1": (
            "Effektbetaling: mistet gevinst fra prisforskelle (reserve, ekstra opladning fra nettet og ekstra tab) "
            "er fratrukket. Tallene gælder år 1 og indgår ikke i tilbagebetalingstid og "
            "nutidsværdi."
        ),
        # meter-data hook (besscalc/meter_data.py, own meter data)
        "md_res_hourly": "timeværdier",
        "md_res_quarter": "kvartersværdier",
        "md_own": (
            "Forbrug: husstandens egne måledata (fx fra Eloverblik), {annual_kwh} kWh/år i "
            "{resolution}, lagt over referenceåret efter ugedag og årstid i stedet for en "
            "standardprofil."
        ),
        "md_pv_caveat": (
            "Bemærk: Hvis solcellerne allerede var installeret i måleperioden, viser "
            "Eloverblik kun køb fra nettet (det forbrug, solcellerne ikke selv dækkede). "
            "Beregningen lægger solcelleproduktionen oven i, så egetforbruget og dermed "
            "besparelsen kan være undervurderet."
        ),
        # day-view hook (besscalc/day_samples.py, opt-in sample days)
        "dv_sunny_summer": "Solrig sommerdag",
        "dv_dark_winter": "Mørk vinterhverdag",
        "dv_max_spread": "Størst prisforskel",
        "dv_note": (
            "Eksempeldage fra beregningens første år. Prisoptimeret styring er vist med "
            "kendte elpriser for næste døgn (day-ahead-priser) og uden fradrag for "
            "realismefaktoren."
        ),
        # flex-alternatives hook (besscalc/flex_alternatives.py, opt-in analysis)
        "fx_ev_label": "Prisstyret opladning af elbil",
        "fx_hp_label": "Prisstyret varmepumpe",
        "fx_total_label": "Elbil og varmepumpe prisstyret",
        "fx_after_label": "Batteri oven i prisstyret forbrug",
        "fx_battery_label": "Batteri alene ({name})",
        "fx_battery_note": "Prisoptimeret styring på dit nuværende forbrug.",
        "fx_no_ev": "Din forbrugsprofil indeholder ingen elbil.",
        "fx_no_hp": "Din forbrugsprofil indeholder ingen varmepumpe.",
        "fx_meter_data": (
            "Med dine egne måledata kan forbruget ikke opdeles i elbil og varmepumpe."
        ),
        "fx_summary_not_applicable": (
            "Din forbrugsprofil indeholder hverken elbil eller varmepumpe, så der er intet "
            "fleksibelt forbrug at flytte. Sammenligningen er ikke relevant for dig."
        ),
        "fx_summary_meter_data": (
            "Med dine egne måledata kan elbil og varmepumpe ikke skilles ud fra resten af "
            "forbruget, så sammenligningen med prisstyring kan ikke beregnes."
        ),
        "fx_assumption_not_applicable": (
            "Alternativer til et batteri: prisstyring af elbil og varmepumpe vurderes kun, "
            "når forbrugsprofilen indeholder dem."
        ),
        "fx_ev_note": "Ladningen flyttes til de billigste timer mellem kl. {start} og {end}.",
        "fx_hp_note": (
            "Op til {share} % af varmepumpens forbrug flyttes højst {hours} timer "
            "(husets varmelager)."
        ),
        "fx_total_note": "Begge dele styres efter elprisen, uden batteri.",
        "fx_after_note": "Batteriets ekstra besparelse, når {what} allerede styres efter prisen.",
        "fx_name_ev": "elbilens opladning",
        "fx_name_hp": "varmepumpen",
        "fx_join_and": " og ",
        "fx_interval_approx": "ca. {value} kr./år",
        "fx_interval": "{low}–{high} kr./år",
        "fx_cost_none": "uden ekstra udstyr.",
        "fx_cost_some": "for ca. {cost} kr.",
        "fx_summary": (
            "Prisstyring af {what} sparer {flex} {cost} Batteriet alene sparer {battery} for "
            "{price} kr.; oven i den billige fleksibilitet sparer det {after}."
        ),
        "fx_captures_most": (
            " Ærligt råd: Den billige fleksibilitet står for størstedelen af værdien (ca. "
            "{share} %). Start med at styre {what} efter elprisen – et batteri giver derefter "
            "kun ca. {after} kr./år ekstra."
        ),
        "fx_complements": (
            " Batteriet mister ikke værdi af, at {what} styres efter prisen – de to supplerer "
            "hinanden."
        ),
        "fx_retains": (
            " Batteriet beholder ca. {retained} % af sin værdi, også når {what} styres efter prisen."
        ),
        "fx_payback_first": (
            " Målt på tilbagebetalingstid er prisstyring det klart billigste første skridt."
        ),
        "fx_ev_assumption": (
            "Elbil: opladningen (ca. {kwh} kWh/år) flyttes til de billigste kvarterer mens "
            "bilen holder, kl. {start}–{end}, med højst {kw} kW ladeeffekt. Samme energi pr. "
            "døgn (middag til middag)."
        ),
        "fx_hp_assumption": (
            "Varmepumpe: op til {share} % af forbruget (ca. {kwh} kWh/år i alt) kan flyttes "
            "højst {hours} timer frem eller tilbage inden for samme døgn; et kvarter kan højst "
            "få {boost} % ekstra. Ekstra varmetab ved forskydning og komfortgrænser er ikke "
            "modelleret i detaljer."
        ),
        "fx_range": (
            "Øvre ende af intervallet antager kendte elpriser for næste døgn (day-ahead-priser) "
            "og fuld fleksibilitet; "
            "nedre ende er ganget med realismefaktor {realism} og en tilgængelighedsfaktor "
            "(elbil {ev_avail}, varmepumpe {hp_avail})."
        ),
        "fx_profile_source": (
            "Elbil- og varmepumpeforbrug er udledt af standardprofilen '{profile}', ikke af "
            "dine egne måledata."
        ),
        "fx_costs": (
            "Udgifter: prisstyret elbilopladning {ev_cost} kr. (de fleste nye ladebokse kan det "
            "i forvejen), styring af varmepumpe {hp_cost} kr. Tilbagebetalingstiden beregnes over "
            "samme horisont ({horizon} år) som batteriet."
        ),
        "fx_comparison": (
            "Batteriet sammenlignes med prisoptimeret styring; 'oven i' er batteriets "
            "besparelse, når forbruget først er flyttet til de billige timer."
        ),
        # advanced-mode hook: installer overrides (advanced.py)
        "adv_label_battery_usable_capacity_kwh": "Brugbar kapacitet",
        "adv_phrase_battery_usable_capacity_kwh": "batteriets brugbare kapacitet",
        "adv_label_battery_charge_power_kw": "Ladeeffekt",
        "adv_phrase_battery_charge_power_kw": "batteriets ladeeffekt",
        "adv_label_battery_discharge_power_kw": "Afladeeffekt",
        "adv_phrase_battery_discharge_power_kw": "batteriets afladeeffekt",
        "adv_label_battery_roundtrip_efficiency_pct": "Virkningsgrad (round-trip)",
        "adv_phrase_battery_roundtrip_efficiency_pct": "batteriets virkningsgrad",
        "adv_label_battery_min_soc_pct": "Min. ladetilstand",
        "adv_phrase_battery_min_soc_pct": "batteriets min. ladetilstand",
        "adv_label_battery_max_soc_pct": "Maks. ladetilstand",
        "adv_phrase_battery_max_soc_pct": "batteriets maks. ladetilstand",
        "adv_label_battery_cycle_life": "Cykluslevetid",
        "adv_phrase_battery_cycle_life": "batteriets cykluslevetid (til 80 %)",
        "adv_label_battery_calendar_degradation_pct_yr": "Kalenderdegradering",
        "adv_phrase_battery_calendar_degradation_pct_yr": "batteriets kalenderdegradering",
        "adv_label_battery_end_of_life_pct": "Levetidsgrænse (restkapacitet)",
        "adv_phrase_battery_end_of_life_pct": "batteriets levetidsgrænse",
        "adv_label_battery_price_dkk": "Batteripris",
        "adv_phrase_battery_price_dkk": "batteriprisen",
        "adv_label_battery_installation_cost_dkk": "Installationsomkostning",
        "adv_phrase_battery_installation_cost_dkk": "installationsomkostningen",
        "adv_label_battery_warranty_years": "Garanti",
        "adv_phrase_battery_warranty_years": "batteriets garanti",
        "adv_label_pv_enabled": "Solceller",
        "adv_phrase_pv_enabled": "solceller",
        "adv_label_pv_kwp": "Solcellestørrelse",
        "adv_phrase_pv_kwp": "solcelleanlæggets størrelse",
        "adv_label_pv_azimuth_deg": "Orientering (azimut)",
        "adv_phrase_pv_azimuth_deg": "solcellernes azimut",
        "adv_label_pv_tilt_deg": "Hældning",
        "adv_phrase_pv_tilt_deg": "solcellernes hældning",
        "adv_label_pv_inverter_limit_kw": "Inverterbegrænsning",
        "adv_phrase_pv_inverter_limit_kw": "inverterbegrænsningen",
        "adv_label_pv_export_allowed": "Eksport tilladt",
        "adv_phrase_pv_export_allowed": "eksport af solcelleoverskud",
        "adv_label_pv_price_dkk": "Solcellepris",
        "adv_phrase_pv_price_dkk": "solcelleprisen",
        "adv_label_ev_has_ev": "Elbil",
        "adv_phrase_ev_has_ev": "elbil",
        "adv_label_ev_km_per_year": "Kørsel",
        "adv_phrase_ev_km_per_year": "elbilens kørsel",
        "adv_label_ev_kwh_per_km": "Elbilens forbrug",
        "adv_phrase_ev_kwh_per_km": "elbilens forbrug",
        "adv_label_ev_charger_kw": "Ladeboks",
        "adv_phrase_ev_charger_kw": "ladeboksens effekt",
        "adv_label_ev_charge_start_hour": "Ladevindue start",
        "adv_phrase_ev_charge_start_hour": "ladevinduets start",
        "adv_label_ev_charge_end_hour": "Ladevindue slut",
        "adv_phrase_ev_charge_end_hour": "ladevinduets slut",
        "adv_label_heat_pump_annual_kwh": "Varmepumpe",
        "adv_phrase_heat_pump_annual_kwh": "varmepumpens årsforbrug",
        "adv_label_household_annual_kwh": "Husstandens forbrug",
        "adv_phrase_household_annual_kwh": "husstandens årsforbrug",
        "adv_label_household_profile": "Forbrugsprofil",
        "adv_phrase_household_profile": "forbrugsprofilen",
        "adv_label_grid_price_area": "Elprisområde",
        "adv_phrase_grid_price_area": "elprisområdet",
        "adv_label_grid_dso": "Netselskab",
        "adv_phrase_grid_dso": "netselskabet",
        "adv_label_grid_tax_scenario": "Afgiftsscenarie",
        "adv_phrase_grid_tax_scenario": "afgiftsscenariet",
        "adv_label_grid_supplier_markup_dkk_kwh": "Leverandørtillæg",
        "adv_phrase_grid_supplier_markup_dkk_kwh": "leverandørtillægget",
        "adv_label_economics_discount_rate_pct": "Diskonteringsrente",
        "adv_phrase_economics_discount_rate_pct": "diskonteringsrenten",
        "adv_label_economics_lifetime_years": "Levetid",
        "adv_phrase_economics_lifetime_years": "levetiden",
        "adv_label_economics_spot_escalation_pct_yr": "Spotprisudvikling",
        "adv_phrase_economics_spot_escalation_pct_yr": "spotprisudviklingen",
        "adv_label_economics_tariff_escalation_pct_yr": "Tarifudvikling",
        "adv_phrase_economics_tariff_escalation_pct_yr": "tarifudviklingen",
        "adv_label_economics_realism_factor": "Realismefaktor",
        "adv_phrase_economics_realism_factor": "realismefaktoren",
        "adv_label_economics_strategy": "Valgt styring",
        "adv_phrase_economics_strategy": "den valgte styring",
        "adv_set": "Avanceret: {phrase} sat til {value}.",
        "adv_bool": "Avanceret: {phrase}: {value}.",
        "adv_yes": "ja",
        "adv_no": "nej",
        "adv_clock": "kl. {hour:02d}",
        "adv_unit_cycles": "cyklusser",
        "adv_unit_pct_yr": "%/år",
        "adv_unit_dkk": "kr.",
        "adv_unit_years": "år",
        "adv_unit_km_yr": "km/år",
        "adv_unit_kwh_yr": "kWh/år",
        "adv_unit_dkk_kwh": "kr./kWh",
        "adv_value_self_consumption": "standardstyring (egetforbrug)",
        "adv_value_price_optimized": "prisoptimeret styring",
        "adv_value_low_2026_27": "nedsat elafgift 2026–27, derefter fuld sats",
        "adv_value_normalized_post_2027": "fuld elafgift alle år",
        "adv_tariff_label": "Nettarif {band}",
        "adv_tariff_phrase": "nettariffen ({band})",
        "adv_band_winter_low": "vinter lav",
        "adv_band_winter_high": "vinter høj",
        "adv_band_winter_peak": "vinter spids",
        "adv_band_summer_low": "sommer lav",
        "adv_band_summer_high": "sommer høj",
        "adv_band_summer_peak": "sommer spids",
        "adv_note_eol": "Avanceret: når batteriets restkapacitet falder under {pct} %, regnes det som udtjent og giver ingen besparelse resten af perioden (udskiftning er ikke medregnet).",
        "adv_note_warranty": "Avanceret: beregningsperioden ({years} år) er længere end garantien ({warranty} år).",
        "adv_note_power": "Avanceret: styringen planlægger med ladeeffekten; afladningen begrænses af afladeeffekten.",
        "adv_note_pv_approx": "Avanceret: solcelleproduktionen er tilnærmet – azimut afrundes til nærmeste profil ({orientation}) og hældningen skalerer årsudbyttet med faktor {factor} i forhold til profilens 35°.",
        "adv_note_inverter": "Avanceret: solcelleproduktion over inverterbegrænsningen afskæres (tabes) kvarter for kvarter, ca. {kwh} kWh/år.",
        "adv_note_no_export": "Avanceret: eksport ikke tilladt – overskydende solcellestrøm afregnes til 0 kr. (svarer til nulstilling/afskæring).",
        "adv_note_composed": "Avanceret: forbruget er sammensat af grundprofil ({base} kWh/år){parts}.",
        "adv_part_ev": " + elbil ({kwh} kWh/år)",
        "adv_part_hp": " + varmepumpe ({kwh} kWh/år)",
        "adv_note_ev_window_short": "Avanceret: ladevinduet er for kort til elbilens behov ved den valgte ladeeffekt; energien er fordelt jævnt over hele vinduet.",
        "adv_note_tariff": "Avanceret: nettariffen er tilpasset; tidsbåndenes timer følger det valgte netselskab.",
        "strategy_optimal": "Optimeret styring (avanceret)",  # optimal-dispatch hook
        "optimal_plan": "{label}: batteriet planlægges med matematisk optimering (dynamisk programmering) hver dag kl. {hour}, når næste døgns spotpriser offentliggøres (planlægningshorisont 11–35 timer). Kendte tariffer, afgifter og moms indgår; batteriet eksporterer fortsat ikke til nettet.",  # optimal-dispatch hook
        "optimal_forecast": "{label} bygger på prognoser: solcelleproduktion med vejrprognosefejl (ca. ±{sigma_pct} % pr. døgn) og forbrug ud fra de seneste {days} dages mønster. I drift følger batteriet det faktiske forbrug.",  # optimal-dispatch hook
        "optimal_wear": "{label} medregner en slidomkostning på {wear} kr. pr. kWh afladet, så batteriet ikke slides for ubetydelige prisforskelle. Batteriets aldring (kalender + cyklusser) beregnes som for de øvrige styringer.",  # optimal-dispatch hook
        "optimal_realism": "Gevinsten ved {label_lower} er skaleret med realismefaktor {factor} (styringsudfald, større prognosefejl m.m.); intervallet viser både skaleret og uskaleret værdi. Med perfekt forudsigelse ville besparelsen i år 1 teoretisk være {perfect} kr.",  # optimal-dispatch hook
        "optimal_sampled": "{label} er beregnet præcist for år {years}; øvrige år er interpoleret lineært.",  # optimal-dispatch hook
    },
    "en": {
        "disclaimer": (
            "The calculation is indicative and based on historical prices and "
            "standard assumptions. It does not constitute financial, technical or "
            "tax advice. Actual savings depend on future electricity prices, taxes, "
            "tariffs, consumption patterns and the battery's actual performance and "
            "may differ significantly."
        ),
        "unknown_source": "unknown source",
        "unknown_version": "unknown",
        "reference_year": "Reference year for prices and profiles: {year} ({source}).",
        "dq_part_synthetic": (
            "the reference data (spot prices and solar profiles) are synthetic placeholders"
        ),
        "dq_part_unverified": (
            "{unverified} of {used} tariff and tax rates used are not "
            "verified against official sources"
        ),
        "dq_part_outside": (
            "{count} rates are not valid for simulation years {years} and are carried "
            "forward unchanged"
        ),
        "dq_synthetic": (
            "WARNING about the data basis: {details}. Run the ingestion scripts with real data "
            "before showing results externally."
        ),
        "dq_unverified": "Data basis: {details}.",
        "dq_note": "Note: {details}.",
        "dso": "Grid company: {dso_name}, tariff version {version}.",
        "tax_scenario": (
            "Tax scenario: {scenario} with year-indexed electricity tax; "
            "VAT {vat_pct:.0f}% on the full purchase price."
        ),
        "contract": "Electricity contract: spot price + {markup_ore:.1f} øre/kWh supplier markup.",
        "dso_approximated": (
            "Grid company: {actual_dso} is not yet included in the calculator — tariffs are "
            "approximated with the rates of {dso_name}, tariff version {version}."
        ),
        "consumption": (
            "Consumption profile: '{profile}' ({annual_kwh} kWh/year), standardised "
            "synthetic profile split into {parts}."
        ),
        "consumption_part_base": "approx. {kwh} kWh household",
        "consumption_part_ev": (
            "{kwh} kWh electric car ({km} km/year × {per_km} kWh/km, {charging})"
        ),
        "consumption_part_hp": (
            "{kwh} kWh heat pump (air-to-water, driven by a synthetic Danish outdoor "
            "temperature with lower COP in frost; approx. 20% domestic hot water)"
        ),
        "consumption_scaled_down": (
            " The electric car/heat pump has been scaled down so that the household accounts "
            "for at least 30% of annual consumption — enter a higher annual consumption if this "
            "does not fit."
        ),
        "ev_charging_evening": "charging in the evening on arrival home, approx. 17:00–22:00",
        "ev_charging_night": "smart charging in cheap night hours, approx. 00:00–06:00",
        "sizing_power_low": (
            "The battery's power ({power} kW) is low compared with the household's evening "
            "peak (approx. {peak} kW on a busy evening 17:00–22:00 in the simulated profile). "
            "The battery can therefore only cover part of the peak demand when electricity "
            "prices are highest"
        ),
        "sizing_power_low_ev_evening": (
            " — consider a battery with higher power or smart night charging of the car."
        ),
        "sizing_power_low_default": " — consider a battery with higher power.",
        "pv": "Solar PV: {kwp:.1f} kWp, orientation {orientation}, tilt {tilt}°.",
        "no_pv": "No solar PV included.",
        "degradation": (
            "Battery degradation: calendar ageing {calendar_pct}%/year plus cycle ageing, "
            "where {cycle_life} full equivalent cycles cost 20% of the capacity "
            "({per_100} percentage points per 100 cycles). Each year is simulated with the "
            "capacity left after the previous year's ageing, and each control strategy ages "
            "by its own number of cycles (energy discharged / usable capacity). Linear model "
            "without a knee; capacity is kept at no less than {floor_pct:.0f}%, and the battery "
            "is assumed not to be replaced during the period."
        ),
        "degradation_strategy": (
            "{label}: approx. {efc_year1} cycles in year 1 and {efc_avg} per year on average; "
            "remaining capacity after {years} years {soh_pct}% ({eol})."
        ),
        "degradation_eol_reached": "reaches {eol_pct:.0f}% in year {year}",
        "degradation_eol_not_reached": "does not reach {eol_pct:.0f}% within {years} years",
        "strategy_self_consumption": "Standard control",
        "strategy_price_optimized": "Price-optimised control",
        "realism": (
            "Price-optimised control assumes known day-ahead prices; the gain is scaled by "
            "a realism factor of {factor:.2f} (the interval shows both)."
        ),
        "no_export": (
            "The battery does not export to the grid (only solar surplus is sold) — this keeps "
            "the tax treatment simple."
        ),
        "sell_side": (
            "Sales are settled at spot minus the feed-in fee; no electricity tax or VAT on sales "
            "for private households (rules not verified). {note}"
        ),
        "npv": "Net present value (NPV) calculated at a {rate_pct:.1f}% discount rate.",
        "escalation": (
            "Price projection: the reference year's spot prices change by "
            "{spot_pct:+.1f}%/year and grid and system tariffs by "
            "{tariff_pct:+.1f}%/year from year 2 (electricity tax follows the "
            "tax scenario). The projection is nominal and should be read together with "
            "the discount rate."
        ),
        # --- sensitivity analysis -------------------------------------------
        "tax_label_low_2026_27": "temporarily reduced electricity tax 2026-27",
        "tax_label_normalized_post_2027": "full electricity tax in all years",
        "sens_case_base": "Main calculation",
        "sens_case_spot_low": "Spot prices -30%",
        "sens_case_spot_high": "Spot prices +30%",
        "sens_case_tariffs_low": "Grid tariffs -20%",
        "sens_case_tariffs_high": "Grid tariffs +20%",
        "sens_case_tax_other": "Tax scenario: {tax}",
        "sens_case_discount": "Discount rate {rate_pct:.1f}%",
        "sens_driver_spot": "Spot prices ±30%",
        "sens_driver_tariffs": "Grid tariffs ±20%",
        "sens_driver_tax": "Tax scenario",
        "sens_driver_discount_rate": "Discount rate ±2 pp.",
        "sens_intro": (
            "Sensitivity analysis: each scenario changes one assumption at a time; everything "
            "else is as in the main calculation (same reference year, consumption, solar PV "
            "and battery)."
        ),
        "sens_spot": (
            "Spot prices -30%/+30%: all spot prices in the reference year (purchase and sale) "
            "are multiplied by 0.7 and 1.3 respectively, so the price spread over the day "
            "changes too."
        ),
        "sens_tariffs": (
            "Grid tariffs -20%/+20%: the grid company's and Energinet's tariffs are multiplied "
            "by 0.8 and 1.2 respectively; electricity tax and VAT are as in the main calculation."
        ),
        "sens_tax": "Tax scenario: calculated with '{other}' instead of '{base}'.",
        "sens_discount": (
            "Discount rate ±2 percentage points: changes only the net present value, not the "
            "savings."
        ),
        "sens_approximation": (
            "The price and tax scenarios are an approximation: the first year and the first "
            "year after each change in electricity tax are simulated in full, other years follow "
            "the main calculation's trajectory (degradation, projection). The deviation from a "
            "full simulation is below {max_error_pct:.0f}% of the battery price in net present "
            "value on test cases."
        ),
        "sens_envelope": (
            "The price-uncertainty interval runs from the lowest realistic value to the highest "
            "upper bound across the price, tariff and tax scenarios. It is not a statistical "
            "confidence interval, and future prices may fall outside it."
        ),
        "pv_package_horizon": (
            "Solar PV alone and the combined package (solar PV + battery): payback time "
            "and net present value are calculated over the same horizon ({years} years) "
            "and discount rate as the battery, without a separate lifetime for the PV system."
        ),
        "fin_note_offer": (
            "Illustrative example — not a credit offer. The final price, interest rate and APR "
            "depend on the lender's credit assessment and terms."
        ),
        "fin_note_terms": (
            "Fixed borrowing rate {rate} % p.a. with monthly payments over {months} months; "
            "an establishment fee of DKK {fee} is added to the loan."
        ),
        "fin_note_aaop": (
            "The APR is calculated from the loan amount, interest and fees in the example; "
            "other costs (e.g. registration or insurance) are not included."
        ),
        "fin_note_savings": (
            "The savings are the same calculated (indicative) savings as above and are not "
            "guaranteed; the loan payments are due regardless of the actual savings."
        ),
        "gs_not_verified": " (not verified)",
        "gs_scenario": (
            "Grid services via an aggregator is a SCENARIO with high uncertainty: the revenue is "
            "based on synthetic capacity prices{verified}, not on Energinet market data. Prices "
            "fluctuate strongly hour by hour and have fallen markedly as more batteries bid in — "
            "they may fall further. The revenue is not guaranteed and is not included in the "
            "savings, payback time or net present value above."
        ),
        "gs_reservation": (
            "Grid services – {label}: {reserved_kw} kW ({share_pct} % of the battery's "
            "power) and the SoC band {band_low}–{band_high} % are reserved "
            "for {hours} hours/day. The household control gets the rest "
            "({household_kw} kW, {household_kwh} kWh usable); the "
            "lost savings are calculated with an extra simulation of the reduced battery."
        ),
        "gs_prices": (
            "Grid services: capacity price DKK {price_low}–{price_high}/MW/hour, "
            "{availability_pct} % availability, {owner_pct} % of the revenue "
            "is paid to the owner (the aggregator keeps the rest). Price decline "
            "{decline_low_pct} %/year (low) to {decline_high_pct} %/year (high) over the lifetime."
        ),
        "gs_wear": (
            "Grid services: extra wear from activations ({cycles} full "
            "cycles/year) is valued at approx. DKK {wear}/year. The aggregator's fees, "
            "binding period, prequalification, metering requirements and any tax on the revenue "
            "are not included."
        ),
        "gs_linear": (
            "Grid services: lost household savings are scaled linearly with the share of "
            "reserved hours (simplification)."
        ),
        "gs_title": "Grid services via an aggregator (scenario)",
        # capacity-tariff hook (besscalc/capacity_tariff.py, opt-in scenario)
        "ct_per_month": "per month",
        "ct_per_year": "per year",
        "ct_avg_15": "15-minute",
        "ct_avg_60": "hourly",
        "ct_not_verified": " (not verified)",
        "ct_hypothetical": (
            "A capacity tariff is a HYPOTHETICAL future scenario: '{name}', "
            "DKK {rate}/kW {per} excl. VAT, measured as the highest {avg} average. No grid "
            "company charges ordinary households a capacity tariff today; design and rate are "
            "illustrative{verified}."
        ),
        "ct_overlay": (
            "Capacity tariff: the battery keeps a reserve ready for the peak period and limits "
            "grid import to a cap chosen per month (per year for annual measurement) to "
            "maximise the net savings. Consumption is assumed known in advance; the low end of "
            "the range scales the capacity savings by the realism factor {realism}."
        ),
        "ct_year1": (
            "Capacity tariff: lost arbitrage (reserve holding, extra grid charging and extra "
            "losses) is deducted. The figures apply to year 1 and are not included in the "
            "payback time or net present value."
        ),
        # meter-data hook (besscalc/meter_data.py, own meter data)
        "md_res_hourly": "hourly values",
        "md_res_quarter": "15-minute values",
        "md_own": (
            "Consumption: the household's own meter data (e.g. from Eloverblik), "
            "{annual_kwh} kWh/year in {resolution}, mapped onto the reference year by weekday "
            "and season instead of a standard profile."
        ),
        "md_pv_caveat": (
            "Note: if the solar panels were already installed during the metering period, "
            "Eloverblik only shows purchases from the grid (consumption after the panels' own "
            "use). The calculation adds the solar production on top, so self-consumption and "
            "thus the savings may be underestimated."
        ),
        # day-view hook (besscalc/day_samples.py, opt-in sample days)
        "dv_sunny_summer": "Sunny summer day",
        "dv_dark_winter": "Dark winter weekday",
        "dv_max_spread": "Largest price spread",
        "dv_note": (
            "Sample days from the first year of the calculation. Price-optimised control is "
            "shown with known day-ahead prices (before the realism factor)."
        ),
        # flex-alternatives hook (besscalc/flex_alternatives.py, opt-in analysis)
        "fx_ev_label": "Price-smart EV charging",
        "fx_hp_label": "Price-smart heat pump",
        "fx_total_label": "EV and heat pump, price-smart",
        "fx_after_label": "Battery on top of price-smart consumption",
        "fx_battery_label": "Battery alone ({name})",
        "fx_battery_note": "Price-optimised control on your current consumption.",
        "fx_no_ev": "Your consumption profile has no electric car.",
        "fx_no_hp": "Your consumption profile has no heat pump.",
        "fx_meter_data": (
            "With your own meter data, consumption cannot be split into EV and heat pump."
        ),
        "fx_summary_not_applicable": (
            "Your consumption profile has neither an electric car nor a heat pump, so there is "
            "no flexible consumption to move. The comparison is not relevant for you."
        ),
        "fx_summary_meter_data": (
            "With your own meter data, the EV and heat pump cannot be separated from the rest "
            "of the consumption, so the comparison with price-smart control cannot be "
            "calculated."
        ),
        "fx_assumption_not_applicable": (
            "Alternatives to a battery: price-smart control of an EV and a heat pump is only "
            "assessed when the consumption profile includes them."
        ),
        "fx_ev_note": "Charging is moved to the cheapest hours between {start}:00 and {end}:00.",
        "fx_hp_note": (
            "Up to {share}% of the heat pump's consumption is moved by at most {hours} hours "
            "(the house's thermal storage)."
        ),
        "fx_total_note": "Both follow the electricity price, without a battery.",
        "fx_after_note": ("The battery's extra savings when {what} already follows the price."),
        "fx_name_ev": "the EV charging",
        "fx_name_hp": "the heat pump",
        "fx_join_and": " and ",
        "fx_interval_approx": "approx. DKK {value}/year",
        "fx_interval": "DKK {low}–{high}/year",
        "fx_cost_none": "without extra equipment",
        "fx_cost_some": "for approx. DKK {cost}",
        "fx_summary": (
            "Price-smart control of {what} saves {flex} {cost}. The battery alone saves "
            "{battery} for DKK {price}; on top of the cheap flexibility it saves {after}."
        ),
        "fx_captures_most": (
            " Honest advice: the cheap flexibility delivers most of the value (approx. "
            "{share}%). Start by letting {what} follow the electricity price – a battery then "
            "only adds approx. DKK {after}/year."
        ),
        "fx_complements": (
            " The battery does not lose value when {what} follows the price – the two "
            "complement each other."
        ),
        "fx_retains": (
            " The battery keeps approx. {retained}% of its value even when {what} follows the "
            "price."
        ),
        "fx_payback_first": (
            " Measured by payback time, price-smart control is clearly the cheapest first step."
        ),
        "fx_ev_assumption": (
            "EV: charging (approx. {kwh} kWh/year) is moved to the cheapest quarter-hours while "
            "the car is parked, {start}:00–{end}:00, with at most {kw} kW charging power. Same "
            "energy per day (noon to noon)."
        ),
        "fx_hp_assumption": (
            "Heat pump: up to {share}% of the consumption (approx. {kwh} kWh/year in total) can "
            "be moved at most {hours} hours earlier or later within the same day; a quarter-hour "
            "can receive at most {boost}% extra. Extra heat loss from shifting and comfort "
            "limits are not modelled in detail."
        ),
        "fx_range": (
            "The upper end of the range assumes known day-ahead prices and full flexibility; "
            "the lower end is multiplied by the realism factor {realism} and an availability "
            "factor (EV {ev_avail}, heat pump {hp_avail})."
        ),
        "fx_profile_source": (
            "EV and heat pump consumption is derived from the standard profile '{profile}', "
            "not from your own meter data."
        ),
        "fx_costs": (
            "Costs: price-smart EV charging DKK {ev_cost} (most new chargers can already do "
            "this), heat pump control DKK {hp_cost}. Payback over the same horizon ({horizon} "
            "years) as the battery."
        ),
        "fx_comparison": (
            "The battery is compared with price-optimised control; 'on top' is the battery's "
            "saving once the consumption has been moved to the cheap hours."
        ),
        # advanced-mode hook: installer overrides (advanced.py)
        "adv_label_battery_usable_capacity_kwh": "Usable capacity",
        "adv_phrase_battery_usable_capacity_kwh": "the battery's usable capacity",
        "adv_label_battery_charge_power_kw": "Charge power",
        "adv_phrase_battery_charge_power_kw": "the battery's charge power",
        "adv_label_battery_discharge_power_kw": "Discharge power",
        "adv_phrase_battery_discharge_power_kw": "the battery's discharge power",
        "adv_label_battery_roundtrip_efficiency_pct": "Round-trip efficiency",
        "adv_phrase_battery_roundtrip_efficiency_pct": "the battery's efficiency",
        "adv_label_battery_min_soc_pct": "Min. state of charge",
        "adv_phrase_battery_min_soc_pct": "the battery's min. state of charge",
        "adv_label_battery_max_soc_pct": "Max. state of charge",
        "adv_phrase_battery_max_soc_pct": "the battery's max. state of charge",
        "adv_label_battery_cycle_life": "Cycle life",
        "adv_phrase_battery_cycle_life": "the battery's cycle life (to 80 %)",
        "adv_label_battery_calendar_degradation_pct_yr": "Calendar degradation",
        "adv_phrase_battery_calendar_degradation_pct_yr": "the battery's calendar degradation",
        "adv_label_battery_end_of_life_pct": "End-of-life limit (SoH)",
        "adv_phrase_battery_end_of_life_pct": "the battery's end-of-life limit",
        "adv_label_battery_price_dkk": "Battery price",
        "adv_phrase_battery_price_dkk": "the battery price",
        "adv_label_battery_installation_cost_dkk": "Installation cost",
        "adv_phrase_battery_installation_cost_dkk": "the installation cost",
        "adv_label_battery_warranty_years": "Warranty",
        "adv_phrase_battery_warranty_years": "the battery warranty",
        "adv_label_pv_enabled": "Solar panels",
        "adv_phrase_pv_enabled": "solar panels",
        "adv_label_pv_kwp": "PV size",
        "adv_phrase_pv_kwp": "the PV system size",
        "adv_label_pv_azimuth_deg": "Orientation (azimuth)",
        "adv_phrase_pv_azimuth_deg": "the panel azimuth",
        "adv_label_pv_tilt_deg": "Tilt",
        "adv_phrase_pv_tilt_deg": "the panel tilt",
        "adv_label_pv_inverter_limit_kw": "Inverter limit",
        "adv_phrase_pv_inverter_limit_kw": "the inverter limit",
        "adv_label_pv_export_allowed": "Export allowed",
        "adv_phrase_pv_export_allowed": "export of PV surplus",
        "adv_label_pv_price_dkk": "PV price",
        "adv_phrase_pv_price_dkk": "the PV price",
        "adv_label_ev_has_ev": "Electric car",
        "adv_phrase_ev_has_ev": "electric car",
        "adv_label_ev_km_per_year": "Driving",
        "adv_phrase_ev_km_per_year": "the car's driving",
        "adv_label_ev_kwh_per_km": "Car consumption",
        "adv_phrase_ev_kwh_per_km": "the car's consumption",
        "adv_label_ev_charger_kw": "Charger",
        "adv_phrase_ev_charger_kw": "the charger power",
        "adv_label_ev_charge_start_hour": "Charging window start",
        "adv_phrase_ev_charge_start_hour": "the charging window start",
        "adv_label_ev_charge_end_hour": "Charging window end",
        "adv_phrase_ev_charge_end_hour": "the charging window end",
        "adv_label_heat_pump_annual_kwh": "Heat pump",
        "adv_phrase_heat_pump_annual_kwh": "the heat pump's annual consumption",
        "adv_label_household_annual_kwh": "Household consumption",
        "adv_phrase_household_annual_kwh": "the household's annual consumption",
        "adv_label_household_profile": "Consumption profile",
        "adv_phrase_household_profile": "the consumption profile",
        "adv_label_grid_price_area": "Price area",
        "adv_phrase_grid_price_area": "the price area",
        "adv_label_grid_dso": "Grid company",
        "adv_phrase_grid_dso": "the grid company",
        "adv_label_grid_tax_scenario": "Tax scenario",
        "adv_phrase_grid_tax_scenario": "the tax scenario",
        "adv_label_grid_supplier_markup_dkk_kwh": "Supplier markup",
        "adv_phrase_grid_supplier_markup_dkk_kwh": "the supplier markup",
        "adv_label_economics_discount_rate_pct": "Discount rate",
        "adv_phrase_economics_discount_rate_pct": "the discount rate",
        "adv_label_economics_lifetime_years": "Lifetime",
        "adv_phrase_economics_lifetime_years": "the lifetime",
        "adv_label_economics_spot_escalation_pct_yr": "Spot price trend",
        "adv_phrase_economics_spot_escalation_pct_yr": "the spot price trend",
        "adv_label_economics_tariff_escalation_pct_yr": "Tariff trend",
        "adv_phrase_economics_tariff_escalation_pct_yr": "the tariff trend",
        "adv_label_economics_realism_factor": "Realism factor",
        "adv_phrase_economics_realism_factor": "the realism factor",
        "adv_label_economics_strategy": "Chosen control",
        "adv_phrase_economics_strategy": "the chosen control",
        "adv_set": "Advanced: {phrase} set to {value}.",
        "adv_bool": "Advanced: {phrase}: {value}.",
        "adv_yes": "yes",
        "adv_no": "no",
        "adv_clock": "{hour:02d}:00",
        "adv_unit_cycles": "cycles",
        "adv_unit_pct_yr": "%/yr",
        "adv_unit_dkk": "DKK",
        "adv_unit_years": "years",
        "adv_unit_km_yr": "km/yr",
        "adv_unit_kwh_yr": "kWh/yr",
        "adv_unit_dkk_kwh": "DKK/kWh",
        "adv_value_self_consumption": "standard control (self-consumption)",
        "adv_value_price_optimized": "price-optimised control",
        "adv_value_low_2026_27": "low electricity tax 2026-27",
        "adv_value_normalized_post_2027": "normalised electricity tax",
        "adv_tariff_label": "Grid tariff {band}",
        "adv_tariff_phrase": "the grid tariff ({band})",
        "adv_band_winter_low": "winter low",
        "adv_band_winter_high": "winter high",
        "adv_band_winter_peak": "winter peak",
        "adv_band_summer_low": "summer low",
        "adv_band_summer_high": "summer high",
        "adv_band_summer_peak": "summer peak",
        "adv_note_eol": "Advanced: once the battery's remaining capacity falls below {pct} % it is treated as worn out and saves nothing for the rest of the period (replacement is not included).",
        "adv_note_warranty": "Advanced: the calculation period ({years} years) is longer than the warranty ({warranty} years).",
        "adv_note_power": "Advanced: the control plans with the charge power; discharging is limited by the discharge power.",
        "adv_note_pv_approx": "Advanced: PV production is approximated — the azimuth is rounded to the nearest profile ({orientation}) and the tilt scales the annual yield by a factor of {factor} relative to the profile's 35°.",
        "adv_note_inverter": "Advanced: PV production above the inverter limit is clipped (lost) quarter-hour by quarter-hour, about {kwh} kWh/yr.",
        "adv_note_no_export": "Advanced: export not allowed — surplus PV power is settled at DKK 0 (equivalent to zero export/curtailment).",
        "adv_note_composed": "Advanced: consumption is composed of the base profile ({base} kWh/yr){parts}.",
        "adv_part_ev": " + electric car ({kwh} kWh/yr)",
        "adv_part_hp": " + heat pump ({kwh} kWh/yr)",
        "adv_note_ev_window_short": "Advanced: the charging window is too short for the car's needs at the chosen charger power; the energy is spread evenly over the whole window.",
        "adv_note_tariff": "Advanced: the grid tariff is customised; the time bands' hours follow the selected grid company.",
        "strategy_optimal": "Optimised control (advanced)",  # optimal-dispatch hook
        "optimal_plan": "{label}: the battery is scheduled by mathematical optimisation (dynamic programming) every day at {hour}:00, when the next day's spot prices are published (planning horizon 11–35 hours). Known tariffs, taxes and VAT are included; the battery still does not export to the grid.",  # optimal-dispatch hook
        "optimal_forecast": "{label} relies on forecasts: solar production with weather-forecast errors (about ±{sigma_pct} % per day) and consumption from the pattern of the last {days} days. In operation the battery follows the actual consumption.",  # optimal-dispatch hook
        "optimal_wear": "{label} includes a wear cost of DKK {wear} per kWh discharged, so the battery is not cycled for negligible price differences. Battery ageing (calendar + cycles) is calculated as for the other control modes.",  # optimal-dispatch hook
        "optimal_realism": "The gain from {label_lower} is scaled by a realism factor of {factor} (control outages, larger forecast errors etc.); the interval shows both the scaled and the unscaled value. With perfect foresight the year-1 saving would in theory be DKK {perfect}.",  # optimal-dispatch hook
        "optimal_sampled": "{label} is calculated exactly for year {years}; the other years are interpolated linearly.",  # optimal-dispatch hook
    },
}


def normalize_language(language: str | None) -> Language:
    """Map any input to a supported language, falling back to Danish."""
    return language if language in LANGUAGES else DEFAULT_LANGUAGE  # type: ignore[return-value]


def format_number(language: str | None, value: float, decimals: int = 0) -> str:
    """Grouped number in the language's convention: da 12.345,6 / en 12,345.6."""
    plain = f"{value:,.{decimals}f}"
    if normalize_language(language) == "da":
        return plain.replace(",", "X").replace(".", ",").replace("X", ".")
    return plain


def format_decimal(language: str | None, value: float) -> str:
    """Ungrouped `str(value)` with the language's decimal mark (0.18 -> '0,18' in da)."""
    plain = str(value)
    return plain.replace(".", ",") if normalize_language(language) == "da" else plain


def text(language: str | None, key: str, **values: object) -> str:
    """Render catalogue entry `key` in `language` (unknown language -> Danish)."""
    template = TEXTS[normalize_language(language)][key]
    return template.format(**values) if values else template

# Backlog

- [2026-07-12] Phase 3: add Emporia Vue circuit-level energy monitoring (roadmap.md:107) (status: open)
- [2026-07-12] Phase 4 automation: window notifications (roadmap.md:166) (status: open)
- [2026-07-12] Phase 4 automation: HVAC recommendations (roadmap.md:167) (status: open)
- [2026-07-12] Phase 4 automation: shade scheduling (roadmap.md:169) (status: open)
- [2026-07-12] Phase 5: connect Ardua AI (daily reports, TOU optimization, HVAC advice, anomaly/unusual-usage explanations, long-term trends) (roadmap.md:181-195) (status: open)
- [2026-12-03] Move the last two Tuya devices (front-door camera reboot plug, back-patio light switch) from Comanche to ComancheIOT: reset, re-pair in Smart Life, reserve IPs, add via tuya-local, record in hardware.md (roadmap.md:223) (status: open)
- [2026-12-03] Optional: route Alexa through HA instead of brand skills; check alexa_smart_home_bridge/ coverage first (roadmap.md:247) (status: open)
- [2026-12-10] Merge gas_collector's and govee_collector's duplicated MQTT setup and watchdog health logic into one shared module, after gas_collector has run live for a while (gas_collector/health.py docstring) (status: open)
- [2026-12-11] Re-derive gas_tariff.py and slc_tariff.py from each new Enbridge/SLC bill (Enbridge gas cost is quarterly; SLC sewer units reset each July from Dec-Feb use) (status: open)
- [2026-12-11] Refresh the Cars page's gas prices (cars_dashboard/gas.py GAS_PRICES, AAA Salt Lake City average) monthly or so, and spot-check the twins' EPA mpg on fueleconomy.gov (blocked from homer when added) (status: open)
- [2026-12-13] Bill the energy report on RMP's real cycle (about the 22nd to the 20th; 07/22-08/20/2026 and 10/20-11/19/2026 confirmed) instead of calendar months, and check the Aug 2026 bill's line items for how RMP split the Aug 10 rate change (energy_report/billing.py; docs/tou-report.md) (status: open)
- [2026-12-23] Use energy_report/bill_charges.py (surcharges + taxes, about +25%) for the Cars page's charging cost and the energy report's plan comparison, which still use bare Schedule 1 prices; needs bills before 10/20/2026 to cover earlier months (status: open)

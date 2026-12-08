# Section 8 Deal Analyzer

Ranks candidate houses by how well they'd perform as Section 8 rentals.

## Use it
1. `pip install pandas` (if you don't have it)
2. Replace the EXAMPLE rows in `candidates.csv` with real listings from Zillow/Redfin
   - `area`: `OKC` (Oklahoma, Cleveland, Canadian, Logan, McClain counties) or `TULSA`
   - `rehab_estimate`: your best guess at repairs (fixer-uppers)
   - `fmr_override`: only if the house is outside both metros - type that area's FMR
   - `market_rent`: what similar non-voucher houses nearby rent for (Zillow/Rentometer comps).
     The housing authority won't approve more than this, so rent is capped at it. Leave blank to skip.
   - `tax_override`, `insurance_override`: yearly $ for this house (county assessor / a real quote).
     Blank = use the defaults in `ASSUMPTIONS`.
   - `months_to_rent`: months you pay the bills before the first rent check (rehab time + PHA
     inspection/lease-up). Blank = `ASSUMPTIONS["months_to_rent"]` (1). Shows up as `startup_cost`.
3. `python section8_analyzer.py` (all-cash) or `python section8_analyzer.py --loan`
4. Send `ranked_deals.csv` to family

## Before trusting the numbers
Edit `ASSUMPTIONS` at the top of the script:
- **Utility allowance** and **payment standard** - get the real schedule from the housing authority (OKC Housing Authority, Norman HA, etc.). This changes rent the most.
- **Insurance** - get one real quote; Oklahoma premiums vary a lot.
- **Property tax** - check the county assessor for a specific house.

## Reading the results
- **cap_rate_%** - yearly profit / total cost. All-cash, this is your return. 8%+ is good.
- **rent_to_cost_%** - the "1% rule" quick screen. 1%+ is a strong sign.
- **grade** - A (10%+), B (8%+), C (6%+), Pass.

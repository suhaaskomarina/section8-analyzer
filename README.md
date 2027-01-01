# Section 8 Investment Analyzer

[![tests](https://github.com/suhaaskomarina/section8-analyzer/actions/workflows/tests.yml/badge.svg?branch=main)](https://github.com/suhaaskomarina/section8-analyzer/actions/workflows/tests.yml)

Estimates what a house would earn as a Section 8 (Housing Choice Voucher) rental in the Oklahoma City
and Tulsa metros, then grades it and ranks it against other houses.

**[Try the live calculator](https://suhaaskomarina.github.io/section8-analyzer/)**

![The website's calculator showing rent, cash flow, cap rate and grade for a sample house](docs/screenshot.png)

![Map of Oklahoma City and Tulsa ZIP codes shaded by estimated return on a typical home](docs/map.jpg)

## What it does
- Looks up HUD's FY2027 voucher rent for the house's ZIP code (251 ZIPs) and bedroom count
- Subtracts taxes, insurance, vacancy, repairs and loan payments to get cash flow, cap rate and
  cash-on-cash return
- Maps the estimated return on a typical home in each ZIP code, because the highest rents often come
  with prices that cancel them out
- Stress-tests each deal: 10% less rent, a 1-point higher rate, and the most you could pay and still get a C

## How it's built
| Part | What it is |
|---|---|
| `section8_analyzer.py` | The model, command line and local web server (Python, pandas) |
| `web.html` | The deal board: edit houses, move sliders, save. All math runs in Python |
| `docs/index.html` | The public website. No backend; its calculator is a JavaScript copy of the model |
| `fmr_cache.json` | HUD rents by ZIP code |
| `build_map.py` | Turns Census Bureau ZIP outlines and home values into `docs/zip_map.js` for the website's map |
| `test_section8_analyzer.py` | 17 tests, run by GitHub Actions on every push |

Because the model exists in both Python and JavaScript, one test runs the website's real code in Node.js
and compares it with Python on 12,048 cases. It caught three bugs when first written: grades rounded
differently, a maximum price capped too low, and startup loan payments left out of that price.

## Easiest: the interactive deal board
```
pip install pandas jinja2 requests
python section8_analyzer.py --web
```
Your browser opens http://localhost:8001 (Ctrl+C in the terminal stops it). There you can:
- see every house ranked on a chart, with its grade and how it holds up if rent comes in 10% lower
- switch between **All cash** and **With a loan**
- drag the sliders (interest rate, insurance, vacancy, ...) and watch every number update.
  Slider changes are for trying things out and aren't saved; **Reset** puts them back.
- click a house to edit it, or **Add a house**. **Save changes** writes `candidates.csv`
  (the previous version is kept as `candidates.csv.bak`).

It only runs on your computer; nobody else can open it. Use `--web my_houses.csv` for a different file.

## Use it
1. `pip install pandas jinja2 requests pytest` (if you don't have them)
2. Replace the EXAMPLE rows in `candidates.csv` with real listings from Zillow/Redfin
   - `area`: `OKC` (Oklahoma, Cleveland, Canadian, Logan, McClain counties) or `TULSA`
   - `zip`: important - HUD sets OKC and Tulsa voucher rents by ZIP. If a ZIP isn't in HUD's table the
     script uses the metro average and tells you (see `rent_basis` in the results)
   - `rehab_estimate`: your best guess at repairs (fixer-uppers)
   - `fmr_override`: only if the house is outside both metros - type that area's FMR
   - `market_rent`: what similar non-voucher houses nearby rent for (Zillow/Rentometer comps).
     The housing authority won't approve more than this, so rent is capped at it. Leave blank to skip.
   - `tax_override`, `insurance_override`: yearly $ for this house (county assessor / a real quote).
     Blank = use the defaults in `ASSUMPTIONS`.
   - `months_to_rent`: months you pay the bills before the first rent check (rehab time + PHA
     inspection/lease-up). Blank = `ASSUMPTIONS["months_to_rent"]` (1). Shows up as `startup_cost`.
   - `heat`: `gas` or `elec` (blank = gas). Picks which utility allowance applies.
   - `landlord_pays_utilities`: `yes` if you'll pay the utility bills. You then get the full
     payment standard as rent, but the allowance amount is counted as your utility expense.
   - Houses with 5+ bedrooms get HUD's rule: the 4BR rent plus 15% per extra bedroom.
3. `python section8_analyzer.py` (all-cash) or `python section8_analyzer.py --loan`
4. Send `ranked_deals.html` (color-coded, opens in any browser) or `ranked_deals.csv` to family

## Keep HUD rents current (every October)
1. Get a free token: sign up at https://www.huduser.gov/hudapi/public/register, choose the
   Fair Market Rents dataset, then "Create New Token".
2. In PowerShell: `$env:HUD_TOKEN = "your-token"` then `python section8_analyzer.py --fetch-fmr`
3. This updates `fmr_cache.json` (rents for every ZIP) and copies them into the website, `docs/index.html`.
4. If HUD added ZIP codes, run `python build_map.py` to add them to the map (no token needed).

`fmr_cache.json` currently holds HUD's FY2027 rents (Oct 1 2026 - Sep 30 2027), copied from
https://www.huduser.gov/datasets/fmr/fmr2027

## Before trusting the numbers
Edit `ASSUMPTIONS` at the top of the script:
- **Utility allowance** and **payment standard** - the gas/electric numbers are placeholders. Get the
  real schedule from the housing authority (OKC Housing Authority, Norman HA, etc.). This changes rent the most.
- **Insurance** - get one real quote; Oklahoma premiums vary a lot.
- **Property tax** - check the county assessor for a specific house.

After editing, run `python -m pytest` to check the math still works. The website has its own copy of the defaults in `docs/index.html`;
the tests fail if the two disagree (that check needs Node.js).

## Reading the results
- **cap_rate_%** - yearly profit / total cost. All-cash, this is your return. 8%+ is good.
- **rent_to_cost_%** - the "1% rule" quick screen. 1%+ is a strong sign.
- **grade** - A (10%+), B (8%+), C (6%+), Pass.
- **max_price_for_C** - the highest price at which the house still grades C. Use it to decide what to offer.
- **coc_if_rent_-10%** - cash-on-cash return if rent comes in 10% lower than expected.
- **coc_if_rate_+1%** (`--loan` only) - cash-on-cash return if the interest rate is 1 point higher.

Estimates only, not financial advice. Not affiliated with HUD.

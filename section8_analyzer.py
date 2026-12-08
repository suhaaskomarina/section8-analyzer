"""
Section 8 Deal Analyzer
=======================
Reads candidate houses from a CSV, estimates what a Section 8 (Housing Choice
Voucher) tenant's rent would bring in, subtracts realistic expenses, and ranks
the houses so the best deals float to the top.

Run it:
    python section8_analyzer.py                      # uses candidates.csv
    python section8_analyzer.py my_houses.csv        # use a different file
    python section8_analyzer.py --loan               # model a mortgage instead of all-cash

Output:
    - a ranked table printed in the terminal
    - ranked_deals.csv (open it in Excel / Google Sheets to share)

Java-to-Python notes are marked with  # [java]  so you can see what's different.
"""

import sys
import pandas as pd  # [java] like importing a library; `as pd` is just a short alias

# ---------------------------------------------------------------------------
# 1. HUD Fair Market Rents (FY2026, effective Oct 1 2025 - Sep 30 2026)
#    Source: HUD USER FY2026 FMRs. Update these every October from
#    https://www.huduser.gov/portal/datasets/fmr.html
#    OKC metro area includes Oklahoma, Cleveland (Norman), Canadian (Mustang,
#    Yukon), Logan, and McClain counties. Edmond, Moore, Midwest City, Bethany
#    are all in it.
# ---------------------------------------------------------------------------
FMR = {  # [java] a dict is like HashMap<String, HashMap<Integer, Integer>>
    "OKC":   {0: 939, 1: 1017, 2: 1244, 3: 1675, 4: 1857},
    "TULSA": {0: 933, 1: 987,  2: 1217, 3: 1602, 4: 1858},
}

# ---------------------------------------------------------------------------
# 2. Assumptions - CHANGE THESE to match reality. Each one is a guess until
#    you confirm it.
# ---------------------------------------------------------------------------
ASSUMPTIONS = {
    # The housing authority pays up to its "payment standard" (usually 90-110%
    # of FMR). 1.00 = exactly FMR. Ask OKC Housing Authority / your local PHA.
    "payment_standard_pct": 1.00,

    # Utility allowance: FMR covers rent + tenant-paid utilities, so the rent
    # YOU get = payment standard - utility allowance. These are placeholders;
    # get the real schedule from the housing authority that runs the voucher.
    "utility_allowance": {0: 150, 1: 175, 2: 210, 3: 260, 4: 300},

    "property_tax_rate": 0.012,   # % of purchase price per year (OK is ~1.0-1.4%)
    "insurance_per_year": 3000,   # Oklahoma has high hail/wind premiums - get a quote
    "vacancy_pct": 0.05,          # % of rent lost to empty months
    "maintenance_pct": 0.08,      # % of rent for repairs
    "capex_pct": 0.05,            # % of rent saved for big items (roof, HVAC)
    "management_pct": 0.00,       # 0 if family self-manages, ~0.08-0.10 for a manager
    "closing_cost_pct": 0.02,     # % of price paid at closing (cash buyers pay less)
    # Months you pay taxes/insurance/HOA/loan before the first rent check
    # (PHA inspection + lease paperwork). Per-house months_to_rent overrides it.
    "months_to_rent": 1,

    # Only used with --loan
    "down_payment_pct": 0.25,
    "interest_rate": 0.07,
    "loan_years": 30,
}


# ---------------------------------------------------------------------------
# 3. Helper functions
# ---------------------------------------------------------------------------
def monthly_mortgage_payment(principal, annual_rate, years):
    """Standard amortized loan payment formula."""
    r = annual_rate / 12
    n = years * 12
    if r == 0:
        return principal / n
    return principal * r * (1 + r) ** n / ((1 + r) ** n - 1)  # [java] ** is Math.pow


def section8_rent(row, a):
    """Monthly rent the landlord receives from a voucher tenant."""
    beds = min(int(row["beds"]), 4)  # FMR table tops out at 4BR here
    # If you typed your own number in the fmr_override column, use that
    if pd.notna(row.get("fmr_override")) and row.get("fmr_override") != "":
        fmr = float(row["fmr_override"])
    else:
        area = str(row["area"]).upper()
        if area not in FMR:
            raise ValueError(f"Unknown area '{area}' for {row['address']}. "
                             f"Use OKC or TULSA, or fill in fmr_override.")
        fmr = FMR[area][beds]
    payment_standard = fmr * a["payment_standard_pct"]
    rent = payment_standard - a["utility_allowance"][beds]
    # PHA "rent reasonableness": it won't approve more than similar unassisted houses rent for
    if row.get("market_rent") not in (None, ""):
        rent = min(rent, float(row["market_rent"]))
    return rent


def analyze(row, a, use_loan=False):
    """Run the numbers on one house. Returns a dict of results."""
    price = float(row["list_price"])
    rehab = float(row.get("rehab_estimate") or 0)
    rent = section8_rent(row, a)

    # --- yearly operating expenses ---
    # Per-house yearly $ from the county assessor / a real quote beats the defaults
    taxes = float(row.get("tax_override") or price * a["property_tax_rate"])
    insurance = float(row.get("insurance_override") or a["insurance_per_year"])
    yearly_rent = rent * 12
    vacancy = yearly_rent * a["vacancy_pct"]
    maintenance = yearly_rent * a["maintenance_pct"]
    capex = yearly_rent * a["capex_pct"]
    management = yearly_rent * a["management_pct"]
    hoa = float(row.get("hoa_monthly") or 0) * 12
    expenses = taxes + insurance + vacancy + maintenance + capex + management + hoa

    noi = yearly_rent - expenses          # Net Operating Income (before any loan)

    # --- financing ---
    if use_loan:
        loan = price * (1 - a["down_payment_pct"])
        debt_service = monthly_mortgage_payment(loan, a["interest_rate"], a["loan_years"]) * 12
    else:
        loan = 0
        debt_service = 0

    # --- startup: bills paid while the house earns nothing (rehab + lease-up) ---
    months_to_rent = float(row.get("months_to_rent") or a["months_to_rent"])
    startup_cost = months_to_rent * (taxes + insurance + hoa + debt_service) / 12
    all_in_cost = price * (1 + a["closing_cost_pct"]) + rehab + startup_cost
    cash_invested = all_in_cost - loan

    cash_flow = noi - debt_service

    return {
        "address": row["address"],
        "city": row["city"],
        "beds": int(row["beds"]),
        "price": price,
        "rehab": rehab,
        "startup_cost": round(startup_cost),
        "all_in_cost": round(all_in_cost),
        "monthly_rent": round(rent),
        "monthly_expenses": round(expenses / 12),
        "monthly_cash_flow": round(cash_flow / 12),
        "cap_rate_%": round(noi / all_in_cost * 100, 2),
        "cash_on_cash_%": round(cash_flow / cash_invested * 100, 2),
        # "1% rule": monthly rent / all-in cost. >=1% is a classic quick screen
        "rent_to_cost_%": round(rent / all_in_cost * 100, 2),
        "payback_years": round(cash_invested / cash_flow, 1) if cash_flow > 0 else None,
        "notes": row.get("notes", ""),
        "listing_url": row.get("listing_url", ""),
    }


def grade(cap_rate):
    """Simple letter grade so non-numbers people (family) can skim."""
    if cap_rate >= 10: return "A"
    if cap_rate >= 8:  return "B"
    if cap_rate >= 6:  return "C"
    return "Pass"


# ---------------------------------------------------------------------------
# 4. Main program
# ---------------------------------------------------------------------------
def main():
    args = [x for x in sys.argv[1:] if not x.startswith("--")]
    use_loan = "--loan" in sys.argv
    csv_path = args[0] if args else "candidates.csv"

    houses = pd.read_csv(csv_path, dtype=str).fillna("")  # [java] one line replaces a whole BufferedReader loop
    results = [analyze(row, ASSUMPTIONS, use_loan) for _, row in houses.iterrows()]
    # [java] ^ a "list comprehension": a for-loop that builds a list in one line

    df = pd.DataFrame(results)
    df["grade"] = df["cap_rate_%"].apply(grade)
    df = df.sort_values("cash_on_cash_%", ascending=False).reset_index(drop=True)
    df.index += 1  # rank starts at 1

    mode = "LOAN" if use_loan else "ALL-CASH"
    print(f"\nSection 8 Deal Ranking ({mode}) - {len(df)} houses\n")
    show = ["address", "city", "beds", "all_in_cost", "monthly_rent",
            "monthly_cash_flow", "cap_rate_%", "cash_on_cash_%", "rent_to_cost_%", "grade"]
    print(df[show].to_string())

    df.to_csv("ranked_deals.csv", index_label="rank")
    print("\nSaved full results to ranked_deals.csv")
    print("Reminder: rent assumes the house passes HUD inspection (HQS/NSPIRE) and "
          "the PHA approves it as reasonable rent.\n")


if __name__ == "__main__":  # [java] this is Python's version of public static void main
    main()

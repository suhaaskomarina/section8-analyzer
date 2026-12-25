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
    python section8_analyzer.py --fetch-fmr          # download current HUD rents first
                                                     # (needs HUD_TOKEN, see README)
    python section8_analyzer.py --web                # interactive page at http://localhost:8001

Output:
    - a ranked table printed in the terminal
    - ranked_deals.csv  (every column; open in Excel / Google Sheets)
    - ranked_deals.html (color-coded by grade; open in a browser or email it to family)

Java-to-Python notes are marked with  # [java]  so you can see what's different.
"""

import copy
import http.server
import json
import os
import re
import shutil
import sys
import webbrowser
from pathlib import Path

import pandas as pd  # [java] like importing a library; `as pd` is just a short alias

# ---------------------------------------------------------------------------
# 1. HUD Fair Market Rents (FY2027, effective Oct 1 2026 - Sep 30 2027)
#    HUD requires ZIP-level rents (Small Area FMRs) for vouchers in both
#    metros. Those live in fmr_cache.json; this metro-wide table is only the
#    fallback for a ZIP that isn't in it. Run with --fetch-fmr every October
#    to refresh both, or look them up at
#    https://www.huduser.gov/portal/datasets/fmr.html
#    OKC metro area includes Oklahoma, Cleveland (Norman), Canadian (Mustang,
#    Yukon), Logan, and McClain counties. Edmond, Moore, Midwest City, Bethany
#    are all in it.
# ---------------------------------------------------------------------------
FMR = {  # [java] a dict is like HashMap<String, HashMap<Integer, Integer>>
    "OKC":   {0: 958, 1: 1040, 2: 1264, 3: 1713, 4: 1923},
    "TULSA": {0: 947, 1: 1007, 2: 1229, 3: 1611, 4: 1882},
}

# ZIP-level "Small Area FMRs", loaded from fmr_cache.json.
# {"OKC": {"73110": [0BR, 1BR, ..., 4BR]}}
ZIP_FMR = {}

HUD_METRO_CODES = {"OKC": "METRO36420M36420", "TULSA": "METRO46140M46140"}
FMR_CACHE = Path(__file__).with_name("fmr_cache.json")
SITE_PAGE = Path(__file__).parent / "docs" / "index.html"
HUD_BEDROOM_KEYS = ["Efficiency", "One-Bedroom", "Two-Bedroom", "Three-Bedroom", "Four-Bedroom"]

# ---------------------------------------------------------------------------
# 2. Assumptions - CHANGE THESE to match reality. Each one is a guess until
#    you confirm it.
# ---------------------------------------------------------------------------
ASSUMPTIONS = {
    # The housing authority pays up to its "payment standard" (usually 90-110%
    # of FMR). 1.00 = exactly FMR. Ask OKC Housing Authority / your local PHA.
    "payment_standard_pct": 1.00,

    # Utility allowance: FMR covers rent + tenant-paid utilities, so the rent
    # YOU get = payment standard - utility allowance. Electric heat usually gets
    # a bigger allowance than gas. These are PLACEHOLDERS; get the real schedule
    # (single-family detached) from the housing authority that runs the voucher.
    "utility_allowance": {
        "gas":  {0: 150, 1: 175, 2: 210, 3: 260, 4: 300},
        "elec": {0: 180, 1: 210, 2: 255, 3: 315, 4: 365},
    },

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


def fetch_fmr(token):
    """Download this year's FMRs (and ZIP-level ones if HUD uses them) into fmr_cache.json."""
    import requests  # only needed here, so plain runs don't require it
    cache = {}
    for area, code in HUD_METRO_CODES.items():
        r = requests.get(f"https://www.huduser.gov/hudapi/public/fmr/data/{code}",
                         headers={"Authorization": f"Bearer {token}"}, timeout=30)
        r.raise_for_status()
        data = r.json()["data"]
        basic = data["basicdata"]
        # Metro-wide areas return one object; Small Area FMR metros return a list of ZIPs
        rows = basic if isinstance(basic, list) else [dict(basic, zip_code="MSA level")]
        tables = {row["zip_code"]: [round(float(row[k])) for k in HUD_BEDROOM_KEYS] for row in rows}
        cache[area] = {"year": data.get("year") or basic.get("year"),
                       "metro": tables.pop("MSA level"), "zips": tables}
        print(f"  {area}: FY{cache[area]['year']} FMRs, {len(tables)} ZIP-level tables")
    FMR_CACHE.write_text(json.dumps(cache, indent=1))
    sync_site()
    print(f"Saved {FMR_CACHE.name} and updated {SITE_PAGE.name}\n")


def sync_site():
    """The website has no Python behind it, so copy the cached rents and year into its page."""
    cache = json.loads(FMR_CACHE.read_text())
    zips = {z: rents for c in cache.values() for z, rents in c["zips"].items()}
    page = SITE_PAGE.read_text(encoding="utf-8")
    page = re.sub(r"const ZIP_FMR = .*;", f"const ZIP_FMR = {json.dumps(zips, separators=(',', ':'))};", page)
    page = re.sub(r"FY20\d\d", f"FY{cache['OKC']['year']}", page)
    SITE_PAGE.write_text(page, encoding="utf-8")


def load_fmr_cache():
    """If fmr_cache.json exists, its HUD numbers replace the FMR table above."""
    if not FMR_CACHE.exists():
        return
    for area, c in json.loads(FMR_CACHE.read_text()).items():
        FMR[area] = dict(enumerate(c["metro"]))
        ZIP_FMR[area] = c["zips"]


def zip5(row):
    return str(row.get("zip") or "").strip()[:5]  # also accepts ZIP+4


def rent_basis(row):
    """Which HUD number the rent came from, so a mistyped ZIP is visible in the results."""
    if row.get("fmr_override") not in (None, ""):
        return "your FMR override"
    if zip5(row) in ZIP_FMR.get(str(row["area"]).upper(), {}):
        return f"ZIP {zip5(row)}"
    return "metro average - ZIP not found"


def section8_rent(row, a):
    """Returns (monthly rent the landlord receives, monthly utilities the landlord pays)."""
    beds = int(row["beds"])
    b = min(beds, 4)  # FMR and utility tables top out at 4BR
    # If you typed your own number in the fmr_override column, use that
    if row.get("fmr_override") not in (None, ""):
        fmr = float(row["fmr_override"])
    else:
        area = str(row["area"]).upper()
        if area not in FMR:
            raise ValueError(f"Unknown area '{area}' for {row['address']}. "
                             f"Use OKC or TULSA, or fill in fmr_override.")
        table = ZIP_FMR.get(area, {}).get(zip5(row), FMR[area])
        fmr = table[b] * (1 + 0.15 * max(beds - 4, 0))  # HUD: +15% of the 4BR FMR per bedroom past 4

    heat = (row.get("heat") or "gas").lower()
    if heat not in a["utility_allowance"]:
        raise ValueError(f"heat must be gas or elec for {row['address']}, got '{heat}'")
    allowance = a["utility_allowance"][heat][b]

    payment_standard = fmr * a["payment_standard_pct"]
    if str(row.get("landlord_pays_utilities", "")).lower() in ("yes", "y", "true", "1"):
        # PHA pays the full standard to you, but you pay the bills (~ the allowance)
        rent, utilities = payment_standard, allowance
    else:
        rent, utilities = payment_standard - allowance, 0
    # PHA "rent reasonableness": it won't approve more than similar unassisted houses rent for
    if row.get("market_rent") not in (None, ""):
        rent = min(rent, float(row["market_rent"]))
    return rent, utilities


def analyze(row, a, use_loan=False, rent_factor=1.0):
    """Run the numbers on one house. Returns a dict of results.
    rent_factor scales the rent for what-if checks (0.9 = rent comes in 10% low)."""
    price = float(row["list_price"])
    rehab = float(row.get("rehab_estimate") or 0)
    rent, utilities_monthly = section8_rent(row, a)
    rent *= rent_factor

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
    utilities = utilities_monthly * 12
    expenses = taxes + insurance + vacancy + maintenance + capex + management + hoa + utilities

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
    startup_cost = months_to_rent * (taxes + insurance + hoa + utilities + debt_service) / 12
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
        "rent_basis": rent_basis(row),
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


def max_price_for_c(row, a, use_loan=False):
    """Highest list price at which the house still grades C or better (what to offer).
    Cap rate falls as price rises, so a binary search finds the cutoff."""
    lo, hi = 0.0, 10_000_000.0
    for _ in range(40):
        mid = (lo + hi) / 2
        ok = grade(analyze({**row, "list_price": mid}, a, use_loan)["cap_rate_%"]) != "Pass"
        lo, hi = (mid, hi) if ok else (lo, mid)
    return round(lo, -3) if lo > 0 else None  # None = no price works


def what_ifs(row, a, use_loan):
    """Stress tests: how the deal holds up if things go worse than planned."""
    out = {
        "coc_if_rent_-10%": analyze(row, a, use_loan, rent_factor=0.9)["cash_on_cash_%"],
        "max_price_for_C": max_price_for_c(row, a, use_loan),
    }
    if use_loan:
        worse_rate = {**a, "interest_rate": a["interest_rate"] + 0.01}  # [java] copy of the map with one key changed
        out["coc_if_rate_+1%"] = analyze(row, worse_rate, True)["cash_on_cash_%"]
    return out


GRADE_COLORS = {"A": "#c6efce", "B": "#e2f0d9", "C": "#fff2cc", "Pass": "#f4cccc"}


def save_html(df, columns, title, path="ranked_deals.html"):
    """Color-coded table family can open in any browser."""
    table = (df[columns].style
             .apply(lambda r: [f"background-color: {GRADE_COLORS[r['grade']]}"] * len(r), axis=1)
             .format(precision=2, na_rep="")
             .to_html())
    Path(path).write_text(
        f"<!DOCTYPE html><html><head><meta charset='utf-8'><title>{title}</title>"
        "<style>body{font-family:sans-serif;margin:2em} td,th{padding:4px 10px}</style></head>"
        f"<body><h2>{title}</h2>{table}<p>Green = good deal, yellow = OK, red = pass. "
        "Rent assumes the house passes HUD inspection and the housing authority approves the rent.</p>"
        "</body></html>", encoding="utf-8")


# ---------------------------------------------------------------------------
# 4. Web app (--web): the page in web.html calls these over HTTP
# ---------------------------------------------------------------------------
WEB_PAGE = Path(__file__).with_name("web.html")


def parse_assumptions(d):
    """Assumptions sent by the page -> same shape as ASSUMPTIONS, every value a number.
    Raises KeyError/ValueError/TypeError on anything missing or non-numeric."""
    a = copy.deepcopy(ASSUMPTIONS)  # [java] deep copy so the page never changes the defaults
    for key, value in a.items():
        if key == "utility_allowance":
            for heat, table in value.items():
                for beds in table:
                    table[beds] = float(d[key][heat][str(beds)])  # JSON keys are strings
        else:
            a[key] = float(d[key])
    return a


def clean_houses(houses):
    """Houses sent by the page -> list of {column: text}. Raises ValueError if malformed."""
    if not isinstance(houses, list) or len(houses) > 1000:
        raise ValueError("houses must be a list of at most 1000 rows")
    if not all(isinstance(h, dict) for h in houses):
        raise ValueError("each house must be an object")
    return [{str(k): "" if v is None else str(v) for k, v in h.items()} for h in houses]


def analyze_all(houses, a, use_loan):
    """Like the CLI, but a bad row becomes an error entry instead of stopping everything."""
    out = []
    for i, h in enumerate(houses):
        try:
            r = {**analyze(h, a, use_loan), **what_ifs(h, a, use_loan)}
            r["grade"] = grade(r["cap_rate_%"])
        except (ValueError, KeyError, ZeroDivisionError) as e:
            r = {"address": h.get("address", ""), "error": str(e) or type(e).__name__}
        out.append({**r, "row": i})
    return out


def save_houses(path, houses):
    """Overwrite the CSV, keeping the previous version as <name>.bak."""
    if not houses:
        raise ValueError("nothing to save - add at least one house")
    path = Path(path)
    if path.exists():
        shutil.copy(path, path.with_name(path.name + ".bak"))
    columns = list(dict.fromkeys(k for h in houses for k in h))  # first-seen order, no duplicates
    pd.DataFrame(houses, columns=columns).to_csv(path, index=False)


class WebHandler(http.server.BaseHTTPRequestHandler):
    csv_path = Path("candidates.csv")  # set by serve()

    def allowed(self):
        # Host check blocks DNS rebinding; Origin check stops other sites posting here (Save writes a file).
        ok = {f"localhost:{self.server.server_port}", f"127.0.0.1:{self.server.server_port}"}
        origin = self.headers.get("Origin")
        if self.headers.get("Host") not in ok or (origin and origin.removeprefix("http://") not in ok):
            self.send_error(403)
            return False
        return True

    def send(self, code, body, ctype="application/json"):
        if ctype == "application/json":
            body = json.dumps(body).encode()
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        if not self.allowed():
            return
        if self.path == "/":
            self.send(200, WEB_PAGE.read_bytes(), "text/html; charset=utf-8")
        elif self.path == "/api/data":
            houses = pd.read_csv(self.csv_path, dtype=str).fillna("")
            self.send(200, {"houses": houses.to_dict("records"), "columns": list(houses.columns),
                            "assumptions": ASSUMPTIONS, "file": self.csv_path.name})
        else:
            self.send_error(404)

    def do_POST(self):
        if not self.allowed():
            return
        size = int(self.headers.get("Content-Length", 0))
        if size > 2_000_000:
            return self.send(413, {"error": "request too large"})
        try:
            body = json.loads(self.rfile.read(size))
            houses = clean_houses(body["houses"])
            if self.path == "/api/analyze":
                a = parse_assumptions(body["assumptions"])
                self.send(200, analyze_all(houses, a, bool(body.get("use_loan"))))
            elif self.path == "/api/save":
                save_houses(self.csv_path, houses)
                self.send(200, {"saved": len(houses), "file": self.csv_path.name})
            else:
                self.send_error(404)
        except (ValueError, KeyError, TypeError, AttributeError) as e:
            self.send(400, {"error": f"bad request: {e}"})

    def log_message(self, *args):
        pass  # keep the terminal quiet


def serve(csv_path, port=8001):
    WebHandler.csv_path = Path(csv_path).resolve()
    srv = http.server.ThreadingHTTPServer(("127.0.0.1", port), WebHandler)  # this machine only
    url = f"http://localhost:{port}"
    print(f"Section 8 deal board running at {url}  (Ctrl+C to stop)")
    webbrowser.open(url)
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass


# ---------------------------------------------------------------------------
# 5. Main program
# ---------------------------------------------------------------------------
def main():
    args = [x for x in sys.argv[1:] if not x.startswith("--")]
    use_loan = "--loan" in sys.argv
    csv_path = args[0] if args else "candidates.csv"

    if "--fetch-fmr" in sys.argv:
        token = os.environ.get("HUD_TOKEN")
        if not token:
            sys.exit("Set HUD_TOKEN first (free token from huduser.gov, see README).")
        print("Downloading HUD Fair Market Rents...")
        fetch_fmr(token)
    load_fmr_cache()
    if "--web" in sys.argv:
        return serve(csv_path)

    houses =pd.read_csv(csv_path, dtype=str).fillna("")  # [java] one line replaces a whole BufferedReader loop
    results = [{**analyze(row, ASSUMPTIONS, use_loan), **what_ifs(row, ASSUMPTIONS, use_loan)}
               for _, row in houses.iterrows()]
    # [java] ^ a "list comprehension": a for-loop that builds a list in one line

    df = pd.DataFrame(results)
    df["grade"] = df["cap_rate_%"].apply(grade)
    df = df.sort_values("cash_on_cash_%", ascending=False).reset_index(drop=True)
    df.index += 1  # rank starts at 1

    mode = "LOAN" if use_loan else "ALL-CASH"
    title = f"Section 8 Deal Ranking ({mode}) - {len(df)} houses"
    print(f"\n{title}\n")
    show = ["address", "city", "beds", "all_in_cost", "monthly_rent", "monthly_cash_flow",
            "cap_rate_%", "cash_on_cash_%", "rent_to_cost_%", "max_price_for_C", "grade"]
    print(df[show].to_string())

    for _, r in df[df["rent_basis"].str.startswith("metro")].iterrows():
        print(f"\nCheck the ZIP for {r['address']}: not in HUD's table, so its rent is only the metro average.")

    df.to_csv("ranked_deals.csv", index_label="rank")
    stress = ["coc_if_rent_-10%"] + (["coc_if_rate_+1%"] if use_loan else [])
    save_html(df, show[:-1] + stress + ["grade"], title)
    print("\nSaved full results to ranked_deals.csv and ranked_deals.html")
    print("Reminder: rent assumes the house passes HUD inspection (HQS/NSPIRE) and "
          "the PHA approves it as reasonable rent.\n")


if __name__ == "__main__":  # [java] this is Python's version of public static void main
    main()

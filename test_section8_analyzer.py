"""Run with:  python -m pytest   (checks the math still works after you edit assumptions)"""
import pytest

import section8_analyzer as s8

A = s8.ASSUMPTIONS


def house(**overrides):
    """A plain 3BR OKC house; pass column=value to change any field."""
    row = {"address": "Test", "city": "OKC", "zip": "73110", "area": "OKC", "beds": "3",
           "list_price": "150000", "rehab_estimate": "", "hoa_monthly": ""}
    row.update(overrides)
    return row


def test_mortgage_payment():
    # $100k at 6% for 30 years is a textbook $599.55/month
    assert s8.monthly_mortgage_payment(100_000, 0.06, 30) == pytest.approx(599.55, abs=0.01)


def test_rent_is_fmr_minus_utility_allowance():
    rent, utilities = s8.section8_rent(house(), A)
    assert rent == s8.FMR["OKC"][3] - A["utility_allowance"]["gas"][3]
    assert utilities == 0


def test_market_rent_caps_rent():
    assert s8.section8_rent(house(market_rent="1200"), A)[0] == 1200


def test_electric_heat_uses_its_allowance():
    rent = s8.section8_rent(house(heat="elec"), A)[0]
    assert rent == s8.FMR["OKC"][3] - A["utility_allowance"]["elec"][3]


def test_landlord_pays_utilities():
    rent, utilities = s8.section8_rent(house(landlord_pays_utilities="yes"), A)
    assert rent == s8.FMR["OKC"][3]
    assert utilities == A["utility_allowance"]["gas"][3]


def test_five_bedrooms_get_15_percent_more_than_four():
    rent = s8.section8_rent(house(beds="5"), A)[0]
    assert rent == pytest.approx(s8.FMR["OKC"][4] * 1.15 - A["utility_allowance"]["gas"][4])


def test_zip_level_fmr_used_when_present(monkeypatch):
    monkeypatch.setitem(s8.ZIP_FMR, "OKC", {"73110": [1, 2, 3, 2000, 5]})
    assert s8.section8_rent(house(), A)[0] == 2000 - A["utility_allowance"]["gas"][3]


def test_overrides_and_startup_months():
    r = s8.analyze(house(tax_override="1000", insurance_override="2000", months_to_rent="3"), A)
    assert r["startup_cost"] == 750  # 3 months of (1000 + 2000) / 12


def test_max_price_for_c_lands_on_6_percent_cap_rate():
    row = house()
    price = s8.max_price_for_c(row, A)
    assert s8.analyze({**row, "list_price": price}, A)["cap_rate_%"] == pytest.approx(6, abs=0.05)


# --- web app (--web) ---
import json


def test_page_assumptions_round_trip():
    sent = json.loads(json.dumps(A))  # what the page sends back: bedroom keys become strings
    assert s8.parse_assumptions(sent) == A


def test_page_assumptions_reject_text():
    bad = json.loads(json.dumps(A))
    bad["interest_rate"] = "lots"
    with pytest.raises(ValueError):
        s8.parse_assumptions(bad)


def test_bad_house_becomes_error_row_not_crash():
    rows = s8.analyze_all([house(), house(list_price="")], A, False)
    assert "error" not in rows[0] and rows[0]["grade"]
    assert rows[1]["error"] and rows[1]["row"] == 1


def test_clean_houses_rejects_non_list():
    with pytest.raises(ValueError):
        s8.clean_houses({"address": "x"})


def test_save_keeps_backup(tmp_path):
    path = tmp_path / "houses.csv"
    path.write_text("address\nold\n")
    s8.save_houses(path, [house(list_price="99000")])
    assert (tmp_path / "houses.csv.bak").read_text() == "address\nold\n"
    assert "99000" in path.read_text()
    with pytest.raises(ValueError):
        s8.save_houses(path, [])


# --- website (docs/index.html) has its own JavaScript copy of the math ---
import re
import shutil
import subprocess


def site_script():
    page = s8.SITE_PAGE.read_text(encoding="utf-8")
    return page[page.index("const ZIP_FMR"):page.index("const $ =")]


def test_site_rents_match_cache():
    cache = json.loads(s8.FMR_CACHE.read_text())
    site = json.loads(re.search(r"const ZIP_FMR = (.*);", site_script())[1])
    assert site == {z: r for c in cache.values() for z, r in c["zips"].items()}
    # every ZIP on the map needs a HUD rent, and every home value needs an outline
    script = (s8.SITE_PAGE.parent / "zip_map.js").read_text(encoding="utf-8")
    values, shapes = (json.loads(re.search(rf"const {name} = (.*);", script)[1]) for name in ("HOME_VALUE", "ZIP_SHAPES"))
    for area, c in cache.items():
        assert shapes[area] and set(shapes[area]) <= set(c["zips"])
        assert all(d.startswith("M") for d in shapes[area].values())
        assert all((z in shapes["OKC"] or z < "74000") == (area == "OKC") for z in c["zips"])  # how the map tells the metros apart
    assert len(values) > 100 and set(values) <= set(shapes["OKC"]) | set(shapes["TULSA"])
    assert all(20_000 < v < 2_000_000 for v in values.values())


@pytest.mark.skipif(not shutil.which("node"), reason="needs Node.js")
def test_site_math_matches_python(monkeypatch):
    for name in ("FMR", "ZIP_FMR"):
        monkeypatch.setattr(s8, name, dict(getattr(s8, name)))  # undo the cache load afterwards
    s8.load_fmr_cache()
    cases = [dict(zip=z, area=area, beds=beds, price=price, rehab=rehab, down=down, rate=rate)
             for area, zips in s8.ZIP_FMR.items() for z in zips
             for beds in (2, 3, 4, 5) for price, rehab in ((50_000, 0), (98_000, 18_000), (300_000, 80_000))
             for down, rate in ((0.15, 0.12), (0.25, 0.07), (0.6, 0.03), (1, 0.07))]
    js = site_script() + """
      const cases = JSON.parse(require("fs").readFileSync(0, "utf8"));
      console.log(JSON.stringify(cases.map(h => { const m = calc(h);
        return [m.rent, m.cf / 12, m.allIn, m.cap, m.coc, calc(h, 0.9).coc, maxPriceForC(h), grade(m.cap)]; })));"""
    out = subprocess.run(["node", "-e", js], input=json.dumps(cases), capture_output=True, text=True, check=True)
    for c, got in zip(cases, json.loads(out.stdout), strict=True):
        h = house(zip=c["zip"], area=c["area"], beds=str(c["beds"]), list_price=str(c["price"]), rehab_estimate=str(c["rehab"]))
        a, loan = {**A, "down_payment_pct": c["down"], "interest_rate": c["rate"]}, c["down"] < 1
        r, w = s8.analyze(h, a, loan), s8.what_ifs(h, a, loan)
        want = [r["monthly_rent"], r["monthly_cash_flow"], r["all_in_cost"], r["cap_rate_%"], r["cash_on_cash_%"], w["coc_if_rent_-10%"]]
        # Python rounds its results, so allow half a dollar / half a hundredth of a percent
        for g, x, tol in zip(got, want, [.501] * 3 + [.00501] * 3):
            assert abs(g - x) <= tol, (c, got, want)
        assert got[6] == w["max_price_for_C"], (c, got, w)
        assert got[7] == s8.grade(r["cap_rate_%"]), (c, got)
    # the answer must not depend on the list price (it was once capped at 3x)
    assert s8.max_price_for_c(house(list_price="20000"), A) == s8.max_price_for_c(house(), A)


def test_unknown_zip_is_flagged():
    assert s8.rent_basis(house(zip="99999")) == "metro average - ZIP not found"
    assert s8.zip5(house(zip="73110-1234")) == "73110"

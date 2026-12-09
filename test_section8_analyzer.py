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

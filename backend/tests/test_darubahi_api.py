"""DaruBahi backend API tests - end-to-end coverage of auth, products, sales, stock, dashboard, reports."""
import os
import random
import sys
from concurrent.futures import ThreadPoolExecutor

import pytest
import requests

BASE_URL = os.environ.get("EXPO_PUBLIC_BACKEND_URL", "http://localhost:8001").rstrip("/")
API = f"{BASE_URL}/api"

# Pure-function unit tests below import server.py directly (no HTTP needed
# to check date-bucketing math) — make sure backend/ is importable regardless
# of the cwd pytest was invoked from.
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import server as server_module  # noqa: E402

TEST_PHONE = "9999999999"
TEST_OTP = "123456"


# ---- timezone bucketing (pure functions, no HTTP) ----
def test_date_bucketing_uses_shop_timezone_not_utc():
    # SHOP_TZ_OFFSET_MINUTES defaults to 330 (IST, UTC+5:30). A sale at
    # 20:00 UTC on Aug 6 is 01:30 IST on Aug 7 — it must bucket into Aug 7,
    # not Aug 6, or every India-based shop's "today" flips 5.5 hours early.
    iso = "2026-08-06T20:00:00+00:00"
    assert server_module._date_key(iso) == "2026-08-07"
    assert server_module._month_key(iso) == "2026-08"

    start, end = server_module._day_bounds("2026-08-07")
    assert start <= iso < end

    iso_same_day = "2026-08-06T17:00:00+00:00"  # 22:30 IST, still Aug 6
    assert server_module._date_key(iso_same_day) == "2026-08-06"

    m_start, m_end = server_module._month_bounds("2026-08")
    assert m_start <= iso < m_end
    assert not (m_start <= "2026-07-31T10:00:00+00:00" < m_end)


# ---- session / auth ----
@pytest.fixture(scope="module")
def s():
    sess = requests.Session()
    sess.headers.update({"Content-Type": "application/json"})
    return sess


@pytest.fixture(scope="module")
def auth(s):
    # send otp
    r = s.post(f"{API}/auth/send-otp", json={"phone": TEST_PHONE}, timeout=20)
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["sent"] is True
    assert body["dev_otp"] == TEST_OTP
    # verify otp
    r = s.post(f"{API}/auth/verify-otp", json={"phone": TEST_PHONE, "code": TEST_OTP}, timeout=20)
    assert r.status_code == 200, r.text
    j = r.json()
    assert "token" in j
    token = j["token"]
    headers = {"Authorization": f"Bearer {token}"}

    # Ensure shop is set up (idempotent)
    r = s.post(
        f"{API}/auth/setup-shop",
        json={
            "shop_name": "TEST_QA_Shop",
            "owner_name": "TEST_QA_Owner",
            "shop_type": "Composite (FL+BB)",
            "address": "Test Address",
            "license_number": "TEST-LIC-1",
        },
        headers=headers,
        timeout=20,
    )
    assert r.status_code == 200, r.text
    user = r.json()
    assert user["shop_name"] == "TEST_QA_Shop"
    return {"headers": headers, "user": user}


# ---- root/health ----
def test_root(s):
    r = s.get(f"{API}/", timeout=15)
    assert r.status_code == 200
    assert "DaruBahi" in r.json().get("message", "")


# ---- auth ----
def test_send_otp_dev_bypass(s):
    r = s.post(f"{API}/auth/send-otp", json={"phone": TEST_PHONE})
    assert r.status_code == 200
    j = r.json()
    assert j.get("dev_mode") is True and j.get("dev_otp") == TEST_OTP


def test_verify_bad_otp(s):
    s.post(f"{API}/auth/send-otp", json={"phone": TEST_PHONE})
    r = s.post(f"{API}/auth/verify-otp", json={"phone": TEST_PHONE, "code": "000000"})
    assert r.status_code == 400


def test_me_unauth(s):
    r = s.get(f"{API}/auth/me")
    assert r.status_code == 401


def test_me_ok(s, auth):
    r = s.get(f"{API}/auth/me", headers=auth["headers"])
    assert r.status_code == 200
    assert r.json()["phone"] == "+919999999999"


def test_send_otp_rate_limited(s):
    phone = f"+9199888{random.randint(10000, 99999)}"
    for _ in range(5):
        r = s.post(f"{API}/auth/send-otp", json={"phone": phone})
        assert r.status_code == 200
    r = s.post(f"{API}/auth/send-otp", json={"phone": phone})
    assert r.status_code == 429


def test_verify_otp_rate_limited(s):
    phone = f"+9199777{random.randint(10000, 99999)}"
    s.post(f"{API}/auth/send-otp", json={"phone": phone})
    for _ in range(5):
        r = s.post(f"{API}/auth/verify-otp", json={"phone": phone, "code": "000000"})
        assert r.status_code == 400
    r = s.post(f"{API}/auth/verify-otp", json={"phone": phone, "code": "000000"})
    assert r.status_code == 429


def test_logout_revokes_token(s):
    phone = f"+9199666{random.randint(10000, 99999)}"
    r = s.post(f"{API}/auth/send-otp", json={"phone": phone})
    assert r.status_code == 200
    dev_otp = r.json().get("dev_otp")
    assert dev_otp, "dev fallback should return an OTP outside production"

    r = s.post(f"{API}/auth/verify-otp", json={"phone": phone, "code": dev_otp})
    assert r.status_code == 200
    headers = {"Authorization": f"Bearer {r.json()['token']}"}

    r = s.post(
        f"{API}/auth/setup-shop",
        json={"shop_name": "Logout Test Shop", "owner_name": "Tester", "shop_type": "Desi"},
        headers=headers,
    )
    assert r.status_code == 200

    r = s.get(f"{API}/auth/me", headers=headers)
    assert r.status_code == 200

    r = s.post(f"{API}/auth/logout", headers=headers)
    assert r.status_code == 200
    assert r.json()["logged_out"] is True

    r = s.get(f"{API}/auth/me", headers=headers)
    assert r.status_code == 401


def test_products_unauth(s):
    r = s.get(f"{API}/products")
    assert r.status_code == 401


# ---- categories ----
def test_categories_presets(s, auth):
    r = s.get(f"{API}/categories", headers=auth["headers"])
    assert r.status_code == 200
    body = r.json()
    for c in ["Whisky", "Rum", "Beer", "Wine"]:
        assert c in body["categories"]


def test_categories_add_custom(s, auth):
    custom = f"TEST_CAT_{random.randint(1000,9999)}"
    r = s.post(f"{API}/categories", json={"name": custom}, headers=auth["headers"])
    assert r.status_code == 200
    r2 = s.get(f"{API}/categories", headers=auth["headers"])
    assert custom in r2.json()["categories"]


def test_categories_case_insensitive_dedup(s, auth):
    r = s.post(f"{API}/categories", json={"name": "beer"}, headers=auth["headers"])
    assert r.status_code == 200
    assert r.json()["name"] == "Beer"  # canonical preset casing, not a near-duplicate

    custom = f"TEST_Dedup_{random.randint(1000,9999)}"
    r1 = s.post(f"{API}/categories", json={"name": custom}, headers=auth["headers"])
    assert r1.status_code == 200
    r2 = s.post(f"{API}/categories", json={"name": custom.upper()}, headers=auth["headers"])
    assert r2.status_code == 200
    assert r2.json()["name"] == custom  # returns the existing canonical name

    listing = s.get(f"{API}/categories", headers=auth["headers"]).json()["categories"]
    assert listing.count(custom) == 1  # no near-duplicate entry


def test_category_delete_custom_and_block_preset(s, auth):
    custom = f"TEST_Del_{random.randint(1000,9999)}"
    s.post(f"{API}/categories", json={"name": custom}, headers=auth["headers"])

    r = s.delete(f"{API}/categories/{custom}", headers=auth["headers"])
    assert r.status_code == 200 and r.json()["deleted"] is True

    listing = s.get(f"{API}/categories", headers=auth["headers"]).json()["categories"]
    assert custom not in listing

    r = s.delete(f"{API}/categories/Whisky", headers=auth["headers"])
    assert r.status_code == 400  # presets can't be deleted

    r = s.delete(f"{API}/categories/TEST_Nonexistent_Category", headers=auth["headers"])
    assert r.status_code == 404


# ---- products ----
@pytest.fixture(scope="module")
def product(s, auth):
    payload = {
        "category": "Whisky",
        "brand_name": f"TEST_Brand_{random.randint(1000,9999)}",
        "size": "750ml",
        "cost_price": 500.0,
        "selling_price": 800.0,
        "current_stock": 10,
        "min_stock": 2,
    }
    r = s.post(f"{API}/products", json=payload, headers=auth["headers"])
    assert r.status_code == 200, r.text
    p = r.json()
    assert p["brand_name"] == payload["brand_name"]
    assert p["current_stock"] == 10
    yield p
    s.delete(f"{API}/products/{p['id']}", headers=auth["headers"])


def test_product_list_and_filter(s, auth, product):
    r = s.get(f"{API}/products", headers=auth["headers"])
    assert r.status_code == 200
    ids = [p["id"] for p in r.json()]
    assert product["id"] in ids

    r2 = s.get(f"{API}/products?category=Whisky", headers=auth["headers"])
    assert product["id"] in [p["id"] for p in r2.json()]


def test_product_update(s, auth, product):
    payload = {
        "category": "Whisky",
        "brand_name": product["brand_name"],
        "size": "750ml",
        "cost_price": 500.0,
        "selling_price": 850.0,
        "current_stock": 10,
        "min_stock": 2,
    }
    r = s.put(f"{API}/products/{product['id']}", json=payload, headers=auth["headers"])
    assert r.status_code == 200
    assert r.json()["selling_price"] == 850.0


def test_get_product_by_id(s, auth, product):
    r = s.get(f"{API}/products/{product['id']}", headers=auth["headers"])
    assert r.status_code == 200
    assert r.json()["id"] == product["id"]


def test_get_product_by_id_404_for_missing(s, auth):
    r = s.get(f"{API}/products/does-not-exist", headers=auth["headers"])
    assert r.status_code == 404


def test_product_duplicate_brand_size_rejected(s, auth, product):
    payload = {
        "category": product["category"],
        "brand_name": product["brand_name"],
        "size": product["size"].upper(),  # case-insensitive match
        "cost_price": 1.0,
        "selling_price": 2.0,
        "current_stock": 0,
        "min_stock": 0,
    }
    r = s.post(f"{API}/products", json=payload, headers=auth["headers"])
    assert r.status_code == 400

    # editing the product itself to its own values must NOT trip the check
    same_payload = {
        "category": product["category"],
        "brand_name": product["brand_name"],
        "size": product["size"],
        "cost_price": product["cost_price"],
        "selling_price": product["selling_price"],
        "current_stock": product["current_stock"],
        "min_stock": product["min_stock"],
    }
    r2 = s.put(f"{API}/products/{product['id']}", json=same_payload, headers=auth["headers"])
    assert r2.status_code == 200


# ---- sales ----
def test_sale_success_decrements_stock_and_profit(s, auth, product):
    before = s.get(f"{API}/products", headers=auth["headers"]).json()
    p_before = next(p for p in before if p["id"] == product["id"])
    stock_before = p_before["current_stock"]

    r = s.post(f"{API}/sales", json={"product_id": product["id"], "quantity": 2}, headers=auth["headers"])
    assert r.status_code == 200, r.text
    sale = r.json()
    assert sale["quantity"] == 2
    # profit = 2 * (selling - cost) = 2 * (850 - 500) = 700
    assert sale["profit"] == pytest.approx(2 * (p_before["selling_price"] - p_before["cost_price"]))
    assert sale["total_revenue"] == pytest.approx(2 * p_before["selling_price"])

    after = s.get(f"{API}/products", headers=auth["headers"]).json()
    p_after = next(p for p in after if p["id"] == product["id"])
    assert p_after["current_stock"] == stock_before - 2


def test_sale_rejects_over_stock(s, auth, product):
    r = s.post(
        f"{API}/sales",
        json={"product_id": product["id"], "quantity": 99999},
        headers=auth["headers"],
    )
    assert r.status_code == 400


def _fresh_product(s, auth, current_stock=10):
    payload = {
        "category": "Whisky",
        "brand_name": f"TEST_Edit_{random.randint(1000, 9999)}",
        "size": "750ml",
        "cost_price": 400.0,
        "selling_price": 700.0,
        "current_stock": current_stock,
        "min_stock": 2,
    }
    r = s.post(f"{API}/products", json=payload, headers=auth["headers"])
    assert r.status_code == 200, r.text
    return r.json()


def test_sale_concurrent_requests_never_oversell(s, auth):
    payload = {
        "category": "Whisky",
        "brand_name": f"TEST_Race_{random.randint(1000, 9999)}",
        "size": "750ml",
        "cost_price": 100.0,
        "selling_price": 200.0,
        "current_stock": 5,
        "min_stock": 0,
    }
    r = s.post(f"{API}/products", json=payload, headers=auth["headers"])
    assert r.status_code == 200
    prod = r.json()

    def try_sell(_):
        return requests.post(
            f"{API}/sales",
            json={"product_id": prod["id"], "quantity": 1},
            headers=auth["headers"],
            timeout=20,
        )

    with ThreadPoolExecutor(max_workers=10) as ex:
        results = list(ex.map(try_sell, range(10)))

    successes = [r for r in results if r.status_code == 200]
    failures = [r for r in results if r.status_code == 400]
    assert len(successes) == 5, "atomic conditional update must cap successful sales at available stock"
    assert len(failures) == 5

    final = s.get(f"{API}/products", headers=auth["headers"]).json()
    p_final = next(p for p in final if p["id"] == prod["id"])
    assert p_final["current_stock"] == 0  # never negative, never over-decremented


def test_sale_edit_adjusts_stock_and_profit(s, auth):
    prod = _fresh_product(s, auth, current_stock=10)
    r = s.post(f"{API}/sales", json={"product_id": prod["id"], "quantity": 3}, headers=auth["headers"])
    assert r.status_code == 200
    sale = r.json()

    r = s.put(f"{API}/sales/{sale['id']}", json={"quantity": 5}, headers=auth["headers"])
    assert r.status_code == 200, r.text
    updated = r.json()
    assert updated["quantity"] == 5
    assert updated["total_revenue"] == pytest.approx(5 * prod["selling_price"])
    assert updated["profit"] == pytest.approx(5 * (prod["selling_price"] - prod["cost_price"]))

    after = s.get(f"{API}/products", headers=auth["headers"]).json()
    p_after = next(p for p in after if p["id"] == prod["id"])
    # stock started at 10, sold 3 -> 7, then edited to sell 5 total -> 5
    assert p_after["current_stock"] == 5


def test_sale_edit_rejects_over_allocation(s, auth):
    prod = _fresh_product(s, auth, current_stock=4)
    r = s.post(f"{API}/sales", json={"product_id": prod["id"], "quantity": 2}, headers=auth["headers"])
    assert r.status_code == 200
    sale = r.json()

    # only 2 remain in stock (4 - 2 sold); editing to 10 would need 8 more than available
    r = s.put(f"{API}/sales/{sale['id']}", json={"quantity": 10}, headers=auth["headers"])
    assert r.status_code == 400


def test_sale_cancel_restores_stock(s, auth):
    prod = _fresh_product(s, auth, current_stock=8)
    r = s.post(f"{API}/sales", json={"product_id": prod["id"], "quantity": 3}, headers=auth["headers"])
    assert r.status_code == 200
    sale = r.json()

    after_sale = s.get(f"{API}/products", headers=auth["headers"]).json()
    assert next(p for p in after_sale if p["id"] == prod["id"])["current_stock"] == 5

    r = s.delete(f"{API}/sales/{sale['id']}", headers=auth["headers"])
    assert r.status_code == 200 and r.json()["cancelled"] is True

    after_cancel = s.get(f"{API}/products", headers=auth["headers"]).json()
    assert next(p for p in after_cancel if p["id"] == prod["id"])["current_stock"] == 8

    r = s.get(f"{API}/sales/{sale['id']}", headers=auth["headers"])
    assert r.status_code == 404


# ---- stock entries ----
def test_stock_entry_computes_closing(s, auth, product):
    before = s.get(f"{API}/products", headers=auth["headers"]).json()
    p_before = next(p for p in before if p["id"] == product["id"])
    opening = p_before["current_stock"]

    r = s.post(
        f"{API}/stock-entries",
        json={"product_id": product["id"], "stock_added": 5, "sold_quantity": 1, "damaged_quantity": 0},
        headers=auth["headers"],
    )
    assert r.status_code == 200, r.text
    entry = r.json()
    assert entry["opening_stock"] == opening
    assert entry["closing_stock"] == opening + 5 - 1

    after = s.get(f"{API}/products", headers=auth["headers"]).json()
    p_after = next(p for p in after if p["id"] == product["id"])
    assert p_after["current_stock"] == opening + 5 - 1


def test_stock_entry_rejects_negative_closing(s, auth, product):
    r = s.post(
        f"{API}/stock-entries",
        json={"product_id": product["id"], "stock_added": 0, "sold_quantity": 999, "damaged_quantity": 0},
        headers=auth["headers"],
    )
    assert r.status_code == 400


# ---- dashboard + reports ----
def test_dashboard(s, auth):
    r = s.get(f"{API}/dashboard", headers=auth["headers"])
    assert r.status_code == 200
    d = r.json()
    for k in [
        "shop_name", "today_revenue", "today_profit", "month_revenue",
        "month_profit", "product_count", "top_sellers", "recent_sales", "low_stock",
    ]:
        assert k in d
    assert isinstance(d["top_sellers"], list)


def test_daily_report(s, auth):
    r = s.get(f"{API}/reports/daily", headers=auth["headers"])
    assert r.status_code == 200
    d = r.json()
    for k in ["date", "total_revenue", "total_profit", "total_bottles", "brands"]:
        assert k in d


def test_monthly_report(s, auth):
    r = s.get(f"{API}/reports/monthly", headers=auth["headers"])
    assert r.status_code == 200
    d = r.json()
    for k in ["month", "total_revenue", "total_profit", "top_brands", "categories",
              "remaining_stock_units", "remaining_stock_value", "total_expenses",
              "net_profit", "expenses_by_category"]:
        assert k in d
    assert len(d["top_brands"]) <= 5


# ---- expenses ----
def test_expense_crud_and_net_profit(s, auth):
    before = s.get(f"{API}/reports/monthly", headers=auth["headers"]).json()

    r = s.post(
        f"{API}/expenses",
        json={"category": "Electricity", "amount": 500.0, "note": "TEST expense"},
        headers=auth["headers"],
    )
    assert r.status_code == 200, r.text
    expense = r.json()
    assert expense["amount"] == 500.0

    listed = s.get(f"{API}/expenses", headers=auth["headers"]).json()
    assert expense["id"] in [e["id"] for e in listed]

    after = s.get(f"{API}/reports/monthly", headers=auth["headers"]).json()
    assert after["total_expenses"] == pytest.approx(before["total_expenses"] + 500.0)
    assert after["net_profit"] == pytest.approx(after["total_profit"] - after["total_expenses"])
    assert "Electricity" in [c["category"] for c in after["expenses_by_category"]]

    dash = s.get(f"{API}/dashboard", headers=auth["headers"]).json()
    assert "month_expenses" in dash and "month_net_profit" in dash

    r = s.delete(f"{API}/expenses/{expense['id']}", headers=auth["headers"])
    assert r.status_code == 200 and r.json()["deleted"] is True

    listed_after = s.get(f"{API}/expenses", headers=auth["headers"]).json()
    assert expense["id"] not in [e["id"] for e in listed_after]


# ---- delete + verify ----
def test_product_soft_delete(s, auth):
    # create a fresh product
    payload = {
        "category": "Beer",
        "brand_name": f"TEST_Del_{random.randint(1000,9999)}",
        "size": "650ml",
        "cost_price": 100.0,
        "selling_price": 150.0,
        "current_stock": 3,
        "min_stock": 1,
    }
    r = s.post(f"{API}/products", json=payload, headers=auth["headers"])
    assert r.status_code == 200
    pid = r.json()["id"]

    r = s.delete(f"{API}/products/{pid}", headers=auth["headers"])
    assert r.status_code == 200 and r.json().get("deleted") is True

    listing = s.get(f"{API}/products", headers=auth["headers"]).json()
    assert pid not in [p["id"] for p in listing]

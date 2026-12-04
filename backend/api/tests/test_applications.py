"""Applications: the admins book an interview with each vendor and rider who
applies, agree a commission rate with them, and that rate is what checkout
and rider pay use from then on."""

from conftest import ADDRESS, API, add_product

INTERVIEW = {"interview_at": "2027-01-12T10:30:00+03:00", "interview_place": "Market office, Moi Avenue"}


async def apply_for_stall(seller, plan="boutique"):
    r = await seller.post(f"{API}/seller/applications", json={
        "store_name": f"Shop {seller.id.hex[:6]}", "country": "GH", "support_email": "help@example.com",
        "plan_code": plan, "business": {"legal_name": "Sam Trading Ltd"},
        "phone": "+233 20 555 0101", "id_number": "GHA-123456789"})
    assert r.status_code == 201, r.text
    return r.json()["id"]


async def test_vendor_interview_and_agreed_commission(actor, admin):
    seller = actor("Sam Seller")
    store_id = await apply_for_stall(seller)

    r = await admin.patch(f"{API}/admin/stores/{store_id}", json={**INTERVIEW, "commission_rate": 0.04})
    assert r.status_code == 200, r.text
    s = r.json()
    assert s["status"] == "pending" and s["interview_place"] == "Market office, Moi Avenue"
    assert s["commission_rate"] == 0.04 and s["plan_commission_rate"] == 0.1
    assert s["interview_at"].startswith("2027-01-12T07:30")

    # The applicant sees when and where, and the rate they'll pay.
    me = (await seller.get(f"{API}/seller/me")).json()
    assert me["store"]["interview_place"] == "Market office, Moi Avenue"
    assert me["plan"]["commission_rate"] == 0.04

    # Approving leaves the terms alone.
    r = await admin.patch(f"{API}/admin/stores/{store_id}", json={"status": "active"})
    assert r.json()["commission_rate"] == 0.04
    await seller.patch(f"{API}/seller/me", json={"pickup": {"lat": 5.6037, "lng": -0.1870, "label": "Osu shop"}})
    vid = (await add_product(seller, price=2500))["variants"][0]["id"]

    buyer = actor("Ama Buyer")
    await buyer.post(f"{API}/cart/items", json={"variant_id": vid, "quantity": 2})
    r = await buyer.post(f"{API}/checkout", json={"shipping_address": ADDRESS, "payment_method": "cod"})
    assert r.status_code == 201, r.text
    so = (await seller.get(f"{API}/seller/orders")).json()["items"][0]
    assert so["commission_cents"] == 200  # 4% of 5000, not the plan's 10%

    # Clearing the rate puts the store back on its plan.
    r = await admin.patch(f"{API}/admin/stores/{store_id}", json={"commission_rate": None})
    assert r.json()["commission_rate"] is None and r.json()["interview_place"] == "Market office, Moi Avenue"
    assert (await seller.get(f"{API}/seller/me")).json()["plan"]["commission_rate"] == 0.1


async def test_rider_interview_and_agreed_commission(actor, admin):
    rider = actor("Kofi Rider")
    r = await rider.post(f"{API}/rider/applications", json={
        "full_name": "Kofi Mensah", "phone": "+233 20 123 4567", "city": "Accra", "vehicle": "motorbike", "id_number": "A1234567"})
    assert r.status_code == 201, r.text

    r = await admin.patch(f"{API}/admin/riders/{rider.id}/terms", json={**INTERVIEW, "commission_rate": 0.5})
    assert r.status_code == 200, r.text
    assert r.json()["status"] == "applicant" and r.json()["commission_rate"] == 0.5
    queue = (await admin.get(f"{API}/admin/rider-applications?page_size=100")).json()["items"]
    mine = next(x for x in queue if x["id"] == str(rider.id))
    assert mine["interview_place"] == "Market office, Moi Avenue"

    me = (await rider.get(f"{API}/rider/me")).json()
    assert me["interview_place"] == "Market office, Moi Avenue" and me["interview_at"]
    assert me["rules"]["commission_rate"] == 0.5

    # Another rider with no agreed rate stays on the default.
    other = actor("Yaw Rider")
    await other.post(f"{API}/rider/applications", json={
        "full_name": "Yaw Boateng", "phone": "+233 20 765 4321", "city": "Accra", "vehicle": "bicycle", "id_number": "B7654321"})
    default = (await admin.get(f"{API}/admin/settings")).json()["rider_commission_rate"]
    assert (await other.get(f"{API}/rider/me")).json()["rules"]["commission_rate"] == default

    # Leaving a field out keeps it.
    r = await admin.patch(f"{API}/admin/riders/{rider.id}/terms", json={"interview_place": "Phone call"})
    assert r.json()["commission_rate"] == 0.5 and r.json()["interview_place"] == "Phone call"


async def test_only_admins_set_terms_and_rates_are_checked(actor, admin):
    seller = actor("Sam Seller")
    store_id = await apply_for_stall(seller)
    rider = actor("Kofi Rider")
    await rider.post(f"{API}/rider/applications", json={
        "full_name": "Kofi Mensah", "phone": "+233 20 123 4567", "city": "Accra", "vehicle": "motorbike", "id_number": "A1234567"})

    for who in (seller, rider, actor()):
        assert (await who.patch(f"{API}/admin/stores/{store_id}", json={"commission_rate": 0})).status_code == 403
        assert (await who.patch(f"{API}/admin/riders/{rider.id}/terms", json={"commission_rate": 0})).status_code == 403

    for bad in ({"commission_rate": 1}, {"commission_rate": -0.1}, {"interview_place": "x" * 201},
                {"interview_at": "next tuesday"}, {"owner_id": str(seller.id)}):
        assert (await admin.patch(f"{API}/admin/stores/{store_id}", json=bad)).status_code == 422, bad
    assert (await admin.patch(f"{API}/admin/riders/{rider.id}/terms", json={"commission_rate": 2})).status_code == 422
    r = await admin.patch(f"{API}/admin/riders/00000000-0000-0000-0000-000000000000/terms", json={})
    assert r.status_code == 404


async def test_applications_need_phone_id_and_email(actor, admin, client):
    seller = actor("Sam Seller")
    stall = {"store_name": "Shop X", "country": "GH", "support_email": "help@example.com", "plan_code": "starter",
             "business": {"legal_name": "Sam Trading Ltd"}, "phone": "+233 20 555 0101", "id_number": "GHA-123456789"}
    for missing in ("phone", "id_number"):
        body = {k: v for k, v in stall.items() if k != missing}
        assert (await seller.post(f"{API}/seller/applications", json=body)).status_code == 422, missing
    for bad in ({"id_number": "12"}, {"id_number": "<script>"}, {"phone": "call me"}):
        assert (await seller.post(f"{API}/seller/applications", json={**stall, **bad})).status_code == 422, bad
    r = await seller.post(f"{API}/seller/applications", json=stall)
    assert r.status_code == 201, r.text
    s = (await admin.get(f"{API}/admin/stores/{r.json()['id']}")).json()
    assert s["application"]["contact"] == {"phone": "+233 20 555 0101", "id_number": "GHA-123456789", "email": seller.email}

    rider = actor("Kofi Rider")
    ride = {"full_name": "Kofi Mensah", "phone": "+233 20 123 4567", "city": "Accra", "vehicle": "motorbike"}
    assert (await rider.post(f"{API}/rider/applications", json=ride)).status_code == 422
    r = await rider.post(f"{API}/rider/applications", json={**ride, "id_number": " A1234567 "})
    assert r.status_code == 201, r.text
    assert "id_number" not in r.json()  # not echoed back outside the admin console
    queue = (await admin.get(f"{API}/admin/rider-applications?page_size=100")).json()["items"]
    mine = next(x for x in queue if x["id"] == str(rider.id))
    assert mine["id_number"] == "A1234567" and mine["phone"] == "+233 20 123 4567" and mine["email"] == rider.email

    # The public store pages never show an applicant's contact details.
    await admin.patch(f"{API}/admin/stores/{s['id']}", json={"status": "active"})
    page = (await client.get(f"{API}/stores/{s['slug']}")).text
    assert "GHA-123456789" not in page and "555 0101" not in page

"""Road routing: putting a run in order, ETAs, and what happens when the
router is slow, wrong or gone."""

import httpx
import pytest

from app import routing
from app.geo import haversine_km
from conftest import API, hire_rider
from test_payments_runs import buy, settings_reset, shop_at, spot, store_order_of  # noqa: F401


# ---------------------------------------------------------------------------
# A fake OSRM: streets on a grid, so every trip goes along then across.
# ---------------------------------------------------------------------------


def _pts(path: str) -> list[tuple[float, float]]:
    coords = path.rsplit("/", 1)[1]
    return [(float(c.split(",")[1]), float(c.split(",")[0])) for c in coords.split(";")]


def _grid_m(a, b) -> float:
    return (haversine_km(a[0], a[1], b[0], a[1]) + haversine_km(b[0], a[1], b[0], b[1])) * 1000


class FakeOSRM:
    """Answers /table and /route like OSRM does, at 10 m/s on grid streets."""

    def __init__(self):
        self.calls: list[str] = []
        self.down = False

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.calls.append(request.url.path)
        if self.down:
            raise httpx.ConnectError("router down", request=request)
        pts = _pts(request.url.path)
        if "/table/" in request.url.path:
            dist = [[_grid_m(a, b) for b in pts] for a in pts]
            return httpx.Response(200, json={"code": "Ok", "distances": dist,
                                             "durations": [[d / 10 for d in row] for row in dist]})
        line, legs = [], []
        for a, b in zip(pts, pts[1:], strict=False):
            line += [[a[1], a[0]], [a[1], b[0]]]
            d = _grid_m(a, b)
            legs.append({"distance": d, "duration": d / 10})
        line.append([pts[-1][1], pts[-1][0]])
        return httpx.Response(200, json={"code": "Ok", "routes": [{"legs": legs, "geometry": {"type": "LineString", "coordinates": line}}]})


@pytest.fixture
def fake_router(monkeypatch):
    fake = FakeOSRM()
    osrm = routing.OSRM("http://osrm.test", transport=httpx.MockTransport(fake))
    monkeypatch.setattr(routing, "get_router", lambda settings: osrm)
    return fake


# ---------------------------------------------------------------------------
# Ordering on its own
# ---------------------------------------------------------------------------


def test_best_order_takes_the_short_way_but_never_drops_before_collecting():
    # On a line: 0 is the rider at km 0, shop 1 at km 1, drop 2 at km 9, drop 3 at km 2.
    at = [0, 1, 9, 2]
    cost = [[abs(a - b) for b in at] for a in at]
    needs = {2: {1}, 3: {1}}
    assert routing.best_order(cost, 0, [1, 2, 3], needs) == [1, 3, 2]
    # The drop-off at km 0.5 is closer than the shop, but its parcel is still there.
    at = [0, 2, 0.5]
    cost = [[abs(a - b) for b in at] for a in at]
    assert routing.best_order(cost, 0, [1, 2], {2: {1}}) == [1, 2]


def test_best_order_finds_better_than_the_nearest_stop_first():
    # Nearest first goes 1, 2, then all the way back for 3. Going 3, 1, 2 is shorter.
    at = [0, 1, 10, -2]
    cost = [[abs(a - b) for b in at] for a in at]
    order = routing.best_order(cost, 0, [1, 2, 3], {})
    total = sum(cost[a][b] for a, b in zip([0] + order, order, strict=False))
    assert order == [3, 1, 2] and total == 14


def test_ties_keep_the_order_the_orders_came_in():
    cost = [[0, 1, 1], [1, 0, 0], [1, 0, 0]]
    assert routing.best_order(cost, 0, [1, 2], {}) == [1, 2]
    assert routing.best_order(cost, 0, [2, 1], {}) == [2, 1]


def test_straight_fallback_and_thinning():
    way = routing.straight([(0.0, 0.0), (0.0, 0.01)], "bicycle")
    assert not way.routed and way.path == [(0.0, 0.0), (0.0, 0.01)]
    assert way.legs[0].distance_m == pytest.approx(1.11 * 1.3 * 1000, rel=0.01)
    assert way.legs[0].duration_s == pytest.approx(way.legs[0].distance_m / (15 / 3.6))
    long = [(i * 1e-5, 0.0) for i in range(10_001)]
    thin = routing.thin(long, 4000)
    assert len(thin) <= 4000 and thin[0] == long[0] and thin[-1] == long[-1]


# ---------------------------------------------------------------------------
# The client
# ---------------------------------------------------------------------------


async def test_router_answers_are_checked_cached_and_a_dead_router_is_left_alone():
    fake = FakeOSRM()
    osrm = routing.OSRM("http://osrm.test", transport=httpx.MockTransport(fake))
    pts = [(-1.29, 36.82), (-1.28, 36.83)]
    got = await osrm.route(pts)
    assert got is not None and len(got[1]) == 3
    await osrm.route(pts)
    assert len(fake.calls) == 1  # cached

    fake.down = True
    assert await osrm.route([(-1.29, 36.82), (-1.27, 36.84)]) is None
    calls = len(fake.calls)
    # Backing off: no new request goes out for a while, and the fallback is instant.
    assert await osrm.table([(-1.29, 36.82), (-1.27, 36.84), (-1.26, 36.85)]) is None
    assert len(fake.calls) == calls
    way = await routing.road(osrm, [(-1.29, 36.82), (-1.27, 36.84)], "motorbike")
    assert not way.routed and len(way.path) == 2

    # Nonsense from the router is ignored, not drawn.
    bad = routing.OSRM("http://osrm.test", transport=httpx.MockTransport(lambda r: httpx.Response(
        200, json={"code": "Ok", "routes": [{"legs": [{"distance": 1, "duration": 1}], "geometry": {"coordinates": [[999, 1], [1, 1]]}}]})))
    assert await bad.route(pts) is None
    worse = routing.OSRM("http://osrm.test", transport=httpx.MockTransport(lambda r: httpx.Response(200, content=b"<html>")))
    assert await worse.table(pts + [(-1.0, 36.0)]) is None
    nope = routing.OSRM("http://osrm.test", transport=httpx.MockTransport(lambda r: httpx.Response(400, json={"code": "NoRoute"})))
    assert await nope.route(pts) is None


async def test_plan_puts_the_close_drop_first_and_adds_up_the_etas():
    fake = FakeOSRM()
    osrm = routing.OSRM("http://osrm.test", transport=httpx.MockTransport(fake))
    a, b = "a" * 8, "b" * 8
    stops = [
        {"kind": "pickup", "lat": -1.290, "lng": 36.820, "label": "Stall", "delivery_ids": [a, b]},
        {"kind": "dropoff", "lat": -1.290, "lng": 36.880, "label": "Far", "delivery_ids": [a]},
        {"kind": "dropoff", "lat": -1.290, "lng": 36.830, "label": "Near", "delivery_ids": [b]},
    ]
    plan = await routing.plan_run(osrm, (-1.291, 36.819), stops, "motorbike", stop_seconds=120)
    assert [w["label"] for w in plan["route"]] == [None, "Stall", "Near", "Far"]
    assert plan["routed"] is True and len(plan["path"]) > 4
    legs = [w["leg_duration_s"] for w in plan["route"][1:]]
    etas = [w["eta_s"] for w in plan["route"][1:]]
    assert etas[0] == legs[0] and etas[1] == legs[0] + 120 + legs[1] and etas[2] == etas[1] + 120 + legs[2]
    assert plan["duration_s"] == etas[2]
    assert plan["distance_m"] == sum(w["leg_distance_m"] for w in plan["route"][1:])

    # A cyclist rides the same roads at their own pace.
    slow = await routing.plan_run(osrm, (-1.291, 36.819), stops, "bicycle", stop_seconds=0)
    first = slow["route"][1]
    assert first["leg_duration_s"] == pytest.approx(first["leg_distance_m"] / (15 / 3.6), abs=1)

    # No position yet: still ordered and drawn, but no ETAs.
    blind = await routing.plan_run(osrm, None, stops, "motorbike")
    assert [w["label"] for w in blind["route"]] == ["Stall", "Near", "Far"]
    assert all(w["eta_s"] is None for w in blind["route"]) and blind["duration_s"] is None

    # Router gone: same order from straight lines, straight legs on the map.
    fake.down = True
    osrm2 = routing.OSRM("http://osrm.test", transport=httpx.MockTransport(fake))
    off = await routing.plan_run(osrm2, (-1.291, 36.819), stops, "motorbike")
    assert [w["label"] for w in off["route"]] == [None, "Stall", "Near", "Far"]
    assert off["routed"] is False and len(off["path"]) == 4
    assert all(isinstance(w["eta_s"], int) for w in off["route"])


# ---------------------------------------------------------------------------
# Through the API
# ---------------------------------------------------------------------------


async def test_the_run_is_routed_by_road_and_reroutes_from_the_phone(actor, admin, db, fake_router, settings_reset):
    s1, v1 = await shop_at(actor, admin, spot(20))
    s2, v2 = await shop_at(actor, admin, spot(20, 0, 0.5))
    rider = await hire_rider(actor, admin, **spot(20, 0, -0.5))
    far = await buy(actor(), v1, spot(20, 0, 6))  # ordered first, 6 km east
    near = await buy(actor(), v2, spot(20, 0, 1))  # ordered later, 1 km east
    for o in (far, near):
        r = await rider.post(f"{API}/rider/open-jobs/{await store_order_of(db, o['order_id'])}/claim")
        assert r.status_code == 200, r.text

    run = (await rider.get(f"{API}/rider/run")).json()
    assert run["routed"] is True
    kinds = [w["kind"] for w in run["route"]]
    assert kinds == ["rider", "pickup", "pickup", "dropoff", "dropoff"]
    # The near drop-off comes first, and the stop list follows the route.
    assert [s["order_number"] for s in run["stops"]] == [near["order_number"], far["order_number"]]
    assert run["route"][3]["delivery_ids"] == [run["stops"][0]["id"]]
    etas = [w["eta_s"] for w in run["route"]]
    assert etas == sorted(etas) and etas[0] == 0 and run["duration_s"] == etas[-1]
    assert run["distance_m"] > 4000 and len(run["path"]) > len(run["route"])
    assert all(set(p) == {"lat", "lng"} for p in run["path"])

    # The phone's own fix wins over the last one sent, so a rider who took
    # another road gets a new line straight away.
    moved = spot(20, 1.5, 0)
    r = await rider.get(f"{API}/rider/run", params=moved)
    assert r.status_code == 200
    again = r.json()
    assert again["route"][0]["lat"] == pytest.approx(moved["lat"]) and again["path"][0]["lat"] == pytest.approx(moved["lat"], abs=1e-5)
    assert (await rider.get(f"{API}/rider/run", params={"lat": 91, "lng": 0})).status_code == 422

    # The router goes down: the run still loads, in a sensible order, with straight legs.
    fake_router.down = True
    routing_off = await rider.get(f"{API}/rider/run", params=spot(20, 0.2, 0))
    assert routing_off.status_code == 200
    off = routing_off.json()
    assert off["routed"] is False and len(off["path"]) == len(off["route"])
    assert [s["order_number"] for s in off["stops"]] == [near["order_number"], far["order_number"]]


async def test_buyer_eta_is_by_road(actor, admin, db, fake_router, settings_reset):
    seller, vid = await shop_at(actor, admin, spot(21))
    rider = await hire_rider(actor, admin, **spot(21, 0, -1))
    buyer = actor("Wanjiru Buyer")
    order = await buy(buyer, vid, spot(21, 3, 0))
    so = await store_order_of(db, order["order_id"])
    assert (await rider.post(f"{API}/rider/open-jobs/{so}/claim")).status_code == 200
    t = (await buyer.get(f"{API}/orders/{order['order_id']}/tracking")).json()
    # 1 km west to the shop then 3 km north on grid streets at 10 m/s, plus 3 minutes at the shop.
    road_s = (1.0 + 3.0) * 1000 / 10 + 180
    assert t["eta_minutes"] == pytest.approx(road_s / 60, abs=1.5)
    assert any("/route/" in c for c in fake_router.calls)


def test_router_url_must_be_http():
    from app.config import Settings

    with pytest.raises(ValueError):
        Settings(database_url="postgres://x", routing_url="file:///etc/passwd", environment="test")
    assert Settings(database_url="postgres://x", routing_url="http://osrm:5000/", environment="test").routing_url == "http://osrm:5000"
    assert Settings(database_url="postgres://x", routing_url="", environment="test").routing_url == "https://router.project-osrm.org"
    assert Settings(database_url="postgres://x", routing_url="off", environment="test").routing_url == ""

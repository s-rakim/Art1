"""Road routing for riders.

Talks to an OSRM server (ROUTING_URL): /table gives the drive time between
every pair of stops, which is how a run gets put in a sensible order, and
/route gives the line along the roads plus the distance and time of each leg.

Every call is allowed to fail. When the router is off, slow or down, legs fall
back to straight lines times a road factor (see geo.py) and the map joins the
stops with straight legs, so riders still see where to go. Answers are cached
for a few minutes, and a router that just failed is left alone for a short
while so a dead router never holds up the API.
"""

from __future__ import annotations

import logging
import math
import time
from collections import OrderedDict
from dataclasses import dataclass
from typing import Any

import httpx

from .geo import ROAD_FACTOR, SPEED_KMH, haversine_km

log = logging.getLogger(__name__)

Pt = tuple[float, float]  # (lat, lng)

# The public OSRM server answers up to 100 points; a run is never near that.
MAX_POINTS = 25
# A long run on full geometry can be a few thousand points; thin it past this.
MAX_PATH_POINTS = 4000
CACHE_SECONDS = 600
CACHE_SIZE = 1024
BACKOFF_SECONDS = 30
# OSRM's times are for a car. Walkers and cyclists get road distance at their own pace.
OWN_PACE = {"on_foot", "bicycle"}


@dataclass
class Leg:
    distance_m: float
    duration_s: float


@dataclass
class Route:
    legs: list[Leg]
    path: list[Pt]
    routed: bool


def _num(v: Any) -> bool:
    return isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v)


def _lnglat_ok(p: Any) -> bool:
    return isinstance(p, list) and len(p) >= 2 and _num(p[0]) and _num(p[1]) and abs(p[0]) <= 180 and abs(p[1]) <= 90


def _speed_ms(vehicle: str) -> float:
    return SPEED_KMH.get(vehicle, 20) / 3.6


def pace(distance_m: float, router_s: float | None, vehicle: str) -> float:
    """Seconds for a leg: the router's time for motor vehicles, the rider's
    own speed over the road distance for walkers and cyclists."""
    if router_s is None or vehicle in OWN_PACE:
        return distance_m / _speed_ms(vehicle)
    return router_s


def straight(pts: list[Pt], vehicle: str) -> Route:
    """The fallback: straight legs, stretched by the usual road factor."""
    legs = []
    for a, b in zip(pts, pts[1:], strict=False):
        d = haversine_km(*a, *b) * ROAD_FACTOR * 1000
        legs.append(Leg(d, d / _speed_ms(vehicle)))
    return Route(legs=legs, path=list(pts), routed=False)


def thin(path: list[Pt], limit: int = MAX_PATH_POINTS) -> list[Pt]:
    if len(path) <= limit:
        return path
    step = math.ceil(len(path) / (limit - 1))
    out = path[::step]
    if out[-1] != path[-1]:
        out.append(path[-1])
    return out


class OSRM:
    """A small OSRM client with a cache and a back-off."""

    def __init__(self, base_url: str, profile: str = "driving", timeout: float = 4.0,
                 transport: httpx.AsyncBaseTransport | None = None):
        self.base_url = base_url.rstrip("/")
        self.profile = profile
        self._client = httpx.AsyncClient(
            timeout=httpx.Timeout(timeout, connect=min(timeout, 2.0)),
            transport=transport,
            headers={"User-Agent": "bazaar-api/1.0"},
            follow_redirects=False,
        )
        self._cache: OrderedDict[tuple, tuple[float, dict]] = OrderedDict()
        self._down_until = 0.0

    @property
    def enabled(self) -> bool:
        return bool(self.base_url)

    async def close(self) -> None:
        await self._client.aclose()

    async def _get(self, service: str, pts: list[Pt], params: dict) -> dict | None:
        if not self.enabled or not 2 <= len(pts) <= MAX_POINTS:
            return None
        key = (service, tuple((round(a, 5), round(b, 5)) for a, b in pts), tuple(sorted(params.items())))
        now = time.monotonic()
        hit = self._cache.get(key)
        if hit and hit[0] > now:
            self._cache.move_to_end(key)
            return hit[1]
        if now < self._down_until:
            return None
        coords = ";".join(f"{lng:.6f},{lat:.6f}" for lat, lng in pts)
        url = f"{self.base_url}/{service}/v1/{self.profile}/{coords}"
        try:
            resp = await self._client.get(url, params=params)
            body = resp.json() if resp.status_code < 500 and resp.status_code != 429 else None
        except (httpx.HTTPError, ValueError) as exc:
            log.warning("router unavailable: %s", exc.__class__.__name__)
            self._down_until = now + BACKOFF_SECONDS
            return None
        if body is None:
            log.warning("router answered %s", resp.status_code)
            self._down_until = now + BACKOFF_SECONDS
            return None
        if not isinstance(body, dict) or body.get("code") != "Ok":
            # NoRoute, NoSegment and friends: a real answer, just not a useful one.
            return None
        self._cache[key] = (now + CACHE_SECONDS, body)
        while len(self._cache) > CACHE_SIZE:
            self._cache.popitem(last=False)
        return body

    async def table(self, pts: list[Pt]) -> tuple[list[list[float | None]], list[list[float | None]]] | None:
        """Drive times (s) and distances (m) between every pair of points.
        Cells the router can't connect come back as None."""
        body = await self._get("table", pts, {"annotations": "duration,distance"})
        if body is None:
            return None
        n = len(pts)

        def grid(name: str) -> list[list[float | None]] | None:
            rows = body.get(name)
            if not isinstance(rows, list) or len(rows) != n:
                return None
            out = []
            for row in rows:
                if not isinstance(row, list) or len(row) != n:
                    return None
                out.append([float(v) if _num(v) and v >= 0 else None for v in row])
            return out

        dur, dist = grid("durations"), grid("distances")
        return (dur, dist) if dur is not None and dist is not None else None

    async def route(self, pts: list[Pt]) -> tuple[list[tuple[float, float]], list[Pt]] | None:
        """(distance m, duration s) per leg and the road line through pts in order."""
        body = await self._get("route", pts, {"overview": "full", "geometries": "geojson", "steps": "false"})
        if body is None:
            return None
        routes = body.get("routes")
        if not isinstance(routes, list) or not routes or not isinstance(routes[0], dict):
            return None
        r = routes[0]
        legs = r.get("legs")
        line = (r.get("geometry") or {}).get("coordinates") if isinstance(r.get("geometry"), dict) else None
        if not isinstance(legs, list) or len(legs) != len(pts) - 1:
            return None
        if not isinstance(line, list) or len(line) < 2 or len(line) > 200_000 or not all(_lnglat_ok(p) for p in line):
            return None
        out = []
        for leg in legs:
            if not isinstance(leg, dict) or not _num(leg.get("distance")) or not _num(leg.get("duration")):
                return None
            out.append((float(leg["distance"]), float(leg["duration"])))
        return out, thin([(float(p[1]), float(p[0])) for p in line])


async def road(osrm: OSRM | None, pts: list[Pt], vehicle: str) -> Route:
    """The way through pts in this order, by road when the router answers."""
    got = await osrm.route(pts) if osrm and len(pts) >= 2 else None
    if got is None:
        return straight(pts, vehicle)
    legs, path = got
    return Route(legs=[Leg(d, pace(d, s, vehicle)) for d, s in legs], path=path, routed=True)


# ---------------------------------------------------------------------------
# Putting a run in order
# ---------------------------------------------------------------------------


def _feasible(seq: list[int], needs: dict[int, set[int]]) -> bool:
    seen: set[int] = set()
    for i in seq:
        if not needs.get(i, set()) <= seen:
            return False
        seen.add(i)
    return True


def _cost(cost: list[list[float]], start: int, seq: list[int]) -> float:
    total, prev = 0.0, start
    for i in seq:
        total += cost[prev][i]
        prev = i
    return total


def best_order(cost: list[list[float]], start: int, todo: list[int], needs: dict[int, set[int]]) -> list[int]:
    """The cheapest way to visit every point in todo once, starting at start
    and not ending anywhere in particular, never visiting a point before the
    points it needs (a drop-off before the shop its parcel comes from).

    Nearest feasible neighbour first, then moves and reversals that keep the
    order valid and make it cheaper, until none do. Runs are a handful of
    stops, so this lands on the best order or very close to it. Ties keep the
    order todo came in, which is oldest order first."""
    left = list(todo)
    seq: list[int] = []
    seen: set[int] = set()
    cur = start
    while left:
        ok = [i for i in left if needs.get(i, set()) <= seen] or left
        nxt = min(ok, key=lambda i: (cost[cur][i], left.index(i)))
        seq.append(nxt)
        seen.add(nxt)
        left.remove(nxt)
        cur = nxt
    if not _feasible(seq, needs):
        return seq

    best = _cost(cost, start, seq)
    n = len(seq)
    for _ in range(50):
        improved = False
        for i in range(n):
            for j in range(n):
                if i == j:
                    continue
                cand = seq[:]
                cand.insert(j, cand.pop(i))
                c = _cost(cost, start, cand)
                if c < best - 1e-6 and _feasible(cand, needs):
                    seq, best, improved = cand, c, True
        for i in range(n - 1):
            for j in range(i + 1, n):
                cand = seq[:i] + seq[i:j + 1][::-1] + seq[j + 1:]
                c = _cost(cost, start, cand)
                if c < best - 1e-6 and _feasible(cand, needs):
                    seq, best, improved = cand, c, True
        if not improved:
            break
    return seq


def _straight_costs(pts: list[Pt]) -> list[list[float]]:
    return [[haversine_km(*a, *b) for b in pts] for a in pts]


async def plan_run(osrm: OSRM | None, start: Pt | None, stops: list[dict], vehicle: str,
                   stop_seconds: int = 180) -> dict:
    """Orders a run's waypoints and works out the road between them.

    stops are waypoint dicts (kind pickup or dropoff, lat, lng, label,
    delivery_ids). A drop-off is never put before the pickup that shares one
    of its delivery ids. Returns the route (the rider first when start is
    known) with each waypoint's leg and ETA filled in, the line to draw, and
    the totals. ETAs count stop_seconds at every stop before the one in
    question, for parking, handover and payment."""
    if not stops:
        return {"route": [], "path": [], "routed": False, "distance_m": None, "duration_s": None}
    pts = ([start] if start else []) + [(float(w["lat"]), float(w["lng"])) for w in stops]
    off = 1 if start else 0
    pickup_of = {d: off + j for j, w in enumerate(stops) if w["kind"] == "pickup" for d in w["delivery_ids"]}
    needs = {off + i: {pickup_of[d] for d in w["delivery_ids"] if d in pickup_of}
             for i, w in enumerate(stops) if w["kind"] == "dropoff"}
    origin = 0
    todo = list(range(1, len(pts)))

    order = [origin] + todo
    if len(todo) > 1:
        cost = None
        m = await osrm.table(pts) if osrm else None
        if m is not None:
            dur, dist = m
            grid = dist if vehicle in OWN_PACE else dur
            far = _straight_costs(pts)
            # Unconnected pairs (an island, a closed road) cost a lot but stay possible.
            cost = [[grid[a][b] if grid[a][b] is not None else far[a][b] * 1e6 for b in range(len(pts))] for a in range(len(pts))]
        order = [origin] + best_order(cost or _straight_costs(pts), origin, todo, needs)

    ordered = [pts[i] for i in order]
    way = await road(osrm, ordered, vehicle)
    # The router starts the line on the nearest road. Start it where the rider
    # actually is (a compound, a market lane) so the phone doesn't think they've
    # left the route before they've moved.
    if start and way.routed and way.path and way.path[0] != start:
        way.path.insert(0, start)

    route: list[dict] = []
    if start:
        route.append({"kind": "rider", "lat": start[0], "lng": start[1], "label": None, "delivery_ids": [],
                      "leg_distance_m": None, "leg_duration_s": None, "eta_s": 0})
    clock = 0.0
    total_m = total_s = 0.0
    for k, i in enumerate(order):
        if i < off:
            continue
        w = dict(stops[i - off])
        leg = way.legs[k - 1] if k >= 1 else None
        if leg is not None:
            if clock and route and route[-1]["kind"] != "rider":
                clock += stop_seconds
            clock += leg.duration_s
            total_m += leg.distance_m
            total_s += leg.duration_s
        w["leg_distance_m"] = round(leg.distance_m) if leg else None
        w["leg_duration_s"] = round(leg.duration_s) if leg else None
        w["eta_s"] = round(clock) if start and leg else None
        route.append(w)
    return {
        "route": route,
        "path": [{"lat": round(a, 5), "lng": round(b, 5)} for a, b in way.path],
        "routed": way.routed,
        "distance_m": round(total_m) if len(ordered) > 1 else None,
        "duration_s": round(total_s + stop_seconds * max(0, len(stops) - 1)) if start and len(ordered) > 1 else None,
    }


async def eta_seconds(osrm: OSRM | None, pts: list[Pt], vehicle: str, stop_seconds: int = 0) -> int | None:
    """Time to ride through pts in order, adding stop_seconds at each point
    between the first and the last."""
    if len(pts) < 2:
        return None
    way = await road(osrm, pts, vehicle)
    return round(sum(leg.duration_s for leg in way.legs) + stop_seconds * (len(pts) - 2))


# ---------------------------------------------------------------------------
# One client per process
# ---------------------------------------------------------------------------

_osrm: OSRM | None = None


def get_router(settings) -> OSRM | None:
    global _osrm
    if not settings.routing_url:
        return None
    if _osrm is None or _osrm.base_url != settings.routing_url.rstrip("/"):
        _osrm = OSRM(settings.routing_url, settings.routing_profile, settings.routing_timeout_seconds)
    return _osrm


async def close_router() -> None:
    global _osrm
    if _osrm is not None:
        await _osrm.close()
        _osrm = None

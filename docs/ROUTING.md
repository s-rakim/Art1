# Rider routes and road routing

Riders see the way to go along real roads, their stops in the quickest order,
and a distance and arrival time for every stop and for the whole run. This
page covers how that works and how to run your own router.

## What the rider gets

- **Road lines.** The blue line on the rider's map follows the streets, on
  the web app, the phone app and the portal.
- **The quickest order.** Shops to collect from and drop-offs are put in the
  order that takes the least riding time. A drop-off never comes before the
  shop its parcel is collected from. When two orders are just as quick, the
  older order goes first.
- **Distances and ETAs.** Each stop shows something like "Shop in about
  3 min · door in about 13 min · 6.4 km", and the run shows its total. ETAs
  allow three minutes at each stop for parking and the handover
  (`ROUTING_STOP_SECONDS`).
- **Rerouting.** If a rider strays more than about 60 metres off the line,
  the app asks for a new route from where they are. While a run is on, the
  route is also refreshed every minute or so, which keeps the ETAs counting
  down.
- **Buyers' ETAs** on the order tracking page use the same road times.

Walkers and cyclists get road distances at their own pace; the router's times
are for motor vehicles.

## Where it runs

All of it happens in the API, in `GET /api/v1/rider/run`. Phones and browsers
never talk to the router, so there is nothing to set in the web or mobile
app. The API asks an [OSRM](https://project-osrm.org) server for:

- `/table`: riding times between every pair of stops, to choose the order;
- `/route`: the line along the roads and the time of each leg.

Answers are cached for ten minutes. If the router is slow (over four
seconds), down or answering nonsense, the API leaves it alone for thirty
seconds and falls back to straight lines times a road factor of 1.3. The run
still loads, still in a sensible order, and the response says
`"routed": false` so the apps can say the times are estimates.

## Settings

| Setting | Default | What it does |
| --- | --- | --- |
| `ROUTING_URL` | the public OSRM demo | Your router, e.g. `http://osrm:5000`. `off` turns routing off |
| `ROUTING_PROFILE` | `driving` | The profile name in the router's URLs |
| `ROUTING_TIMEOUT_SECONDS` | `4` | How long to wait before falling back |
| `ROUTING_STOP_SECONDS` | `180` | Time counted at each stop |

## The public demo, and why to replace it

Out of the box the API uses `router.project-osrm.org`. It's fine for trying
the site out, but it is a demo: it asks for light use, has no uptime promise,
and every rider's position and the drop-off points pass through it. The API
logs a warning at start-up when it's used in production.

For a real fleet, run your own. It's one more container on the same server.

## Running your own router

On the server, from the repo folder:

```bash
./routing/prepare.sh                  # Kenya; or e.g. ./routing/prepare.sh africa/uganda
```

It downloads the region from Geofabrik (OpenStreetMap, updated daily),
builds the road graph in `routing/data` and prints the lines to put in
`.env`:

```
ROUTING_URL=http://osrm:5000
OSRM_DATA=kenya-latest
COMPOSE_PROFILES=routing
```

Then:

```bash
docker compose up -d osrm
docker compose up -d api
```

Kenya takes roughly ten minutes and 4 GB of memory to build on a 4-core ARM
Ampere box, and the router then uses about 1 GB. The image is published for
both ARM and x86.

Covering more than one country: Geofabrik publishes each country on its own.
Download the ones you need and merge them with `osmium merge` into one file,
or build each and run one router per country.

### Keeping the roads fresh

New roads and one-way changes reach OpenStreetMap all the time. Every few
weeks:

```bash
./routing/prepare.sh
docker compose restart osrm
```

The script builds into a temporary folder and only swaps the files in at
the end, so the running router keeps answering until the restart.

### A fleet on bicycles

`PROFILE=bicycle ./routing/prepare.sh` builds the graph with cycle lanes and
without motorways. Keep `ROUTING_PROFILE=driving`; OSRM ignores the name and
uses whatever graph it loaded.

## When something is wrong

| What you see | Likely cause |
| --- | --- |
| "Road directions are unavailable right now" on the rider's run | The API can't reach `ROUTING_URL`. Check `docker compose logs api` for `router unavailable`, and `docker compose ps osrm` |
| `osrm` keeps restarting | `OSRM_DATA` doesn't match a file in `routing/data`. `ls routing/data` shows the `.osrm` name to use |
| Lines cut across buildings or water | The rider is outside the area you built, or the data is old. Rebuild with the right region |
| A drop-off in a compound shows a short straight piece at the end | Normal: the router stops at the nearest road |
| ETAs look too short in heavy traffic | OSRM doesn't know live traffic. Raise `ROUTING_STOP_SECONDS` to pad each stop |

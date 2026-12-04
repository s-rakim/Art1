#!/usr/bin/env sh
# Builds the road data for the osrm service in compose.yml.
#
#   ./routing/prepare.sh                     # Kenya
#   ./routing/prepare.sh africa/tanzania     # any Geofabrik region
#   PROFILE=bicycle ./routing/prepare.sh     # a fleet on bicycles
#
# Downloads the region from Geofabrik (OpenStreetMap, updated daily), runs
# osrm-extract, -partition and -customize in the same image the service
# uses, and swaps the result into routing/data only once it's all built, so
# a running router keeps working until you restart it. Re-run it every few
# weeks to pick up new roads, then:
#
#   docker compose --profile routing restart osrm
#
# Kenya takes about 10 minutes and 4 GB of memory on a 4-core ARM server.
set -eu

REGION="${1:-africa/kenya}"
PROFILE="${PROFILE:-car}"
IMAGE="${OSRM_IMAGE:-ghcr.io/project-osrm/osrm-backend:v26.9.0-debian}"
NAME="$(basename "$REGION")-latest"
HERE="$(cd "$(dirname "$0")" && pwd)"
DATA="$HERE/data"
WORK="$DATA/.build"

case "$REGION" in
  *[!a-z0-9/-]*) echo "Region should look like africa/kenya" >&2; exit 2 ;;
esac
case "$PROFILE" in
  car|bicycle|foot) ;;
  *) echo "PROFILE is car, bicycle or foot" >&2; exit 2 ;;
esac

rm -rf "$WORK"
mkdir -p "$WORK"
echo "Downloading $REGION from Geofabrik"
curl -fL --retry 3 -o "$WORK/$NAME.osm.pbf" "https://download.geofabrik.de/$REGION-latest.osm.pbf"

run() { docker run --rm -v "$WORK:/data" "$IMAGE" "$@"; }
echo "Building the road graph with the $PROFILE profile"
run osrm-extract -p "/opt/$PROFILE.lua" "/data/$NAME.osm.pbf"
run osrm-partition "/data/$NAME.osrm"
run osrm-customize "/data/$NAME.osrm"

rm -f "$WORK/$NAME.osm.pbf"
find "$DATA" -maxdepth 1 -name "$NAME.osrm*" -exec rm -f {} +
mv "$WORK"/* "$DATA"/
rmdir "$WORK"

echo
echo "Done. In .env set:"
echo "  ROUTING_URL=http://osrm:5000"
echo "  OSRM_DATA=$NAME"
echo "  COMPOSE_PROFILES=routing"
echo "then: docker compose up -d osrm && docker compose up -d api"

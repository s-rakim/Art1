import type { LatLng } from "./types";

/** Straight-line distance in kilometres. */
export function km(a: LatLng, b: LatLng) {
  const rad = Math.PI / 180;
  const dLat = (b.lat - a.lat) * rad;
  const dLng = (b.lng - a.lng) * rad;
  const h = Math.sin(dLat / 2) ** 2 + Math.cos(a.lat * rad) * Math.cos(b.lat * rad) * Math.sin(dLng / 2) ** 2;
  return 12742 * Math.asin(Math.min(1, Math.sqrt(h)));
}

/**
 * Where `p` sits on `path`: the segment it is closest to and how far off it is, in metres.
 * Flat-earth maths around p, which is plenty for a city-sized route.
 */
export function onPath(p: LatLng, path: LatLng[]): { index: number; metres: number } {
  if (path.length < 2) return { index: 0, metres: Infinity };
  const kx = 111320 * Math.cos((p.lat * Math.PI) / 180);
  const ky = 110540;
  let best = { index: 0, metres: Infinity };
  for (let i = 0; i < path.length - 1; i++) {
    const ax = (path[i].lng - p.lng) * kx, ay = (path[i].lat - p.lat) * ky;
    const bx = (path[i + 1].lng - p.lng) * kx, by = (path[i + 1].lat - p.lat) * ky;
    const dx = bx - ax, dy = by - ay;
    const len = dx * dx + dy * dy;
    const t = len ? Math.max(0, Math.min(1, -(ax * dx + ay * dy) / len)) : 0;
    const d = Math.hypot(ax + t * dx, ay + t * dy);
    if (d < best.metres) best = { index: i, metres: d };
  }
  return best;
}

/** How far off the line a rider can be before we work out a new one: GPS wobble plus a street's width. */
export const OFF_ROUTE_M = 60;

/** The part of the line still ahead of the rider, starting where they are. */
export function ahead(p: LatLng, path: LatLng[]): LatLng[] {
  if (path.length < 2) return path;
  const { index, metres } = onPath(p, path);
  if (metres > OFF_ROUTE_M * 3) return [p, ...path];
  return [p, ...path.slice(index + 1)];
}

/** "850 m" or "4.2 km". */
export function distanceLabel(m: number) {
  return m < 950 ? `${Math.max(50, Math.round(m / 50) * 50)} m` : `${(m / 1000).toFixed(m < 9950 ? 1 : 0)} km`;
}

/** "6 min" or "1 h 20 min". */
export function durationLabel(s: number) {
  const min = Math.max(1, Math.round(s / 60));
  return min < 60 ? `${min} min` : `${Math.floor(min / 60)} h${min % 60 ? ` ${min % 60} min` : ""}`;
}

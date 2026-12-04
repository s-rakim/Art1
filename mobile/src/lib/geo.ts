export type Pt = { lat: number; lng: number };

export function distanceKm(a: Pt, b: Pt): number {
  const R = 6371;
  const dLat = ((b.lat - a.lat) * Math.PI) / 180;
  const dLng = ((b.lng - a.lng) * Math.PI) / 180;
  const s = Math.sin(dLat / 2) ** 2 + Math.cos((a.lat * Math.PI) / 180) * Math.cos((b.lat * Math.PI) / 180) * Math.sin(dLng / 2) ** 2;
  return 2 * R * Math.asin(Math.sqrt(s));
}

/**
 * Where p sits on path: the closest segment and how far off it is, in metres.
 * Flat-earth maths around p, which is plenty for a city-sized route.
 */
export function onPath(p: Pt, path: Pt[]): { index: number; metres: number } {
  if (path.length < 2) return { index: 0, metres: Infinity };
  const kx = 111320 * Math.cos((p.lat * Math.PI) / 180);
  const ky = 110540;
  let best = { index: 0, metres: Infinity };
  for (let i = 0; i < path.length - 1; i++) {
    const ax = (path[i].lng - p.lng) * kx;
    const ay = (path[i].lat - p.lat) * ky;
    const dx = (path[i + 1].lng - p.lng) * kx - ax;
    const dy = (path[i + 1].lat - p.lat) * ky - ay;
    const len = dx * dx + dy * dy;
    const t = len ? Math.max(0, Math.min(1, -(ax * dx + ay * dy) / len)) : 0;
    const d = Math.hypot(ax + t * dx, ay + t * dy);
    if (d < best.metres) best = { index: i, metres: d };
  }
  return best;
}

/** How far off the line a rider can be before the app asks for a new one. */
export const OFF_ROUTE_M = 60;

/** The part of the line still ahead of the rider, as [lng, lat] pairs for the map. */
export function lineAhead(path: Pt[], me: Pt | null): [number, number][] {
  if (path.length < 2) return [];
  let rest = path;
  if (me) {
    const { index, metres } = onPath(me, path);
    rest = metres > OFF_ROUTE_M * 3 ? [me, ...path] : [me, ...path.slice(index + 1)];
  }
  return rest.map((p) => [p.lng, p.lat]);
}

/** "850 m" or "4.2 km". */
export function distanceLabel(m: number): string {
  return m < 950 ? `${Math.max(50, Math.round(m / 50) * 50)} m` : `${(m / 1000).toFixed(m < 9950 ? 1 : 0)} km`;
}

/** "6 min" or "1 h 20 min". */
export function durationLabel(s: number): string {
  const min = Math.max(1, Math.round(s / 60));
  return min < 60 ? `${min} min` : `${Math.floor(min / 60)} h${min % 60 ? ` ${min % 60} min` : ''}`;
}

/** Google Maps directions through every stop, which opens the Maps app on both platforms. */
export function directionsUrl(stops: Pt[], origin?: Pt | null): string {
  if (!stops.length) return '';
  const fmt = (p: Pt) => `${p.lat},${p.lng}`;
  const dest = stops[stops.length - 1];
  const via = stops.slice(0, -1).map(fmt).join('|');
  const params = new URLSearchParams({ api: '1', destination: fmt(dest), travelmode: 'driving' });
  if (origin) params.set('origin', fmt(origin));
  if (via) params.set('waypoints', via);
  return `https://www.google.com/maps/dir/?${params.toString()}`;
}

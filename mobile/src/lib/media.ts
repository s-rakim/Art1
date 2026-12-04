import { config } from './config';

/**
 * Turns a photo or video URL from the API into one the app can load.
 *
 * The web app is served from the same domain as the API, so the server can hand out
 * site paths such as /demo/products/coat.webp and the browser fills in the domain.
 * The app has no page to resolve against, so a path like that gets the site's own
 * address (EXPO_PUBLIC_API_URL) in front. Full https links pass through untouched.
 * Anything else (protocol-relative, data:, file:, plain http to another host) is dropped,
 * which the caller treats the same as having no photo.
 */
export function mediaUrl(value: string | null | undefined): string | null {
  if (!value) return null;
  if (value.startsWith('/') && !value.startsWith('//')) return config.apiUrl ? `${config.apiUrl}${value}` : null;
  if (value.startsWith('https://')) return value;
  // A local test server is allowed plain http, the same rule config.ts applies to the API.
  if (/^http:\/\/(localhost|127\.0\.0\.1)(:\d+)?\//.test(value)) return value;
  return null;
}

/** Shop lists only show items with a photo, the same rule the API and the web app follow. */
export function withPhoto<T extends { image_url?: string | null }>(items: T[] | undefined): T[] {
  return (items ?? []).filter((p) => !!mediaUrl(p.image_url));
}

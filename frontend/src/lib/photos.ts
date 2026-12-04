/**
 * Shop lists only show items with a photo. The API already leaves photo-less listings out;
 * this is the same rule on the client for anything that slips through (demo data, a vendor
 * who just removed their last photo, an old cached page).
 */
export function withPhoto<T extends { image_url?: string | null }>(items: T[]): T[] {
  return items.filter((p) => !!p.image_url);
}

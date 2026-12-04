/**
 * Where a product lives on its own stall's page: /s/<store>/<product>.
 * Shop previews (the rail, the home lists, product cards) send shoppers here so they land
 * on the item inside the vendor's store rather than on a page with no shop around it.
 * /p/<product> still works for old links and for places that only know the product slug.
 */
export function productHref(p: { slug: string; store: { slug: string } }): string {
  return `/s/${encodeURIComponent(p.store.slug)}/${encodeURIComponent(p.slug)}`;
}

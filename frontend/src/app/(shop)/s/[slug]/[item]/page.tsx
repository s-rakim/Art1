import type { Metadata } from "next";
import { notFound, permanentRedirect } from "next/navigation";
import { ProductView } from "@/components/product-view";
import { StoreBand } from "@/components/store-band";
import { api } from "@/lib/api";
import { productHref } from "@/lib/links";
import { safeSlug } from "@/lib/safe";

type Params = Promise<{ slug: string; item: string }>;

async function load(params: Params) {
  const { slug, item } = await params;
  const storeSlug = safeSlug(slug);
  const itemSlug = safeSlug(item);
  if (!storeSlug || !itemSlug) return null;
  const product = await api.product(itemSlug);
  return product ? { storeSlug, product } : null;
}

export async function generateMetadata({ params }: { params: Params }): Promise<Metadata> {
  const found = await load(params);
  if (!found) return { title: "Not found" };
  const { product } = found;
  return { title: `${product.title} · ${product.store.name}`, description: product.description.slice(0, 160) };
}

/** One item shown inside its stall: the stall's banner on top, the product underneath. */
export default async function StoreItemPage({ params }: { params: Params }) {
  const found = await load(params);
  if (!found) notFound();
  const { storeSlug, product } = found;
  // An item only lives under the stall that sells it; a stale or hand-edited link gets sent there.
  if (product.store.slug !== storeSlug) permanentRedirect(productHref(product));
  const store = await api.store(storeSlug);
  if (!store || store.status !== "active") notFound();

  return (
    <>
      <div className="pt-4">
        <StoreBand store={store} compact />
      </div>
      <ProductView product={product} inStore />
    </>
  );
}

import type { Metadata } from "next";
import Link from "next/link";
import { notFound } from "next/navigation";
import { ProductGrid } from "@/components/product-card";
import { StoreBand } from "@/components/store-band";
import { StoreSwitcher } from "@/components/store-switcher";
import { Breadcrumbs } from "@/components/ui";
import { api } from "@/lib/api";
import { forSwitcher } from "@/lib/switcher";
import { compact, pct } from "@/lib/format";
import { parseQuery, type SP } from "@/lib/query";
import { safeSlug } from "@/lib/safe";

type Params = Promise<{ slug: string }>;

export async function generateMetadata({ params }: { params: Params }): Promise<Metadata> {
  const slug = safeSlug((await params).slug);
  const s = slug ? await api.store(slug) : null;
  return { title: s ? s.name : "Store", description: s?.tagline };
}

const tabs: Array<[string, string]> = [["popular", "Bestsellers"], ["newest", "New"], ["price_asc", "Price ↑"], ["rating", "Top rated"]];

export default async function StorePage({ params, searchParams }: { params: Params; searchParams: Promise<SP> }) {
  const slug = safeSlug((await params).slug);
  const store = slug ? await api.store(slug) : null;
  if (!store || store.status !== "active") notFound();
  const sp = await searchParams;
  const query = parseQuery(sp, { store: store.slug, page_size: 48 });
  const sort = query.sort ?? "popular";
  const [products, all] = await Promise.all([api.products({ ...query, sort }), api.stores().catch(() => null)]);
  const stalls = (all?.items ?? []).filter((s) => s.status === undefined || s.status === "active").map(forSwitcher);

  return (
    <>
      <div className="px-4 pt-4 md:px-6"><Breadcrumbs items={[["Home", "/"], ["Stores", "/stores"], [store.name]]} /></div>
      {stalls.length > 2 && (
        <div className="px-4 pb-2 md:px-6">
          {/* Keyed by stall so arriving from anywhere else starts with this stall in front. */}
          <StoreSwitcher key={store.slug} stores={stalls} current={store.slug} compactCards />
        </div>
      )}
      <StoreBand store={store} />

      <div className="px-4 md:px-6">
        <dl className="grid grid-cols-2 border-b border-border sm:grid-cols-5">
          {([
            ["Rating", store.review_count === 0 ? "New" : `★ ${store.rating.toFixed(1)}`],
            ["Followers", store.follower_count != null ? compact(store.follower_count) : null],
            ["Items", String(store.product_count)],
            ["Reply rate", store.response_rate != null ? pct(store.response_rate) : null],
            ["Ships on time", store.on_time_rate != null ? pct(store.on_time_rate) : null],
            ["Open since", String(new Date(store.joined_at).getUTCFullYear())],
          ] as Array<[string, string | null]>).filter(([, v]) => v !== null).slice(0, 5).map(([k, v]) => (
            <div key={k} className="py-3 pr-4">
              <dt className="label">{k}</dt>
              <dd className="price text-[18px]">{v}</dd>
            </div>
          ))}
        </dl>
      </div>

      <div className="px-4 py-5 md:px-6">
        <nav aria-label="Sort products" className="mb-4 flex flex-wrap gap-1">
          {tabs.map(([v, l]) => (
            <Link
              key={v}
              href={`/s/${store.slug}${v === "popular" ? "" : `?sort=${v}`}`}
              aria-current={sort === v ? "page" : undefined}
              className={`btn btn-sm ${sort === v ? "" : "btn-tertiary"}`}
            >
              {l}
            </Link>
          ))}
        </nav>
        <ProductGrid items={products.items} />

        <section id="contact" className="mt-12 grid scroll-mt-16 gap-6 border-t border-border pt-6 md:grid-cols-2">
          <div>
            <h2 className="heading text-[20px]">About the shop</h2>
            <p className="mt-1 whitespace-pre-line text-maxcontrast">{store.description}</p>
          </div>
          <div className="panel p-5">
            <h3 className="font-semibold">Questions about an order or a custom run?</h3>
            <p className="mt-1 text-[14px] text-maxcontrast">
              {store.response_rate != null ? `${store.name} replies to ${pct(store.response_rate)} of messages, usually within a day. ` : ""}
              Messages go through the marketplace so we can help if anything goes wrong.
            </p>
            <Link href={`/login?next=${encodeURIComponent(`/s/${store.slug}#contact`)}`} className="btn btn-primary mt-4">Log in to message the seller</Link>
          </div>
        </section>
      </div>
    </>
  );
}

import Link from "next/link";
import { Message } from "@/components/icons";
import { shortDate } from "@/lib/format";
import type { Store } from "@/lib/types";

/**
 * The stall's banner, laid out like a Nextcloud profile page: a primary band with a large avatar.
 * On an item page (compact) the band shrinks and its name links back to the whole stall.
 */
export function StoreBand({ store, compact = false }: { store: Store; compact?: boolean }) {
  const avatar = compact ? "h-[52px] w-[52px] text-[22px]" : "h-[72px] w-[72px] text-[30px]";
  return (
    <section className="mx-4 rounded-large bg-primary-element text-primary-element-text md:mx-6">
      <div className={`px-5 md:px-7 ${compact ? "py-4" : "pt-6 pb-6"}`}>
        <div className="flex flex-wrap items-center justify-between gap-4">
          <div className="flex min-w-0 items-center gap-4">
            <span aria-hidden className={`flex shrink-0 items-center justify-center rounded-full bg-primary-element-text font-semibold text-primary-element ${avatar}`}>
              {store.name.slice(0, 1).toUpperCase()}
            </span>
            <div className="min-w-0">
              <p className="text-[14px] opacity-90">
                {store.verified ? "Verified store" : "Independent store"} · {store.country} · since {shortDate(store.joined_at)}
              </p>
              {compact ? (
                <p className="heading mt-0.5 text-[20px]">
                  <Link href={`/s/${store.slug}`} className="hover:underline">{store.name}</Link>
                </p>
              ) : (
                <h1 className="heading mt-1 text-[26px]">{store.name}</h1>
              )}
              <p className={`mt-1 max-w-xl opacity-90 ${compact ? "text-[14px]" : "text-[16px]"}`}>{store.tagline}</p>
            </div>
          </div>
          <div className="flex gap-2">
            {compact && (
              <Link href={`/s/${store.slug}`} className="btn border-transparent bg-primary-element-text text-primary-element hover:opacity-90">
                Everything in this shop
              </Link>
            )}
            <a href={compact ? `/s/${store.slug}#contact` : "#contact"} className={`btn hover:opacity-90 ${compact ? "border-primary-element-text/50 bg-transparent text-primary-element-text" : "border-transparent bg-primary-element-text text-primary-element"}`}>
              <Message size={18} /> Contact
            </a>
          </div>
        </div>
      </div>
    </section>
  );
}

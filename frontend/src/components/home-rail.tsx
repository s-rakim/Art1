"use client";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { useEffect, useMemo, useState } from "react";
import { productHref } from "@/lib/links";
import { safeImageUrl } from "@/lib/safe";
import type { ProductCard } from "@/lib/types";
import { ClothingRailHero, type GarmentKind, type RailGarment } from "./ui/product-rail-gallery";

const HEX = /^#[0-9a-fA-F]{3,8}$/;

function kindOf(p: ProductCard): GarmentKind {
  const t = p.title.toLowerCase();
  if (/hood/.test(t)) return "hoodie";
  if (/coat|parka|trench|dress|gown|abaya|kaftan/.test(t) || p.art?.shape === "dress") return "coat";
  if (/jacket|vest|blazer|gilet/.test(t) || p.art?.shape === "jacket") return "jacket";
  if (/(^|[^t-])shirt|blouse|oxford|button/.test(t)) return "shirt";
  if (/knit|sweater|cardigan|sweatshirt|crew|jumper|henley|long sleeve/.test(t)) return "knit";
  return "tee";
}

/**
 * Photos that fail to load. The rail uses each photo as its own shape mask, so a broken one would
 * leave an empty hanger; those pieces come off the rail.
 */
function useBrokenImages(urls: string[]) {
  const [broken, setBroken] = useState<ReadonlySet<string>>(new Set());
  const key = urls.join("\n");
  useEffect(() => {
    let live = true;
    for (const url of key ? key.split("\n") : []) {
      const probe = new Image();
      probe.onerror = () => {
        if (live) setBroken((b) => (b.has(url) ? b : new Set(b).add(url)));
      };
      probe.src = url;
    }
    return () => {
      live = false;
    };
  }, [key]);
  return broken;
}

/**
 * The home page's clothing rail: real pieces from the market's clothing shops, shown with the
 * shop's own photo. Picking a piece opens it on its stall's page. Pieces without a photo, or
 * whose photo won't load, are left off. The hang tag names the shop.
 */
export function HomeRail({ products }: { products: ProductCard[] }) {
  const router = useRouter();
  // Only pieces with a photo go on the rail; nothing is drawn in their place.
  const withPhotos = useMemo(
    () => products.flatMap((p) => { const photo = safeImageUrl(p.image_url); return photo ? [{ p, photo }] : []; }).slice(0, 12),
    [products],
  );
  const broken = useBrokenImages(useMemo(() => withPhotos.map((x) => x.photo), [withPhotos]));
  const items = useMemo<RailGarment[]>(
    () =>
      withPhotos.filter(({ photo }) => !broken.has(photo)).slice(0, 10).map(({ p, photo }) => {
        const color = [p.colors?.[0], p.art?.fg, p.art?.bg].find((c): c is string => !!c && HEX.test(c));
        return {
          id: p.id,
          name: p.title,
          description: `From ${p.store.name}`,
          kind: kindOf(p),
          color,
          image: photo,
          tag: p.store.name.length > 18 ? `${p.store.name.slice(0, 17)}…` : p.store.name,
          details: [p.store.name, ...(p.review_count ? [`★ ${p.rating.toFixed(1)}`] : []), ...(p.sold_count ? [`${p.sold_count.toLocaleString("en-US")} sold`] : [])],
          href: productHref(p),
        };
      }),
    [withPhotos, broken],
  );
  if (items.length < 3) return null;
  return (
    <div className="mx-auto mb-6 max-w-[1400px] overflow-hidden rounded-large bg-main-background shadow-[0_0_10px_rgb(0_0_0/0.12)]">
      <ClothingRailHero
        items={items}
        hanger="wood"
        autoplay
        eyebrow="On the rail"
        heading="Fresh from the market's clothing shops"
        caption="Brush along the rail and tap a piece to see it in its shop."
        labels={{ front: "Front", back: "Back", close: "Close", show: "Show", view: "See it in the shop" }}
        onPick={(i) => router.push(items[i].href!)}
        action={
          <div className="flex flex-wrap justify-center gap-2">
            <Link href="/c/women" className="btn btn-primary">Shop women</Link>
            <Link href="/c/men" className="btn btn-secondary">Shop men</Link>
          </div>
        }
      />
    </div>
  );
}

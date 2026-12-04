"use client";

import { useState } from "react";
import { safeImageUrl } from "@/lib/safe";

/**
 * A listing's photo. Photos are fitted whole by default (cut-outs and odd aspect ratios stay
 * uncropped on the frame's background); pass fit="cover" to fill the frame instead.
 *
 * There is no drawn stand-in. With no photo, or one that won't load (deleted from storage,
 * blocked host, flaky network), this renders an empty frame marked data-photo-missing. Shop
 * lists hide any tile holding that marker (see .photo-tile in globals.css), so a listing only
 * shows up once its vendor has a working photo. Carts, orders and the vendor's own pages keep
 * the line and just show the empty frame.
 */
export function ProductImage({
  src, alt, className, fit = "contain",
}: { src?: string | null; alt: string; className?: string; fit?: "contain" | "cover" }) {
  const url = safeImageUrl(src);
  const [failed, setFailed] = useState<string | null>(null);
  if (url && failed !== url) {
    return (
      // eslint-disable-next-line @next/next/no-img-element
      <img
        src={url}
        alt={alt}
        referrerPolicy="no-referrer"
        loading="lazy"
        onError={() => setFailed(url)}
        // A server-rendered image can fail before React is listening; catch that on mount.
        ref={(el) => {
          if (el && el.complete && el.naturalWidth === 0) setFailed(url);
        }}
        className={`h-full w-full ${fit === "cover" ? "object-cover" : "object-contain"} ${className ?? ""}`}
      />
    );
  }
  return (
    <span data-photo-missing role="img" aria-label={alt ? `${alt}, no photo yet` : "No photo yet"} className={`block h-full w-full bg-background-dark ${className ?? ""}`} />
  );
}

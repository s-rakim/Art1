import { Image } from 'expo-image';
import { router } from 'expo-router';
import { useState } from 'react';
import { Pressable, View } from 'react-native';

import type { Schemas } from '@/api/client';
import { money } from '@/lib/format';
import { mediaUrl } from '@/lib/media';
import { color, radius, space } from '@/theme';
import { T } from '@/ui';

/**
 * One item in a shop list: the vendor's photo, title, price and shop. An item with no
 * photo, or whose photo won't load, isn't shown at all; nothing is drawn in its place.
 */
export function ProductTile({ p, width }: { p: Schemas['ProductCard']; width: number }) {
  const uri = mediaUrl(p.image_url);
  const [failed, setFailed] = useState<string | null>(null);
  if (!uri || failed === uri) return null;
  return (
    <Pressable
      onPress={() => router.push(`/shop/product/${p.slug}`)}
      accessibilityRole="button"
      accessibilityLabel={`${p.title}, ${p.price_cents != null ? money(p.price_cents, p.currency) : 'price on request'}, from ${p.store.name}`}
      style={({ pressed }) => [{ width, gap: space.xs, opacity: pressed ? 0.85 : 1 }]}
    >
      <View style={{ width, height: width, borderRadius: radius.container, backgroundColor: color.backgroundHover, overflow: 'hidden' }}>
        <Image source={{ uri }} style={{ flex: 1 }} contentFit="contain" transition={150} onError={() => setFailed(uri)} accessible={false} />
      </View>
      <T lines={2}>{p.title}</T>
      {p.price_cents != null ? <T bold>{money(p.price_cents, p.currency)}</T> : null}
      <T small muted lines={1}>
        {p.store.name}
      </T>
    </Pressable>
  );
}

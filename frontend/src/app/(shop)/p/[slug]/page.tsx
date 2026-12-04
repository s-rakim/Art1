import type { Metadata } from "next";
import { notFound } from "next/navigation";
import { ProductView } from "@/components/product-view";
import { api } from "@/lib/api";
import { safeSlug } from "@/lib/safe";

type Params = Promise<{ slug: string }>;

async function load(raw: string) {
  const slug = safeSlug(raw);
  return slug ? api.product(slug) : null;
}

export async function generateMetadata({ params }: { params: Params }): Promise<Metadata> {
  const p = await load((await params).slug);
  if (!p) return { title: "Not found" };
  return { title: p.title, description: p.description.slice(0, 160) };
}

export default async function ProductPage({ params }: { params: Params }) {
  const product = await load((await params).slug);
  if (!product) notFound();
  return <ProductView product={product} />;
}

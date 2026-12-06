"use client";
import type { ReactNode } from "react";
import { isStaff, useAuth } from "@/lib/auth";

/**
 * Shows its children to visitors and shoppers only. Admins, vendors and riders already work
 * here, so the apply-to-work bits are just noise for them. Held back until we know who's
 * signed in, so staff never see it flash in.
 */
export function CustomersOnly({ children }: { children: ReactNode }) {
  const { ready, roles } = useAuth();
  if (!ready || isStaff(roles)) return null;
  return <>{children}</>;
}

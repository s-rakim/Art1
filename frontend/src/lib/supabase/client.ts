"use client";
import { createBrowserClient } from "@supabase/ssr";
import type { SupabaseClient } from "@supabase/supabase-js";
import { AUTH_ENABLED, SUPABASE_ANON_KEY, SUPABASE_URL } from "../config";

let client: SupabaseClient | null = null;

export function supabase(): SupabaseClient | null {
  if (!AUTH_ENABLED) return null;
  if (!client) {
    client = createBrowserClient(SUPABASE_URL, SUPABASE_ANON_KEY);
    takeSessionFromHash(client);
  }
  return client;
}

/**
 * Some email links land here with the session after the # (#access_token=...&refresh_token=...):
 * invites sent from the Supabase dashboard, and confirmations for accounts made in the portal,
 * which signs up without PKCE. This client only accepts PKCE links (?code=...), so on its own it
 * throws those away and the visitor stays signed out with the token left in the address bar.
 * Take the session from the hash ourselves and wipe it from the URL either way.
 */
function takeSessionFromHash(sb: SupabaseClient) {
  if (typeof window === "undefined" || !window.location.hash) return;
  const params = new URLSearchParams(window.location.hash.slice(1));
  const access_token = params.get("access_token");
  const refresh_token = params.get("refresh_token");
  if (!access_token && !params.has("error_description")) return;

  // The client reads the URL a tick later, so it never sees the hash and doesn't reject it.
  window.history.replaceState(window.history.state, "", window.location.pathname + window.location.search);

  if (access_token && refresh_token) {
    // setSession checks the token with Supabase before keeping it, then fires onAuthStateChange.
    sb.auth.setSession({ access_token, refresh_token }).then(({ error }) => {
      if (error) console.warn("Sign-in link could not be used:", error.message);
    });
  }
}

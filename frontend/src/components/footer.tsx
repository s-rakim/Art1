import Link from "next/link";
import { STORE_NAME } from "@/lib/config";
import { Store, Truck } from "./icons";

const cols: Array<[string, Array<[string, string]>]> = [
  ["Shop", [["Today's deals", "/deals"], ["New in", "/search?sort=newest"], ["All stores", "/stores"], ["Wholesale", "/wholesale"]]],
  ["Work with us", [["Rent a stall", "/sell"], ["Talk to the market team", "/sell#contact"], ["How applying works", "#apply"], ["Log in", "/login"]]],
  ["Help", [["Your orders", "/orders"], ["Returns", "/help/returns"], ["Shipping", "/help/shipping"], ["Buyer protection", "/help/protection"]]],
];

const roles = [
  {
    icon: Store,
    title: "Sell in the market",
    body: "Open a stall, list your products and we bring you the shoppers. You keep your own prices.",
    href: "/signup?as=vendor",
    cta: "Apply for a stall",
  },
  {
    icon: Truck,
    title: "Ride with us",
    body: "Pick up parcels from the stalls and deliver them across town. Work the shifts that suit you.",
    href: "/rider/apply",
    cta: "Apply to ride",
  },
];

const steps = [
  "Fill in the application here on the website.",
  "The market team calls you to book an interview.",
  "At the interview you agree your commission, then you're approved and can start.",
];

/**
 * Vendors and riders apply on the website only; the phone app is for signing in once approved.
 * Every application goes to the admins, who interview the applicant and agree their commission.
 */
function Apply() {
  return (
    <section id="apply" aria-labelledby="apply-h" className="mb-8 scroll-mt-20 border-b border-border pb-8">
      <h2 id="apply-h" className="text-[18px] font-semibold">Apply to work with {STORE_NAME}</h2>
      <ol className="mt-2 flex flex-col gap-1 text-maxcontrast sm:flex-row sm:gap-6">
        {steps.map((s, i) => (
          <li key={s} className="flex gap-2"><span className="font-semibold text-main-text tabular-nums">{i + 1}.</span>{s}</li>
        ))}
      </ol>
      <div className="mt-4 grid gap-3 sm:grid-cols-2">
        {roles.map(({ icon: Icon, title, body, href, cta }) => (
          <div key={href} className="flex flex-col gap-3 rounded-container border border-border p-4 sm:flex-row sm:items-center">
            <Icon size={28} aria-hidden className="shrink-0 text-maxcontrast" />
            <div className="flex-1">
              <p className="font-semibold">{title}</p>
              <p className="text-[13px] text-maxcontrast">{body}</p>
            </div>
            <Link href={href} className="btn btn-secondary btn-sm shrink-0 self-start sm:self-center">{cta}</Link>
          </div>
        ))}
      </div>
      <p className="mt-3 text-[13px] text-maxcontrast">Applications are only taken here, not in the phone app. Once you&apos;re approved, sign in to the app with the same email and password.</p>
    </section>
  );
}

/** The wallpaper is Nextcloud's default background, used under its CC BY-SA 4.0 licence. */
export function WallpaperCredit() {
  return (
    <>
      Background: &ldquo;Fluid&rdquo; by Jo Myoung Hee, Nextcloud GmbH,{" "}
      <a href="https://creativecommons.org/licenses/by-sa/4.0/" className="underline underline-offset-2" rel="license noopener noreferrer" target="_blank">CC BY-SA 4.0</a>
    </>
  );
}

export function Footer() {
  return (
    <footer className="mt-16 border-t border-border px-4 pt-8 pb-6 text-[14px] md:px-6">
      <Apply />
      <div className="grid gap-8 sm:grid-cols-2 lg:grid-cols-[1.4fr_repeat(3,1fr)]">
        <div>
          <p className="font-semibold">{STORE_NAME}</p>
          <p className="mt-1 max-w-xs text-maxcontrast">
            A market of independent shops under one roof. Every store here rents its own stall, sets its own prices, and ships its own orders.
          </p>
        </div>
        {cols.map(([title, links]) => (
          <div key={title}>
            <p className="mb-1 font-semibold">{title}</p>
            <ul>
              {links.map(([label, href]) => (
                <li key={href}><Link href={href} className="text-maxcontrast hover:text-main-text hover:underline">{label}</Link></li>
              ))}
            </ul>
          </div>
        ))}
      </div>
      <p className="mt-8 text-[13px] text-maxcontrast">
        © {new Date().getFullYear()} {STORE_NAME}. Prices include the seller&apos;s fees; taxes are added at checkout.
      </p>
      <p className="mt-1 text-[13px] text-maxcontrast">
        <WallpaperCredit />
      </p>
    </footer>
  );
}

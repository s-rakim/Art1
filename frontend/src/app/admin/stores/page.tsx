"use client";
import Link from "next/link";
import { useState } from "react";
import { ErrorLine, PageTitle, Table } from "@/components/dash";
import { TermsModal, TermsSummary } from "@/components/application-terms";
import { StatusTag } from "@/components/status-tag";
import { Modal, ModalFooter } from "@/components/ui/modal";
import { api, ApiError } from "@/lib/api";
import { shortDate } from "@/lib/format";
import type { AdminStore } from "@/lib/types";
import { useApi } from "@/lib/use-api";
import { useLiveReload } from "@/lib/live";

type Change = Parameters<typeof api.adminUpdateStore>[2];
const str = (v: unknown) => (typeof v === "string" && v.trim() ? v : null);

export default function AdminStores() {
  const { data, setData, error, token, reload } = useApi((t) => api.adminStores(t));
  // A new stall application shows up without a refresh.
  useLiveReload(["application"], reload, 60000, (e) => e.type === "application" && e.kind === "vendor");
  const plans = useApi((t) => api.adminPlans(t));
  const [busy, setBusy] = useState<string | null>(null);
  const [msg, setMsg] = useState<string | null>(null);
  const [asking, setAsking] = useState<{ store: AdminStore; status: "suspended" | "rejected" } | null>(null);
  const [note, setNote] = useState("");
  const [q, setQ] = useState("");
  // The interview and commission window; approve means saving it also approves the stall.
  const [terms, setTerms] = useState<{ store: AdminStore; approve: boolean } | null>(null);

  async function update(s: AdminStore, body: Change) {
    setBusy(s.id);
    setMsg(null);
    try {
      const r = await api.adminUpdateStore(token, s.id, body);
      setData((d) => (d ? { ...d, items: d.items.map((x) => (x.id === s.id ? { ...x, ...r, application: r.application ?? x.application } : x)) } : d));
      setAsking(null);
      setTerms(null);
      setNote("");
    } catch (e) {
      setMsg(e instanceof ApiError ? e.message : "Update failed.");
    } finally {
      setBusy(null);
    }
  }

  const all = data?.items ?? [];
  const pending = all.filter((s) => s.status === "pending");
  const rest = all.filter((s) => s.status !== "pending" && `${s.name} ${s.slug} ${s.owner_email ?? ""}`.toLowerCase().includes(q.toLowerCase()));
  const planName = (code: string) => plans.data?.find((p) => p.code === code)?.name ?? code;
  const planRate = (s: AdminStore) => s.plan_commission_rate ?? plans.data?.find((p) => p.code === s.plan_code)?.commission_rate;

  return (
    <>
      <PageTitle title="Stores" kicker={`${all.filter((s) => s.status === "active").length} trading · ${pending.length} waiting for review`} />
      <p className="-mt-2 mb-5 max-w-2xl text-[14px] text-maxcontrast">Vendors apply on the website. Book an interview with each one, agree their commission, then approve the stall with that rate.</p>
      <ErrorLine error={error ?? msg} />

      {pending.length > 0 && (
        <section className="mb-10">
          <p className="label mb-2">Stall applications</p>
          <ul className="grid gap-3 lg:grid-cols-2">
            {pending.map((s) => {
              const biz = (s.application?.business ?? {}) as Record<string, unknown>;
              const site = str(biz.website);
              const contact = (s.application?.contact ?? {}) as Record<string, unknown>;
              return (
                <li key={s.id} className="card flex flex-col">
                  <div className="flex items-center justify-between gap-3 border-b border-border p-4">
                    <span className="heading text-[20px]">{s.name}</span>
                    <span className="tabular-nums text-[12px] text-maxcontrast">/s/{s.slug}</span>
                  </div>
                  <dl className="grid flex-1 grid-cols-[130px_1fr] gap-x-3 gap-y-1 p-4 text-[13px]">
                    <dt className="text-maxcontrast">Email</dt><dd className="break-all">{str(contact.email) ?? s.owner_email ?? "Unknown"}</dd>
                    <dt className="text-maxcontrast">Phone</dt><dd>{str(contact.phone) ?? str(biz.phone) ?? <span className="text-maxcontrast">Not given</span>}</dd>
                    <dt className="text-maxcontrast">ID number</dt><dd className="tabular-nums">{str(contact.id_number) ?? <span className="text-maxcontrast">Not given</span>}</dd>
                    <dt className="text-maxcontrast">Business</dt><dd>{str(biz.legal_name) ?? "Not given"}</dd>
                    {str(biz.registration_number) && <><dt className="text-maxcontrast">Registration</dt><dd className="tabular-nums">{str(biz.registration_number)}</dd></>}
                    {str(biz.tax_id) && <><dt className="text-maxcontrast">Tax ID</dt><dd className="tabular-nums">{str(biz.tax_id)}</dd></>}
                    {site && <><dt className="text-maxcontrast">Website</dt><dd className="break-all">{/^https:\/\//.test(site) ? <a className="underline" href={site} target="_blank" rel="noopener noreferrer nofollow">{site}</a> : site}</dd></>}
                    <dt className="text-maxcontrast">Ships from</dt><dd>{s.country ?? "Not given"}</dd>
                    <dt className="text-maxcontrast">Plan</dt><dd>{planName(s.plan_code)}</dd>
                    <dt className="text-maxcontrast">Applied</dt><dd>{shortDate(s.created_at)}</dd>
                    {str(s.application?.message) && <><dt className="text-maxcontrast">Their note</dt><dd className="whitespace-pre-line">{str(s.application.message)}</dd></>}
                    <TermsSummary terms={s} defaultRate={planRate(s)} />
                  </dl>
                  <div className="flex flex-wrap gap-2 border-t border-border p-3">
                    <button disabled={busy === s.id} onClick={() => setTerms({ store: s, approve: false })} className="btn btn-secondary btn-sm">{s.interview_at ? "Change interview or terms" : "Book interview"}</button>
                    <button disabled={busy === s.id} onClick={() => setTerms({ store: s, approve: true })} className="btn btn-primary btn-sm">Approve stall</button>
                    <button disabled={busy === s.id} onClick={() => { setAsking({ store: s, status: "rejected" }); setNote(""); }} className="btn btn-tertiary btn-sm">Reject</button>
                  </div>
                </li>
              );
            })}
          </ul>
        </section>
      )}

      <div className="mb-3 flex items-center gap-3">
        <input className="field max-w-xs" placeholder="Search stores or owners" value={q} onChange={(e) => setQ(e.target.value)} aria-label="Search stores" />
      </div>
      <Table head={["Store", "Owner", "Plan", "Commission", "Country", "Live items", "Status", ""]}>
        {rest.map((s) => (
          <tr key={s.id}>
            <td className="px-3 py-2.5">
              {s.status === "active" ? <Link className="hover:underline" href={`/s/${s.slug}`}>{s.name}</Link> : s.name}
              {s.review_note && <span className="block text-[12px] text-maxcontrast">{s.review_note}</span>}
            </td>
            <td className="px-3 py-2.5 text-[13px]">{s.owner_email}</td>
            <td className="px-3 py-2.5">
              <select
                aria-label={`Plan for ${s.name}`}
                disabled={busy === s.id || !plans.data}
                className="rounded-element border border-border bg-main-background px-1 py-1 text-[13px]"
                value={s.plan_code}
                onChange={(e) => update(s, { plan_code: e.target.value })}
              >
                {(plans.data ?? [{ id: s.plan_code, code: s.plan_code, name: s.plan_code }]).map((p) => <option key={p.id} value={p.code}>{p.name}</option>)}
              </select>
            </td>
            <td className="px-3 py-2.5 text-[13px] tabular-nums">
              <button disabled={busy === s.id} onClick={() => setTerms({ store: s, approve: false })} className="hover:underline" aria-label={`Commission for ${s.name}`}>
                {s.commission_rate != null ? `${+(s.commission_rate * 100).toFixed(2)}% agreed` : <span className="text-maxcontrast">{planRate(s) != null ? `${+(planRate(s)! * 100).toFixed(2)}% plan` : "Plan rate"}</span>}
              </button>
            </td>
            <td className="px-3 py-2.5">{s.country}</td>
            <td className="px-3 py-2.5 tabular-nums text-[13px]">{s.product_count}</td>
            <td className="px-3 py-2.5"><StatusTag status={s.status} /></td>
            <td className="px-3 py-2.5 text-right whitespace-nowrap">
              {s.status === "active" ? (
                <button disabled={busy === s.id} onClick={() => { setAsking({ store: s, status: "suspended" }); setNote(""); }} className="btn btn-tertiary btn-sm text-text-error">Suspend</button>
              ) : (
                <button disabled={busy === s.id} onClick={() => update(s, { status: "active", review_note: "" })} className="btn btn-tertiary btn-sm">Reinstate</button>
              )}
            </td>
          </tr>
        ))}
      </Table>

      <TermsModal
        key={terms ? `${terms.store.id}-${terms.approve}` : "none"}
        open={!!terms}
        name={terms?.store.name ?? ""}
        terms={terms?.store ?? {}}
        defaultRate={terms ? planRate(terms.store) : null}
        approveLabel={terms?.approve ? "Approve stall" : undefined}
        busy={!!terms && busy === terms.store.id}
        onClose={() => setTerms(null)}
        onSave={(t) => terms && update(terms.store, terms.approve ? { ...t, status: "active" } : t)}
      />

      <Modal
        open={!!asking}
        onClose={() => setAsking(null)}
        busy={!!asking && busy === asking.store.id}
        title={asking ? `${asking.status === "rejected" ? "Reject" : "Suspend"} ${asking.store.name}` : ""}
      >
        {asking && (
          <form
            onSubmit={(e) => {
              e.preventDefault();
              update(asking.store, { status: asking.status, review_note: note.trim() });
            }}
          >
            <p className="px-4 text-[14px] text-maxcontrast">{asking.status === "suspended" ? "Their listings disappear right away and rent stops." : "They can see this note and apply again."}</p>
            <label className="block p-4"><span className="label">Reason the vendor will see</span>
              <textarea required minLength={5} maxLength={500} rows={3} className="field mt-1" value={note} onChange={(e) => setNote(e.target.value)} />
            </label>
            <ModalFooter>
              <button type="button" onClick={() => setAsking(null)} className="btn btn-tertiary">Cancel</button>
              <button disabled={busy === asking.store.id} className="btn btn-error">{asking.status === "rejected" ? "Reject" : "Suspend"}</button>
            </ModalFooter>
          </form>
        )}
      </Modal>
    </>
  );
}

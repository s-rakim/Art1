"use client";
import { useState } from "react";
import { Modal, ModalFooter } from "@/components/ui/modal";
import type { ApplicationTerms } from "@/lib/types";

/** "Tue 12 Jan, 10:30" in the viewer's own time zone. */
export function interviewWhen(iso: string) {
  return new Date(iso).toLocaleString("en-GB", { weekday: "short", day: "numeric", month: "short", hour: "2-digit", minute: "2-digit" });
}

const rate = (n: number) => `${+(n * 100).toFixed(2)}%`;

/** An ISO time as the value a datetime-local input wants, in local time. */
function toLocalInput(iso: string | null | undefined) {
  if (!iso) return "";
  const d = new Date(iso);
  const p = (n: number) => String(n).padStart(2, "0");
  return `${d.getFullYear()}-${p(d.getMonth() + 1)}-${p(d.getDate())}T${p(d.getHours())}:${p(d.getMinutes())}`;
}

/** Interview and commission lines for an application card. */
export function TermsSummary({ terms, defaultRate }: { terms: ApplicationTerms; defaultRate: number | null | undefined }) {
  return (
    <>
      <dt className="text-maxcontrast">Interview</dt>
      <dd>{terms.interview_at ? `${interviewWhen(terms.interview_at)}${terms.interview_place ? ` · ${terms.interview_place}` : ""}` : <span className="text-maxcontrast">Not booked yet</span>}</dd>
      <dt className="text-maxcontrast">Commission</dt>
      <dd>
        {terms.commission_rate != null
          ? <>{rate(terms.commission_rate)} <span className="text-maxcontrast">agreed</span></>
          : <span className="text-maxcontrast">{defaultRate != null ? `Not agreed yet (default ${rate(defaultRate)})` : "Not agreed yet"}</span>}
      </dd>
    </>
  );
}

/**
 * Books the interview with an applicant and records the commission agreed with them. The same
 * window approves them: "approve" turns the save button into "Save and approve", and then the
 * commission has to be filled in, so nobody is approved without agreed terms.
 */
export function TermsModal({
  open,
  name,
  terms,
  defaultRate,
  approveLabel,
  busy,
  onClose,
  onSave,
}: {
  open: boolean;
  name: string;
  terms: ApplicationTerms;
  defaultRate: number | null | undefined;
  /** Set when this save also approves the applicant, e.g. "Hire" or "Approve stall". */
  approveLabel?: string;
  busy: boolean;
  onClose: () => void;
  onSave: (terms: { interview_at: string | null; interview_place: string | null; commission_rate: number | null }) => void;
}) {
  // The parent gives each applicant its own key, so these start from that applicant's terms.
  const [when, setWhen] = useState(() => toLocalInput(terms.interview_at));
  const [place, setPlace] = useState(terms.interview_place ?? "");
  const [percent, setPercent] = useState(() => {
    const r = terms.commission_rate ?? (approveLabel ? defaultRate : null);
    return r != null ? String(+(r * 100).toFixed(2)) : "";
  });

  return (
    <Modal open={open} onClose={onClose} busy={busy} title={approveLabel ? `${approveLabel}: ${name}` : `Interview and terms: ${name}`}>
      <form
        onSubmit={(e) => {
          e.preventDefault();
          onSave({
            interview_at: when ? new Date(when).toISOString() : null,
            interview_place: place.trim() || null,
            commission_rate: percent.trim() === "" ? null : Math.round(Number(percent) * 100) / 10000,
          });
        }}
      >
        <p className="px-4 text-[14px] text-maxcontrast">
          {approveLabel
            ? "Confirm the commission you agreed at the interview. It applies from the moment they're approved."
            : "The applicant sees the interview time and place when they check on their application."}
        </p>
        <div className="grid gap-3 p-4 sm:grid-cols-2">
          <label className="block"><span className="label">Interview date and time</span>
            <input type="datetime-local" className="field mt-1" value={when} onChange={(e) => setWhen(e.target.value)} />
          </label>
          <label className="block"><span className="label">Where, or how</span>
            <input className="field mt-1" maxLength={200} placeholder="Phone call, or the market office" value={place} onChange={(e) => setPlace(e.target.value)} />
          </label>
          <label className="block sm:col-span-2"><span className="label">Agreed commission (%)</span>
            <input
              type="number"
              inputMode="decimal"
              min={0}
              max={99.99}
              step={0.01}
              required={!!approveLabel}
              className="field mt-1 block max-w-[160px]"
              placeholder={defaultRate != null ? String(+(defaultRate * 100).toFixed(2)) : ""}
              value={percent}
              onChange={(e) => setPercent(e.target.value)}
            />
            <span className="mt-1 block text-[12px] text-maxcontrast">
              {defaultRate != null ? `Leave empty to use the default, ${rate(defaultRate)}.` : "Leave empty to use the default rate."}
            </span>
          </label>
        </div>
        <ModalFooter>
          <button type="button" onClick={onClose} className="btn btn-tertiary">Cancel</button>
          <button disabled={busy} className="btn btn-primary">{approveLabel ? `Save and ${approveLabel.toLowerCase()}` : "Save"}</button>
        </ModalFooter>
      </form>
    </Modal>
  );
}

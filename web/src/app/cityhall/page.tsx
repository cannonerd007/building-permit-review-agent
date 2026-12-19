"use client";

import React, { useCallback, useEffect, useState } from "react";
import Link from "next/link";
import {
  ArrowLeft,
  Siren,
  FileLock2,
  ShieldCheck,
  Plus,
  Send,
  AlertTriangle,
  Clock,
} from "lucide-react";
import {
  PRARequestItem,
  Triage311Ticket,
  fetch311TicketsApi,
  fetchPRARequestsApi,
  signOff311TicketApi,
  signOffPRARequestApi,
  submit311RequestApi,
  submitPRARequestApi,
} from "@/lib/api";
import { GovernanceBanner } from "@/components/GovernanceBanner";

const PRIORITY_STYLE: Record<string, string> = {
  EMERGENCY_P0: "bg-red-600 text-white font-bold animate-pulse",
  HIGH_P1: "bg-amber-500 text-slate-950 font-bold",
  STANDARD_P2: "bg-sky-100 text-sky-900 font-semibold border border-sky-200",
  REFERRAL_OUTSIDE_CITY: "bg-purple-100 text-purple-900 font-semibold border border-purple-200",
};

export default function CityHallExpansionPage() {
  const [tab, setTab] = useState<"311" | "PRA">("311");

  // 311 state
  const [tickets, setTickets] = useState<Triage311Ticket[]>([]);
  const [selected311, setSelected311] = useState<Triage311Ticket | null>(null);
  const [showNew311, setShowNew311] = useState(false);
  const [new311Addr, setNew311Addr] = useState("2214 NW Market St, Seattle, WA 98107");
  const [new311Desc, setNew311Desc] = useState("");
  const [new311Reporter, setNew311Reporter] = useState("Ballard Resident");

  // PRA state
  const [praList, setPraList] = useState<PRARequestItem[]>([]);
  const [selectedPRA, setSelectedPRA] = useState<PRARequestItem | null>(null);
  const [showNewPRA, setShowNewPRA] = useState(false);
  const [praRequester, setPraRequester] = useState("Morgan Lee");
  const [praText, setPraText] = useState("All intake notes and fee records for 2026 backyard cottage permit.");
  const [praCommercial, setPraCommercial] = useState(false);
  const [praDocTitle, setPraDocTitle] = useState("SDCI Intake Record Memo");
  const [praDocContent, setPraDocContent] = useState(
    "Handled by planner.smith@seattle.gov. Owner SSN: 445-12-8890, Personal Email: owner.private@gmail.com, Bank Acct #: 440011229988."
  );

  // Shared HITL sign-off controls
  const [officerName, setOfficerName] = useState("K. Okafor (City Hall Public Disclosure / CSB)");
  const [officerNote, setOfficerNote] = useState("");
  const [busy, setBusy] = useState(false);
  const [toast, setToast] = useState<string | null>(null);

  const notify = (msg: string) => {
    setToast(msg);
    setTimeout(() => setToast(null), 3500);
  };

  const loadAll = useCallback(async () => {
    try {
      const [r311, rPra] = await Promise.all([
        fetch311TicketsApi(),
        fetchPRARequestsApi(),
      ]);
      setTickets(r311.tickets);
      if (r311.tickets.length > 0) {
        setSelected311((prev) =>
          prev
            ? r311.tickets.find((x) => x.request_id === prev.request_id) || r311.tickets[0]
            : r311.tickets[0]
        );
      }
      setPraList(rPra.requests);
      if (rPra.requests.length > 0) {
        setSelectedPRA((prev) =>
          prev
            ? rPra.requests.find((x) => x.request_id === prev.request_id) || rPra.requests[0]
            : rPra.requests[0]
        );
      }
    } catch (e) {
      notify(e instanceof Error ? e.message : "Failed to load City Hall queues");
    }
  }, []);

  useEffect(() => {
    loadAll();
  }, [loadAll]);

  async function handleCreate311(e: React.FormEvent) {
    e.preventDefault();
    setBusy(true);
    try {
      const created = await submit311RequestApi({
        description: new311Desc,
        location_address: new311Addr,
        reporter_name: new311Reporter,
      });
      await loadAll();
      setSelected311(created);
      setShowNew311(false);
      setNew311Desc("");
      notify(`Triaged ${created.request_id} -> ${created.assigned_department}`);
    } catch (err) {
      notify(err instanceof Error ? err.message : "311 submission failed");
    } finally {
      setBusy(false);
    }
  }

  async function handleSignOff311() {
    if (!selected311) return;
    setBusy(true);
    try {
      const updated = await signOff311TicketApi(
        selected311.request_id,
        officerName,
        officerNote
      );
      await loadAll();
      setSelected311(updated);
      setOfficerNote("");
      notify(`Signed off 311 dispatch ${updated.request_id}.`);
    } catch (err) {
      notify(err instanceof Error ? err.message : "Sign-off failed");
    } finally {
      setBusy(false);
    }
  }

  async function handleCreatePRA(e: React.FormEvent) {
    e.preventDefault();
    setBusy(true);
    try {
      const created = await submitPRARequestApi({
        requester_name: praRequester,
        request_text: praText,
        declared_commercial_purpose: praCommercial,
        documents: praDocContent.trim()
          ? [{ doc_id: "DOC-LIVE-01", title: praDocTitle, content: praDocContent }]
          : [],
      });
      await loadAll();
      setSelectedPRA(created);
      setShowNewPRA(false);
      notify(
        `Processed ${created.request_id}: ${created.total_redactions} PII redaction(s), status=${created.disposition}`
      );
    } catch (err) {
      notify(err instanceof Error ? err.message : "PRA processing failed");
    } finally {
      setBusy(false);
    }
  }

  async function handleSignOffPRA() {
    if (!selectedPRA) return;
    setBusy(true);
    try {
      const updated = await signOffPRARequestApi(
        selectedPRA.request_id,
        officerName,
        officerNote
      );
      await loadAll();
      setSelectedPRA(updated);
      setOfficerNote("");
      notify(`Signed off Public Records disclosure ${updated.request_id}.`);
    } catch (err) {
      notify(err instanceof Error ? err.message : "PRA sign-off blocked");
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="min-h-screen flex flex-col bg-slate-50">
      <GovernanceBanner />

      <header className="bg-slate-900 text-white border-b border-slate-800">
        <div className="max-w-7xl mx-auto px-6 py-4 flex flex-wrap items-center justify-between gap-4">
          <div className="flex items-center gap-3">
            <Link
              href="/"
              className="px-3 py-1.5 rounded-lg bg-slate-800 hover:bg-slate-700 text-xs font-medium flex items-center gap-1.5 text-slate-200 border border-slate-700"
            >
              <ArrowLeft className="w-3.5 h-3.5" />
              <span>Permit Queue</span>
            </Link>
            <div>
              <h1 className="text-base font-bold">
                City Hall v2.0 Platform — 311 Triage &amp; Public Records (`RCW 42.56`) Copilot
              </h1>
              <p className="text-xs text-slate-400">
                Shared Policy Pack: <code className="text-emerald-300">seattle_wa_cityhall_v2</code> •
                Hybrid RAG + Deterministic Redaction + Mandatory Human Sign-Off
              </p>
            </div>
          </div>

          <div className="flex items-center gap-2">
            <button
              onClick={() => setTab("311")}
              className={`px-3.5 py-2 rounded-lg text-xs font-bold flex items-center gap-1.5 transition ${
                tab === "311"
                  ? "bg-sky-500 text-slate-950"
                  : "bg-slate-800 text-slate-300 hover:bg-slate-700"
              }`}
            >
              <Siren className="w-3.5 h-3.5" />
              <span>311 Service Triage ({tickets.length})</span>
            </button>
            <button
              onClick={() => setTab("PRA")}
              className={`px-3.5 py-2 rounded-lg text-xs font-bold flex items-center gap-1.5 transition ${
                tab === "PRA"
                  ? "bg-emerald-500 text-slate-950"
                  : "bg-slate-800 text-slate-300 hover:bg-slate-700"
              }`}
            >
              <FileLock2 className="w-3.5 h-3.5" />
              <span>Public Records / FOIA ({praList.length})</span>
            </button>
          </div>
        </div>
      </header>

      {toast && (
        <div className="fixed bottom-4 right-4 z-50 bg-slate-900 text-white px-4 py-2.5 rounded-lg shadow-xl border border-slate-700 text-xs font-medium">
          {toast}
        </div>
      )}

      {/* ==================== TAB 1: SEATTLE 311 TRIAGE ==================== */}
      {tab === "311" && (
        <main className="max-w-7xl w-full mx-auto px-6 py-6 grid grid-cols-1 lg:grid-cols-12 gap-6 flex-1">
          {/* Left 5 cols: 311 Queue + New Request Form */}
          <div className="lg:col-span-5 space-y-3">
            <div className="flex items-center justify-between">
              <h2 className="text-xs font-bold uppercase tracking-wider text-slate-600">
                Incoming 311 Citizen Queue
              </h2>
              <button
                onClick={() => setShowNew311(!showNew311)}
                className="px-3 py-1.5 rounded-lg bg-slate-900 hover:bg-slate-800 text-white text-xs font-bold flex items-center gap-1"
              >
                <Plus className="w-3.5 h-3.5" />
                <span>Submit Live 311</span>
              </button>
            </div>

            {showNew311 && (
              <form
                onSubmit={handleCreate311}
                className="bg-white p-4 rounded-xl border-2 border-slate-900 space-y-2.5 shadow"
              >
                <div className="text-xs font-bold text-slate-900">
                  New Seattle 311 Citizen Report
                </div>
                <input
                  type="text"
                  required
                  value={new311Addr}
                  onChange={(e) => setNew311Addr(e.target.value)}
                  placeholder="Location / Street Intersection"
                  className="w-full px-2.5 py-1.5 text-xs rounded border border-slate-300"
                />
                <textarea
                  rows={3}
                  required
                  value={new311Desc}
                  onChange={(e) => setNew311Desc(e.target.value)}
                  placeholder="Describe issue (e.g., Smell of natural gas near meter, or neighbor building deck without permit)..."
                  className="w-full px-2.5 py-1.5 text-xs rounded border border-slate-300"
                />
                <div className="flex justify-end gap-2">
                  <button
                    type="button"
                    onClick={() => setShowNew311(false)}
                    className="px-2.5 py-1 text-xs text-slate-600"
                  >
                    Cancel
                  </button>
                  <button
                    type="submit"
                    disabled={busy}
                    className="px-3 py-1.5 rounded bg-sky-600 text-white text-xs font-bold flex items-center gap-1"
                  >
                    <Send className="w-3 h-3" />
                    <span>Triage &amp; Route</span>
                  </button>
                </div>
              </form>
            )}

            <div className="space-y-2.5">
              {tickets.map((t) => {
                const active = selected311?.request_id === t.request_id;
                return (
                  <div
                    key={t.request_id}
                    onClick={() => setSelected311(t)}
                    className={`p-3.5 rounded-xl border cursor-pointer transition bg-white ${
                      active
                        ? "ring-2 ring-sky-500 border-sky-400 shadow"
                        : "border-slate-200 hover:border-slate-400"
                    }`}
                  >
                    <div className="flex items-center justify-between gap-2">
                      <span className="font-mono text-xs font-bold text-slate-900">
                        {t.request_id}
                      </span>
                      <span
                        className={`px-2 py-0.5 rounded text-[10px] ${
                          PRIORITY_STYLE[t.priority] || PRIORITY_STYLE.STANDARD_P2
                        }`}
                      >
                        {t.priority} • {t.sla_hours}h SLA
                      </span>
                    </div>
                    <div className="text-xs font-semibold text-slate-800 mt-1">
                      {t.location_address}
                    </div>
                    <div className="text-[11px] text-slate-600 mt-0.5">
                      → {t.assigned_department}
                    </div>
                    {t.signed_off && (
                      <div className="text-[10px] text-emerald-700 font-bold mt-1">
                        ✓ Dispatched by {t.signed_off_by}
                      </div>
                    )}
                  </div>
                );
              })}
            </div>
          </div>

          {/* Right 7 cols: Selected 311 Ticket Dispatch Detail */}
          <div className="lg:col-span-7">
            {selected311 && (
              <div className="bg-white rounded-xl border border-slate-200 p-5 shadow-2xs space-y-4">
                <div className="flex flex-wrap items-start justify-between gap-2 border-b border-slate-100 pb-3">
                  <div>
                    <div className="flex items-center gap-2">
                      <span className="font-mono font-bold text-sm text-slate-900">
                        {selected311.request_id}
                      </span>
                      <span
                        className={`px-2 py-0.5 rounded text-[10px] ${
                          PRIORITY_STYLE[selected311.priority]
                        }`}
                      >
                        {selected311.priority}
                      </span>
                    </div>
                    <h3 className="text-sm font-bold text-slate-900 mt-1">
                      {selected311.location_address}
                    </h3>
                    <p className="text-xs text-slate-500">
                      Reported by {selected311.reporter_name} on {selected311.submitted_date}
                    </p>
                  </div>
                  <div className="text-right text-xs">
                    <div className="font-bold text-slate-900">
                      Target SLA: {selected311.sla_hours} hr(s)
                    </div>
                    <div className="text-slate-500">{selected311.category_label}</div>
                  </div>
                </div>

                {selected311.requires_human_escalation && (
                  <div className="p-3 rounded-lg bg-red-50 border border-red-300 text-xs text-red-900 flex items-start gap-2">
                    <AlertTriangle className="w-4 h-4 text-red-600 shrink-0 mt-0.5" />
                    <div>
                      <strong>Immediate Human Dispatch Escalation:</strong>{" "}
                      {selected311.escalation_reason}
                    </div>
                  </div>
                )}

                <div className="p-3 rounded-lg bg-slate-50 border border-slate-200 text-xs space-y-1">
                  <div>
                    <strong>Routed Department:</strong>{" "}
                    <span className="text-sky-800 font-bold">
                      {selected311.assigned_department}
                    </span>
                  </div>
                  <div>
                    <strong>Internal Work Order:</strong>{" "}
                    <span className="font-mono text-[11px]">
                      {selected311.internal_work_order}
                    </span>
                  </div>
                  <div>
                    <strong>Grounded Policy Citation:</strong>{" "}
                    <span className="font-mono font-bold">
                      {selected311.citation.section_id}
                    </span>{" "}
                    — <em>&ldquo;{selected311.citation.excerpt}&rdquo;</em>
                  </div>
                </div>

                <div>
                  <div className="text-xs font-bold text-slate-700 mb-1.5">
                    Drafted Citizen Acknowledgment Message
                  </div>
                  <pre className="whitespace-pre-wrap font-mono text-[11px] p-3.5 rounded-xl bg-slate-950 text-slate-100 leading-relaxed">
                    {selected311.citizen_reply_markdown}
                  </pre>
                </div>

                {/* Human Dispatcher Sign-Off */}
                <div className="pt-3 border-t border-slate-200 flex flex-wrap items-center justify-between gap-2">
                  <input
                    type="text"
                    value={officerName}
                    onChange={(e) => setOfficerName(e.target.value)}
                    className="px-3 py-1.5 text-xs rounded-lg border border-slate-300 flex-1 min-w-[200px]"
                    placeholder="CSB Dispatcher Name"
                  />
                  <button
                    onClick={handleSignOff311}
                    disabled={busy || selected311.signed_off}
                    className="px-4 py-2 rounded-lg bg-emerald-600 hover:bg-emerald-500 text-white text-xs font-bold flex items-center gap-1.5 disabled:opacity-50"
                  >
                    <ShieldCheck className="w-4 h-4" />
                    <span>
                      {selected311.signed_off
                        ? `Dispatched (${selected311.signed_off_by})`
                        : "Approve & Dispatch Work Order"}
                    </span>
                  </button>
                </div>
              </div>
            )}
          </div>
        </main>
      )}

      {/* ==================== TAB 2: PUBLIC RECORDS (RCW 42.56) ==================== */}
      {tab === "PRA" && (
        <main className="max-w-7xl w-full mx-auto px-6 py-6 grid grid-cols-1 lg:grid-cols-12 gap-6 flex-1">
          {/* Left 4 cols: PRA Queue + Live Redactor Input */}
          <div className="lg:col-span-4 space-y-3">
            <div className="flex items-center justify-between">
              <h2 className="text-xs font-bold uppercase tracking-wider text-slate-600">
                Public Records Requests (`RCW 42.56`)
              </h2>
              <button
                onClick={() => setShowNewPRA(!showNewPRA)}
                className="px-3 py-1.5 rounded-lg bg-slate-900 hover:bg-slate-800 text-white text-xs font-bold flex items-center gap-1"
              >
                <Plus className="w-3.5 h-3.5" />
                <span>Live Redactor</span>
              </button>
            </div>

            {showNewPRA && (
              <form
                onSubmit={handleCreatePRA}
                className="bg-white p-4 rounded-xl border-2 border-slate-900 space-y-2.5 shadow"
              >
                <div className="text-xs font-bold text-slate-900">
                  Run Live RCW 42.56 PII &amp; Privilege Scan
                </div>
                <input
                  type="text"
                  required
                  value={praRequester}
                  onChange={(e) => setPraRequester(e.target.value)}
                  placeholder="Requester Name"
                  className="w-full px-2.5 py-1.5 text-xs rounded border border-slate-300"
                />
                <input
                  type="text"
                  required
                  value={praText}
                  onChange={(e) => setPraText(e.target.value)}
                  placeholder="Public records request description"
                  className="w-full px-2.5 py-1.5 text-xs rounded border border-slate-300"
                />
                <label className="flex items-center gap-2 text-xs text-slate-700">
                  <input
                    type="checkbox"
                    checked={praCommercial}
                    onChange={(e) => setPraCommercial(e.target.checked)}
                  />
                  <span>Requester declared commercial solicitation purpose</span>
                </label>
                <textarea
                  rows={4}
                  value={praDocContent}
                  onChange={(e) => setPraDocContent(e.target.value)}
                  placeholder="Paste responsive municipal record text containing SSNs, personal emails, phones, bank accounts, or ATTORNEY-CLIENT PRIVILEGED notes..."
                  className="w-full font-mono text-[11px] p-2.5 rounded border border-slate-300"
                />
                <div className="flex justify-end gap-2">
                  <button
                    type="button"
                    onClick={() => setShowNewPRA(false)}
                    className="px-2.5 py-1 text-xs text-slate-600"
                  >
                    Cancel
                  </button>
                  <button
                    type="submit"
                    disabled={busy}
                    className="px-3 py-1.5 rounded bg-emerald-600 text-white text-xs font-bold"
                  >
                    Scan &amp; Redact
                  </button>
                </div>
              </form>
            )}

            <div className="space-y-2.5">
              {praList.map((p) => {
                const active = selectedPRA?.request_id === p.request_id;
                return (
                  <div
                    key={p.request_id}
                    onClick={() => setSelectedPRA(p)}
                    className={`p-3.5 rounded-xl border cursor-pointer transition bg-white ${
                      active
                        ? "ring-2 ring-emerald-500 border-emerald-400 shadow"
                        : "border-slate-200 hover:border-slate-400"
                    }`}
                  >
                    <div className="flex items-center justify-between gap-2">
                      <span className="font-mono text-xs font-bold text-slate-900">
                        {p.request_id}
                      </span>
                      <span
                        className={`px-2 py-0.5 rounded text-[10px] font-bold ${
                          p.disposition === "NEEDS_LEGAL_ESCALATION"
                            ? "bg-amber-500 text-slate-950"
                            : p.total_redactions > 0
                            ? "bg-sky-100 text-sky-900"
                            : "bg-emerald-100 text-emerald-800"
                        }`}
                      >
                        {p.total_redactions} Redaction(s)
                      </span>
                    </div>
                    <div className="text-xs font-semibold text-slate-800 mt-1">
                      {p.requester_name}
                    </div>
                    <div className="text-[11px] text-slate-500 line-clamp-2 mt-0.5">
                      {p.request_text}
                    </div>
                    <div className="text-[10px] text-slate-500 mt-1.5 flex items-center gap-1 font-mono">
                      <Clock className="w-3 h-3" />
                      <span>5-Day Due: {p.five_business_day_deadline}</span>
                    </div>
                  </div>
                );
              })}
            </div>
          </div>

          {/* Right 8 cols: Side-by-Side Redaction Diff + Statutory Exemption Log */}
          <div className="lg:col-span-8">
            {selectedPRA && (
              <div className="bg-white rounded-xl border border-slate-200 p-5 shadow-2xs space-y-4">
                <div className="flex flex-wrap items-start justify-between gap-2 border-b border-slate-100 pb-3">
                  <div>
                    <span className="font-mono font-bold text-sm text-slate-900">
                      {selectedPRA.request_id}
                    </span>{" "}
                    <span className="text-xs text-slate-500">
                      • {selectedPRA.requester_name}
                    </span>
                    <p className="text-xs text-slate-700 mt-1">
                      {selectedPRA.request_text}
                    </p>
                  </div>
                  <div className="text-right text-xs font-mono">
                    <div className="font-bold text-slate-900">
                      5-Day Deadline: {selectedPRA.five_business_day_deadline}
                    </div>
                    <div className="text-[11px] text-slate-500">
                      RCW 42.56.520 Mandate
                    </div>
                  </div>
                </div>

                {selectedPRA.escalation_reasons.length > 0 && (
                  <div className="p-3.5 rounded-xl bg-amber-50 border border-amber-300 text-xs text-amber-950 space-y-1">
                    <div className="font-bold flex items-center gap-1.5">
                      <AlertTriangle className="w-4 h-4 text-amber-600" />
                      <span>Mandatory City Attorney / Disclosure Officer Hold</span>
                    </div>
                    <ul className="list-disc pl-5 space-y-0.5 text-[11px]">
                      {selectedPRA.escalation_reasons.map((r, i) => (
                        <li key={i}>{r}</li>
                      ))}
                    </ul>
                  </div>
                )}

                {/* Side-by-Side Original vs. Redacted Documents */}
                {selectedPRA.redacted_documents.map((doc) => (
                  <div
                    key={doc.doc_id}
                    className="rounded-xl border border-slate-200 overflow-hidden"
                  >
                    <div className="px-3.5 py-2 bg-slate-100 border-b border-slate-200 text-xs font-bold flex items-center justify-between">
                      <span>
                        {doc.doc_id} — {doc.title}
                      </span>
                      <span className="font-mono text-[11px] text-slate-600">
                        {doc.redaction_count} span(s) redacted
                      </span>
                    </div>
                    <div className="grid grid-cols-1 md:grid-cols-2 divide-y md:divide-y-0 md:divide-x divide-slate-200 text-[11px] font-mono">
                      <div className="p-3 bg-red-50/30">
                        <div className="text-[10px] font-sans font-bold uppercase text-red-700 mb-1">
                          Unredacted Source Record (Internal Only)
                        </div>
                        <div className="whitespace-pre-wrap leading-relaxed text-slate-700">
                          {doc.original_text}
                        </div>
                      </div>
                      <div className="p-3 bg-emerald-50/30">
                        <div className="text-[10px] font-sans font-bold uppercase text-emerald-800 mb-1">
                          RCW 42.56 Redacted Release Copy
                        </div>
                        <div className="whitespace-pre-wrap leading-relaxed text-slate-900 font-semibold">
                          {doc.redacted_text}
                        </div>
                      </div>
                    </div>
                  </div>
                ))}

                {/* Statutory Exemption Log Table */}
                {selectedPRA.exemption_log.length > 0 && (
                  <div>
                    <div className="text-xs font-bold text-slate-800 mb-1.5">
                      Statutory RCW 42.56.210(3) Exemption Log ({selectedPRA.exemption_log.length})
                    </div>
                    <div className="overflow-x-auto border border-slate-200 rounded-lg">
                      <table className="w-full text-left text-[11px]">
                        <thead className="bg-slate-100 text-slate-600 font-bold">
                          <tr>
                            <th className="p-2">ID</th>
                            <th className="p-2">Category</th>
                            <th className="p-2">Masked Value</th>
                            <th className="p-2">Statutory Citation</th>
                          </tr>
                        </thead>
                        <tbody className="divide-y divide-slate-100">
                          {selectedPRA.exemption_log.map((ex) => (
                            <tr key={ex.entry_id}>
                              <td className="p-2 font-mono font-bold">{ex.entry_id}</td>
                              <td className="p-2">{ex.exemption_category}</td>
                              <td className="p-2 font-mono">{ex.masked_identifier}</td>
                              <td className="p-2 font-mono font-bold text-sky-800">
                                {ex.section_id}
                              </td>
                            </tr>
                          ))}
                        </tbody>
                      </table>
                    </div>
                  </div>
                )}

                {/* Disclosure Officer Sign-Off */}
                <div className="pt-3 border-t border-slate-200 space-y-2">
                  <div className="flex flex-wrap gap-2">
                    <input
                      type="text"
                      value={officerName}
                      onChange={(e) => setOfficerName(e.target.value)}
                      placeholder="Public Disclosure Officer Name"
                      className="px-3 py-1.5 text-xs rounded-lg border border-slate-300 flex-1"
                    />
                    <input
                      type="text"
                      value={officerNote}
                      onChange={(e) => setOfficerNote(e.target.value)}
                      placeholder={
                        selectedPRA.requires_human_escalation
                          ? "Mandatory legal determination note (required for escalated requests)"
                          : "Optional disclosure sign-off note"
                      }
                      className="px-3 py-1.5 text-xs rounded-lg border border-slate-300 flex-[2]"
                    />
                  </div>
                  <div className="flex justify-end">
                    <button
                      onClick={handleSignOffPRA}
                      disabled={busy || selectedPRA.signed_off}
                      className="px-4 py-2 rounded-lg bg-emerald-600 hover:bg-emerald-500 text-white text-xs font-bold flex items-center gap-1.5 disabled:opacity-50"
                    >
                      <ShieldCheck className="w-4 h-4" />
                      <span>
                        {selectedPRA.signed_off
                          ? `Signed Off (${selectedPRA.signed_off_by})`
                          : "Approve Exemption Log & Release Response"}
                      </span>
                    </button>
                  </div>
                </div>
              </div>
            )}
          </div>
        </main>
      )}
    </div>
  );
}

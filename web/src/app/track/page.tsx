"use client";

import React, { useCallback, useEffect, useState } from "react";
import Link from "next/link";
import {
  ArrowLeft,
  CheckCircle2,
  Clock,
  FileText,
  Search,
  ShieldCheck,
  AlertCircle,
} from "lucide-react";
import {
  PublicPermitTracker,
  fetchPublicPermitTrackerApi,
} from "@/lib/api";

const DEMO_PERMIT_IDS = ["CASE-009", "CASE-001", "CASE-024"];

export default function PublicPermitTrackerPage() {
  const [queryId, setQueryId] = useState("CASE-009");
  const [tracker, setTracker] = useState<PublicPermitTracker | null>(null);
  const [showLetter, setShowLetter] = useState(false);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const loadPermit = useCallback(async (id: string) => {
    if (!id.trim()) return;
    setLoading(true);
    setError(null);
    try {
      const res = await fetchPublicPermitTrackerApi(id);
      setTracker(res);
    } catch (err) {
      setTracker(null);
      setError(err instanceof Error ? err.message : "Permit not found");
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    loadPermit("CASE-009");
  }, [loadPermit]);

  return (
    <div className="min-h-screen flex flex-col bg-slate-50">
      <div className="bg-amber-100 border-b border-amber-300 text-amber-950 px-4 py-2 text-xs font-semibold text-center">
        Public Applicant Status Portal — Privacy-Sanitized Read-Only View (Internal Examiner Notes &amp;
        PII Excluded per Municipal Governance Policy)
      </div>

      <header className="bg-slate-900 text-white border-b border-slate-800">
        <div className="max-w-5xl mx-auto px-6 py-4 flex flex-wrap items-center justify-between gap-4">
          <div className="flex items-center gap-3">
            <Link
              href="/"
              className="p-2 rounded-lg bg-slate-800 hover:bg-slate-700 text-slate-300 border border-slate-700"
            >
              <ArrowLeft className="w-4 h-4" />
            </Link>
            <div>
              <h1 className="text-base font-bold tracking-tight">
                Public Building Permit Status &amp; Correction Tracker
              </h1>
              <p className="text-xs text-slate-400">
                Track milestone progress and required plan revisions using your Permit Application ID
              </p>
            </div>
          </div>

          <Link
            href="/precheck"
            className="px-3.5 py-2 rounded-lg bg-violet-600 hover:bg-violet-500 text-white text-xs font-bold"
          >
            Test Revisions in What-If Simulator &rarr;
          </Link>
        </div>
      </header>

      <main className="max-w-5xl w-full mx-auto px-6 py-6 flex-1 space-y-5">
        {/* Search Box */}
        <div className="bg-white rounded-xl border border-slate-200 p-5 shadow-2xs space-y-3">
          <form
            onSubmit={(e) => {
              e.preventDefault();
              loadPermit(queryId);
            }}
            className="flex gap-2"
          >
            <input
              type="text"
              value={queryId}
              onChange={(e) => setQueryId(e.target.value)}
              placeholder="Enter Permit Application ID (e.g. CASE-009)"
              className="flex-1 rounded-lg border border-slate-300 px-3.5 py-2 text-xs font-mono text-slate-900"
            />
            <button
              type="submit"
              disabled={loading}
              className="px-4 py-2 rounded-lg bg-slate-900 hover:bg-slate-800 text-white text-xs font-bold flex items-center gap-1.5"
            >
              <Search className="w-3.5 h-3.5" />
              <span>{loading ? "Looking up..." : "Track Permit"}</span>
            </button>
          </form>

          <div className="flex items-center gap-2 text-xs text-slate-500">
            <span>Sample IDs:</span>
            {DEMO_PERMIT_IDS.map((id) => (
              <button
                key={id}
                type="button"
                onClick={() => {
                  setQueryId(id);
                  loadPermit(id);
                }}
                className="px-2 py-0.5 rounded bg-slate-100 hover:bg-slate-200 font-mono text-slate-800 font-semibold"
              >
                {id}
              </button>
            ))}
          </div>
        </div>

        {error && (
          <div className="p-4 rounded-xl bg-rose-50 border border-rose-200 text-rose-800 text-xs font-medium">
            {error}
          </div>
        )}

        {tracker && (
          <div className="space-y-5">
            {/* Governance Status Banner */}
            <div
              className={`p-4 rounded-xl border flex flex-wrap items-center justify-between gap-3 ${
                tracker.is_official_determination
                  ? "bg-emerald-50 border-emerald-300 text-emerald-950"
                  : "bg-amber-50 border-amber-300 text-amber-950"
              }`}
            >
              <div className="flex items-center gap-2.5">
                <ShieldCheck className="w-5 h-5 shrink-0" />
                <div>
                  <div className="text-xs font-extrabold">{tracker.status_banner}</div>
                  <div className="text-[11px] opacity-85">
                    Application <b>{tracker.application_id}</b> • {tracker.site_address} • Zone{" "}
                    <b>{tracker.zoning_district}</b> • Applicant: <b>{tracker.applicant_initials}</b>
                  </div>
                </div>
              </div>
              <span className="px-2.5 py-1 rounded-full bg-white/80 border border-current/20 text-xs font-mono font-bold">
                {tracker.overall_disposition}
              </span>
            </div>

            {/* 4-Stage Milestone Timeline */}
            <div className="bg-white rounded-xl border border-slate-200 p-5 shadow-2xs space-y-3">
              <h2 className="text-sm font-bold text-slate-900">Permit Review Milestone Timeline</h2>
              <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-3">
                {tracker.milestones.map((m) => (
                  <div
                    key={m.stage}
                    className={`p-3.5 rounded-xl border space-y-1 ${
                      m.state === "COMPLETED"
                        ? "bg-emerald-50/60 border-emerald-200"
                        : m.state === "IN_PROGRESS"
                        ? "bg-sky-50/70 border-sky-200"
                        : "bg-slate-50 border-slate-200"
                    }`}
                  >
                    <div className="flex items-center gap-1.5 text-xs font-bold text-slate-900">
                      {m.state === "COMPLETED" ? (
                        <CheckCircle2 className="w-4 h-4 text-emerald-600 shrink-0" />
                      ) : (
                        <Clock className="w-4 h-4 text-sky-600 shrink-0" />
                      )}
                      <span>{m.stage}</span>
                    </div>
                    <p className="text-[11px] text-slate-600 leading-snug">{m.detail}</p>
                  </div>
                ))}
              </div>
            </div>

            {/* Actionable Corrections */}
            <div className="bg-white rounded-xl border border-slate-200 p-5 shadow-2xs space-y-4">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <div>
                  <h2 className="text-sm font-bold text-slate-900">
                    Required Applicant Plan Revisions ({tracker.actionable_corrections.length})
                  </h2>
                  {tracker.counts.PENDING_SPECIALIST_REVIEW > 0 && (
                    <p className="text-xs text-amber-800 mt-0.5">
                      Note: {tracker.counts.PENDING_SPECIALIST_REVIEW} additional item(s) are
                      currently under internal City Specialist / Planner verification.
                    </p>
                  )}
                </div>
                <button
                  type="button"
                  onClick={() => setShowLetter((s) => !s)}
                  className="px-3 py-1.5 rounded-lg bg-slate-100 hover:bg-slate-200 text-slate-800 text-xs font-semibold flex items-center gap-1.5"
                >
                  <FileText className="w-3.5 h-3.5" />
                  <span>{showLetter ? "View Itemized Checklist" : "View Correction Letter"}</span>
                </button>
              </div>

              {showLetter ? (
                <pre className="p-4 rounded-xl bg-slate-900 text-slate-100 text-xs font-mono whitespace-pre-wrap overflow-x-auto max-h-[520px]">
                  {tracker.applicant_letter_markdown}
                </pre>
              ) : tracker.actionable_corrections.length === 0 ? (
                <div className="p-6 rounded-xl bg-emerald-50/60 border border-emerald-200 text-center text-xs text-emerald-900 font-semibold">
                  No applicant plan revisions are currently flagged on legible sheets ({tracker.counts.PASS}{" "}
                  standards verified compliant).
                </div>
              ) : (
                <div className="space-y-2.5">
                  {tracker.actionable_corrections.map((item, i) => (
                    <div
                      key={`${item.rule_id}-${i}`}
                      className="p-4 rounded-xl bg-rose-50/50 border border-rose-200 space-y-1.5"
                    >
                      <div className="flex flex-wrap items-center justify-between gap-2">
                        <div className="flex items-center gap-1.5 text-xs font-bold text-rose-900">
                          <AlertCircle className="w-4 h-4 text-rose-600" />
                          <span>
                            {item.rule_id} — {item.code_title}
                          </span>
                        </div>
                        <span className="text-[11px] font-mono font-semibold bg-white text-sky-900 px-2 py-0.5 rounded border border-sky-200">
                          {item.section_id}
                          {item.sheet_page ? ` • Sheet Page ${item.sheet_page}` : ""}
                        </span>
                      </div>
                      <p className="text-xs text-slate-800">{item.summary}</p>
                      <p className="text-[11px] text-slate-700 bg-white px-3 py-1.5 rounded border border-rose-100">
                        <b>Required Revision:</b> {item.recommended_action}
                      </p>
                    </div>
                  ))}
                </div>
              )}
            </div>
          </div>
        )}
      </main>
    </div>
  );
}

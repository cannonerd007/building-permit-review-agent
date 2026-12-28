"use client";

import React, { useCallback, useEffect, useState } from "react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import {
  Building2,
  Search,
  Upload,
  AlertTriangle,
  XCircle,
  CheckCircle2,
  Clock,
  ShieldCheck,
  ArrowRight,
  RefreshCw,
  BarChart3,
  BookOpen,
  FileDown,
  Landmark,
  Sliders,
  Briefcase,
} from "lucide-react";
import {
  ApplicationSummary,
  AuditLedgerVerification,
  DashboardKPIs,
  fetchApplications,
  fetchAuditLedgerVerificationApi,
  getApplicationsCsvExportUrl,
} from "@/lib/api";
import { GovernanceBanner } from "@/components/GovernanceBanner";
import { UploadPermitModal } from "@/components/UploadPermitModal";

const DISPOSITION_BADGE: Record<
  string,
  { label: string; classes: string }
> = {
  NEEDS_HUMAN_JUDGMENT: {
    label: "Needs Human Judgment",
    classes: "bg-amber-100 text-amber-900 border border-amber-300",
  },
  CORRECTIONS_REQUIRED: {
    label: "Corrections Required",
    classes: "bg-red-100 text-red-800 border border-red-200",
  },
  READY_FOR_VERIFICATION: {
    label: "Ready for Verification",
    classes: "bg-emerald-100 text-emerald-800 border border-emerald-200",
  },
};

export default function ReviewerDashboardQueuePage() {
  const router = useRouter();
  const [kpis, setKpis] = useState<DashboardKPIs | null>(null);
  const [apps, setApps] = useState<ApplicationSummary[]>([]);
  const [filter, setFilter] = useState<string>("ALL");
  const [permitTypeFilter, setPermitTypeFilter] = useState<string>("ALL");
  const [signedOffOnly, setSignedOffOnly] = useState<boolean>(false);
  const [search, setSearch] = useState<string>("");
  const [loading, setLoading] = useState<boolean>(true);
  const [error, setError] = useState<string | null>(null);
  const [uploadOpen, setUploadOpen] = useState<boolean>(false);
  const [auditVerification, setAuditVerification] =
    useState<AuditLedgerVerification | null>(null);

  const loadQueue = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const res = await fetchApplications({
        disposition: filter,
        permit_type: permitTypeFilter,
        signed_off_only: signedOffOnly,
        search,
      });
      setKpis(res.kpis);
      setApps(res.applications);
      fetchAuditLedgerVerificationApi()
        .then((v) => setAuditVerification(v))
        .catch(() => null);
    } catch (err) {
      setError(
        err instanceof Error
          ? err.message
          : "Cannot connect to FastAPI server on http://127.0.0.1:8000"
      );
    } finally {
      setLoading(false);
    }
  }, [filter, permitTypeFilter, signedOffOnly, search]);

  useEffect(() => {
    loadQueue();
  }, [loadQueue]);

  return (
    <div className="min-h-screen flex flex-col bg-slate-50">
      <GovernanceBanner />

      {/* Top Municipal Navigation Header */}
      <header className="bg-slate-900 text-white border-b border-slate-800">
        <div className="max-w-7xl mx-auto px-6 py-4 flex flex-wrap items-center justify-between gap-4">
          <div className="flex items-center gap-3">
            <div className="p-2.5 rounded-lg bg-sky-500/20 border border-sky-400/30">
              <Building2 className="w-5 h-5 text-sky-400" />
            </div>
            <div>
              <h1 className="text-base font-bold tracking-tight">
                Municipal Building Permit &amp; City Hall AI Copilot
              </h1>
              <p className="text-xs text-slate-400 flex flex-wrap items-center gap-1.5">
                <span>Code Packs:</span>
                <code className="text-sky-300">WA</code>
                <span>•</span>
                <code className="text-violet-300">CA</code>
                <span>•</span>
                <code className="text-amber-300">TX</code>
                <span>•</span>
                <code className="text-orange-300">INDIA NBC</code>
                {auditVerification?.ledger_valid && (
                  <span
                    className="ml-1 inline-flex items-center gap-1 px-2 py-0.5 rounded-full bg-emerald-500/15 text-emerald-300 border border-emerald-500/30 text-[10px] font-mono"
                    title={`SHA-256 Head: ${auditVerification.head_sha256} (${auditVerification.total_audit_events} immutable events)`}
                  >
                    <ShieldCheck className="w-3 h-3" />
                    SHA-256 Ledger Verified ({auditVerification.total_audit_events})
                  </span>
                )}
              </p>
            </div>
          </div>

          <div className="flex items-center gap-2.5 flex-wrap">
            <Link
              href="/studio"
              className="px-3 py-2 rounded-lg bg-orange-500/20 hover:bg-orange-500/30 text-xs font-bold flex items-center gap-1.5 text-orange-300 border border-orange-400/40"
            >
              <Briefcase className="w-3.5 h-3.5" />
              <span>Architect Studio SaaS</span>
            </Link>
            <Link
              href="/code-packs"
              className="px-3 py-2 rounded-lg bg-amber-500/15 hover:bg-amber-500/25 text-xs font-bold flex items-center gap-1.5 text-amber-300 border border-amber-400/30"
            >
              <BookOpen className="w-3.5 h-3.5" />
              <span>Policy &amp; Code Studio</span>
            </Link>
            <Link
              href="/precheck"
              className="px-3 py-2 rounded-lg bg-violet-500/15 hover:bg-violet-500/25 text-xs font-bold flex items-center gap-1.5 text-violet-300 border border-violet-400/30"
            >
              <Sliders className="w-3.5 h-3.5" />
              <span>Applicant Pre-Check &amp; Simulator</span>
            </Link>
            <Link
              href="/track"
              className="px-3 py-2 rounded-lg bg-sky-500/15 hover:bg-sky-500/25 text-xs font-bold flex items-center gap-1.5 text-sky-300 border border-sky-400/30"
            >
              <Search className="w-3.5 h-3.5" />
              <span>Public Permit Tracker</span>
            </Link>
            <Link
              href="/cityhall"
              className="px-3 py-2 rounded-lg bg-emerald-500/15 hover:bg-emerald-500/25 text-xs font-bold flex items-center gap-1.5 text-emerald-300 border border-emerald-500/30"
            >
              <Landmark className="w-3.5 h-3.5" />
              <span>City Hall v2.0: 311 &amp; FOIA</span>
            </Link>
            <Link
              href="/analytics"
              className="px-3 py-2 rounded-lg bg-slate-800 hover:bg-slate-700 text-xs font-semibold flex items-center gap-1.5 text-sky-300 border border-slate-700"
            >
              <BarChart3 className="w-3.5 h-3.5" />
              <span>ROI &amp; Bottlenecks</span>
            </Link>
            <a
              href={getApplicationsCsvExportUrl()}
              className="px-3 py-2 rounded-lg bg-slate-800 hover:bg-slate-700 text-xs font-medium flex items-center gap-1.5 text-slate-200 border border-slate-700"
              title="Download full municipal permit triage register as CSV"
            >
              <FileDown className="w-3.5 h-3.5 text-emerald-400" />
              <span>Export CSV</span>
            </a>
            <button
              onClick={loadQueue}
              className="px-3 py-2 rounded-lg bg-slate-800 hover:bg-slate-700 text-xs font-medium flex items-center gap-1.5 text-slate-200 border border-slate-700"
            >
              <RefreshCw className="w-3.5 h-3.5" />
              <span>Refresh</span>
            </button>
            <button
              onClick={() => setUploadOpen(true)}
              className="px-4 py-2 rounded-lg bg-sky-500 hover:bg-sky-400 text-slate-950 text-xs font-bold flex items-center gap-1.5 shadow"
            >
              <Upload className="w-3.5 h-3.5" />
              <span>Upload Permit Package</span>
            </button>
          </div>
        </div>
      </header>

      <main className="max-w-7xl w-full mx-auto px-6 py-6 space-y-6 flex-1">
        {/* KPI Cards */}
        {kpis && (
          <div className="grid grid-cols-2 md:grid-cols-5 gap-3.5">
            <div className="bg-white rounded-xl p-4 border border-slate-200 shadow-2xs">
              <div className="text-xs text-slate-500 font-medium">
                Total Submittals
              </div>
              <div className="text-2xl font-bold text-slate-900 mt-1">
                {kpis.total_applications}
              </div>
              <div className="text-[11px] text-slate-400 mt-1">
                Avg copilot pass: {kpis.mean_agent_latency_seconds}s
              </div>
            </div>

            <div className="bg-amber-50/70 rounded-xl p-4 border border-amber-200 shadow-2xs">
              <div className="text-xs text-amber-900 font-semibold flex items-center gap-1.5">
                <AlertTriangle className="w-3.5 h-3.5 text-amber-600" />
                <span>Escalation Queue</span>
              </div>
              <div className="text-2xl font-bold text-amber-950 mt-1">
                {kpis.needs_human_judgment}
              </div>
              <div className="text-[11px] text-amber-800/80 mt-1">
                Overlays, scans &amp; conflicts
              </div>
            </div>

            <div className="bg-red-50/60 rounded-xl p-4 border border-red-200 shadow-2xs">
              <div className="text-xs text-red-900 font-semibold flex items-center gap-1.5">
                <XCircle className="w-3.5 h-3.5 text-red-600" />
                <span>Corrections Drafted</span>
              </div>
              <div className="text-2xl font-bold text-red-950 mt-1">
                {kpis.corrections_required}
              </div>
              <div className="text-[11px] text-red-800/80 mt-1">
                Cited letters ready
              </div>
            </div>

            <div className="bg-emerald-50/60 rounded-xl p-4 border border-emerald-200 shadow-2xs">
              <div className="text-xs text-emerald-900 font-semibold flex items-center gap-1.5">
                <CheckCircle2 className="w-3.5 h-3.5 text-emerald-600" />
                <span>Clean Pre-Screen</span>
              </div>
              <div className="text-2xl font-bold text-emerald-950 mt-1">
                {kpis.ready_for_verification}
              </div>
              <div className="text-[11px] text-emerald-800/80 mt-1">
                {kpis.signed_off_count} examiner signed off
              </div>
            </div>

            <div className="bg-slate-900 text-white rounded-xl p-4 border border-slate-800 shadow-2xs col-span-2 md:col-span-1">
              <div className="text-xs text-sky-300 font-semibold flex items-center gap-1.5">
                <Clock className="w-3.5 h-3.5 text-sky-400" />
                <span>Est. Staff Time Saved</span>
              </div>
              <div className="text-2xl font-bold text-white mt-1">
                {kpis.estimated_hours_saved} hrs
              </div>
              <div className="text-[11px] text-slate-400 mt-1">
                vs. 75 min/app manual baseline
              </div>
            </div>
          </div>
        )}

        {/* Filter Bar & Search */}
        <div className="bg-white rounded-xl p-3.5 border border-slate-200 flex flex-wrap items-center justify-between gap-3">
          <div className="flex items-center gap-1.5 flex-wrap">
            {[
              { id: "ALL", label: "All Queue" },
              { id: "NEEDS_HUMAN_JUDGMENT", label: "Needs Human Judgment" },
              { id: "CORRECTIONS_REQUIRED", label: "Corrections Required" },
              { id: "READY_FOR_VERIFICATION", label: "Ready for Verification" },
            ].map((tab) => (
              <button
                key={tab.id}
                onClick={() => {
                  setSignedOffOnly(false);
                  setFilter(tab.id);
                }}
                className={`px-3 py-1.5 rounded-lg text-xs font-semibold transition ${
                  !signedOffOnly && filter === tab.id
                    ? "bg-slate-900 text-white"
                    : "text-slate-600 hover:bg-slate-100"
                }`}
              >
                {tab.label}
              </button>
            ))}
            <button
              onClick={() => setSignedOffOnly(!signedOffOnly)}
              className={`px-3 py-1.5 rounded-lg text-xs font-semibold flex items-center gap-1 transition ${
                signedOffOnly
                  ? "bg-emerald-700 text-white"
                  : "text-slate-600 hover:bg-slate-100"
              }`}
            >
              <ShieldCheck className="w-3.5 h-3.5" />
              <span>Signed Off</span>
            </button>
          </div>

          <div className="flex items-center gap-2 min-w-[260px] flex-1 max-w-md justify-end">
            <select
              value={permitTypeFilter}
              onChange={(e) => setPermitTypeFilter(e.target.value)}
              className="px-2.5 py-1.5 text-xs rounded-lg border border-slate-300 bg-white font-medium text-slate-700"
            >
              <option value="ALL">All Permit Types</option>
              <option value="detached_adu">Detached ADU</option>
              <option value="residential_deck">Residential Deck</option>
            </select>
            <div className="relative flex-1">
              <Search className="w-4 h-4 text-slate-400 absolute left-3 top-1/2 -translate-y-1/2" />
              <input
                type="text"
                value={search}
                onChange={(e) => setSearch(e.target.value)}
                placeholder="Search Case ID, address, APN, or zone..."
                className="w-full pl-9 pr-3 py-1.5 text-xs rounded-lg border border-slate-300 focus:outline-none focus:ring-2 focus:ring-sky-500"
              />
            </div>
          </div>
        </div>

        {/* Queue Table */}
        {error ? (
          <div className="bg-red-50 border border-red-200 rounded-xl p-6 text-sm text-red-800">
            <strong>Backend Connection Error:</strong> {error}. Start the FastAPI server with{" "}
            <code className="bg-red-100 px-1.5 py-0.5 rounded font-mono">
              uv run permit-api
            </code>
            .
          </div>
        ) : loading ? (
          <div className="bg-white border border-slate-200 rounded-xl p-12 text-center text-sm text-slate-500">
            Loading municipal permit review queue...
          </div>
        ) : (
          <div className="bg-white border border-slate-200 rounded-xl overflow-hidden shadow-2xs">
            <div className="overflow-x-auto">
              <table className="w-full text-left border-collapse">
                <thead>
                  <tr className="bg-slate-100/80 border-b border-slate-200 text-[11px] font-bold uppercase text-slate-600 tracking-wider">
                    <th className="py-3 px-4">Application</th>
                    <th className="py-3 px-4">Site Address &amp; Parcel</th>
                    <th className="py-3 px-3">Zone</th>
                    <th className="py-3 px-4">Triage Disposition</th>
                    <th className="py-3 px-4">Findings Breakdown</th>
                    <th className="py-3 px-4">Examiner Status</th>
                    <th className="py-3 px-4 text-right">Workspace</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-slate-100 text-xs">
                  {apps.map((app) => {
                    const badge =
                      DISPOSITION_BADGE[app.overall_disposition] ||
                      DISPOSITION_BADGE.CORRECTIONS_REQUIRED;

                    return (
                      <tr
                        key={app.application_id}
                        className="hover:bg-sky-50/40 transition"
                      >
                        <td className="py-3.5 px-4 font-mono font-bold text-slate-900">
                          <div className="flex items-center gap-1.5">
                            <Link
                              href={`/applications/${app.application_id}`}
                              className="hover:text-sky-700 hover:underline"
                            >
                              {app.application_id}
                            </Link>
                            <span
                              className={`px-1.5 py-0.5 rounded text-[9px] font-bold uppercase ${
                                app.permit_type === "residential_deck"
                                  ? "bg-teal-100 text-teal-800 border border-teal-200"
                                  : "bg-sky-100 text-sky-800 border border-sky-200"
                              }`}
                            >
                              {app.permit_type === "residential_deck" ? "DECK" : "DADU"}
                            </span>
                          </div>
                        </td>
                        <td className="py-3.5 px-4">
                          <div className="font-medium text-slate-900">
                            {app.site_address}
                          </div>
                          <div className="text-[11px] text-slate-500">
                            APN: <span className="font-mono">{app.parcel_apn}</span> •{" "}
                            {app.applicant_name}
                          </div>
                        </td>
                        <td className="py-3.5 px-3">
                          <span className="px-2 py-0.5 rounded bg-slate-100 border border-slate-200 font-mono font-semibold text-slate-700">
                            {app.zoning_district}
                          </span>
                        </td>
                        <td className="py-3.5 px-4">
                          <span
                            className={`px-2.5 py-1 rounded-full text-[11px] font-semibold inline-block ${badge.classes}`}
                          >
                            {badge.label}
                          </span>
                        </td>
                        <td className="py-3.5 px-4">
                          <div className="flex items-center gap-1.5 font-mono text-[11px]">
                            {app.escalate_count > 0 && (
                              <span className="px-2 py-0.5 rounded bg-amber-100 text-amber-900 font-bold">
                                {app.escalate_count} ESC
                              </span>
                            )}
                            {app.fail_count > 0 && (
                              <span className="px-2 py-0.5 rounded bg-red-100 text-red-800 font-bold">
                                {app.fail_count} FAIL
                              </span>
                            )}
                            {app.missing_count > 0 && (
                              <span className="px-2 py-0.5 rounded bg-orange-100 text-orange-800 font-bold">
                                {app.missing_count} MISS
                              </span>
                            )}
                            <span className="px-2 py-0.5 rounded bg-emerald-50 text-emerald-700">
                              {app.pass_count} PASS
                            </span>
                          </div>
                        </td>
                        <td className="py-3.5 px-4">
                          {app.signed_off ? (
                            <span className="inline-flex items-center gap-1 text-emerald-700 font-semibold">
                              <ShieldCheck className="w-3.5 h-3.5" />
                              <span>Signed ({app.signed_off_by})</span>
                            </span>
                          ) : (
                            <span className="text-slate-400">Pending Sign-Off</span>
                          )}
                        </td>
                        <td className="py-3.5 px-4 text-right">
                          <Link
                            href={`/applications/${app.application_id}`}
                            className="inline-flex items-center gap-1 px-3 py-1.5 rounded-lg bg-slate-900 hover:bg-slate-800 text-white font-semibold text-xs"
                          >
                            <span>Review</span>
                            <ArrowRight className="w-3.5 h-3.5" />
                          </Link>
                        </td>
                      </tr>
                    );
                  })}
                  {apps.length === 0 && (
                    <tr>
                      <td
                        colSpan={7}
                        className="py-10 text-center text-slate-500"
                      >
                        No permit applications match the selected filter.
                      </td>
                    </tr>
                  )}
                </tbody>
              </table>
            </div>
          </div>
        )}
      </main>

      <UploadPermitModal
        open={uploadOpen}
        onClose={() => setUploadOpen(false)}
        onUploaded={(newId) => router.push(`/applications/${newId}`)}
      />
    </div>
  );
}

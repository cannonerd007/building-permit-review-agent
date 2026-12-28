"use client";

import React, { useCallback, useEffect, useState } from "react";
import Link from "next/link";
import { useParams } from "next/navigation";
import {
  ArrowLeft,
  AlertTriangle,
  ShieldCheck,
  FileDown,
  Save,
  RotateCcw,
  Crosshair,
  History,
  FileText,
  ListChecks,
  ChevronDown,
  ChevronUp,
  FileUp,
} from "lucide-react";
import {
  API_BASE,
  ApplicationDetail,
  ComplianceFinding,
  FindingStatus,
  ResubmissionDiffReport,
  fetchApplicationDetail,
  overrideFindingApi,
  regenerateLetterApi,
  saveCorrectionLetterApi,
  signOffApplicationApi,
} from "@/lib/api";
import { GovernanceBanner } from "@/components/GovernanceBanner";
import { PlanSheetViewer } from "@/components/PlanSheetViewer";
import { ResubmitModal } from "@/components/ResubmitModal";

const STATUS_META: Record<
  FindingStatus,
  { label: string; pill: string; cardBorder: string }
> = {
  ESCALATE: {
    label: "ESCALATE",
    pill: "bg-amber-500 text-slate-950 font-bold",
    cardBorder: "border-amber-300 bg-amber-50/40",
  },
  FAIL: {
    label: "FAIL",
    pill: "bg-red-600 text-white font-bold",
    cardBorder: "border-red-200 bg-red-50/30",
  },
  MISSING_INFO: {
    label: "MISSING INFO",
    pill: "bg-orange-500 text-white font-bold",
    cardBorder: "border-orange-200 bg-orange-50/30",
  },
  PASS: {
    label: "PASS",
    pill: "bg-emerald-100 text-emerald-800 font-semibold",
    cardBorder: "border-slate-200 bg-white",
  },
};

const ORDER_PRIORITY: Record<FindingStatus, number> = {
  ESCALATE: 0,
  FAIL: 1,
  MISSING_INFO: 2,
  PASS: 3,
};

export default function ApplicationReviewWorkspacePage() {
  const params = useParams<{ id: string }>();
  const appId = decodeURIComponent(params.id);

  const [detail, setDetail] = useState<ApplicationDetail | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  // Split-screen viewer state
  const [activePage, setActivePage] = useState<number>(2);
  const [zoom, setZoom] = useState<number>(1.0);
  const [selectedFindingId, setSelectedFindingId] = useState<string | null>(null);

  // Right-pane console tabs
  const [rightTab, setRightTab] = useState<"FINDINGS" | "LETTER" | "AUDIT">("FINDINGS");
  const [statusFilter, setStatusFilter] = useState<string>("NON_PASS");
  const [expandedTraceId, setExpandedTraceId] = useState<string | null>(null);

  // Finding override form state
  const [editingFindingId, setEditingFindingId] = useState<string | null>(null);
  const [overrideStatus, setOverrideStatus] = useState<FindingStatus>("PASS");
  const [reviewerName, setReviewerName] = useState<string>("J. Martinez (SDCI Senior Examiner)");
  const [overrideReason, setOverrideReason] = useState<string>("");
  const [overrideAction, setOverrideAction] = useState<string>("");
  const [busyAction, setBusyAction] = useState<boolean>(false);
  const [toast, setToast] = useState<string | null>(null);

  // Letter editor, Resubmission & Sign-off modal state
  const [letterDraft, setLetterDraft] = useState<string>("");
  const [signOffModalOpen, setSignOffModalOpen] = useState<boolean>(false);
  const [signOffNotes, setSignOffNotes] = useState<string>("");
  const [resubmitOpen, setResubmitOpen] = useState<boolean>(false);
  const [diffReport, setDiffReport] = useState<ResubmissionDiffReport | null>(null);

  const showToast = (msg: string) => {
    setToast(msg);
    setTimeout(() => setToast(null), 3500);
  };

  const loadDetail = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const data = await fetchApplicationDetail(appId);
      setDetail(data);
      setLetterDraft(data.review_output.correction_letter_markdown || "");

      // Default active sheet to first non-pass finding's evidence page (or Site Plan page 2)
      const firstActionable = [...data.review_output.findings].sort(
        (a, b) => ORDER_PRIORITY[a.status] - ORDER_PRIORITY[b.status]
      )[0];
      if (firstActionable && firstActionable.status !== "PASS") {
        setSelectedFindingId(firstActionable.finding_id);
        if (firstActionable.evidence?.source_page) {
          setActivePage(firstActionable.evidence.source_page);
        }
      } else {
        setStatusFilter("ALL");
        setActivePage(data.sheets.length >= 2 ? 2 : 1);
      }
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to load application");
    } finally {
      setLoading(false);
    }
  }, [appId]);

  useEffect(() => {
    loadDetail();
  }, [loadDetail]);

  function handleFocusFinding(f: ComplianceFinding) {
    setSelectedFindingId(f.finding_id);
    if (f.evidence?.source_page) {
      setActivePage(f.evidence.source_page);
    }
  }

  async function handleSubmitOverride(findingId: string) {
    if (!overrideReason.trim()) {
      showToast("Please enter an audit reason for this determination.");
      return;
    }
    setBusyAction(true);
    try {
      const updated = await overrideFindingApi(appId, findingId, {
        new_status: overrideStatus,
        reviewer_id: reviewerName,
        reason: overrideReason,
        recommended_action: overrideAction || undefined,
        regenerate_letter: true,
      });
      setDetail(updated);
      setLetterDraft(updated.review_output.correction_letter_markdown || "");
      setEditingFindingId(null);
      setOverrideReason("");
      setOverrideAction("");
      showToast(`Saved ${findingId} -> ${overrideStatus} and refreshed Correction Letter.`);
    } catch (err) {
      showToast(err instanceof Error ? err.message : "Override failed");
    } finally {
      setBusyAction(false);
    }
  }

  async function handleSaveLetter() {
    setBusyAction(true);
    try {
      const updated = await saveCorrectionLetterApi(appId, letterDraft, reviewerName);
      setDetail(updated);
      showToast("Saved Correction Letter edits to immutable audit trail.");
    } catch (err) {
      showToast(err instanceof Error ? err.message : "Failed to save letter");
    } finally {
      setBusyAction(false);
    }
  }

  async function handleRegenerateLetter() {
    setBusyAction(true);
    try {
      const updated = await regenerateLetterApi(appId, reviewerName);
      setDetail(updated);
      setLetterDraft(updated.review_output.correction_letter_markdown || "");
      showToast("Regenerated Correction Letter from current findings.");
    } catch (err) {
      showToast(err instanceof Error ? err.message : "Regeneration failed");
    } finally {
      setBusyAction(false);
    }
  }

  async function handleConfirmSignOff(e: React.FormEvent) {
    e.preventDefault();
    setBusyAction(true);
    try {
      const updated = await signOffApplicationApi(appId, reviewerName, signOffNotes);
      setDetail(updated);
      setLetterDraft(updated.review_output.correction_letter_markdown || "");
      setSignOffModalOpen(false);
      showToast(`Application ${appId} officially signed off by ${reviewerName}.`);
    } catch (err) {
      showToast(err instanceof Error ? err.message : "Sign-off failed");
    } finally {
      setBusyAction(false);
    }
  }

  if (loading) {
    return (
      <div className="min-h-screen flex items-center justify-center text-sm text-slate-500">
        Loading application workspace `{appId}`...
      </div>
    );
  }

  if (error || !detail) {
    return (
      <div className="p-8 max-w-xl mx-auto">
        <div className="bg-red-50 border border-red-200 rounded-xl p-5 text-sm text-red-800">
          {error || "Application not found"}
        </div>
        <Link href="/" className="inline-block mt-4 text-xs text-sky-700 hover:underline">
          ← Back to Triage Queue
        </Link>
      </div>
    );
  }

  const findingsSorted = [...detail.review_output.findings].sort(
    (a, b) => ORDER_PRIORITY[a.status] - ORDER_PRIORITY[b.status]
  );
  const visibleFindings = findingsSorted.filter((f) => {
    if (statusFilter === "ALL") return true;
    if (statusFilter === "NON_PASS") return f.status !== "PASS";
    return f.status === statusFilter;
  });

  const unresolvedEscalations = detail.counts.ESCALATE || 0;
  const exportBase = `${API_BASE}/api/applications/${encodeURIComponent(appId)}/export`;
  const erpExportBase = `${API_BASE}/api/applications/${encodeURIComponent(appId)}/erp-export`;
  const redlinePdfUrl = `${API_BASE}/api/applications/${encodeURIComponent(appId)}/redline-pdf?download=true`;

  return (
    <div className="h-screen flex flex-col overflow-hidden bg-slate-100">
      <GovernanceBanner
        signedOff={detail.signed_off}
        signedOffBy={detail.signed_off_by}
        signedOffAt={detail.signed_off_at}
      />

      {/* Workspace Top Bar */}
      <header className="bg-slate-900 text-white px-4 py-2.5 border-b border-slate-800 flex flex-wrap items-center justify-between gap-3 shrink-0">
        <div className="flex items-center gap-3">
          <Link
            href="/"
            className="p-1.5 rounded-lg bg-slate-800 hover:bg-slate-700 text-slate-200 flex items-center gap-1 text-xs font-medium"
          >
            <ArrowLeft className="w-3.5 h-3.5" />
            <span>Queue</span>
          </Link>
          <div>
            <div className="flex items-center gap-2">
              <span className="font-mono font-bold text-sm text-sky-300">
                {detail.application_id}
              </span>
              <span className="text-sm font-semibold">{detail.site_address}</span>
              <span className="px-2 py-0.5 rounded bg-slate-800 text-[11px] font-mono text-slate-300 border border-slate-700">
                Zone: {detail.zoning_district} • APN {detail.parcel_apn}
              </span>
            </div>
          </div>
        </div>

        <div className="flex items-center gap-2">
          <button
            onClick={() => setResubmitOpen(true)}
            className="px-2.5 py-1.5 rounded-lg bg-sky-600 hover:bg-sky-500 text-xs font-bold flex items-center gap-1 text-white"
            title="Upload Cycle #2 revised PDF plan set and auto-verify fixed deficiencies"
          >
            <FileUp className="w-3.5 h-3.5" />
            <span>Cycle #2 Resubmit</span>
          </button>

          {/* Export quick links */}
          <a
            href={redlinePdfUrl}
            className="px-2.5 py-1.5 rounded-lg bg-rose-600/20 hover:bg-rose-600/35 text-xs font-bold flex items-center gap-1 text-rose-200 border border-rose-500/40"
            title="Download Bluebeam-style Visual Redlined Architectural Plan Set PDF with clickable callout annotations"
          >
            <FileDown className="w-3.5 h-3.5 text-rose-400" />
            <span>Redline Plans PDF</span>
          </a>
          <a
            href={`${exportBase}?format=pdf`}
            className="px-2.5 py-1.5 rounded-lg bg-slate-800 hover:bg-slate-700 text-xs font-medium flex items-center gap-1 text-slate-200 border border-slate-700"
          >
            <FileDown className="w-3.5 h-3.5 text-sky-400" />
            <span>Export PDF</span>
          </a>
          <a
            href={`${exportBase}?format=docx`}
            className="px-2.5 py-1.5 rounded-lg bg-slate-800 hover:bg-slate-700 text-xs font-medium flex items-center gap-1 text-slate-200 border border-slate-700"
          >
            <FileDown className="w-3.5 h-3.5 text-sky-400" />
            <span>DOCX</span>
          </a>
          <a
            href={`${erpExportBase}?system=accela&download=true`}
            className="px-2.5 py-1.5 rounded-lg bg-slate-800 hover:bg-slate-700 text-xs font-medium flex items-center gap-1 text-amber-300 border border-slate-700"
            title="Download Accela Civic Platform Construct API v4 sync bundle"
          >
            <FileDown className="w-3.5 h-3.5 text-amber-400" />
            <span>Accela v4</span>
          </a>
          <a
            href={`${erpExportBase}?system=energov&download=true`}
            className="px-2.5 py-1.5 rounded-lg bg-slate-800 hover:bg-slate-700 text-xs font-medium flex items-center gap-1 text-emerald-300 border border-slate-700"
            title="Download Tyler EnerGov PlanReviewCase JSON sync bundle"
          >
            <FileDown className="w-3.5 h-3.5 text-emerald-400" />
            <span>EnerGov</span>
          </a>

          {/* Mandatory Human Examiner Sign-Off Button */}
          <button
            onClick={() => setSignOffModalOpen(true)}
            disabled={unresolvedEscalations > 0}
            title={
              unresolvedEscalations > 0
                ? `Resolve ${unresolvedEscalations} remaining ESCALATE item(s) before signing off`
                : "Complete official Plan Examiner sign-off"
            }
            className={`px-3.5 py-1.5 rounded-lg text-xs font-bold flex items-center gap-1.5 transition ${
              detail.signed_off
                ? "bg-emerald-600 text-white"
                : unresolvedEscalations > 0
                ? "bg-slate-700 text-slate-400 cursor-not-allowed"
                : "bg-emerald-500 hover:bg-emerald-400 text-slate-950 shadow"
            }`}
          >
            <ShieldCheck className="w-4 h-4" />
            <span>
              {detail.signed_off
                ? "Signed Off"
                : unresolvedEscalations > 0
                ? `Resolve ${unresolvedEscalations} Escalation(s) to Sign Off`
                : "Examiner Sign-Off"}
            </span>
          </button>
        </div>
      </header>

      {/* Toast Notification */}
      {toast && (
        <div className="fixed bottom-4 right-4 z-50 bg-slate-900 text-white px-4 py-2.5 rounded-lg shadow-xl border border-slate-700 text-xs font-medium">
          {toast}
        </div>
      )}

      {/* Split-Screen Main Content */}
      <div className="flex-1 grid grid-cols-1 lg:grid-cols-12 min-h-0">
        {/* LEFT PANE (7 cols): Interactive Architectural Plan Sheet Viewer */}
        <div className="lg:col-span-7 h-full min-h-[380px] border-r border-slate-300 overflow-hidden">
          <PlanSheetViewer
            applicationId={detail.application_id}
            sheets={detail.sheets}
            activePage={activePage}
            onSelectPage={setActivePage}
            findings={detail.review_output.findings}
            selectedFindingId={selectedFindingId}
            onSelectFinding={(fid) => {
              const found = detail.review_output.findings.find((x) => x.finding_id === fid);
              if (found) handleFocusFinding(found);
            }}
            zoom={zoom}
            onChangeZoom={setZoom}
          />
        </div>

        {/* RIGHT PANE (5 cols): Findings, Correction Letter Editor & Immutable Audit Trail */}
        <div className="lg:col-span-5 h-full flex flex-col bg-white overflow-hidden">
          {/* Console Navigation Tabs */}
          <div className="px-4 pt-2.5 border-b border-slate-200 bg-slate-50 flex items-center gap-1 shrink-0">
            <button
              onClick={() => setRightTab("FINDINGS")}
              className={`px-3 py-2 text-xs font-bold rounded-t-lg border-b-2 flex items-center gap-1.5 ${
                rightTab === "FINDINGS"
                  ? "border-slate-900 text-slate-900 bg-white"
                  : "border-transparent text-slate-500 hover:text-slate-800"
              }`}
            >
              <ListChecks className="w-3.5 h-3.5" />
              <span>Findings ({detail.review_output.findings.length})</span>
              {unresolvedEscalations > 0 && (
                <span className="px-1.5 py-0.2 rounded-full bg-amber-500 text-slate-950 text-[10px]">
                  {unresolvedEscalations}
                </span>
              )}
            </button>

            <button
              onClick={() => setRightTab("LETTER")}
              className={`px-3 py-2 text-xs font-bold rounded-t-lg border-b-2 flex items-center gap-1.5 ${
                rightTab === "LETTER"
                  ? "border-slate-900 text-slate-900 bg-white"
                  : "border-transparent text-slate-500 hover:text-slate-800"
              }`}
            >
              <FileText className="w-3.5 h-3.5" />
              <span>Correction Letter</span>
            </button>

            <button
              onClick={() => setRightTab("AUDIT")}
              className={`px-3 py-2 text-xs font-bold rounded-t-lg border-b-2 flex items-center gap-1.5 ${
                rightTab === "AUDIT"
                  ? "border-slate-900 text-slate-900 bg-white"
                  : "border-transparent text-slate-500 hover:text-slate-800"
              }`}
            >
              <History className="w-3.5 h-3.5" />
              <span>Audit Log ({detail.audit_events.length})</span>
            </button>
          </div>

          {/* TAB 1: FINDINGS & ESCALATIONS */}
          {rightTab === "FINDINGS" && (
            <div className="flex-1 flex flex-col min-h-0">
              <div className="px-4 py-2.5 border-b border-slate-100 flex flex-wrap items-center gap-1.5 bg-white shrink-0">
                {[
                  {
                    id: "NON_PASS",
                    label: `Action Items (${
                      (detail.counts.ESCALATE || 0) +
                      (detail.counts.FAIL || 0) +
                      (detail.counts.MISSING_INFO || 0)
                    })`,
                  },
                  { id: "ESCALATE", label: `Escalate (${detail.counts.ESCALATE || 0})` },
                  { id: "FAIL", label: `Fail (${detail.counts.FAIL || 0})` },
                  {
                    id: "MISSING_INFO",
                    label: `Missing (${detail.counts.MISSING_INFO || 0})`,
                  },
                  { id: "ALL", label: `All (${detail.review_output.findings.length})` },
                ].map((f) => (
                  <button
                    key={f.id}
                    onClick={() => setStatusFilter(f.id)}
                    className={`px-2.5 py-1 rounded-md text-[11px] font-semibold transition ${
                      statusFilter === f.id
                        ? "bg-slate-900 text-white"
                        : "bg-slate-100 text-slate-600 hover:bg-slate-200"
                    }`}
                  >
                    {f.label}
                  </button>
                ))}
              </div>

              <div className="flex-1 overflow-y-auto p-4 space-y-3">
                {diffReport && (
                  <div
                    className={`p-3 rounded-xl border text-xs space-y-1.5 ${
                      diffReport.all_deficiencies_resolved
                        ? "bg-emerald-50 border-emerald-300 text-emerald-950"
                        : "bg-sky-50 border-sky-300 text-sky-950"
                    }`}
                  >
                    <div className="font-bold flex items-center justify-between">
                      <span>Cycle #2 Resubmission Diff Verified</span>
                      <span className="font-mono text-[11px]">
                        {diffReport.resolved_items.length} Resolved •{" "}
                        {diffReport.unresolved_items.length} Unresolved •{" "}
                        {diffReport.new_regressions.length} Regressions
                      </span>
                    </div>
                    {diffReport.fact_deltas.length > 0 && (
                      <div className="text-[11px] font-mono">
                        Changes:{" "}
                        {diffReport.fact_deltas
                          .map(
                            (d) =>
                              `${d.field}: ${String(d.cycle1_value)} → ${String(d.cycle2_value)}`
                          )
                          .join(" | ")}
                      </div>
                    )}
                  </div>
                )}

                {detail.discrepancies.length > 0 && (
                  <div className="p-3 rounded-lg bg-amber-50 border border-amber-300 text-xs text-amber-950">
                    <div className="font-bold flex items-center gap-1.5 mb-1">
                      <AlertTriangle className="w-4 h-4 text-amber-600" />
                      <span>Form vs. Architectural Drawing Discrepancy Detected</span>
                    </div>
                    <ul className="list-disc pl-5 space-y-0.5 text-[11px]">
                      {detail.discrepancies.map((d, idx) => (
                        <li key={idx}>{d.note || `${d.field}: form=${d.form_value} vs plan=${d.plan_value}`}</li>
                      ))}
                    </ul>
                  </div>
                )}

                {visibleFindings.map((f) => {
                  const meta = STATUS_META[f.status];
                  const isSelected = f.finding_id === selectedFindingId;
                  const isEditing = editingFindingId === f.finding_id;
                  const isTraceOpen = expandedTraceId === f.finding_id;

                  return (
                    <div
                      key={f.finding_id}
                      onClick={() => handleFocusFinding(f)}
                      className={`rounded-xl border p-3.5 transition cursor-pointer ${
                        meta.cardBorder
                      } ${isSelected ? "ring-2 ring-sky-500 shadow-md" : "hover:border-slate-400"}`}
                    >
                      <div className="flex items-start justify-between gap-2">
                        <div>
                          <div className="flex items-center gap-1.5 flex-wrap">
                            <span
                              className={`px-2 py-0.5 rounded text-[10px] tracking-wide ${meta.pill}`}
                            >
                              {meta.label}
                            </span>
                            <span className="font-mono text-[11px] font-bold text-slate-700">
                              {f.finding_id} • {f.rule_id}
                            </span>
                            {f.human_review.status !== "PENDING" && (
                              <span className="px-1.5 py-0.5 rounded bg-sky-100 text-sky-900 border border-sky-300 text-[10px] font-semibold">
                                {f.human_review.status} by {f.human_review.reviewer_id}
                              </span>
                            )}
                          </div>
                          <h3 className="text-xs font-bold text-slate-900 mt-1.5">
                            {f.citation.title}
                          </h3>
                        </div>

                        {f.evidence && (
                          <button
                            type="button"
                            onClick={(e) => {
                              e.stopPropagation();
                              handleFocusFinding(f);
                            }}
                            className="px-2 py-1 rounded bg-slate-900 text-white text-[10px] font-semibold flex items-center gap-1 shrink-0 hover:bg-sky-700"
                            title="Jump to bounding box on PDF sheet"
                          >
                            <Crosshair className="w-3 h-3" />
                            <span>Page {f.evidence.source_page}</span>
                          </button>
                        )}
                      </div>

                      <p className="text-xs text-slate-800 mt-1.5 leading-relaxed">
                        {f.summary}
                      </p>

                      {/* Grounded Code Citation Box */}
                      <div className="mt-2.5 p-2.5 rounded-lg bg-white/90 border border-slate-200 text-[11px]">
                        <div className="font-bold text-slate-900">
                          Code Citation:{" "}
                          <span className="font-mono text-sky-800">
                            {f.citation.section_id}
                          </span>
                        </div>
                        <p className="text-slate-600 italic mt-0.5">
                          &ldquo;{f.citation.excerpt}&rdquo;
                        </p>
                      </div>

                      {f.recommended_action && f.status !== "PASS" && (
                        <div className="mt-2 text-[11px] text-slate-700">
                          <strong>Action:</strong> {f.recommended_action}
                        </div>
                      )}

                      {f.human_review.override_reason && (
                        <div className="mt-2 p-2 rounded bg-sky-50 border border-sky-200 text-[11px] text-sky-950">
                          <strong>Examiner Determination ({f.human_review.reviewer_id}):</strong>{" "}
                          {f.human_review.override_reason}
                        </div>
                      )}

                      {/* Footer Controls: Deterministic Trace + Human Override */}
                      <div
                        className="mt-3 pt-2 border-t border-slate-200/70 flex items-center justify-between gap-2"
                        onClick={(e) => e.stopPropagation()}
                      >
                        <button
                          type="button"
                          onClick={() =>
                            setExpandedTraceId(isTraceOpen ? null : f.finding_id)
                          }
                          className="text-[11px] text-slate-500 hover:text-slate-900 font-medium flex items-center gap-1"
                        >
                          {isTraceOpen ? (
                            <ChevronUp className="w-3.5 h-3.5" />
                          ) : (
                            <ChevronDown className="w-3.5 h-3.5" />
                          )}
                          <span>Calculation Trace</span>
                        </button>

                        <button
                          type="button"
                          onClick={() => {
                            if (isEditing) {
                              setEditingFindingId(null);
                            } else {
                              setEditingFindingId(f.finding_id);
                              setOverrideStatus(
                                f.status === "ESCALATE" ? "PASS" : f.status
                              );
                              setOverrideAction(f.recommended_action || "");
                            }
                          }}
                          className="px-2.5 py-1 rounded-md bg-white border border-slate-300 hover:bg-slate-100 text-[11px] font-semibold text-slate-800"
                        >
                          {f.status === "ESCALATE"
                            ? "Resolve Escalation"
                            : "Override Determination"}
                        </button>
                      </div>

                      {isTraceOpen && (
                        <pre className="mt-2 p-2.5 rounded-lg bg-slate-950 text-slate-100 text-[10px] font-mono overflow-x-auto">
                          {JSON.stringify(f.calculation_trace, null, 2)}
                        </pre>
                      )}

                      {/* Inline Human Examiner Override / Escalation Resolution Form */}
                      {isEditing && (
                        <div
                          onClick={(e) => e.stopPropagation()}
                          className="mt-3 p-3 rounded-lg bg-white border-2 border-slate-800 space-y-2.5"
                        >
                          <div className="text-[11px] font-bold text-slate-900">
                            Examiner Determination for {f.finding_id}
                          </div>
                          <div className="flex flex-wrap gap-1.5">
                            {(
                              [
                                ["PASS", "Approve (PASS)"],
                                ["FAIL", "Confirm Violation (FAIL)"],
                                ["MISSING_INFO", "Request Info (MISSING)"],
                                ["ESCALATE", "Keep Escalated"],
                              ] as [FindingStatus, string][]
                            ).map(([st, lbl]) => (
                              <button
                                key={st}
                                type="button"
                                onClick={() => setOverrideStatus(st)}
                                className={`px-2.5 py-1 rounded text-[11px] font-semibold border ${
                                  overrideStatus === st
                                    ? "bg-slate-900 text-white border-slate-900"
                                    : "bg-slate-50 text-slate-700 border-slate-300"
                                }`}
                              >
                                {lbl}
                              </button>
                            ))}
                          </div>

                          <input
                            type="text"
                            value={reviewerName}
                            onChange={(e) => setReviewerName(e.target.value)}
                            placeholder="Reviewer Name / ID"
                            className="w-full px-2.5 py-1.5 text-xs rounded border border-slate-300"
                          />

                          <textarea
                            rows={2}
                            value={overrideReason}
                            onChange={(e) => setOverrideReason(e.target.value)}
                            placeholder="Mandatory audit reason (e.g., Verified pre-1948 building permit #389112 on microfilm; nonconforming rear yard setback waived per SMC 23.42.022.C)"
                            className="w-full px-2.5 py-1.5 text-xs rounded border border-slate-300"
                          />

                          {overrideStatus !== "PASS" && (
                            <input
                              type="text"
                              value={overrideAction}
                              onChange={(e) => setOverrideAction(e.target.value)}
                              placeholder="Applicant corrective action instruction (included in Correction Letter)"
                              className="w-full px-2.5 py-1.5 text-xs rounded border border-slate-300"
                            />
                          )}

                          <div className="flex justify-end gap-2">
                            <button
                              type="button"
                              onClick={() => setEditingFindingId(null)}
                              className="px-2.5 py-1 text-xs text-slate-600 hover:bg-slate-100 rounded"
                            >
                              Cancel
                            </button>
                            <button
                              type="button"
                              disabled={busyAction}
                              onClick={() => handleSubmitOverride(f.finding_id)}
                              className="px-3 py-1 text-xs font-bold bg-slate-900 text-white rounded hover:bg-slate-800 disabled:opacity-50"
                            >
                              Save Determination
                            </button>
                          </div>
                        </div>
                      )}
                    </div>
                  );
                })}
              </div>
            </div>
          )}

          {/* TAB 2: EDITABLE CORRECTION LETTER & MULTI-FORMAT EXPORT */}
          {rightTab === "LETTER" && (
            <div className="flex-1 flex flex-col min-h-0 p-4 space-y-3">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <div className="flex items-center gap-1.5">
                  <button
                    onClick={handleSaveLetter}
                    disabled={busyAction}
                    className="px-3 py-1.5 rounded-lg bg-slate-900 hover:bg-slate-800 text-white text-xs font-semibold flex items-center gap-1.5"
                  >
                    <Save className="w-3.5 h-3.5" />
                    <span>Save Edits</span>
                  </button>
                  <button
                    onClick={handleRegenerateLetter}
                    disabled={busyAction}
                    className="px-3 py-1.5 rounded-lg bg-slate-100 hover:bg-slate-200 text-slate-700 text-xs font-semibold flex items-center gap-1.5"
                  >
                    <RotateCcw className="w-3.5 h-3.5" />
                    <span>Reset from Findings</span>
                  </button>
                </div>

                <div className="flex items-center gap-1.5">
                  <a
                    href={`${exportBase}?format=pdf`}
                    className="px-2.5 py-1.5 rounded-lg bg-sky-600 hover:bg-sky-500 text-white text-xs font-bold"
                  >
                    PDF
                  </a>
                  <a
                    href={`${exportBase}?format=docx`}
                    className="px-2.5 py-1.5 rounded-lg bg-slate-800 hover:bg-slate-700 text-white text-xs font-bold"
                  >
                    DOCX
                  </a>
                  <a
                    href={`${exportBase}?format=md`}
                    className="px-2.5 py-1.5 rounded-lg bg-slate-200 hover:bg-slate-300 text-slate-800 text-xs font-bold"
                  >
                    MD
                  </a>
                </div>
              </div>

              <textarea
                value={letterDraft}
                onChange={(e) => setLetterDraft(e.target.value)}
                className="flex-1 w-full font-mono text-xs p-3.5 rounded-xl border border-slate-300 bg-slate-50 focus:bg-white focus:outline-none focus:ring-2 focus:ring-sky-500 leading-relaxed resize-none"
              />
            </div>
          )}

          {/* TAB 3: IMMUTABLE AUDIT TRAIL */}
          {rightTab === "AUDIT" && (
            <div className="flex-1 overflow-y-auto p-4 space-y-3">
              <div className="p-3 rounded-lg bg-slate-100 border border-slate-200 text-[11px] text-slate-700">
                <strong>Append-Only Legal Audit Log:</strong> Protected by SQLite immutability
                triggers. Records every agent step, zoomed crop check, code section retrieved,
                and human examiner override.
              </div>

              <div className="space-y-2.5">
                {detail.audit_events.map((ev) => {
                  const isHuman = ev.actor_type === "HUMAN_REVIEWER";
                  return (
                    <div
                      key={ev.event_id}
                      className={`p-3 rounded-xl border text-xs ${
                        isHuman
                          ? "bg-sky-50/70 border-sky-200"
                          : "bg-white border-slate-200"
                      }`}
                    >
                      <div className="flex items-center justify-between gap-2">
                        <span
                          className={`px-2 py-0.5 rounded text-[10px] font-bold ${
                            isHuman
                              ? "bg-sky-700 text-white"
                              : "bg-slate-800 text-slate-100"
                          }`}
                        >
                          #{ev.event_id} • {ev.event_type}
                        </span>
                        <span className="text-[10px] font-mono text-slate-400">
                          {ev.duration_ms !== null ? `${ev.duration_ms} ms • ` : ""}
                          {new Date(ev.timestamp_utc).toLocaleTimeString()}
                        </span>
                      </div>
                      <div className="font-medium text-slate-900 mt-1.5">
                        {ev.summary}
                      </div>
                      <div className="text-[11px] text-slate-500 mt-0.5">
                        Actor: <span className="font-mono">{ev.actor_id}</span>
                      </div>
                    </div>
                  );
                })}
              </div>
            </div>
          )}
        </div>
      </div>

      {/* Cycle #2 Resubmission Modal */}
      <ResubmitModal
        open={resubmitOpen}
        applicationId={detail.application_id}
        initialFormJson={JSON.stringify(detail.form, null, 2)}
        onClose={() => setResubmitOpen(false)}
        onResubmitted={(updated, diff) => {
          setDetail(updated);
          setLetterDraft(updated.review_output.correction_letter_markdown || "");
          setDiffReport(diff);
          setStatusFilter(diff.all_deficiencies_resolved ? "ALL" : "NON_PASS");
          showToast(
            `Cycle #2 verified: ${diff.resolved_items.length} resolved, ${diff.unresolved_items.length} remaining.`
          );
        }}
      />

      {/* Examiner Sign-Off Modal */}
      {signOffModalOpen && (
        <div className="fixed inset-0 z-50 bg-slate-950/60 flex items-center justify-center p-4">
          <form
            onSubmit={handleConfirmSignOff}
            className="bg-white rounded-xl shadow-2xl border border-slate-200 max-w-md w-full p-5 space-y-4"
          >
            <div className="flex items-center gap-2 text-slate-900 font-bold text-sm">
              <ShieldCheck className="w-5 h-5 text-emerald-600" />
              <span>Official Plan Examiner Sign-Off ({detail.application_id})</span>
            </div>
            <p className="text-xs text-slate-600 leading-relaxed">
              Signing off attests that you have verified all automated findings, drawings,
              and code citations for <strong>{detail.site_address}</strong>, and authorizes
              issuance of the Review Report / Correction Letter.
            </p>
            <div>
              <label className="block text-xs font-semibold text-slate-700 mb-1">
                Authorized Plan Examiner Name &amp; Credential
              </label>
              <input
                type="text"
                required
                value={reviewerName}
                onChange={(e) => setReviewerName(e.target.value)}
                className="w-full px-3 py-2 text-xs rounded-lg border border-slate-300"
              />
            </div>
            <div>
              <label className="block text-xs font-semibold text-slate-700 mb-1">
                Examiner Sign-Off Notes (Optional)
              </label>
              <textarea
                rows={3}
                value={signOffNotes}
                onChange={(e) => setSignOffNotes(e.target.value)}
                placeholder="e.g., Verified Cycle #1 zoning correction items against Sheet A1.0 and Sheet A3.0."
                className="w-full px-3 py-2 text-xs rounded-lg border border-slate-300"
              />
            </div>
            <div className="flex justify-end gap-2 pt-2">
              <button
                type="button"
                onClick={() => setSignOffModalOpen(false)}
                className="px-3 py-1.5 text-xs text-slate-600 hover:bg-slate-100 rounded-lg"
              >
                Cancel
              </button>
              <button
                type="submit"
                disabled={busyAction}
                className="px-4 py-1.5 text-xs font-bold bg-emerald-600 hover:bg-emerald-500 text-white rounded-lg"
              >
                Confirm &amp; Sign Off
              </button>
            </div>
          </form>
        </div>
      )}
    </div>
  );
}

"use client";

import React, { useCallback, useEffect, useState } from "react";
import Link from "next/link";
import {
  ArrowLeft,
  Briefcase,
  Building2,
  CheckCircle2,
  FileDown,
  FileText,
  Lock,
  LogOut,
  ShieldCheck,
  Sparkles,
  Upload,
  UserPlus,
  XCircle,
  AlertTriangle,
} from "lucide-react";
import { GovernanceBanner } from "@/components/GovernanceBanner";
import {
  StudioProjectDetail,
  StudioProjectSummary,
  StudioProjectsWorkspaceResponse,
  StudioUser,
  downloadMyStudioRedlinePdfApi,
  fetchMyStudioProjectDetailApi,
  fetchMyStudioProjectsApi,
  getSampleDxfDownloadUrl,
  loginStudioAccountApi,
  registerStudioAccountApi,
  uploadApplicationApi,
  uploadDxfApplicationApi,
} from "@/lib/api";

const TOKEN_STORAGE_KEY = "permit_studio_jwt_v6";

const STUDIO_CODE_PACKS = [
  {
    id: "india_nbc_udcpr_2026",
    label: "India — NBC 2016, Model Building Bye-Laws & AutoDCR / UDCPR",
    badge: "INDIA • 17 Rules",
  },
  {
    id: "seattle_wa_dadu_2026",
    label: "Seattle, WA — Detached ADU (SMC 23.42.022)",
    badge: "US-WA • 18 Rules",
  },
  {
    id: "sanjose_ca_adu_2026",
    label: "San Jose, CA — Detached ADU (SJMC 20.80.175 & CA Gov. Code)",
    badge: "US-CA • 17 Rules",
  },
  {
    id: "austin_tx_adu_2026",
    label: "Austin, TX — HOME Initiative ADU (LDC 25-2-774)",
    badge: "US-TX • 17 Rules",
  },
  {
    id: "seattle_wa_deck_2026",
    label: "Seattle, WA — Residential Deck (SDCI Tip 312)",
    badge: "US-WA • 12 Rules",
  },
];

export default function ArchitectStudioPortalPage() {
  const [authMode, setAuthMode] = useState<"LOGIN" | "REGISTER">("REGISTER");
  const [token, setToken] = useState<string | null>(null);
  const [user, setUser] = useState<StudioUser | null>(null);
  const [workspace, setWorkspace] =
    useState<StudioProjectsWorkspaceResponse | null>(null);
  const [selectedProject, setSelectedProject] =
    useState<StudioProjectDetail | null>(null);

  // Auth form fields
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [fullName, setFullName] = useState("");
  const [studioName, setStudioName] = useState("");
  const [authError, setAuthError] = useState<string | null>(null);
  const [authLoading, setAuthLoading] = useState(false);

  // Studio upload fields
  const [uploadMode, setUploadMode] = useState<"PDF" | "DXF">("DXF");
  const [codePackId, setCodePackId] = useState("india_nbc_udcpr_2026");
  const [siteAddress, setSiteAddress] = useState("Plot 14, Koregaon Park Layout, Pune");
  const [planFile, setPlanFile] = useState<File | null>(null);
  const [uploading, setUploading] = useState(false);
  const [uploadError, setUploadError] = useState<string | null>(null);

  const loadWorkspace = useCallback(async (jwt: string) => {
    try {
      const ws = await fetchMyStudioProjectsApi(jwt);
      setWorkspace(ws);
      setUser(ws.user);
      if (ws.projects.length > 0) {
        const first = await fetchMyStudioProjectDetailApi(
          jwt,
          ws.projects[0].application_id
        );
        setSelectedProject(first);
      }
    } catch {
      window.localStorage.removeItem(TOKEN_STORAGE_KEY);
      setToken(null);
      setUser(null);
      setWorkspace(null);
    }
  }, []);

  useEffect(() => {
    const saved = window.localStorage.getItem(TOKEN_STORAGE_KEY);
    if (saved) {
      setToken(saved);
      loadWorkspace(saved);
    }
  }, [loadWorkspace]);

  async function handleAuthSubmit(e: React.FormEvent) {
    e.preventDefault();
    setAuthError(null);
    setAuthLoading(true);
    try {
      const res =
        authMode === "REGISTER"
          ? await registerStudioAccountApi({
              email,
              password,
              full_name: fullName,
              studio_name: studioName,
            })
          : await loginStudioAccountApi({ email, password });
      window.localStorage.setItem(TOKEN_STORAGE_KEY, res.token);
      setToken(res.token);
      setUser(res.user);
      await loadWorkspace(res.token);
    } catch (err) {
      setAuthError(err instanceof Error ? err.message : "Authentication failed");
    } finally {
      setAuthLoading(false);
    }
  }

  function handleSignOut() {
    window.localStorage.removeItem(TOKEN_STORAGE_KEY);
    setToken(null);
    setUser(null);
    setWorkspace(null);
    setSelectedProject(null);
  }

  async function handleSelectProject(item: StudioProjectSummary) {
    if (!token) return;
    try {
      const det = await fetchMyStudioProjectDetailApi(token, item.application_id);
      setSelectedProject(det);
    } catch (err) {
      setUploadError(
        err instanceof Error ? err.message : "Failed to load project detail"
      );
    }
  }

  async function handleStudioUpload(e: React.FormEvent) {
    e.preventDefault();
    if (!token || !user) return;
    if (!planFile) {
      setUploadError(
        uploadMode === "DXF"
          ? "Select an AutoCAD ASCII .dxf drawing."
          : "Select an architectural .pdf plan set."
      );
      return;
    }
    setUploading(true);
    setUploadError(null);
    try {
      const applicantLabel = `${user.full_name} (${user.studio_name})`;
      const created =
        uploadMode === "DXF"
          ? await uploadDxfApplicationApi(
              planFile,
              codePackId,
              applicantLabel,
              undefined,
              token
            )
          : await uploadApplicationApi(planFile, {
              codePackId,
              permitType:
                codePackId === "seattle_wa_deck_2026"
                  ? "residential_deck"
                  : "detached_adu",
              siteAddress,
              applicantName: applicantLabel,
              lookupLiveGis: codePackId.startsWith("seattle_wa"),
              authToken: token,
            });
      await loadWorkspace(token);
      const det = await fetchMyStudioProjectDetailApi(
        token,
        created.application_id
      );
      setSelectedProject(det);
      setPlanFile(null);
    } catch (err) {
      setUploadError(err instanceof Error ? err.message : "Studio review failed");
    } finally {
      setUploading(false);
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
              className="p-2 rounded-lg bg-slate-800 hover:bg-slate-700 text-slate-300"
              title="Back to Municipal Queue"
            >
              <ArrowLeft className="w-4 h-4" />
            </Link>
            <div className="p-2.5 rounded-lg bg-orange-500/20 border border-orange-400/30">
              <Briefcase className="w-5 h-5 text-orange-300" />
            </div>
            <div>
              <h1 className="text-base font-bold tracking-tight">
                Architect Studio SaaS Workspace (Multi-Tenant Pre-Sanction Cloud)
              </h1>
              <p className="text-xs text-slate-400">
                Private JWT-isolated drawing checks for COA Architects (India NBC / AutoDCR) &amp; US Residential Studios
              </p>
            </div>
          </div>

          {user ? (
            <div className="flex items-center gap-3">
              <div className="text-right">
                <div className="text-xs font-bold text-orange-300">
                  {user.studio_name}
                </div>
                <div className="text-[11px] text-slate-400">
                  {user.full_name} • {user.email}
                </div>
              </div>
              <button
                onClick={handleSignOut}
                className="px-3 py-2 rounded-lg bg-slate-800 hover:bg-slate-700 text-xs font-semibold flex items-center gap-1.5 text-slate-200 border border-slate-700"
              >
                <LogOut className="w-3.5 h-3.5 text-rose-400" />
                <span>Sign Out</span>
              </button>
            </div>
          ) : (
            <Link
              href="/precheck"
              className="px-3 py-2 rounded-lg bg-slate-800 hover:bg-slate-700 text-xs font-semibold text-violet-300 border border-slate-700"
            >
              Try Instant What-If Simulator
            </Link>
          )}
        </div>
      </header>

      <main className="max-w-7xl w-full mx-auto px-6 py-8 flex-1">
        {!token || !user ? (
          <div className="max-w-md mx-auto bg-white rounded-2xl shadow-lg border border-slate-200 overflow-hidden">
            <div className="p-6 bg-slate-900 text-white">
              <div className="inline-flex items-center gap-1.5 px-2.5 py-1 rounded-full bg-orange-500/20 border border-orange-400/30 text-[11px] font-bold text-orange-300 mb-3">
                <Lock className="w-3 h-3" />
                scrypt + HS256 JWT Multi-Tenant Isolation
              </div>
              <h2 className="text-lg font-bold">
                {authMode === "REGISTER"
                  ? "Create Your Architect Studio Workspace"
                  : "Sign In to Architect Studio"}
              </h2>
              <p className="text-xs text-slate-400 mt-1">
                Pre-screen CAD `.DXF` and `.PDF` sanction drawings privately before Municipal / OBPS submission.
              </p>
            </div>

            <div className="flex border-b border-slate-200 bg-slate-50">
              <button
                type="button"
                onClick={() => {
                  setAuthMode("REGISTER");
                  setAuthError(null);
                }}
                className={`flex-1 py-2.5 text-xs font-bold border-b-2 ${
                  authMode === "REGISTER"
                    ? "border-slate-900 text-slate-900 bg-white"
                    : "border-transparent text-slate-500"
                }`}
              >
                New Studio Account
              </button>
              <button
                type="button"
                onClick={() => {
                  setAuthMode("LOGIN");
                  setAuthError(null);
                }}
                className={`flex-1 py-2.5 text-xs font-bold border-b-2 ${
                  authMode === "LOGIN"
                    ? "border-slate-900 text-slate-900 bg-white"
                    : "border-transparent text-slate-500"
                }`}
              >
                Existing Studio Login
              </button>
            </div>

            <form onSubmit={handleAuthSubmit} className="p-6 space-y-4">
              {authError && (
                <div className="p-3 rounded-lg bg-rose-50 border border-rose-200 text-xs text-rose-700">
                  {authError}
                </div>
              )}

              {authMode === "REGISTER" && (
                <>
                  <div>
                    <label className="block text-xs font-semibold text-slate-700 mb-1">
                      Architecture Studio / Firm Name
                    </label>
                    <input
                      type="text"
                      required
                      value={studioName}
                      onChange={(e) => setStudioName(e.target.value)}
                      placeholder="e.g., Deccan Urban Architects LLP"
                      className="w-full px-3 py-2 rounded-lg border border-slate-300 text-sm"
                    />
                  </div>
                  <div>
                    <label className="block text-xs font-semibold text-slate-700 mb-1">
                      Principal Architect / Applicant Name
                    </label>
                    <input
                      type="text"
                      required
                      value={fullName}
                      onChange={(e) => setFullName(e.target.value)}
                      placeholder="e.g., Ar. Priya Deshmukh (COA)"
                      className="w-full px-3 py-2 rounded-lg border border-slate-300 text-sm"
                    />
                  </div>
                </>
              )}

              <div>
                <label className="block text-xs font-semibold text-slate-700 mb-1">
                  Work Email Address
                </label>
                <input
                  type="email"
                  required
                  value={email}
                  onChange={(e) => setEmail(e.target.value)}
                  placeholder="architect@studio.in"
                  className="w-full px-3 py-2 rounded-lg border border-slate-300 text-sm"
                />
              </div>

              <div>
                <label className="block text-xs font-semibold text-slate-700 mb-1">
                  Password (8+ characters)
                </label>
                <input
                  type="password"
                  required
                  minLength={8}
                  value={password}
                  onChange={(e) => setPassword(e.target.value)}
                  placeholder="••••••••••••"
                  className="w-full px-3 py-2 rounded-lg border border-slate-300 text-sm"
                />
              </div>

              <button
                type="submit"
                disabled={authLoading}
                className="w-full py-2.5 rounded-lg bg-slate-900 hover:bg-slate-800 text-white text-xs font-bold flex items-center justify-center gap-2 disabled:opacity-50"
              >
                <UserPlus className="w-4 h-4 text-orange-300" />
                <span>
                  {authLoading
                    ? "Authenticating..."
                    : authMode === "REGISTER"
                      ? "Launch Private Studio Workspace"
                      : "Sign In to Studio"}
                </span>
              </button>
            </form>
          </div>
        ) : (
          <div className="space-y-6">
            {/* Studio KPIs */}
            <div className="grid grid-cols-2 md:grid-cols-5 gap-3">
              <div className="bg-white p-4 rounded-xl border border-slate-200">
                <div className="text-[11px] font-semibold text-slate-500">
                  Studio Projects
                </div>
                <div className="text-2xl font-bold text-slate-900 mt-1">
                  {workspace?.kpis.total_projects ?? 0}
                </div>
              </div>
              <div className="bg-white p-4 rounded-xl border border-emerald-200">
                <div className="text-[11px] font-semibold text-emerald-700">
                  Ready for Sanction
                </div>
                <div className="text-2xl font-bold text-emerald-700 mt-1">
                  {workspace?.kpis.ready_for_verification ?? 0}
                </div>
              </div>
              <div className="bg-white p-4 rounded-xl border border-rose-200">
                <div className="text-[11px] font-semibold text-rose-700">
                  Revisions Needed
                </div>
                <div className="text-2xl font-bold text-rose-700 mt-1">
                  {workspace?.kpis.corrections_required ?? 0}
                </div>
              </div>
              <div className="bg-white p-4 rounded-xl border border-amber-200">
                <div className="text-[11px] font-semibold text-amber-800">
                  NOC / Planner Escalated
                </div>
                <div className="text-2xl font-bold text-amber-800 mt-1">
                  {workspace?.kpis.needs_human_judgment ?? 0}
                </div>
              </div>
              <div className="bg-white p-4 rounded-xl border border-sky-200">
                <div className="text-[11px] font-semibold text-sky-700">
                  Examiner Signed Off
                </div>
                <div className="text-2xl font-bold text-sky-700 mt-1">
                  {workspace?.kpis.signed_off_count ?? 0}
                </div>
              </div>
            </div>

            <div className="grid grid-cols-1 lg:grid-cols-12 gap-6">
              {/* Left Column: New Studio Check + Private Project List */}
              <div className="lg:col-span-5 space-y-5">
                <form
                  onSubmit={handleStudioUpload}
                  className="bg-white rounded-xl border border-slate-200 p-5 space-y-4 shadow-xs"
                >
                  <div className="flex items-center justify-between">
                    <h2 className="text-sm font-bold text-slate-900 flex items-center gap-2">
                      <Sparkles className="w-4 h-4 text-orange-500" />
                      New Pre-Sanction Drawing Check
                    </h2>
                    <div className="flex rounded-lg border border-slate-200 overflow-hidden text-[11px] font-bold">
                      <button
                        type="button"
                        onClick={() => {
                          setUploadMode("DXF");
                          setPlanFile(null);
                        }}
                        className={`px-2.5 py-1 ${
                          uploadMode === "DXF"
                            ? "bg-slate-900 text-white"
                            : "bg-slate-50 text-slate-600"
                        }`}
                      >
                        AutoCAD .DXF
                      </button>
                      <button
                        type="button"
                        onClick={() => {
                          setUploadMode("PDF");
                          setPlanFile(null);
                        }}
                        className={`px-2.5 py-1 ${
                          uploadMode === "PDF"
                            ? "bg-slate-900 text-white"
                            : "bg-slate-50 text-slate-600"
                        }`}
                      >
                        Plan Set .PDF
                      </button>
                    </div>
                  </div>

                  {uploadError && (
                    <div className="p-2.5 rounded-lg bg-rose-50 border border-rose-200 text-xs text-rose-700">
                      {uploadError}
                    </div>
                  )}

                  <div>
                    <label className="block text-xs font-semibold text-slate-700 mb-1">
                      Target Jurisdiction &amp; Bye-Law Pack
                    </label>
                    <select
                      value={codePackId}
                      onChange={(e) => setCodePackId(e.target.value)}
                      className="w-full px-3 py-2 rounded-lg border border-slate-300 text-xs font-medium bg-white"
                    >
                      {STUDIO_CODE_PACKS.map((p) => (
                        <option key={p.id} value={p.id}>
                          [{p.badge}] {p.label}
                        </option>
                      ))}
                    </select>
                  </div>

                  {uploadMode === "PDF" && (
                    <div>
                      <label className="block text-xs font-semibold text-slate-700 mb-1">
                        Plot / Project Address
                      </label>
                      <input
                        type="text"
                        value={siteAddress}
                        onChange={(e) => setSiteAddress(e.target.value)}
                        className="w-full px-3 py-2 rounded-lg border border-slate-300 text-xs"
                      />
                    </div>
                  )}

                  <div>
                    <div className="flex items-center justify-between mb-1">
                      <label className="text-xs font-semibold text-slate-700">
                        {uploadMode === "DXF"
                          ? "Upload AutoCAD .DXF Drawing"
                          : "Upload Architectural .PDF Plan Set"}
                      </label>
                      {uploadMode === "DXF" && (
                        <div className="flex gap-2 text-[11px]">
                          <a
                            href={getSampleDxfDownloadUrl(true)}
                            className="text-emerald-700 font-semibold hover:underline"
                          >
                            Sample Pass .DXF
                          </a>
                          <a
                            href={getSampleDxfDownloadUrl(false)}
                            className="text-rose-700 font-semibold hover:underline"
                          >
                            Sample Violation .DXF
                          </a>
                        </div>
                      )}
                    </div>
                    <input
                      type="file"
                      accept={uploadMode === "DXF" ? ".dxf" : ".pdf,application/pdf"}
                      onChange={(e) => setPlanFile(e.target.files?.[0] || null)}
                      className="w-full text-xs file:mr-3 file:px-3 file:py-1.5 file:rounded-md file:border-0 file:bg-slate-900 file:text-white file:font-semibold"
                    />
                  </div>

                  <button
                    type="submit"
                    disabled={uploading}
                    className="w-full py-2.5 rounded-lg bg-slate-900 hover:bg-slate-800 text-white text-xs font-bold flex items-center justify-center gap-2 disabled:opacity-50"
                  >
                    <Upload className="w-3.5 h-3.5 text-orange-300" />
                    <span>
                      {uploading
                        ? "Running Deterministic Bye-Law & Geometry Check..."
                        : "Run Private Studio Compliance Audit"}
                    </span>
                  </button>
                </form>

                {/* Studio Project List */}
                <div className="bg-white rounded-xl border border-slate-200 overflow-hidden">
                  <div className="px-4 py-3 bg-slate-900 text-white flex items-center justify-between">
                    <span className="text-xs font-bold flex items-center gap-1.5">
                      <ShieldCheck className="w-3.5 h-3.5 text-emerald-400" />
                      {user.studio_name} — Private Projects ({workspace?.projects.length ?? 0})
                    </span>
                  </div>
                  <div className="divide-y divide-slate-100 max-h-96 overflow-y-auto">
                    {!workspace || workspace.projects.length === 0 ? (
                      <div className="p-6 text-center text-xs text-slate-500">
                        No studio projects yet. Download a Sample `.DXF` above and run your first 2-second compliance audit.
                      </div>
                    ) : (
                      workspace.projects.map((p) => (
                        <button
                          key={p.application_id}
                          type="button"
                          onClick={() => handleSelectProject(p)}
                          className={`w-full text-left p-3.5 hover:bg-slate-50 transition ${
                            selectedProject?.application_id === p.application_id
                              ? "bg-orange-50/60 border-l-4 border-orange-500"
                              : ""
                          }`}
                        >
                          <div className="flex items-center justify-between gap-2">
                            <span className="font-mono text-xs font-bold text-slate-900">
                              {p.application_id}
                            </span>
                            <span className="text-[10px] font-bold px-2 py-0.5 rounded-full bg-slate-100 text-slate-700">
                              {p.overall_disposition.replace(/_/g, " ")}
                            </span>
                          </div>
                          <div className="text-xs text-slate-600 mt-1 truncate">
                            {p.site_address}
                          </div>
                          <div className="text-[11px] text-slate-500 mt-1 flex items-center gap-2">
                            <code>{p.jurisdiction}</code>
                            <span>•</span>
                            <span>Zone {p.zoning_district}</span>
                            <span>•</span>
                            <span className="text-emerald-700 font-semibold">
                              {p.pass_count} Pass
                            </span>
                            {p.fail_count > 0 && (
                              <span className="text-rose-700 font-semibold">
                                {p.fail_count} Fail
                              </span>
                            )}
                          </div>
                        </button>
                      ))
                    )}
                  </div>
                </div>
              </div>

              {/* Right Column: Selected Studio Project Audit Report */}
              <div className="lg:col-span-7">
                {!selectedProject ? (
                  <div className="bg-white rounded-xl border border-slate-200 p-10 text-center text-slate-500 text-xs">
                    <Building2 className="w-8 h-8 mx-auto text-slate-300 mb-2" />
                    Select or upload a drawing on the left to inspect rule-by-rule citations, setback margins, and download your stamped Redline PDF.
                  </div>
                ) : (
                  <div className="bg-white rounded-xl border border-slate-200 overflow-hidden shadow-xs">
                    <div className="p-5 bg-slate-900 text-white flex flex-wrap items-center justify-between gap-3">
                      <div>
                        <div className="flex items-center gap-2">
                          <span className="font-mono text-sm font-bold text-orange-300">
                            {selectedProject.application_id}
                          </span>
                          <span className="text-[11px] px-2 py-0.5 rounded bg-slate-800 text-slate-300 font-mono">
                            Zone: {selectedProject.zoning_district}
                          </span>
                        </div>
                        <div className="text-xs text-slate-300 mt-1">
                          {selectedProject.site_address}
                        </div>
                      </div>
                      <button
                        type="button"
                        onClick={() =>
                          token &&
                          downloadMyStudioRedlinePdfApi(
                            token,
                            selectedProject.application_id
                          )
                        }
                        className="px-3 py-2 rounded-lg bg-rose-600 hover:bg-rose-500 text-white text-xs font-bold flex items-center gap-1.5"
                      >
                        <FileDown className="w-3.5 h-3.5" />
                        <span>Download Stamped Redline PDF</span>
                      </button>
                    </div>

                    <div className="p-5 space-y-4 max-h-[70vh] overflow-y-auto">
                      <div className="space-y-2.5">
                        <h3 className="text-xs font-bold uppercase tracking-wider text-slate-500 flex items-center gap-1.5">
                          <FileText className="w-3.5 h-3.5" />
                          Rule-by-Rule Bye-Law &amp; Setback Findings (
                          {selectedProject.review_output.findings.length})
                        </h3>
                        {selectedProject.review_output.findings.map((f) => (
                          <div
                            key={f.finding_id}
                            className="p-3 rounded-lg border border-slate-200 bg-slate-50/70 space-y-1"
                          >
                            <div className="flex items-center justify-between gap-2">
                              <span className="text-xs font-bold text-slate-900">
                                {f.citation.section_id} — {f.citation.title}
                              </span>
                              {f.status === "PASS" ? (
                                <span className="inline-flex items-center gap-1 px-2 py-0.5 rounded-full text-[10px] font-bold bg-emerald-100 text-emerald-800">
                                  <CheckCircle2 className="w-3 h-3" /> PASS
                                </span>
                              ) : f.status === "FAIL" ? (
                                <span className="inline-flex items-center gap-1 px-2 py-0.5 rounded-full text-[10px] font-bold bg-rose-100 text-rose-800">
                                  <XCircle className="w-3 h-3" /> FAIL
                                </span>
                              ) : (
                                <span className="inline-flex items-center gap-1 px-2 py-0.5 rounded-full text-[10px] font-bold bg-amber-100 text-amber-800">
                                  <AlertTriangle className="w-3 h-3" /> {f.status}
                                </span>
                              )}
                            </div>
                            <p className="text-xs text-slate-700">{f.summary}</p>
                            {f.recommended_action && f.status !== "PASS" && (
                              <p className="text-[11px] text-rose-700 font-medium">
                                Action: {f.recommended_action}
                              </p>
                            )}
                          </div>
                        ))}
                      </div>
                    </div>
                  </div>
                )}
              </div>
            </div>
          </div>
        )}
      </main>
    </div>
  );
}

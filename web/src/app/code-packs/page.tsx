"use client";

import React, { useCallback, useEffect, useState } from "react";
import Link from "next/link";
import {
  ArrowLeft,
  BookOpen,
  Search,
  Sparkles,
  Scale,
  TrendingUp,
  FileCode2,
  Cpu,
  Download,
} from "lucide-react";
import { GovernanceBanner } from "@/components/GovernanceBanner";
import {
  CodePackDetailResponse,
  CodePackManifestItem,
  CompiledCodePackBundle,
  OrdinanceImpactReport,
  RagSearchHit,
  compileOrdinanceApi,
  downloadCompiledCodePackZipApi,
  fetchCodePackDetailApi,
  fetchCodePacksListApi,
  fetchSampleOrdinanceApi,
  hotInstallCompiledCodePackApi,
  runOrdinanceImpactApi,
  searchCodePackRagApi,
} from "@/lib/api";

export default function CodePackStudioPage() {
  const [packs, setPacks] = useState<CodePackManifestItem[]>([]);
  const [selectedPackId, setSelectedPackId] = useState<string>("seattle_wa_dadu_2026");
  const [detail, setDetail] = useState<CodePackDetailResponse | null>(null);
  const [activeTab, setActiveTab] = useState<"IMPACT" | "RULES" | "RAG" | "COMPILER">("IMPACT");
  const [error, setError] = useState<string | null>(null);

  // Ordinance-to-Code-Pack Compiler state (v4.0)
  const [compSlug, setCompSlug] = useState("portland_or");
  const [compCityName, setCompCityName] = useState("City of Portland, OR");
  const [compPermitName, setCompPermitName] = useState("Detached ADU (PCC Title 33.205 & RIP2)");
  const [compMarkdown, setCompMarkdown] = useState("");
  const [compiledBundle, setCompiledBundle] = useState<CompiledCodePackBundle | null>(null);
  const [compiling, setCompiling] = useState(false);
  const [hotInstallNotice, setHotInstallNotice] = useState<string | null>(null);
  const [ackDefaultedParams, setAckDefaultedParams] = useState(false);

  // Hybrid RAG Playground state
  const [ragQuery, setRagQuery] = useState<string>("rear yard setback public alley 0 feet");
  const [ragHits, setRagHits] = useState<RagSearchHit[]>([]);
  const [searchingRag, setSearchingRag] = useState(false);

  // Ordinance Amendment Impact Simulator state
  const [rearSetbackFt, setRearSetbackFt] = useState<number>(4.0);
  const [maxGfaSqft, setMaxGfaSqft] = useState<number>(1200);
  const [maxCoveragePct, setMaxCoveragePct] = useState<number>(50.0);
  const [impactReport, setImpactReport] = useState<OrdinanceImpactReport | null>(null);
  const [runningImpact, setRunningImpact] = useState(false);

  useEffect(() => {
    fetchCodePacksListApi()
      .then((items) => setPacks(items))
      .catch((err) => setError(err instanceof Error ? err.message : "Failed to load code packs"));
    fetchSampleOrdinanceApi()
      .then((sample) => {
        setCompSlug(sample.jurisdiction_slug);
        setCompCityName(sample.jurisdiction_name);
        setCompPermitName(sample.permit_type_name);
        setCompMarkdown(sample.ordinance_markdown);
      })
      .catch(() => null);
  }, []);

  async function handleCompileOrdinance(e: React.FormEvent) {
    e.preventDefault();
    setCompiling(true);
    setError(null);
    setHotInstallNotice(null);
    setAckDefaultedParams(false);
    try {
      const res = await compileOrdinanceApi({
        jurisdiction_slug: compSlug,
        jurisdiction_name: compCityName,
        permit_type_name: compPermitName,
        ordinance_markdown: compMarkdown,
      });
      setCompiledBundle(res);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Ordinance compilation failed");
    } finally {
      setCompiling(false);
    }
  }

  async function handleHotInstallLive() {
    setCompiling(true);
    setError(null);
    try {
      const res = await hotInstallCompiledCodePackApi(
        {
          jurisdiction_slug: compSlug,
          jurisdiction_name: compCityName,
          permit_type_name: compPermitName,
          ordinance_markdown: compMarkdown,
        },
        false,
        ackDefaultedParams
      );
      setCompiledBundle(res.bundle);
      setHotInstallNotice(
        `Hot-installed '${res.pack_id}' live into FastAPI runtime (${res.registered_code_packs.length} active packs) with zero restart!`
      );
      const updatedPacks = await fetchCodePacksListApi();
      setPacks(updatedPacks);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Hot-install failed");
    } finally {
      setCompiling(false);
    }
  }

  const loadPackDetail = useCallback(async (packId: string) => {
    setError(null);
    try {
      const d = await fetchCodePackDetailApi(packId);
      setDetail(d);
      const hits = await searchCodePackRagApi(packId, "setback height coverage exemption", 4);
      setRagHits(hits);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to load code pack detail");
    }
  }, []);

  useEffect(() => {
    loadPackDetail(selectedPackId);
  }, [selectedPackId, loadPackDetail]);

  async function handleRagSearch(e: React.FormEvent) {
    e.preventDefault();
    if (!ragQuery.trim()) return;
    setSearchingRag(true);
    setError(null);
    try {
      const hits = await searchCodePackRagApi(selectedPackId, ragQuery, 5);
      setRagHits(hits);
    } catch (err) {
      setError(err instanceof Error ? err.message : "RAG search failed");
    } finally {
      setSearchingRag(false);
    }
  }

  const executeImpact = useCallback(
    async (
      packId: string,
      overrides: Record<string, Record<string, unknown>>
    ) => {
      if (packId === "seattle_wa_cityhall_v2") {
        setImpactReport(null);
        return;
      }
      setRunningImpact(true);
      setError(null);
      try {
        const rep = await runOrdinanceImpactApi(packId, overrides);
        setImpactReport(rep);
      } catch (err) {
        setError(err instanceof Error ? err.message : "Impact simulation failed");
      } finally {
        setRunningImpact(false);
      }
    },
    []
  );

  useEffect(() => {
    if (selectedPackId === "seattle_wa_dadu_2026") {
      executeImpact("seattle_wa_dadu_2026", {
        SETBACK_REAR: { standard_rear_setback_ft: rearSetbackFt },
        AREA_MAX_GFA: { max_chargeable_gfa_sqft: maxGfaSqft },
        COV_MAX_LOT_COVERAGE: { max_lot_coverage_pct: maxCoveragePct },
      });
    } else {
      setImpactReport(null);
    }
  }, [selectedPackId, rearSetbackFt, maxGfaSqft, maxCoveragePct, executeImpact]);

  function applyPolicyPreset(preset: "CA_HARMONIZATION" | "TIGHTEN_COVERAGE" | "STATUS_QUO") {
    setSelectedPackId("seattle_wa_dadu_2026");
    if (preset === "STATUS_QUO") {
      setRearSetbackFt(5.0);
      setMaxGfaSqft(1000);
      setMaxCoveragePct(50.0);
    } else if (preset === "CA_HARMONIZATION") {
      setRearSetbackFt(3.5);
      setMaxGfaSqft(1200);
      setMaxCoveragePct(55.0);
    } else if (preset === "TIGHTEN_COVERAGE") {
      setRearSetbackFt(5.0);
      setMaxGfaSqft(1000);
      setMaxCoveragePct(42.0);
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
              className="p-2 rounded-lg bg-slate-800 hover:bg-slate-700 text-slate-300 border border-slate-700"
            >
              <ArrowLeft className="w-4 h-4" />
            </Link>
            <div>
              <h1 className="text-base font-bold tracking-tight flex items-center gap-2">
                <BookOpen className="w-4 h-4 text-amber-400" />
                <span>
                  Planning Director Policy &amp; Code Pack Studio — Ordinance Impact Simulator
                </span>
              </h1>
              <p className="text-xs text-slate-400">
                Inspect versioned municipal Rule Cards, audit Hybrid BM25 + Vector RRF retrieval, and
                simulate zoning ordinance reforms across real permit submittals
              </p>
            </div>
          </div>

          <div className="flex items-center gap-2">
            <button
              onClick={() => setActiveTab("IMPACT")}
              className={`px-3 py-2 rounded-lg text-xs font-bold flex items-center gap-1.5 border ${
                activeTab === "IMPACT"
                  ? "bg-amber-400 text-slate-950 border-amber-300"
                  : "bg-slate-800 text-slate-300 border-slate-700 hover:bg-slate-700"
              }`}
            >
              <TrendingUp className="w-3.5 h-3.5" />
              <span>Ordinance Impact Simulator</span>
            </button>
            <button
              onClick={() => setActiveTab("RULES")}
              className={`px-3 py-2 rounded-lg text-xs font-bold flex items-center gap-1.5 border ${
                activeTab === "RULES"
                  ? "bg-sky-500 text-slate-950 border-sky-400"
                  : "bg-slate-800 text-slate-300 border-slate-700 hover:bg-slate-700"
              }`}
            >
              <FileCode2 className="w-3.5 h-3.5" />
              <span>Rule Cards &amp; Corpus</span>
            </button>
            <button
              onClick={() => setActiveTab("RAG")}
              className={`px-3 py-2 rounded-lg text-xs font-bold flex items-center gap-1.5 border ${
                activeTab === "RAG"
                  ? "bg-emerald-400 text-slate-950 border-emerald-300"
                  : "bg-slate-800 text-slate-300 border-slate-700 hover:bg-slate-700"
              }`}
            >
              <Search className="w-3.5 h-3.5" />
              <span>Hybrid RAG Inspector</span>
            </button>
            <button
              onClick={() => setActiveTab("COMPILER")}
              className={`px-3 py-2 rounded-lg text-xs font-bold flex items-center gap-1.5 border ${
                activeTab === "COMPILER"
                  ? "bg-violet-500 text-white border-violet-400"
                  : "bg-slate-800 text-slate-300 border-slate-700 hover:bg-slate-700"
              }`}
            >
              <Cpu className="w-3.5 h-3.5" />
              <span>Ordinance Compiler (New City)</span>
            </button>
          </div>
        </div>
      </header>

      <main className="max-w-7xl w-full mx-auto px-6 py-6 flex-1 space-y-5">
        {error && (
          <div className="p-3.5 rounded-xl bg-rose-50 border border-rose-200 text-rose-800 text-xs font-medium">
            {error}
          </div>
        )}

        {/* Active Code Pack Selector Strip */}
        <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-3">
          {packs.map((p) => (
            <button
              key={p.pack_id}
              onClick={() => setSelectedPackId(p.pack_id)}
              className={`p-3.5 rounded-xl border text-left transition space-y-1 ${
                selectedPackId === p.pack_id
                  ? "bg-slate-900 text-white border-slate-900 shadow"
                  : "bg-white text-slate-800 border-slate-200 hover:border-slate-400"
              }`}
            >
              <div className="text-xs font-bold">{p.jurisdiction_name}</div>
              <div className="text-[11px] opacity-85 truncate">{p.permit_type_name}</div>
              <div className="flex items-center justify-between pt-1 text-[10px] font-mono opacity-75">
                <span>{p.pack_id}</span>
                <span>{p.rule_count} rules</span>
              </div>
            </button>
          ))}
        </div>

        {/* TAB 1: ORDINANCE AMENDMENT IMPACT SIMULATOR */}
        {activeTab === "IMPACT" && (
          <div className="grid grid-cols-1 lg:grid-cols-12 gap-6">
            <div className="lg:col-span-5 bg-white rounded-xl border border-slate-200 p-5 shadow-2xs space-y-4">
              <div className="flex items-center justify-between">
                <h2 className="text-sm font-bold text-slate-900">
                  Counterfactual Zoning Amendment Controls
                </h2>
                {impactReport && (
                  <span className="text-[11px] font-mono bg-amber-50 text-amber-900 px-2 py-0.5 rounded border border-amber-200">
                    {impactReport.latency_ms} ms
                  </span>
                )}
              </div>
              <p className="text-xs text-slate-500">
                Simulate City Council zoning ordinance reforms against the stored Seattle DADU
                application portfolio without mutating live production Code Packs.
              </p>

              <div className="flex flex-wrap gap-1.5">
                <button
                  type="button"
                  onClick={() => applyPolicyPreset("CA_HARMONIZATION")}
                  className="px-2.5 py-1.5 rounded-lg text-[11px] font-semibold bg-emerald-50 text-emerald-800 border border-emerald-200 hover:bg-emerald-100 flex items-center gap-1"
                >
                  <Sparkles className="w-3 h-3" />
                  <span>Housing Supply Reform (3.5 ft Rear / 1,200 sqft / 55% Cov)</span>
                </button>
                <button
                  type="button"
                  onClick={() => applyPolicyPreset("TIGHTEN_COVERAGE")}
                  className="px-2.5 py-1.5 rounded-lg text-[11px] font-semibold bg-rose-50 text-rose-800 border border-rose-200 hover:bg-rose-100"
                >
                  Tighten Coverage to 42%
                </button>
                <button
                  type="button"
                  onClick={() => applyPolicyPreset("STATUS_QUO")}
                  className="px-2.5 py-1.5 rounded-lg text-[11px] font-semibold bg-slate-100 text-slate-700 border border-slate-200 hover:bg-slate-200"
                >
                  Reset Status Quo
                </button>
              </div>

              <div className="space-y-3 pt-2 border-t border-slate-100">
                <div>
                  <label className="block text-xs font-semibold text-slate-700 mb-1">
                    <code>SETBACK_REAR.standard_rear_setback_ft</code>:{" "}
                    <b>{rearSetbackFt} ft</b> (Current SMC: 5.0 ft)
                  </label>
                  <input
                    type="range"
                    min={0}
                    max={10}
                    step={0.5}
                    value={rearSetbackFt}
                    onChange={(e) => setRearSetbackFt(Number(e.target.value))}
                    className="w-full accent-amber-500"
                  />
                </div>

                <div>
                  <label className="block text-xs font-semibold text-slate-700 mb-1">
                    <code>AREA_MAX_GFA.max_chargeable_gfa_sqft</code>:{" "}
                    <b>{maxGfaSqft} sq ft</b> (Current SMC: 1,000 sq ft)
                  </label>
                  <input
                    type="range"
                    min={800}
                    max={1500}
                    step={50}
                    value={maxGfaSqft}
                    onChange={(e) => setMaxGfaSqft(Number(e.target.value))}
                    className="w-full accent-amber-500"
                  />
                </div>

                <div>
                  <label className="block text-xs font-semibold text-slate-700 mb-1">
                    <code>COV_MAX_LOT_COVERAGE.max_lot_coverage_pct</code>:{" "}
                    <b>{maxCoveragePct}%</b> (Current SMC: 50.0%)
                  </label>
                  <input
                    type="range"
                    min={35}
                    max={65}
                    step={1}
                    value={maxCoveragePct}
                    onChange={(e) => setMaxCoveragePct(Number(e.target.value))}
                    className="w-full accent-amber-500"
                  />
                </div>
              </div>
            </div>

            <div className="lg:col-span-7 bg-white rounded-xl border border-slate-200 p-5 shadow-2xs space-y-4">
              {!impactReport ? (
                <div className="text-xs text-slate-500 py-10 text-center">
                  {runningImpact
                    ? "Evaluating ordinance amendment across portfolio..."
                    : "Select seattle_wa_dadu_2026 to simulate portfolio impact across the 28 seeded Seattle applications."}
                </div>
              ) : (
                <>
                  <div className="grid grid-cols-2 sm:grid-cols-4 gap-3">
                    <div className="p-3 rounded-xl bg-slate-50 border border-slate-200">
                      <div className="text-[11px] text-slate-500">Portfolio Evaluated</div>
                      <div className="text-xl font-extrabold text-slate-900 mt-0.5">
                        {impactReport.applications_evaluated}
                      </div>
                    </div>
                    <div className="p-3 rounded-xl bg-emerald-50 border border-emerald-200">
                      <div className="text-[11px] text-emerald-800 font-semibold">
                        Ready Submittals
                      </div>
                      <div className="text-xl font-extrabold text-emerald-900 mt-0.5">
                        {impactReport.baseline_ready_count} &rarr; {impactReport.amended_ready_count}
                      </div>
                    </div>
                    <div className="p-3 rounded-xl bg-amber-50 border border-amber-200">
                      <div className="text-[11px] text-amber-900 font-semibold">
                        Net Violation Delta
                      </div>
                      <div className="text-xl font-extrabold text-amber-900 mt-0.5">
                        {impactReport.net_fail_findings_delta > 0
                          ? `+${impactReport.net_fail_findings_delta}`
                          : impactReport.net_fail_findings_delta}
                      </div>
                    </div>
                    <div className="p-3 rounded-xl bg-sky-50 border border-sky-200">
                      <div className="text-[11px] text-sky-900 font-semibold">
                        Staff Hours Saved
                      </div>
                      <div className="text-xl font-extrabold text-sky-900 mt-0.5">
                        {impactReport.estimated_examiner_hours_saved}h
                      </div>
                    </div>
                  </div>

                  <div className="space-y-2">
                    <h3 className="text-xs font-bold text-slate-800">
                      Affected Permit Applications &amp; Rule Verdict Transitions (
                      {impactReport.rule_transitions.length})
                    </h3>
                    {impactReport.rule_transitions.length === 0 ? (
                      <div className="text-xs text-slate-500 py-6 text-center bg-slate-50 rounded-xl border border-slate-200">
                        No rule verdicts flipped relative to baseline ordinance thresholds.
                      </div>
                    ) : (
                      <div className="space-y-2 max-h-[460px] overflow-y-auto pr-1">
                        {impactReport.rule_transitions.map((tr, i) => (
                          <div
                            key={`${tr.application_id}-${tr.rule_id}-${i}`}
                            className={`p-3 rounded-xl border text-xs space-y-1 ${
                              tr.direction === "RELAXED_TO_PASS"
                                ? "bg-emerald-50/70 border-emerald-200"
                                : "bg-rose-50/70 border-rose-200"
                            }`}
                          >
                            <div className="flex items-center justify-between">
                              <span className="font-bold text-slate-900">
                                {tr.application_id} — {tr.site_address}
                              </span>
                              <span className="font-mono text-[11px] font-bold">
                                {tr.rule_id}: {tr.baseline_status} &rarr; {tr.amended_status}
                              </span>
                            </div>
                            <p className="text-[11px] text-slate-700">{tr.amended_summary}</p>
                          </div>
                        ))}
                      </div>
                    )}
                  </div>
                </>
              )}
            </div>
          </div>
        )}

        {/* TAB 2: STRUCTURED RULE CARDS & LEGAL CORPUS */}
        {activeTab === "RULES" && detail && (
          <div className="grid grid-cols-1 lg:grid-cols-2 gap-6">
            <div className="bg-white rounded-xl border border-slate-200 p-5 shadow-2xs space-y-3">
              <h2 className="text-sm font-bold text-slate-900 flex items-center gap-1.5">
                <Scale className="w-4 h-4 text-sky-600" />
                <span>Structured Deterministic Rule Cards ({detail.rules.length})</span>
              </h2>
              <div className="space-y-2.5 max-h-[620px] overflow-y-auto pr-1">
                {detail.rules.map((r) => (
                  <div
                    key={r.rule_id}
                    className="p-3.5 rounded-xl bg-slate-50 border border-slate-200 space-y-1.5"
                  >
                    <div className="flex items-center justify-between gap-2">
                      <span className="text-xs font-bold font-mono text-slate-900">
                        {r.rule_id}
                      </span>
                      <span className="text-[11px] font-mono bg-sky-50 text-sky-800 px-2 py-0.5 rounded border border-sky-200">
                        {r.section_id}
                      </span>
                    </div>
                    <div className="text-xs font-semibold text-slate-800">{r.title}</div>
                    <pre className="text-[11px] bg-slate-900 text-emerald-300 p-2 rounded-lg overflow-x-auto">
                      {JSON.stringify(r.parameters, null, 2)}
                    </pre>
                  </div>
                ))}
              </div>
            </div>

            <div className="bg-white rounded-xl border border-slate-200 p-5 shadow-2xs space-y-3">
              <h2 className="text-sm font-bold text-slate-900">
                Indexed Legal Markdown Corpus ({detail.sections.length} Sections)
              </h2>
              <div className="space-y-2.5 max-h-[620px] overflow-y-auto pr-1">
                {detail.sections.map((s) => (
                  <div
                    key={s.section_id}
                    className="p-3.5 rounded-xl bg-slate-50 border border-slate-200 space-y-1"
                  >
                    <div className="flex items-center justify-between">
                      <span className="text-xs font-bold font-mono text-sky-800">
                        {s.section_id}
                      </span>
                      <span className="text-[10px] font-mono text-slate-400">
                        {s.corpus_file}
                      </span>
                    </div>
                    <div className="text-xs font-semibold text-slate-900">{s.title}</div>
                    <p className="text-xs text-slate-600 leading-relaxed">{s.body}</p>
                  </div>
                ))}
              </div>
            </div>
          </div>
        )}

        {/* TAB 3: LIVE HYBRID BM25 + SUBWORD VECTOR RRF INSPECTOR */}
        {activeTab === "RAG" && (
          <div className="bg-white rounded-xl border border-slate-200 p-5 shadow-2xs space-y-4">
            <form onSubmit={handleRagSearch} className="flex gap-2">
              <input
                type="text"
                value={ragQuery}
                onChange={(e) => setRagQuery(e.target.value)}
                placeholder="Search municipal code sections (e.g. 'alley rear setback', '800 sq ft state exemption', 'attorney-client privilege')..."
                className="flex-1 rounded-lg border border-slate-300 px-3.5 py-2 text-xs text-slate-900"
              />
              <button
                type="submit"
                disabled={searchingRag}
                className="px-4 py-2 rounded-lg bg-slate-900 hover:bg-slate-800 text-white text-xs font-bold flex items-center gap-1.5"
              >
                <Search className="w-3.5 h-3.5" />
                <span>{searchingRag ? "Searching..." : "Run Hybrid RRF Search"}</span>
              </button>
            </form>

            <div className="space-y-2.5">
              {ragHits.map((h, idx) => (
                <div
                  key={h.section_id}
                  className="p-4 rounded-xl bg-slate-50 border border-slate-200 space-y-1.5"
                >
                  <div className="flex flex-wrap items-center justify-between gap-2">
                    <div className="flex items-center gap-2">
                      <span className="px-2 py-0.5 rounded bg-slate-900 text-white text-[11px] font-bold">
                        #{idx + 1}
                      </span>
                      <span className="text-xs font-bold font-mono text-sky-800">
                        {h.section_id}
                      </span>
                      <span className="text-xs font-semibold text-slate-900">{h.title}</span>
                    </div>
                    <div className="flex items-center gap-2 text-[11px] font-mono">
                      <span className="px-2 py-0.5 rounded bg-emerald-50 text-emerald-800 border border-emerald-200">
                        RRF={h.rrf_score}
                      </span>
                      <span className="px-2 py-0.5 rounded bg-slate-200/70 text-slate-700">
                        BM25={h.bm25_score}
                      </span>
                      <span className="px-2 py-0.5 rounded bg-violet-50 text-violet-800 border border-violet-200">
                        Vec={h.vector_score}
                      </span>
                    </div>
                  </div>
                  <p className="text-xs text-slate-700 leading-relaxed">{h.body}</p>
                </div>
              ))}
            </div>
          </div>
        )}

        {/* TAB 4: ORDINANCE-TO-CODE-PACK COMPILER (v4.0) */}
        {activeTab === "COMPILER" && (
          <div className="grid grid-cols-1 lg:grid-cols-12 gap-6">
            <form
              onSubmit={handleCompileOrdinance}
              className="lg:col-span-6 bg-white rounded-xl border border-slate-200 p-5 shadow-2xs space-y-3.5"
            >
              <div>
                <h2 className="text-sm font-bold text-slate-900">
                  Compile Raw Municipal Ordinance &rarr; Grounded Code Pack
                </h2>
                <p className="text-xs text-slate-500 mt-0.5">
                  Paste any US city&apos;s ADU zoning code (pre-loaded with Portland, OR Title
                  33.205) to extract deterministic rule thresholds, enforce 100% legal section
                  citation grounding, run a 17-rule smoke test, and export a ready-to-install{" "}
                  <code>.zip</code> Code Pack.
                </p>
              </div>

              <div className="grid grid-cols-2 gap-3">
                <div>
                  <label className="block text-[11px] font-semibold text-slate-600 mb-1">
                    Jurisdiction Slug
                  </label>
                  <input
                    type="text"
                    value={compSlug}
                    onChange={(e) => setCompSlug(e.target.value)}
                    className="w-full rounded-lg border border-slate-300 px-2.5 py-1.5 text-xs font-mono text-slate-900"
                    required
                  />
                </div>
                <div>
                  <label className="block text-[11px] font-semibold text-slate-600 mb-1">
                    City / Jurisdiction Name
                  </label>
                  <input
                    type="text"
                    value={compCityName}
                    onChange={(e) => setCompCityName(e.target.value)}
                    className="w-full rounded-lg border border-slate-300 px-2.5 py-1.5 text-xs text-slate-900"
                    required
                  />
                </div>
              </div>

              <div>
                <label className="block text-[11px] font-semibold text-slate-600 mb-1">
                  Raw Municipal Ordinance Text / Markdown
                </label>
                <textarea
                  rows={14}
                  value={compMarkdown}
                  onChange={(e) => setCompMarkdown(e.target.value)}
                  className="w-full font-mono text-xs p-3 rounded-lg border border-slate-300 bg-slate-950 text-slate-100"
                  required
                />
              </div>

              <div className="flex items-center gap-2">
                <button
                  type="submit"
                  disabled={compiling}
                  className="flex-1 py-2.5 rounded-lg bg-violet-600 hover:bg-violet-500 text-white text-xs font-bold flex items-center justify-center gap-1.5"
                >
                  <Cpu className="w-3.5 h-3.5" />
                  <span>
                    {compiling ? "Compiling & Grounding Citations..." : "Compile & Smoke-Test Code Pack"}
                  </span>
                </button>
                {compiledBundle && (
                  <>
                    <button
                      type="button"
                      onClick={handleHotInstallLive}
                      disabled={compiling}
                      className="px-3.5 py-2.5 rounded-lg bg-emerald-600 hover:bg-emerald-500 text-white text-xs font-bold flex items-center gap-1.5"
                    >
                      <Sparkles className="w-3.5 h-3.5" />
                      <span>Hot-Install Live</span>
                    </button>
                    <button
                      type="button"
                      onClick={() =>
                        downloadCompiledCodePackZipApi({
                          jurisdiction_slug: compSlug,
                          jurisdiction_name: compCityName,
                          permit_type_name: compPermitName,
                          ordinance_markdown: compMarkdown,
                        })
                      }
                      className="px-3.5 py-2.5 rounded-lg bg-slate-900 hover:bg-slate-800 text-white text-xs font-bold flex items-center gap-1.5"
                    >
                      <Download className="w-3.5 h-3.5 text-emerald-400" />
                      <span>Download .ZIP</span>
                    </button>
                  </>
                )}
              </div>
              {hotInstallNotice && (
                <div className="p-3 rounded-lg bg-emerald-50 border border-emerald-200 text-emerald-900 text-xs font-semibold">
                  {hotInstallNotice}
                </div>
              )}
            </form>

            <div className="lg:col-span-6 bg-white rounded-xl border border-slate-200 p-5 shadow-2xs space-y-4">
              <h2 className="text-sm font-bold text-slate-900">
                Compiled Code Pack Verification &amp; Extracted Parameters
              </h2>
              {!compiledBundle ? (
                <div className="text-xs text-slate-500 py-14 text-center">
                  Click &ldquo;Compile &amp; Smoke-Test Code Pack&rdquo; on the left to generate and
                  validate a new jurisdiction Code Pack.
                </div>
              ) : (
                <div className="space-y-3">
                  <div className="p-3.5 rounded-xl bg-emerald-50 border border-emerald-200 text-xs space-y-1">
                    <div className="font-bold text-emerald-900">
                      Compiled {compiledBundle.pack_id} — 100% Citation Grounding Verified
                    </div>
                    <div className="text-[11px] text-emerald-800">
                      Automated Smoke Test: <b>{compiledBundle.smoke_test_disposition}</b> (
                      {compiledBundle.smoke_test_pass_count}/{compiledBundle.smoke_test_total_rules}{" "}
                      rules passed)
                    </div>
                  </div>

                  {compiledBundle.requires_human_review && (
                    <div className="p-3.5 rounded-xl bg-amber-50 border border-amber-300 text-xs space-y-2">
                      <div className="font-bold text-amber-950">
                        Supervisor Review Required — Defaulted Thresholds:{" "}
                        <code>{(compiledBundle.defaulted_parameters || []).join(", ")}</code>
                      </div>
                      <label className="flex items-center gap-2 text-[11px] text-amber-900 font-semibold cursor-pointer">
                        <input
                          type="checkbox"
                          checked={ackDefaultedParams}
                          onChange={(e) => setAckDefaultedParams(e.target.checked)}
                        />
                        <span>
                          I have verified these defaulted thresholds and authorize hot-install
                        </span>
                      </label>
                    </div>
                  )}

                  <div>
                    <div className="text-xs font-bold text-slate-800 mb-1">
                      Extracted Dimensional Thresholds
                    </div>
                    <pre className="text-[11px] bg-slate-900 text-emerald-300 p-3 rounded-xl overflow-x-auto">
                      {JSON.stringify(compiledBundle.extracted_parameters_summary, null, 2)}
                    </pre>
                  </div>

                  <div>
                    <div className="text-xs font-bold text-slate-800 mb-1">
                      Generated Grounded Rule Cards ({compiledBundle.rules.length})
                    </div>
                    <div className="space-y-1.5 max-h-[300px] overflow-y-auto pr-1">
                      {compiledBundle.rules.map((r) => (
                        <div
                          key={r.rule_id}
                          className="p-2.5 rounded-lg bg-slate-50 border border-slate-200 flex items-center justify-between text-xs"
                        >
                          <div>
                            <span className="font-mono font-bold text-slate-900">{r.rule_id}</span>
                            <span className="text-slate-600 ml-2">{r.title}</span>
                          </div>
                          <span className="font-mono text-[11px] text-sky-800 bg-sky-50 px-2 py-0.5 rounded border border-sky-200">
                            {r.section_id}
                          </span>
                        </div>
                      ))}
                    </div>
                  </div>
                </div>
              )}
            </div>
          </div>
        )}
      </main>
    </div>
  );
}

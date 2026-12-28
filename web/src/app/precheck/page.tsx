"use client";

import React, { useCallback, useEffect, useState } from "react";
import Link from "next/link";
import {
  ArrowLeft,
  CheckCircle2,
  XCircle,
  AlertTriangle,
  Sliders,
  Upload,
  FileText,
  Scale,
  Sparkles,
  Globe2,
} from "lucide-react";
import { GovernanceBanner } from "@/components/GovernanceBanner";
import {
  ComplianceFinding,
  EphemeralPdfPrecheckResult,
  WhatIfSimulationInput,
  WhatIfSimulationResult,
  comparePrecheckCitiesApi,
  runEphemeralPdfPrecheckApi,
  simulatePrecheckApi,
} from "@/lib/api";

const DEFAULT_INPUT: WhatIfSimulationInput = {
  code_pack_id: "seattle_wa_dadu_2026",
  site_address: "4412 Wallingford Ave N",
  parcel_apn: "SIM-2026-01",
  zoning_district: "NR3",
  applicant_name: "Architect Self-Service Pre-Check",
  applicant_signed: true,
  include_site_plan: true,
  include_floor_plan: true,
  include_elevations: true,
  has_north_arrow: true,
  has_scale: true,
  lot_area_sqft: 6000,
  existing_house_footprint_sqft: 1600,
  existing_other_structures_footprint_sqft: 0,
  existing_adu_count: 0,
  proposed_dadu_footprint_sqft: 650,
  proposed_dadu_gfa_sqft: 850,
  attached_garage_sqft: 0,
  bike_storage_sqft: 0,
  proposed_base_height_ft: 16.0,
  proposed_ridge_height_ft: 19.5,
  roof_pitch_rise_per_12: 5.0,
  front_setback_ft: 22.0,
  rear_setback_ft: 5.0,
  side_setback_min_ft: 5.0,
  side_setback_avg_ft: 7.5,
  building_separation_ft: 6.5,
  pedestrian_path_width_ft: 3.5,
  off_street_parking_spaces_proposed: 0,
  abuts_alley: false,
  is_garage_conversion: false,
  proposed_deck_area_sqft: 280,
  deck_height_above_grade_in: 42,
  guardrail_height_in: 36,
  baluster_spacing_in: 3.5,
  deck_is_covered: false,
  eca_flag: null,
  exceptional_tree_conflict: false,
  historic_or_shoreline_overlay: null,
  average_grade_method_ambiguous: false,
};

const PACK_OPTIONS = [
  {
    id: "seattle_wa_dadu_2026",
    label: "Seattle, WA — Detached ADU (SMC 23.42.022)",
    defaultZone: "NR3",
    zones: ["NR", "NR1", "NR2", "NR3", "RSL", "IG1"],
  },
  {
    id: "sanjose_ca_adu_2026",
    label: "San Jose, CA — Detached ADU (SJMC 20.80.175 & CA Gov. Code 66314)",
    defaultZone: "R-1-8",
    zones: ["R-1-8", "R-1-5", "R-1-2", "R-1", "R-2", "R-M", "HI"],
  },
  {
    id: "austin_tx_adu_2026",
    label: "Austin, TX — Detached ADU (LDC 25-2-774 & HOME Initiative)",
    defaultZone: "SF-3",
    zones: ["SF-1", "SF-2", "SF-3", "SF-3-NP", "LI"],
  },
  {
    id: "india_nbc_udcpr_2026",
    label: "India — Residential Plot / Secondary Block (NBC 2016, MBBL & AutoDCR)",
    defaultZone: "R-1",
    zones: ["R-1", "R-2", "RESIDENTIAL", "UDCPR-R", "PLOT-RES", "MIDC"],
  },
  {
    id: "seattle_wa_deck_2026",
    label: "Seattle, WA — Residential Deck (SDCI Tip 312 & SRC R312)",
    defaultZone: "NR3",
    zones: ["NR", "NR1", "NR2", "NR3", "RSL"],
  },
];

function statusBadge(status: string) {
  if (status === "PASS") {
    return (
      <span className="inline-flex items-center gap-1 px-2 py-0.5 rounded-full text-[11px] font-bold bg-emerald-100 text-emerald-800">
        <CheckCircle2 className="w-3 h-3" /> PASS
      </span>
    );
  }
  if (status === "FAIL") {
    return (
      <span className="inline-flex items-center gap-1 px-2 py-0.5 rounded-full text-[11px] font-bold bg-rose-100 text-rose-800">
        <XCircle className="w-3 h-3" /> FAIL
      </span>
    );
  }
  return (
    <span className="inline-flex items-center gap-1 px-2 py-0.5 rounded-full text-[11px] font-bold bg-amber-100 text-amber-800">
      <AlertTriangle className="w-3 h-3" /> {status}
    </span>
  );
}

export default function ApplicantPreCheckPage() {
  const [tab, setTab] = useState<"SIMULATOR" | "PDF_MOCK">("SIMULATOR");
  const [params, setParams] = useState<WhatIfSimulationInput>(DEFAULT_INPUT);
  const [simResult, setSimResult] = useState<WhatIfSimulationResult | null>(null);
  const [cityComparisons, setCityComparisons] = useState<WhatIfSimulationResult[] | null>(null);
  const [showLetter, setShowLetter] = useState(false);
  const [loadingSim, setLoadingSim] = useState(false);
  const [error, setError] = useState<string | null>(null);

  // Ephemeral PDF mock check state
  const [pdfFile, setPdfFile] = useState<File | null>(null);
  const [pdfPackId, setPdfPackId] = useState("seattle_wa_dadu_2026");
  const [pdfAddress, setPdfAddress] = useState("");
  const [pdfResult, setPdfResult] = useState<EphemeralPdfPrecheckResult | null>(null);
  const [loadingPdf, setLoadingPdf] = useState(false);

  const runSimulation = useCallback(async (input: WhatIfSimulationInput) => {
    setLoadingSim(true);
    setError(null);
    try {
      const res = await simulatePrecheckApi(input);
      setSimResult(res);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Simulation failed");
    } finally {
      setLoadingSim(false);
    }
  }, []);

  useEffect(() => {
    const timer = setTimeout(() => {
      runSimulation(params);
    }, 120);
    return () => clearTimeout(timer);
  }, [params, runSimulation]);

  function updateField<K extends keyof WhatIfSimulationInput>(
    key: K,
    val: WhatIfSimulationInput[K]
  ) {
    setCityComparisons(null);
    setParams((prev) => ({ ...prev, [key]: val }));
  }

  function handlePackChange(newPackId: string) {
    const meta = PACK_OPTIONS.find((p) => p.id === newPackId);
    setCityComparisons(null);
    setParams((prev) => ({
      ...prev,
      code_pack_id: newPackId,
      zoning_district: meta ? meta.defaultZone : prev.zoning_district,
    }));
  }

  function applyPreset(preset: "CLEAN" | "CROSS_CITY" | "CA_PREEMPTION") {
    setCityComparisons(null);
    if (preset === "CLEAN") {
      setParams(DEFAULT_INPUT);
      return;
    }
    if (preset === "CROSS_CITY") {
      setParams({
        ...DEFAULT_INPUT,
        rear_setback_ft: 4.2,
        side_setback_min_ft: 4.2,
        side_setback_avg_ft: 5.5,
        proposed_base_height_ft: 17.5,
        proposed_ridge_height_ft: 22.0,
        roof_pitch_rise_per_12: 5.0,
        building_separation_ft: 5.5,
      });
      return;
    }
    if (preset === "CA_PREEMPTION") {
      setParams({
        ...DEFAULT_INPUT,
        code_pack_id: "sanjose_ca_adu_2026",
        zoning_district: "R-1-8",
        lot_area_sqft: 5200,
        existing_house_footprint_sqft: 1550,
        proposed_dadu_footprint_sqft: 750,
        proposed_dadu_gfa_sqft: 750,
        rear_setback_ft: 4.0,
        side_setback_min_ft: 4.0,
        proposed_base_height_ft: 16.0,
        proposed_ridge_height_ft: 18.0,
      });
    }
  }

  async function handleCompareCities() {
    setError(null);
    try {
      const comps = await comparePrecheckCitiesApi(params);
      setCityComparisons(comps);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Cross-city comparison failed");
    }
  }

  async function handlePdfPrecheck(e: React.FormEvent) {
    e.preventDefault();
    if (!pdfFile) return;
    setLoadingPdf(true);
    setError(null);
    try {
      const res = await runEphemeralPdfPrecheckApi(pdfFile, pdfPackId, pdfAddress);
      setPdfResult(res);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Ephemeral PDF pre-check failed");
    } finally {
      setLoadingPdf(false);
    }
  }

  const isDeck = params.code_pack_id === "seattle_wa_deck_2026";
  const currentPackMeta =
    PACK_OPTIONS.find((p) => p.id === params.code_pack_id) || PACK_OPTIONS[0];

  const activeFindings: ComplianceFinding[] =
    tab === "SIMULATOR" ? simResult?.findings || [] : pdfResult?.findings || [];
  const activeDisposition =
    tab === "SIMULATOR" ? simResult?.overall_disposition : pdfResult?.overall_disposition;
  const activeReadiness =
    tab === "SIMULATOR" ? simResult?.readiness_score_pct : pdfResult?.readiness_score_pct;
  const activeCounts =
    tab === "SIMULATOR" ? simResult?.status_counts : pdfResult?.status_counts;
  const activeLetter =
    tab === "SIMULATOR"
      ? simResult?.correction_letter_markdown
      : pdfResult?.correction_letter_markdown;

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
                <Sliders className="w-4 h-4 text-violet-400" />
                <span>
                  Applicant &amp; Architect Pre-Submission Portal — Live &ldquo;What-If&rdquo;
                  Compliance Simulator
                </span>
              </h1>
              <p className="text-xs text-slate-400">
                Catch fixable zoning &amp; building code violations across Seattle, WA and San Jose,
                CA before entering the official City Hall queue
              </p>
            </div>
          </div>

          <div className="flex items-center gap-2">
            <button
              onClick={() => setTab("SIMULATOR")}
              className={`px-3.5 py-2 rounded-lg text-xs font-bold flex items-center gap-1.5 border ${
                tab === "SIMULATOR"
                  ? "bg-violet-500 text-white border-violet-400"
                  : "bg-slate-800 text-slate-300 border-slate-700 hover:bg-slate-700"
              }`}
            >
              <Sliders className="w-3.5 h-3.5" />
              <span>Live What-If Simulator</span>
            </button>
            <button
              onClick={() => setTab("PDF_MOCK")}
              className={`px-3.5 py-2 rounded-lg text-xs font-bold flex items-center gap-1.5 border ${
                tab === "PDF_MOCK"
                  ? "bg-sky-500 text-slate-950 border-sky-400"
                  : "bg-slate-800 text-slate-300 border-slate-700 hover:bg-slate-700"
              }`}
            >
              <Upload className="w-3.5 h-3.5" />
              <span>Private PDF Mock Plan Check</span>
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

        <div className="grid grid-cols-1 lg:grid-cols-12 gap-6">
          {/* LEFT PANE: Interactive Controls or PDF Upload */}
          <div className="lg:col-span-5 space-y-4">
            {tab === "SIMULATOR" ? (
              <div className="bg-white rounded-xl border border-slate-200 p-5 shadow-2xs space-y-4">
                <div className="flex items-center justify-between">
                  <h2 className="text-sm font-bold text-slate-900">
                    1. Select Jurisdiction &amp; Permit Pack
                  </h2>
                  <span className="text-[11px] font-mono text-violet-700 bg-violet-50 px-2 py-0.5 rounded border border-violet-200">
                    {simResult ? `${simResult.latency_ms} ms` : "..."}
                  </span>
                </div>

                <select
                  value={params.code_pack_id}
                  onChange={(e) => handlePackChange(e.target.value)}
                  className="w-full rounded-lg border border-slate-300 px-3 py-2 text-xs font-semibold text-slate-900 bg-slate-50"
                >
                  {PACK_OPTIONS.map((p) => (
                    <option key={p.id} value={p.id}>
                      {p.label}
                    </option>
                  ))}
                </select>

                {/* Quick Demo Presets */}
                <div className="space-y-1.5">
                  <div className="text-[11px] font-semibold text-slate-500 uppercase tracking-wider">
                    One-Click Demo Scenarios
                  </div>
                  <div className="flex flex-wrap gap-1.5">
                    <button
                      type="button"
                      onClick={() => applyPreset("CLEAN")}
                      className="px-2.5 py-1.5 rounded-lg text-[11px] font-semibold bg-emerald-50 text-emerald-800 border border-emerald-200 hover:bg-emerald-100"
                    >
                      Compliant Baseline
                    </button>
                    <button
                      type="button"
                      onClick={() => applyPreset("CROSS_CITY")}
                      className="px-2.5 py-1.5 rounded-lg text-[11px] font-semibold bg-violet-50 text-violet-800 border border-violet-200 hover:bg-violet-100 flex items-center gap-1"
                    >
                      <Sparkles className="w-3 h-3" />
                      <span>4.2 ft Setback / 22 ft Ridge Split</span>
                    </button>
                    <button
                      type="button"
                      onClick={() => applyPreset("CA_PREEMPTION")}
                      className="px-2.5 py-1.5 rounded-lg text-[11px] font-semibold bg-amber-50 text-amber-900 border border-amber-200 hover:bg-amber-100"
                    >
                      CA 800 sqft State Preemption
                    </button>
                  </div>
                </div>

                {/* Zoning & Lot */}
                <div className="grid grid-cols-2 gap-3 pt-2 border-t border-slate-100">
                  <div>
                    <label className="block text-[11px] font-semibold text-slate-600 mb-1">
                      Zoning District
                    </label>
                    <select
                      value={params.zoning_district || currentPackMeta.defaultZone}
                      onChange={(e) => updateField("zoning_district", e.target.value)}
                      className="w-full rounded-lg border border-slate-300 px-2.5 py-1.5 text-xs text-slate-900"
                    >
                      {currentPackMeta.zones.map((z) => (
                        <option key={z} value={z}>
                          {z}
                        </option>
                      ))}
                    </select>
                  </div>
                  <div>
                    <label className="block text-[11px] font-semibold text-slate-600 mb-1">
                      Lot Area (sq ft): <b>{params.lot_area_sqft.toLocaleString()}</b>
                    </label>
                    <input
                      type="range"
                      min={2500}
                      max={12000}
                      step={100}
                      value={params.lot_area_sqft}
                      onChange={(e) => updateField("lot_area_sqft", Number(e.target.value))}
                      className="w-full accent-violet-600"
                    />
                  </div>
                </div>

                <div>
                  <label className="block text-[11px] font-semibold text-slate-600 mb-1">
                    Existing Primary House Footprint:{" "}
                    <b>{params.existing_house_footprint_sqft} sq ft</b>
                  </label>
                  <input
                    type="range"
                    min={600}
                    max={3500}
                    step={50}
                    value={params.existing_house_footprint_sqft}
                    onChange={(e) =>
                      updateField("existing_house_footprint_sqft", Number(e.target.value))
                    }
                    className="w-full accent-violet-600"
                  />
                </div>

                {!isDeck ? (
                  <>
                    <div className="grid grid-cols-2 gap-3 pt-2 border-t border-slate-100">
                      <div>
                        <label className="block text-[11px] font-semibold text-slate-600 mb-1">
                          ADU Gross Floor Area: <b>{params.proposed_dadu_gfa_sqft} sq ft</b>
                        </label>
                        <input
                          type="range"
                          min={250}
                          max={1400}
                          step={25}
                          value={params.proposed_dadu_gfa_sqft}
                          onChange={(e) =>
                            updateField("proposed_dadu_gfa_sqft", Number(e.target.value))
                          }
                          className="w-full accent-violet-600"
                        />
                      </div>
                      <div>
                        <label className="block text-[11px] font-semibold text-slate-600 mb-1">
                          ADU Footprint: <b>{params.proposed_dadu_footprint_sqft} sq ft</b>
                        </label>
                        <input
                          type="range"
                          min={250}
                          max={1300}
                          step={25}
                          value={params.proposed_dadu_footprint_sqft}
                          onChange={(e) =>
                            updateField("proposed_dadu_footprint_sqft", Number(e.target.value))
                          }
                          className="w-full accent-violet-600"
                        />
                      </div>
                    </div>

                    <div className="grid grid-cols-2 gap-3">
                      <div>
                        <label className="block text-[11px] font-semibold text-slate-600 mb-1">
                          Base / Eave Height: <b>{params.proposed_base_height_ft} ft</b>
                        </label>
                        <input
                          type="range"
                          min={10}
                          max={36}
                          step={0.5}
                          value={params.proposed_base_height_ft}
                          onChange={(e) =>
                            updateField("proposed_base_height_ft", Number(e.target.value))
                          }
                          className="w-full accent-violet-600"
                        />
                      </div>
                      <div>
                        <label className="block text-[11px] font-semibold text-slate-600 mb-1">
                          Ridge Height: <b>{params.proposed_ridge_height_ft} ft</b>
                        </label>
                        <input
                          type="range"
                          min={12}
                          max={40}
                          step={0.5}
                          value={params.proposed_ridge_height_ft}
                          onChange={(e) =>
                            updateField("proposed_ridge_height_ft", Number(e.target.value))
                          }
                          className="w-full accent-violet-600"
                        />
                      </div>
                    </div>

                    <div className="grid grid-cols-2 gap-3 pt-2 border-t border-slate-100">
                      <div>
                        <label className="block text-[11px] font-semibold text-slate-600 mb-1">
                          Rear Setback: <b>{params.rear_setback_ft} ft</b>
                        </label>
                        <input
                          type="range"
                          min={0}
                          max={15}
                          step={0.2}
                          value={params.rear_setback_ft}
                          onChange={(e) =>
                            updateField("rear_setback_ft", Number(e.target.value))
                          }
                          className="w-full accent-violet-600"
                        />
                      </div>
                      <div>
                        <label className="block text-[11px] font-semibold text-slate-600 mb-1">
                          Side Setback (Min): <b>{params.side_setback_min_ft} ft</b>
                        </label>
                        <input
                          type="range"
                          min={0}
                          max={15}
                          step={0.2}
                          value={params.side_setback_min_ft}
                          onChange={(e) =>
                            updateField("side_setback_min_ft", Number(e.target.value))
                          }
                          className="w-full accent-violet-600"
                        />
                      </div>
                    </div>

                    <div className="grid grid-cols-3 gap-2">
                      <div>
                        <label className="block text-[11px] font-semibold text-slate-600 mb-1">
                          Front: <b>{params.front_setback_ft} ft</b>
                        </label>
                        <input
                          type="range"
                          min={5}
                          max={35}
                          step={1}
                          value={params.front_setback_ft}
                          onChange={(e) =>
                            updateField("front_setback_ft", Number(e.target.value))
                          }
                          className="w-full accent-violet-600"
                        />
                      </div>
                      <div>
                        <label className="block text-[11px] font-semibold text-slate-600 mb-1">
                          House Sep: <b>{params.building_separation_ft} ft</b>
                        </label>
                        <input
                          type="range"
                          min={2}
                          max={15}
                          step={0.5}
                          value={params.building_separation_ft}
                          onChange={(e) =>
                            updateField("building_separation_ft", Number(e.target.value))
                          }
                          className="w-full accent-violet-600"
                        />
                      </div>
                      <div>
                        <label className="block text-[11px] font-semibold text-slate-600 mb-1">
                          Access Path: <b>{params.pedestrian_path_width_ft} ft</b>
                        </label>
                        <input
                          type="range"
                          min={2}
                          max={6}
                          step={0.25}
                          value={params.pedestrian_path_width_ft}
                          onChange={(e) =>
                            updateField("pedestrian_path_width_ft", Number(e.target.value))
                          }
                          className="w-full accent-violet-600"
                        />
                      </div>
                    </div>
                  </>
                ) : (
                  <div className="space-y-3 pt-2 border-t border-slate-100">
                    <div className="grid grid-cols-2 gap-3">
                      <div>
                        <label className="block text-[11px] font-semibold text-slate-600 mb-1">
                          Deck Area: <b>{params.proposed_deck_area_sqft} sq ft</b>
                        </label>
                        <input
                          type="range"
                          min={80}
                          max={1500}
                          step={20}
                          value={params.proposed_deck_area_sqft}
                          onChange={(e) =>
                            updateField("proposed_deck_area_sqft", Number(e.target.value))
                          }
                          className="w-full accent-violet-600"
                        />
                      </div>
                      <div>
                        <label className="block text-[11px] font-semibold text-slate-600 mb-1">
                          Height Above Grade: <b>{params.deck_height_above_grade_in}&quot;</b>
                        </label>
                        <input
                          type="range"
                          min={8}
                          max={120}
                          step={2}
                          value={params.deck_height_above_grade_in}
                          onChange={(e) =>
                            updateField("deck_height_above_grade_in", Number(e.target.value))
                          }
                          className="w-full accent-violet-600"
                        />
                      </div>
                    </div>
                    <div className="grid grid-cols-2 gap-3">
                      <div>
                        <label className="block text-[11px] font-semibold text-slate-600 mb-1">
                          Guardrail Height: <b>{params.guardrail_height_in ?? 0}&quot;</b>
                        </label>
                        <input
                          type="range"
                          min={24}
                          max={44}
                          step={1}
                          value={params.guardrail_height_in ?? 36}
                          onChange={(e) =>
                            updateField("guardrail_height_in", Number(e.target.value))
                          }
                          className="w-full accent-violet-600"
                        />
                      </div>
                      <div>
                        <label className="block text-[11px] font-semibold text-slate-600 mb-1">
                          Baluster Spacing: <b>{params.baluster_spacing_in ?? 3.5}&quot;</b>
                        </label>
                        <input
                          type="range"
                          min={2.0}
                          max={6.0}
                          step={0.25}
                          value={params.baluster_spacing_in ?? 3.5}
                          onChange={(e) =>
                            updateField("baluster_spacing_in", Number(e.target.value))
                          }
                          className="w-full accent-violet-600"
                        />
                      </div>
                    </div>
                  </div>
                )}

                {/* Site Flags & Overlays */}
                <div className="pt-2 border-t border-slate-100 grid grid-cols-2 gap-2 text-xs text-slate-700">
                  <label className="flex items-center gap-2 cursor-pointer">
                    <input
                      type="checkbox"
                      checked={params.abuts_alley}
                      onChange={(e) => updateField("abuts_alley", e.target.checked)}
                    />
                    <span>Abuts Public Alley (0 ft Rear)</span>
                  </label>
                  <label className="flex items-center gap-2 cursor-pointer">
                    <input
                      type="checkbox"
                      checked={params.is_garage_conversion}
                      onChange={(e) => updateField("is_garage_conversion", e.target.checked)}
                    />
                    <span>Garage Conversion Waiver</span>
                  </label>
                  <label className="flex items-center gap-2 cursor-pointer">
                    <input
                      type="checkbox"
                      checked={Boolean(params.eca_flag)}
                      onChange={(e) =>
                        updateField(
                          "eca_flag",
                          e.target.checked ? "Steep Slope / WUI Hazard Zone" : null
                        )
                      }
                    />
                    <span>ECA / WUI Fire Hazard Zone</span>
                  </label>
                  <label className="flex items-center gap-2 cursor-pointer">
                    <input
                      type="checkbox"
                      checked={Boolean(params.historic_or_shoreline_overlay)}
                      onChange={(e) =>
                        updateField(
                          "historic_or_shoreline_overlay",
                          e.target.checked ? "Historic Landmark / FEMA Flood Zone" : null
                        )
                      }
                    />
                    <span>Historic / FEMA Flood Zone</span>
                  </label>
                </div>

                {!isDeck && (
                  <button
                    type="button"
                    onClick={handleCompareCities}
                    className="w-full py-2.5 rounded-lg bg-slate-900 hover:bg-slate-800 text-white text-xs font-bold flex items-center justify-center gap-2 shadow-xs"
                  >
                    <Globe2 className="w-4 h-4 text-violet-400" />
                    <span>Compare Across 3 US States: Seattle WA vs. San Jose CA vs. Austin TX</span>
                  </button>
                )}
              </div>
            ) : (
              <form
                onSubmit={handlePdfPrecheck}
                className="bg-white rounded-xl border border-slate-200 p-5 shadow-2xs space-y-4"
              >
                <h2 className="text-sm font-bold text-slate-900">
                  Ephemeral PDF Pre-Check (Zero Queue Footprint)
                </h2>
                <p className="text-xs text-slate-500">
                  Runs the full multimodal PDF sheet classifier, dimension extractor, and
                  deterministic rule engine in an isolated temporary sandbox—nothing is stored in
                  City Hall&apos;s official examiner queue.
                </p>

                <div>
                  <label className="block text-xs font-semibold text-slate-700 mb-1">
                    Jurisdiction &amp; Permit Pack
                  </label>
                  <select
                    value={pdfPackId}
                    onChange={(e) => setPdfPackId(e.target.value)}
                    className="w-full rounded-lg border border-slate-300 px-3 py-2 text-xs font-semibold text-slate-900"
                  >
                    {PACK_OPTIONS.map((p) => (
                      <option key={p.id} value={p.id}>
                        {p.label}
                      </option>
                    ))}
                  </select>
                </div>

                <div>
                  <label className="block text-xs font-semibold text-slate-700 mb-1">
                    Architectural Plan Set (`.pdf`)
                  </label>
                  <input
                    type="file"
                    accept="application/pdf"
                    onChange={(e) => setPdfFile(e.target.files?.[0] || null)}
                    className="w-full text-xs text-slate-700 file:mr-3 file:px-3 file:py-1.5 file:rounded-lg file:border-0 file:bg-sky-100 file:text-sky-900 file:font-semibold"
                    required
                  />
                </div>

                {pdfPackId.startsWith("seattle_wa") && (
                  <div>
                    <label className="block text-xs font-semibold text-slate-700 mb-1">
                      Optional Seattle Street Address (Live ArcGIS Parcel Check)
                    </label>
                    <input
                      type="text"
                      value={pdfAddress}
                      onChange={(e) => setPdfAddress(e.target.value)}
                      placeholder="e.g. 3531 Bagley Ave N"
                      className="w-full rounded-lg border border-slate-300 px-3 py-2 text-xs text-slate-900"
                    />
                  </div>
                )}

                <button
                  type="submit"
                  disabled={!pdfFile || loadingPdf}
                  className="w-full py-2.5 rounded-lg bg-sky-500 hover:bg-sky-400 disabled:opacity-50 text-slate-950 text-xs font-bold"
                >
                  {loadingPdf ? "Running Multimodal PDF Pre-Check..." : "Run Private PDF Pre-Check"}
                </button>
              </form>
            )}

            {/* Cross-City Side-by-Side Comparison Card */}
            {cityComparisons && cityComparisons.length > 0 && (
              <div className="bg-slate-900 text-white rounded-xl p-4 space-y-3 border border-slate-800">
                <div className="flex items-center justify-between">
                  <div className="text-xs font-bold flex items-center gap-1.5 text-violet-300">
                    <Globe2 className="w-4 h-4" />
                    <span>Multi-City ADU Portability Comparison</span>
                  </div>
                  <button
                    onClick={() => setCityComparisons(null)}
                    className="text-[11px] text-slate-400 hover:text-white"
                  >
                    Close
                  </button>
                </div>
                <div className="grid grid-cols-1 sm:grid-cols-3 gap-2.5">
                  {cityComparisons.map((c) => {
                    const failedRules = c.findings.filter((f) => f.status === "FAIL");
                    return (
                      <div
                        key={c.code_pack_id}
                        className="rounded-lg bg-slate-800/90 border border-slate-700 p-3 space-y-1.5"
                      >
                        <div className="text-xs font-bold text-white">{c.jurisdiction_name}</div>
                        <div className="text-[11px] text-slate-300">
                          Readiness: <b>{c.readiness_score_pct}%</b> ({c.status_counts.PASS}/
                          {c.total_rules_checked} PASS)
                        </div>
                        <div className="text-[11px] font-mono text-amber-300">
                          {c.overall_disposition}
                        </div>
                        {failedRules.length > 0 ? (
                          <ul className="text-[11px] text-rose-300 space-y-0.5 pt-1">
                            {failedRules.map((fr) => (
                              <li key={fr.rule_id}>
                                • <b>{fr.rule_id}</b> ({fr.citation.section_id})
                              </li>
                            ))}
                          </ul>
                        ) : (
                          <div className="text-[11px] text-emerald-300 pt-1">
                            Zero code violations detected!
                          </div>
                        )}
                      </div>
                    );
                  })}
                </div>
              </div>
            )}
          </div>

          {/* RIGHT PANE: Real-Time Compliance Checklist & Citations */}
          <div className="lg:col-span-7 space-y-4">
            <div className="bg-white rounded-xl border border-slate-200 p-5 shadow-2xs space-y-4">
              <div className="flex flex-wrap items-center justify-between gap-3">
                <div>
                  <div className="text-xs text-slate-500 font-medium">
                    Pre-Submission Compliance Readiness
                  </div>
                  <div className="flex items-center gap-3 mt-1">
                    <span className="text-2xl font-extrabold text-slate-900">
                      {activeReadiness !== undefined ? `${activeReadiness}%` : "—"}
                    </span>
                    {activeDisposition && (
                      <span
                        className={`px-2.5 py-1 rounded-full text-xs font-bold ${
                          activeDisposition === "READY_FOR_VERIFICATION"
                            ? "bg-emerald-100 text-emerald-800"
                            : activeDisposition === "CORRECTIONS_REQUIRED"
                            ? "bg-rose-100 text-rose-800"
                            : "bg-amber-100 text-amber-900"
                        }`}
                      >
                        {activeDisposition}
                      </span>
                    )}
                    {loadingSim && tab === "SIMULATOR" && (
                      <span className="text-xs text-slate-400">Updating...</span>
                    )}
                  </div>
                </div>

                {activeCounts && (
                  <div className="flex items-center gap-2 text-xs">
                    <span className="px-2.5 py-1 rounded-lg bg-emerald-50 text-emerald-800 font-bold border border-emerald-200">
                      {activeCounts.PASS || 0} PASS
                    </span>
                    <span className="px-2.5 py-1 rounded-lg bg-rose-50 text-rose-800 font-bold border border-rose-200">
                      {activeCounts.FAIL || 0} FAIL
                    </span>
                    <span className="px-2.5 py-1 rounded-lg bg-amber-50 text-amber-900 font-bold border border-amber-200">
                      {activeCounts.ESCALATE || 0} ESCALATE
                    </span>
                  </div>
                )}
              </div>

              <div className="flex items-center justify-between pt-2 border-t border-slate-100">
                <div className="text-xs font-bold text-slate-800 flex items-center gap-1.5">
                  <Scale className="w-3.5 h-3.5 text-slate-500" />
                  <span>Deterministic Rule Verdicts &amp; Grounded Code Citations</span>
                </div>
                {activeLetter && (
                  <button
                    type="button"
                    onClick={() => setShowLetter((s) => !s)}
                    className="px-3 py-1.5 rounded-lg bg-slate-100 hover:bg-slate-200 text-slate-800 text-xs font-semibold flex items-center gap-1.5"
                  >
                    <FileText className="w-3.5 h-3.5" />
                    <span>{showLetter ? "View Rule Checklist" : "View Draft Pre-Check Letter"}</span>
                  </button>
                )}
              </div>

              {showLetter && activeLetter ? (
                <pre className="p-4 rounded-xl bg-slate-900 text-slate-100 text-xs font-mono whitespace-pre-wrap overflow-x-auto max-h-[640px]">
                  {activeLetter}
                </pre>
              ) : (
                <div className="space-y-2.5 max-h-[640px] overflow-y-auto pr-1">
                  {activeFindings.length === 0 ? (
                    <div className="text-xs text-slate-500 py-8 text-center">
                      {tab === "PDF_MOCK"
                        ? "Upload an architectural PDF plan set on the left to run a private mock plan check."
                        : "Loading deterministic rule checks..."}
                    </div>
                  ) : (
                    [...activeFindings]
                      .sort((a, b) => {
                        const order: Record<string, number> = {
                          FAIL: 0,
                          ESCALATE: 1,
                          MISSING_INFO: 2,
                          PASS: 3,
                        };
                        return (order[a.status] ?? 9) - (order[b.status] ?? 9);
                      })
                      .map((f) => (
                        <div
                          key={f.finding_id}
                          className={`p-3.5 rounded-xl border space-y-1.5 ${
                            f.status === "FAIL"
                              ? "bg-rose-50/60 border-rose-200"
                              : f.status === "ESCALATE"
                              ? "bg-amber-50/60 border-amber-200"
                              : "bg-slate-50/60 border-slate-200"
                          }`}
                        >
                          <div className="flex items-center justify-between gap-2">
                            <div className="flex items-center gap-2">
                              {statusBadge(f.status)}
                              <span className="text-xs font-bold text-slate-900">{f.rule_id}</span>
                            </div>
                            <span className="text-[11px] font-mono font-semibold text-sky-800 bg-sky-50 px-2 py-0.5 rounded border border-sky-200">
                              {f.citation.section_id}
                            </span>
                          </div>
                          <p className="text-xs text-slate-800 leading-relaxed">{f.summary}</p>
                          {f.recommended_action && f.status !== "PASS" && (
                            <p className="text-[11px] text-slate-600 bg-white/80 px-2.5 py-1.5 rounded border border-slate-200">
                              <b>How to fix before submitting:</b> {f.recommended_action}
                            </p>
                          )}
                        </div>
                      ))
                  )}
                </div>
              )}
            </div>
          </div>
        </div>
      </main>
    </div>
  );
}

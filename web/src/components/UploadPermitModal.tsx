"use client";

import React, { useState } from "react";
import { Upload, X, FileText, MapPin, Search, CheckCircle2 } from "lucide-react";
import {
  BatchTriageReport,
  GISParcelRecord,
  getSampleDxfDownloadUrl,
  searchSeattleGisParcelsApi,
  uploadApplicationApi,
  uploadBatchZipApi,
  uploadDxfApplicationApi,
} from "@/lib/api";

const SAMPLE_FORM_TEMPLATE = JSON.stringify(
  {
    application_id: "PERMIT-2026-LIVE01",
    jurisdiction: "seattle_wa",
    permit_type: "detached_adu",
    site_address: "4412 Wallingford Ave N, Seattle, WA 98103",
    parcel_apn: "912200-0415",
    zoning_district: "NR3",
    applicant_name: "Puget Sound ADU Studio",
    applicant_signed: true,
    lot_area_sqft: 5600.0,
    existing_house_footprint_sqft: 1480.0,
    existing_other_structures_footprint_sqft: 0.0,
    existing_adu_count: 0,
    proposed_dadu_footprint_sqft: 640.0,
    proposed_dadu_gfa_sqft: 880.0,
    attached_garage_sqft: 0.0,
    bike_storage_sqft: 0.0,
    proposed_base_height_ft: 24.0,
    proposed_ridge_height_ft: 28.0,
    roof_pitch_rise_per_12: 5.0,
    front_setback_ft: 20.0,
    rear_setback_ft: 6.0,
    side_setback_min_ft: 5.0,
    side_setback_avg_ft: 5.5,
    building_separation_ft: 10.0,
    pedestrian_path_width_ft: 3.5,
    off_street_parking_spaces_proposed: 0,
    abuts_alley: false,
    is_garage_conversion: false,
    eca_flag: null,
    exceptional_tree_conflict: false,
    historic_or_shoreline_overlay: null,
    average_grade_method_ambiguous: false,
  },
  null,
  2
);

interface Props {
  open: boolean;
  onClose: () => void;
  onUploaded: (newAppId: string) => void;
}

export function UploadPermitModal({ open, onClose, onUploaded }: Props) {
  const [mode, setMode] = useState<"PDF_GIS" | "PDF_JSON" | "BATCH_ZIP" | "CAD_DXF">("PDF_GIS");
  const [codePackId, setCodePackId] = useState<
    | "seattle_wa_dadu_2026"
    | "seattle_wa_deck_2026"
    | "sanjose_ca_adu_2026"
    | "austin_tx_adu_2026"
    | "india_nbc_udcpr_2026"
  >("seattle_wa_dadu_2026");
  const permitType =
    codePackId === "seattle_wa_deck_2026" ? "residential_deck" : "detached_adu";
  const [pdfFile, setPdfFile] = useState<File | null>(null);
  const [zipFile, setZipFile] = useState<File | null>(null);
  const [dxfFile, setDxfFile] = useState<File | null>(null);
  const [batchReport, setBatchReport] = useState<BatchTriageReport | null>(null);

  // PDF + Live Seattle GIS mode state
  const [gisQuery, setGisQuery] = useState<string>("3531 Bagley Ave N");
  const [gisResults, setGisResults] = useState<GISParcelRecord[]>([]);
  const [selectedParcel, setSelectedParcel] = useState<GISParcelRecord | null>(null);
  const [searchingGis, setSearchingGis] = useState<boolean>(false);
  const [applicantName, setApplicantName] = useState<string>("ADUniverse Homeowner");
  const [customAppId, setCustomAppId] = useState<string>("");

  // Advanced JSON mode state
  const [formJson, setFormJson] = useState<string>(SAMPLE_FORM_TEMPLATE);

  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState<string | null>(null);

  if (!open) return null;

  async function handleGisSearch() {
    if (!gisQuery.trim()) return;
    setSearchingGis(true);
    setError(null);
    try {
      const hits = await searchSeattleGisParcelsApi(gisQuery);
      setGisResults(hits);
      setSelectedParcel(hits[0] || null);
      if (hits.length === 0) {
        setError(`No Seattle GIS parcel matched "${gisQuery}". Try street number + street name or 10-digit PIN.`);
      }
    } catch (err) {
      setError(err instanceof Error ? err.message : "Seattle GIS lookup failed");
    } finally {
      setSearchingGis(false);
    }
  }

  async function handleSubmit(e: React.FormEvent) {
    e.preventDefault();
    if (mode === "CAD_DXF") {
      if (!dxfFile) {
        setError("Please select an AutoCAD ASCII .dxf site drawing.");
        return;
      }
      setSubmitting(true);
      setError(null);
      try {
        const detail = await uploadDxfApplicationApi(
          dxfFile,
          codePackId,
          applicantName,
          customAppId || undefined
        );
        onUploaded(detail.application_id);
        onClose();
      } catch (err) {
        setError(err instanceof Error ? err.message : "CAD DXF intake failed");
      } finally {
        setSubmitting(false);
      }
      return;
    }

    if (mode === "BATCH_ZIP") {
      if (!zipFile) {
        setError("Please select a .zip archive containing architectural PDF plan sets.");
        return;
      }
      setSubmitting(true);
      setError(null);
      try {
        const rep = await uploadBatchZipApi(zipFile, codePackId, customAppId || undefined);
        setBatchReport(rep);
        const firstProcessed = rep.items.find((i) => i.status === "PROCESSED");
        if (firstProcessed) {
          onUploaded(firstProcessed.application_id);
        }
      } catch (err) {
        setError(err instanceof Error ? err.message : "Batch ZIP upload failed");
      } finally {
        setSubmitting(false);
      }
      return;
    }

    if (!pdfFile) {
      setError("Please select an architectural PDF plan set.");
      return;
    }
    setSubmitting(true);
    setError(null);
    try {
      const detail =
        mode === "PDF_GIS"
          ? await uploadApplicationApi(pdfFile, {
              permitType,
              codePackId,
              siteAddress: selectedParcel?.site_address || gisQuery,
              parcelApn: selectedParcel?.parcel_apn,
              applicantName,
              applicationId: customAppId || undefined,
              lookupLiveGis: codePackId.startsWith("seattle_wa"),
            })
          : await uploadApplicationApi(pdfFile, {
              permitType,
              codePackId,
              formJsonText: formJson,
            });
      onUploaded(detail.application_id);
      onClose();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Upload failed");
    } finally {
      setSubmitting(false);
    }
  }

  return (
    <div className="fixed inset-0 z-50 bg-slate-950/60 backdrop-blur-xs flex items-center justify-center p-4">
      <div className="bg-white rounded-xl shadow-2xl border border-slate-200 max-w-2xl w-full overflow-hidden max-h-[92vh] flex flex-col">
        <div className="px-5 py-4 bg-slate-900 text-white flex items-center justify-between shrink-0">
          <div className="flex items-center gap-2">
            <Upload className="w-4 h-4 text-sky-400" />
            <h2 className="font-semibold text-sm">
              Run Agentic Plan Review on New Permit Package
            </h2>
          </div>
          <button
            onClick={onClose}
            className="text-slate-400 hover:text-white p-1 rounded"
          >
            <X className="w-4 h-4" />
          </button>
        </div>

        {/* Mode Switcher */}
        <div className="px-5 pt-3 bg-slate-50 border-b border-slate-200 flex gap-2 shrink-0">
          <button
            type="button"
            onClick={() => setMode("PDF_GIS")}
            className={`px-3 py-2 text-xs font-bold rounded-t-lg border-b-2 ${
              mode === "PDF_GIS"
                ? "border-sky-600 text-slate-900 bg-white"
                : "border-transparent text-slate-500 hover:text-slate-800"
            }`}
          >
            PDF + Live Seattle GIS Lookup (Zero JSON)
          </button>
          <button
            type="button"
            onClick={() => setMode("PDF_JSON")}
            className={`px-3 py-2 text-xs font-bold rounded-t-lg border-b-2 ${
              mode === "PDF_JSON"
                ? "border-sky-600 text-slate-900 bg-white"
                : "border-transparent text-slate-500 hover:text-slate-800"
            }`}
          >
            PDF + Custom Intake Form JSON
          </button>
          <button
            type="button"
            onClick={() => setMode("BATCH_ZIP")}
            className={`px-3 py-2 text-xs font-bold rounded-t-lg border-b-2 ${
              mode === "BATCH_ZIP"
                ? "border-violet-600 text-slate-900 bg-white"
                : "border-transparent text-slate-500 hover:text-slate-800"
            }`}
          >
            Batch .ZIP Intake
          </button>
          <button
            type="button"
            onClick={() => setMode("CAD_DXF")}
            className={`px-3 py-2 text-xs font-bold rounded-t-lg border-b-2 ${
              mode === "CAD_DXF"
                ? "border-emerald-600 text-slate-900 bg-white"
                : "border-transparent text-slate-500 hover:text-slate-800"
            }`}
          >
            CAD .DXF Direct Geometry
          </button>
        </div>

        <form onSubmit={handleSubmit} className="p-5 space-y-4 overflow-y-auto">
          {error && (
            <div className="p-3 rounded-lg bg-red-50 border border-red-200 text-xs text-red-700">
              {error}
            </div>
          )}

          {/* Permit Type / Pluggable Multi-Jurisdiction Code Pack Selector */}
          <div>
            <label className="block text-xs font-semibold text-slate-700 mb-1.5">
              Jurisdiction &amp; Pluggable Code Pack
            </label>
            <div className="grid grid-cols-2 gap-2">
              <button
                type="button"
                onClick={() => setCodePackId("seattle_wa_dadu_2026")}
                className={`p-2.5 rounded-lg border text-left transition ${
                  codePackId === "seattle_wa_dadu_2026"
                    ? "border-slate-900 bg-slate-900 text-white"
                    : "border-slate-300 bg-slate-50 text-slate-700 hover:bg-slate-100"
                }`}
              >
                <div className="text-xs font-bold">Seattle, WA Detached ADU</div>
                <div className="text-[10px] opacity-80 font-mono">
                  seattle_wa_dadu_2026 • 18 rules
                </div>
              </button>
              <button
                type="button"
                onClick={() => setCodePackId("seattle_wa_deck_2026")}
                className={`p-2.5 rounded-lg border text-left transition ${
                  codePackId === "seattle_wa_deck_2026"
                    ? "border-slate-900 bg-slate-900 text-white"
                    : "border-slate-300 bg-slate-50 text-slate-700 hover:bg-slate-100"
                }`}
              >
                <div className="text-xs font-bold">Seattle, WA Deck (Tip 312)</div>
                <div className="text-[10px] opacity-80 font-mono">
                  seattle_wa_deck_2026 • 12 rules
                </div>
              </button>
              <button
                type="button"
                onClick={() => setCodePackId("sanjose_ca_adu_2026")}
                className={`p-2.5 rounded-lg border text-left transition ${
                  codePackId === "sanjose_ca_adu_2026"
                    ? "border-slate-900 bg-slate-900 text-white"
                    : "border-slate-300 bg-slate-50 text-slate-700 hover:bg-slate-100"
                }`}
              >
                <div className="text-xs font-bold">San Jose, CA Detached ADU</div>
                <div className="text-[10px] opacity-80 font-mono">
                  sanjose_ca_adu_2026 • 17 rules
                </div>
              </button>
              <button
                type="button"
                onClick={() => setCodePackId("austin_tx_adu_2026")}
                className={`p-2.5 rounded-lg border text-left transition ${
                  codePackId === "austin_tx_adu_2026"
                    ? "border-slate-900 bg-slate-900 text-white"
                    : "border-slate-300 bg-slate-50 text-slate-700 hover:bg-slate-100"
                }`}
              >
                <div className="text-xs font-bold">Austin, TX ADU (HOME)</div>
                <div className="text-[10px] opacity-80 font-mono">
                  austin_tx_adu_2026 • 17 rules
                </div>
              </button>
              <button
                type="button"
                onClick={() => setCodePackId("india_nbc_udcpr_2026")}
                className={`p-2.5 rounded-lg border text-left transition col-span-2 ${
                  codePackId === "india_nbc_udcpr_2026"
                    ? "border-slate-900 bg-slate-900 text-white"
                    : "border-slate-300 bg-slate-50 text-slate-700 hover:bg-slate-100"
                }`}
              >
                <div className="text-xs font-bold">
                  India — NBC 2016, Model Building Bye-Laws &amp; UDCPR / AutoDCR
                </div>
                <div className="text-[10px] opacity-80 font-mono">
                  india_nbc_udcpr_2026 • 17 rules (R-1 / R-2 / UDCPR-R)
                </div>
              </button>
            </div>
          </div>

          {/* Step 1: PDF, CAD DXF, or Batch ZIP Upload */}
          {mode === "CAD_DXF" ? (
            <div className="space-y-3">
              <div className="flex items-center justify-between">
                <label className="block text-xs font-semibold text-slate-700">
                  1. AutoCAD ASCII `.dxf` Site Drawing (Shoelace Area + Exact Setback Geometry)
                </label>
                <div className="flex items-center gap-2 text-[11px]">
                  <a
                    href={getSampleDxfDownloadUrl(true)}
                    className="text-emerald-700 hover:underline font-semibold"
                  >
                    Sample Compliant .DXF
                  </a>
                  <span className="text-slate-300">|</span>
                  <a
                    href={getSampleDxfDownloadUrl(false)}
                    className="text-rose-700 hover:underline font-semibold"
                  >
                    Sample Violation .DXF
                  </a>
                </div>
              </div>
              <label className="flex items-center justify-center gap-2 border-2 border-dashed border-emerald-300 hover:border-emerald-500 rounded-lg p-4 cursor-pointer bg-emerald-50/40 transition">
                <FileText className="w-5 h-5 text-emerald-600" />
                <span className="text-xs text-slate-800 font-medium">
                  {dxfFile
                    ? `${dxfFile.name} (${(dxfFile.size / 1024).toFixed(1)} KB)`
                    : "Click to choose AutoCAD .dxf drawing"}
                </span>
                <input
                  type="file"
                  accept=".dxf,application/dxf,text/plain"
                  className="hidden"
                  onChange={(e) => setDxfFile(e.target.files?.[0] || null)}
                />
              </label>
            </div>
          ) : mode === "BATCH_ZIP" ? (
            <div className="space-y-3">
              <label className="block text-xs font-semibold text-slate-700">
                1. Multi-Permit `.zip` Archive (Up to 25 PDF Plan Sets + Optional JSON Forms)
              </label>
              <label className="flex items-center justify-center gap-2 border-2 border-dashed border-violet-300 hover:border-violet-500 rounded-lg p-4 cursor-pointer bg-violet-50/40 transition">
                <FileText className="w-5 h-5 text-violet-600" />
                <span className="text-xs text-slate-800 font-medium">
                  {zipFile
                    ? `${zipFile.name} (${(zipFile.size / 1024).toFixed(1)} KB)`
                    : "Click to choose multi-permit .zip archive"}
                </span>
                <input
                  type="file"
                  accept=".zip,application/zip"
                  className="hidden"
                  onChange={(e) => {
                    setBatchReport(null);
                    setZipFile(e.target.files?.[0] || null);
                  }}
                />
              </label>
              {batchReport && (
                <div className="p-3.5 rounded-xl bg-emerald-50 border border-emerald-200 text-xs space-y-1.5">
                  <div className="font-bold text-emerald-900">
                    Batch {batchReport.batch_id}: Processed {batchReport.processed_count}/
                    {batchReport.total_pdfs_found} PDFs in {batchReport.total_latency_seconds}s (
                    {batchReport.estimated_examiner_hours_saved}h saved)
                  </div>
                  <div className="text-[11px] text-emerald-800">
                    Ready: {batchReport.ready_for_verification_count} • Corrections:{" "}
                    {batchReport.corrections_required_count} • Escalated:{" "}
                    {batchReport.needs_human_judgment_count}
                  </div>
                </div>
              )}
            </div>
          ) : (
            <div>
              <label className="block text-xs font-semibold text-slate-700 mb-1.5">
                1. Architectural Plan Set PDF (Real ADUniverse PDF or multi-sheet Site/Floor/Elevations)
              </label>
              <label className="flex items-center justify-center gap-2 border-2 border-dashed border-slate-300 hover:border-slate-500 rounded-lg p-3.5 cursor-pointer bg-slate-50 transition">
                <FileText className="w-5 h-5 text-slate-500" />
                <span className="text-xs text-slate-700 font-medium">
                  {pdfFile
                    ? `${pdfFile.name} (${(pdfFile.size / 1024).toFixed(1)} KB)`
                    : "Click to choose architectural PDF plan set"}
                </span>
                <input
                  type="file"
                  accept="application/pdf"
                  className="hidden"
                  onChange={(e) => setPdfFile(e.target.files?.[0] || null)}
                />
              </label>
            </div>
          )}

          {/* Step 2A: Live Seattle GIS Address / PIN Lookup */}
          {mode === "BATCH_ZIP" || mode === "CAD_DXF" ? null : mode === "PDF_GIS" ? (
            <div className="space-y-3">
              <div>
                <label className="block text-xs font-semibold text-slate-700 mb-1.5">
                  2. Seattle Street Address or 10-Digit King County Parcel PIN (Live ArcGIS Lookup)
                </label>
                <div className="flex gap-2">
                  <div className="relative flex-1">
                    <MapPin className="w-4 h-4 text-slate-400 absolute left-3 top-1/2 -translate-y-1/2" />
                    <input
                      type="text"
                      value={gisQuery}
                      onChange={(e) => setGisQuery(e.target.value)}
                      placeholder="e.g., 3531 Bagley Ave N or 0354000070"
                      className="w-full pl-9 pr-3 py-2 text-xs rounded-lg border border-slate-300 focus:outline-none focus:ring-2 focus:ring-sky-500"
                    />
                  </div>
                  <button
                    type="button"
                    onClick={handleGisSearch}
                    disabled={searchingGis}
                    className="px-3.5 py-2 rounded-lg bg-sky-600 hover:bg-sky-500 text-white text-xs font-bold flex items-center gap-1.5 shrink-0 disabled:opacity-50"
                  >
                    <Search className="w-3.5 h-3.5" />
                    <span>{searchingGis ? "Querying GIS..." : "Lookup Live GIS"}</span>
                  </button>
                </div>
              </div>

              {gisResults.length > 1 && (
                <div className="flex flex-wrap gap-1.5">
                  {gisResults.map((p) => (
                    <button
                      key={p.parcel_apn}
                      type="button"
                      onClick={() => setSelectedParcel(p)}
                      className={`px-2.5 py-1 rounded text-[11px] font-mono border ${
                        selectedParcel?.parcel_apn === p.parcel_apn
                          ? "bg-slate-900 text-white border-slate-900"
                          : "bg-slate-100 text-slate-700 border-slate-300"
                      }`}
                    >
                      {p.site_address} ({p.parcel_apn})
                    </button>
                  ))}
                </div>
              )}

              {selectedParcel && (
                <div className="p-3.5 rounded-xl bg-sky-50/70 border border-sky-200 text-xs space-y-1.5">
                  <div className="flex items-center justify-between">
                    <span className="font-bold text-slate-900 flex items-center gap-1.5">
                      <CheckCircle2 className="w-4 h-4 text-emerald-600" />
                      <span>{selectedParcel.site_address}</span>
                    </span>
                    <span className="px-2 py-0.5 rounded bg-slate-900 text-sky-300 font-mono text-[11px] font-bold">
                      Zone: {selectedParcel.zoning_district}
                    </span>
                  </div>
                  <div className="grid grid-cols-2 sm:grid-cols-3 gap-2 pt-1 text-[11px] text-slate-700">
                    <div>
                      <strong>PIN:</strong>{" "}
                      <span className="font-mono">{selectedParcel.parcel_apn}</span>
                    </div>
                    <div>
                      <strong>Lot Area:</strong>{" "}
                      {selectedParcel.lot_area_sqft.toLocaleString()} sq ft
                    </div>
                    <div>
                      <strong>Existing House:</strong>{" "}
                      {selectedParcel.existing_house_footprint_sqft.toLocaleString()} sq ft
                    </div>
                    <div>
                      <strong>Detached Garage:</strong>{" "}
                      {selectedParcel.existing_other_structures_footprint_sqft.toLocaleString()} sq ft
                    </div>
                    <div>
                      <strong>Abuts Alley:</strong>{" "}
                      {selectedParcel.abuts_alley ? "Yes (0 ft rear)" : "No (5 ft rear)"}
                    </div>
                    <div>
                      <strong>Existing ADUs:</strong> {selectedParcel.existing_adu_count}
                    </div>
                  </div>
                  <div className="text-[11px] pt-1 border-t border-sky-200/70 text-slate-700">
                    <strong>ECA Hazards:</strong>{" "}
                    <span className={selectedParcel.eca_flag ? "text-amber-800 font-semibold" : ""}>
                      {selectedParcel.eca_flag || "None Mapped"}
                    </span>{" "}
                    • <strong>Overlays:</strong>{" "}
                    {selectedParcel.historic_or_shoreline_overlay || "None"}
                  </div>
                </div>
              )}

              <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
                <div>
                  <label className="block text-[11px] font-semibold text-slate-600 mb-1">
                    Applicant / Architect Name
                  </label>
                  <input
                    type="text"
                    value={applicantName}
                    onChange={(e) => setApplicantName(e.target.value)}
                    className="w-full px-3 py-1.5 text-xs rounded-lg border border-slate-300"
                  />
                </div>
                <div>
                  <label className="block text-[11px] font-semibold text-slate-600 mb-1">
                    Optional Custom Application ID
                  </label>
                  <input
                    type="text"
                    value={customAppId}
                    onChange={(e) => setCustomAppId(e.target.value)}
                    placeholder="Auto-generated if blank"
                    className="w-full px-3 py-1.5 text-xs rounded-lg border border-slate-300 font-mono"
                  />
                </div>
              </div>
            </div>
          ) : (
            <div>
              <div className="flex items-center justify-between mb-1.5">
                <label className="text-xs font-semibold text-slate-700">
                  2. Permit Intake Form JSON (`ApplicationForm`)
                </label>
                <button
                  type="button"
                  onClick={() => setFormJson(SAMPLE_FORM_TEMPLATE)}
                  className="text-[11px] text-sky-700 hover:underline"
                >
                  Reset Sample Template
                </button>
              </div>
              <textarea
                rows={10}
                value={formJson}
                onChange={(e) => setFormJson(e.target.value)}
                className="w-full font-mono text-xs p-3 rounded-lg border border-slate-300 bg-slate-950 text-slate-100 focus:outline-none focus:ring-2 focus:ring-sky-500"
              />
            </div>
          )}

          <div className="flex items-center justify-end gap-2 pt-2 border-t border-slate-100">
            <button
              type="button"
              onClick={onClose}
              className="px-3.5 py-2 text-xs font-medium text-slate-600 hover:bg-slate-100 rounded-lg"
            >
              Cancel
            </button>
            <button
              type="submit"
              disabled={submitting}
              className="px-4 py-2 text-xs font-semibold bg-slate-900 hover:bg-slate-800 text-white rounded-lg disabled:opacity-50"
            >
              {submitting
                ? "Running Plan-Act-Observe + GIS Loop..."
                : "Upload & Run Agent Review"}
            </button>
          </div>
        </form>
      </div>
    </div>
  );
}

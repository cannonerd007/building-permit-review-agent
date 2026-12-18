"use client";

import React, { useState } from "react";
import { Upload, X, FileText } from "lucide-react";
import { uploadApplicationApi } from "@/lib/api";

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
  const [pdfFile, setPdfFile] = useState<File | null>(null);
  const [formJson, setFormJson] = useState<string>(SAMPLE_FORM_TEMPLATE);
  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState<string | null>(null);

  if (!open) return null;

  async function handleSubmit(e: React.FormEvent) {
    e.preventDefault();
    if (!pdfFile) {
      setError("Please select an architectural PDF plan set (plan_set.pdf).");
      return;
    }
    setSubmitting(true);
    setError(null);
    try {
      const detail = await uploadApplicationApi(pdfFile, formJson);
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
      <div className="bg-white rounded-xl shadow-2xl border border-slate-200 max-w-2xl w-full overflow-hidden">
        <div className="px-5 py-4 bg-slate-900 text-white flex items-center justify-between">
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

        <form onSubmit={handleSubmit} className="p-5 space-y-4">
          {error && (
            <div className="p-3 rounded-lg bg-red-50 border border-red-200 text-xs text-red-700">
              {error}
            </div>
          )}

          <div>
            <label className="block text-xs font-semibold text-slate-700 mb-1.5">
              1. Architectural Plan Set PDF (Cover, Site Plan, Floor Plan, Elevations)
            </label>
            <label className="flex items-center justify-center gap-2 border-2 border-dashed border-slate-300 hover:border-slate-500 rounded-lg p-4 cursor-pointer bg-slate-50 transition">
              <FileText className="w-5 h-5 text-slate-500" />
              <span className="text-xs text-slate-700 font-medium">
                {pdfFile
                  ? `${pdfFile.name} (${(pdfFile.size / 1024).toFixed(1)} KB)`
                  : "Click to choose plan_set.pdf (e.g., from benchmarks/seattle_wa_dadu_v1/cases/)"}
              </span>
              <input
                type="file"
                accept="application/pdf"
                className="hidden"
                onChange={(e) => setPdfFile(e.target.files?.[0] || null)}
              />
            </label>
          </div>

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
              rows={11}
              value={formJson}
              onChange={(e) => setFormJson(e.target.value)}
              className="w-full font-mono text-xs p-3 rounded-lg border border-slate-300 bg-slate-950 text-slate-100 focus:outline-none focus:ring-2 focus:ring-sky-500"
            />
          </div>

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
                ? "Running Plan-Act-Observe Loop..."
                : "Upload & Run Agent Review"}
            </button>
          </div>
        </form>
      </div>
    </div>
  );
}

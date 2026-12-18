"use client";

import React, { useState } from "react";
import { FileUp, X } from "lucide-react";
import {
  ApplicationDetail,
  ResubmissionDiffReport,
  resubmitApplicationApi,
} from "@/lib/api";

interface Props {
  open: boolean;
  applicationId: string;
  initialFormJson: string;
  onClose: () => void;
  onResubmitted: (
    updated: ApplicationDetail,
    diff: ResubmissionDiffReport
  ) => void;
}

export function ResubmitModal({
  open,
  applicationId,
  initialFormJson,
  onClose,
  onResubmitted,
}: Props) {
  const [pdfFile, setPdfFile] = useState<File | null>(null);
  const [formJson, setFormJson] = useState<string>(initialFormJson);
  const [busy, setBusy] = useState<boolean>(false);
  const [error, setError] = useState<string | null>(null);

  if (!open) return null;

  async function handleSubmit(e: React.FormEvent) {
    e.preventDefault();
    if (!pdfFile) {
      setError("Select a revised Cycle #2 PDF plan set to verify corrections.");
      return;
    }
    setBusy(true);
    setError(null);
    try {
      const res = await resubmitApplicationApi(applicationId, pdfFile, formJson);
      onResubmitted(res.application, res.diff_report);
      onClose();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Resubmission failed");
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="fixed inset-0 z-50 bg-slate-950/60 flex items-center justify-center p-4">
      <div className="bg-white rounded-xl shadow-2xl border border-slate-200 max-w-xl w-full overflow-hidden">
        <div className="px-5 py-3.5 bg-slate-900 text-white flex items-center justify-between">
          <div className="flex items-center gap-2 text-sm font-bold">
            <FileUp className="w-4 h-4 text-sky-400" />
            <span>Upload Cycle #2 Revised Plans ({applicationId})</span>
          </div>
          <button onClick={onClose} className="text-slate-400 hover:text-white">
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
            <label className="block text-xs font-semibold text-slate-700 mb-1">
              Revised Architectural Plan Set PDF (Cycle #2)
            </label>
            <input
              type="file"
              accept="application/pdf"
              onChange={(e) => setPdfFile(e.target.files?.[0] || null)}
              className="w-full text-xs file:mr-3 file:px-3 file:py-1.5 file:rounded-lg file:border-0 file:bg-slate-900 file:text-white file:font-semibold"
            />
          </div>

          <div>
            <label className="block text-xs font-semibold text-slate-700 mb-1">
              Updated Application Form JSON (Optional edits)
            </label>
            <textarea
              rows={8}
              value={formJson}
              onChange={(e) => setFormJson(e.target.value)}
              className="w-full font-mono text-xs p-2.5 rounded-lg border border-slate-300 bg-slate-950 text-slate-100"
            />
          </div>

          <div className="flex justify-end gap-2 pt-2">
            <button
              type="button"
              onClick={onClose}
              className="px-3 py-1.5 text-xs text-slate-600 hover:bg-slate-100 rounded-lg"
            >
              Cancel
            </button>
            <button
              type="submit"
              disabled={busy}
              className="px-4 py-1.5 text-xs font-bold bg-sky-600 hover:bg-sky-500 text-white rounded-lg disabled:opacity-50"
            >
              {busy ? "Diffing Cycle #1 vs Cycle #2..." : "Verify Resubmission"}
            </button>
          </div>
        </form>
      </div>
    </div>
  );
}

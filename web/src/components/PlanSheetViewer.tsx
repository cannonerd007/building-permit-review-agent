"use client";

import React, { useEffect, useRef } from "react";
import { Download, ZoomIn, ZoomOut, RotateCcw, AlertOctagon } from "lucide-react";
import { API_BASE, ComplianceFinding, SheetInfo } from "@/lib/api";

interface Props {
  applicationId: string;
  sheets: SheetInfo[];
  activePage: number;
  onSelectPage: (page: number) => void;
  findings: ComplianceFinding[];
  selectedFindingId: string | null;
  onSelectFinding: (findingId: string) => void;
  zoom: number;
  onChangeZoom: (z: number) => void;
}

const STATUS_BOX_STYLE: Record<string, string> = {
  FAIL: "border-red-600 bg-red-500/18 text-red-900",
  ESCALATE: "border-amber-500 bg-amber-400/22 text-amber-950",
  MISSING_INFO: "border-orange-500 bg-orange-400/20 text-orange-950",
  PASS: "border-emerald-600 bg-emerald-500/12 text-emerald-950",
};

export function PlanSheetViewer({
  applicationId,
  sheets,
  activePage,
  onSelectPage,
  findings,
  selectedFindingId,
  onSelectFinding,
  zoom,
  onChangeZoom,
}: Props) {
  const activeBoxRef = useRef<HTMLDivElement | null>(null);
  const currentSheet = sheets.find((s) => s.page_number === activePage);

  // Findings with visual bounding boxes on the currently viewed page
  const pageFindings = findings.filter(
    (f) =>
      f.evidence &&
      f.evidence.source_page === activePage &&
      (f.status !== "PASS" || f.finding_id === selectedFindingId)
  );

  useEffect(() => {
    if (activeBoxRef.current) {
      activeBoxRef.current.scrollIntoView({
        behavior: "smooth",
        block: "center",
        inline: "center",
      });
    }
  }, [selectedFindingId, activePage]);

  const imgUrl = `${API_BASE}/api/applications/${encodeURIComponent(
    applicationId
  )}/pages/${activePage}.png?dpi=180`;
  const pdfUrl = `${API_BASE}/api/applications/${encodeURIComponent(applicationId)}/pdf`;

  return (
    <div className="flex flex-col h-full bg-slate-900 text-slate-100">
      {/* Top Sheet Tabs & Zoom Toolbar */}
      <div className="px-3 py-2 bg-slate-950 border-b border-slate-800 flex flex-wrap items-center justify-between gap-2">
        <div className="flex items-center gap-1.5 flex-wrap">
          {sheets.map((s) => {
            const isActive = s.page_number === activePage;
            const sheetFindingsCount = findings.filter(
              (f) => f.evidence?.source_page === s.page_number && f.status !== "PASS"
            ).length;

            return (
              <button
                key={s.page_number}
                onClick={() => onSelectPage(s.page_number)}
                className={`px-2.5 py-1.5 rounded-md text-xs font-medium flex items-center gap-1.5 transition ${
                  isActive
                    ? "bg-sky-600 text-white shadow"
                    : "bg-slate-800 text-slate-300 hover:bg-slate-700"
                }`}
              >
                <span>
                  {s.sheet_code ? `${s.sheet_code}` : `P${s.page_number}`} •{" "}
                  {s.sheet_type.replace("_", " ")}
                </span>
                {s.is_raster_only && (
                  <span className="px-1 py-0.2 text-[10px] rounded bg-amber-500/30 text-amber-200 border border-amber-400/40">
                    RASTER
                  </span>
                )}
                {sheetFindingsCount > 0 && (
                  <span className="px-1.5 py-0.2 text-[10px] font-bold rounded-full bg-red-500 text-white">
                    {sheetFindingsCount}
                  </span>
                )}
              </button>
            );
          })}
        </div>

        <div className="flex items-center gap-1.5">
          <button
            onClick={() => onChangeZoom(Math.max(0.65, +(zoom - 0.2).toFixed(2)))}
            className="p-1.5 rounded bg-slate-800 hover:bg-slate-700 text-slate-200"
            title="Zoom out"
          >
            <ZoomOut className="w-3.5 h-3.5" />
          </button>
          <span className="text-xs font-mono w-12 text-center">
            {Math.round(zoom * 100)}%
          </span>
          <button
            onClick={() => onChangeZoom(Math.min(2.4, +(zoom + 0.2).toFixed(2)))}
            className="p-1.5 rounded bg-slate-800 hover:bg-slate-700 text-slate-200"
            title="Zoom in"
          >
            <ZoomIn className="w-3.5 h-3.5" />
          </button>
          <button
            onClick={() => onChangeZoom(1.0)}
            className="p-1.5 rounded bg-slate-800 hover:bg-slate-700 text-slate-200"
            title="Reset zoom"
          >
            <RotateCcw className="w-3.5 h-3.5" />
          </button>
          <a
            href={pdfUrl}
            target="_blank"
            rel="noreferrer"
            className="ml-1 px-2.5 py-1.5 rounded bg-slate-800 hover:bg-slate-700 text-xs font-medium flex items-center gap-1 text-slate-200"
          >
            <Download className="w-3.5 h-3.5" />
            <span>PDF</span>
          </a>
        </div>
      </div>

      {/* Raster scan warning strip if current page is degraded/raster-only */}
      {currentSheet?.is_raster_only && (
        <div className="bg-amber-950/90 border-b border-amber-700 px-3 py-1.5 text-xs text-amber-200 flex items-center gap-2">
          <AlertOctagon className="w-4 h-4 text-amber-400 shrink-0" />
          <span>
            Raster-only scanned sheet detected (effective scan resolution:{" "}
            <strong>{currentSheet.effective_raster_dpi ?? "Unknown"} DPI</strong>). Zoomed 300-DPI
            legibility gate triggered human escalation instead of guessing dimensions.
          </span>
        </div>
      )}

      {/* Scrollable Architectural Sheet Canvas + Normalized Bounding-Box Overlay */}
      <div className="flex-1 overflow-auto p-4 flex justify-center items-start bg-slate-900/95">
        <div
          className="relative bg-white shadow-2xl rounded-xs select-none transition-all duration-150"
          style={{
            width: `${Math.round(920 * zoom)}px`,
            aspectRatio: "11 / 8.5",
          }}
        >
          {/* Crisp PyMuPDF-rendered architectural sheet */}
          {/* eslint-disable-next-line @next/next/no-img-element */}
          <img
            src={imgUrl}
            alt={`Architectural Plan Page ${activePage}`}
            className="w-full h-full object-contain block"
          />

          {/* Interactive Normalized Bounding-Box Evidence Overlays */}
          {pageFindings.map((f) => {
            if (!f.evidence) return null;
            const [x0, y0, x1, y1] = f.evidence.bbox;
            const isSelected = f.finding_id === selectedFindingId;
            const pad = 0.008;
            const leftPct = Math.max(0, (x0 - pad) * 100);
            const topPct = Math.max(0, (y0 - pad) * 100);
            const widthPct = Math.min(100 - leftPct, Math.max(3.5, (x1 - x0 + pad * 2) * 100));
            const heightPct = Math.min(100 - topPct, Math.max(2.4, (y1 - y0 + pad * 2) * 100));

            return (
              <div
                key={f.finding_id}
                ref={isSelected ? activeBoxRef : null}
                onClick={() => onSelectFinding(f.finding_id)}
                style={{
                  left: `${leftPct}%`,
                  top: `${topPct}%`,
                  width: `${widthPct}%`,
                  height: `${heightPct}%`,
                }}
                className={`absolute cursor-pointer rounded-xs transition-all ${
                  STATUS_BOX_STYLE[f.status] || STATUS_BOX_STYLE.PASS
                } ${
                  isSelected
                    ? "border-[3px] ring-4 ring-sky-400/70 z-20 animate-pulse"
                    : "border-2 opacity-85 hover:opacity-100 z-10"
                }`}
                title={`${f.finding_id} (${f.rule_id}): ${f.summary}`}
              >
                <span
                  className={`absolute -top-5 left-0 px-1.5 py-0.5 rounded text-[10px] font-bold whitespace-nowrap shadow ${
                    f.status === "FAIL"
                      ? "bg-red-600 text-white"
                      : f.status === "ESCALATE"
                      ? "bg-amber-500 text-slate-950"
                      : f.status === "MISSING_INFO"
                      ? "bg-orange-500 text-white"
                      : "bg-emerald-600 text-white"
                  }`}
                >
                  {f.finding_id} • {f.rule_id}
                </span>
              </div>
            );
          })}
        </div>
      </div>
    </div>
  );
}

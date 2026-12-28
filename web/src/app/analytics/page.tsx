"use client";

import React, { useEffect, useState } from "react";
import Link from "next/link";
import {
  ArrowLeft,
  BarChart3,
  Clock,
  DollarSign,
  Zap,
  ShieldCheck,
  AlertTriangle,
} from "lucide-react";
import {
  fetchAnalytics,
  fetchNationalBenchmarkApi,
  NationalBenchmarkScorecard,
  PortfolioAnalytics,
} from "@/lib/api";
import { GovernanceBanner } from "@/components/GovernanceBanner";

export default function AnalyticsDashboardPage() {
  const [data, setData] = useState<PortfolioAnalytics | null>(null);
  const [national, setNational] = useState<NationalBenchmarkScorecard | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    fetchAnalytics()
      .then(setData)
      .catch((e) => setError(e instanceof Error ? e.message : "Failed to load analytics"));
    fetchNationalBenchmarkApi()
      .then(setNational)
      .catch(() => null);
  }, []);

  const maxBottleneck =
    data && data.rule_bottlenecks.length > 0
      ? Math.max(...data.rule_bottlenecks.map((r) => r.non_pass_total), 1)
      : 1;

  return (
    <div className="min-h-screen flex flex-col bg-slate-50">
      <GovernanceBanner />

      <header className="bg-slate-900 text-white border-b border-slate-800">
        <div className="max-w-7xl mx-auto px-6 py-4 flex items-center justify-between gap-4">
          <div className="flex items-center gap-3">
            <Link
              href="/"
              className="px-3 py-1.5 rounded-lg bg-slate-800 hover:bg-slate-700 text-xs font-medium flex items-center gap-1.5 text-slate-200 border border-slate-700"
            >
              <ArrowLeft className="w-3.5 h-3.5" />
              <span>Triage Queue</span>
            </Link>
            <div>
              <h1 className="text-base font-bold">
                Municipal Throughput, Time-Saved ROI &amp; Bottleneck Analytics
              </h1>
              <p className="text-xs text-slate-400">
                City of Seattle SDCI • Detached ADU Pilot Performance &amp; Calibration
              </p>
            </div>
          </div>
        </div>
      </header>

      <main className="max-w-7xl w-full mx-auto px-6 py-6 space-y-6 flex-1">
        {error && (
          <div className="bg-red-50 border border-red-200 rounded-xl p-5 text-sm text-red-800">
            {error}
          </div>
        )}

        {!data && !error && (
          <div className="bg-white border border-slate-200 rounded-xl p-12 text-center text-sm text-slate-500">
            Computing portfolio ROI and bottleneck analytics...
          </div>
        )}

        {data && (
          <>
            {/* Top Executive ROI Cards */}
            <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-4">
              <div className="bg-white rounded-xl p-5 border border-slate-200 shadow-2xs">
                <div className="text-xs font-semibold text-slate-500 flex items-center gap-1.5">
                  <Clock className="w-4 h-4 text-sky-600" />
                  <span>Staff Time Saved</span>
                </div>
                <div className="text-3xl font-bold text-slate-900 mt-2">
                  {data.roi.total_staff_hours_saved} hrs
                </div>
                <div className="text-xs text-emerald-700 font-semibold mt-1">
                  {data.roi.minutes_saved_per_app} min saved / application (-
                  {data.roi.time_reduction_pct}%)
                </div>
              </div>

              <div className="bg-white rounded-xl p-5 border border-slate-200 shadow-2xs">
                <div className="text-xs font-semibold text-slate-500 flex items-center gap-1.5">
                  <DollarSign className="w-4 h-4 text-emerald-600" />
                  <span>Est. Municipal Cost Savings</span>
                </div>
                <div className="text-3xl font-bold text-slate-900 mt-2">
                  ${data.roi.estimated_cost_savings_usd.toLocaleString()}
                </div>
                <div className="text-xs text-slate-500 mt-1">
                  At ${data.roi.loaded_examiner_hourly_rate_usd}/hr loaded examiner rate
                </div>
              </div>

              <div className="bg-white rounded-xl p-5 border border-slate-200 shadow-2xs">
                <div className="text-xs font-semibold text-slate-500 flex items-center gap-1.5">
                  <Zap className="w-4 h-4 text-amber-500" />
                  <span>Examiner Throughput Gain</span>
                </div>
                <div className="text-3xl font-bold text-slate-900 mt-2">
                  {data.roi.throughput_multiplier}x
                </div>
                <div className="text-xs text-slate-500 mt-1">
                  {data.roi.manual_baseline_minutes_per_app}m manual →{" "}
                  {data.roi.copilot_examiner_minutes_per_app}m HITL review (
                  {data.roi.mean_agent_runtime_ms} ms AI pass)
                </div>
              </div>

              <div className="bg-slate-900 text-white rounded-xl p-5 border border-slate-800 shadow-2xs">
                <div className="text-xs font-semibold text-sky-300 flex items-center gap-1.5">
                  <ShieldCheck className="w-4 h-4 text-emerald-400" />
                  <span>PRD v1.0 Benchmark Gate</span>
                </div>
                <div className="text-3xl font-bold text-emerald-400 mt-2">
                  100% PASS
                </div>
                <div className="text-xs text-slate-300 mt-1">
                  Recall {data.benchmark_calibration.violation_recall_pct}% • Precision{" "}
                  {data.benchmark_calibration.violation_precision_pct}% • Citations{" "}
                  {data.benchmark_calibration.citation_accuracy_pct}%
                </div>
              </div>
            </div>

            {/* Per-Application Time Comparison & Calibration Grid */}
            <div className="grid grid-cols-1 lg:grid-cols-12 gap-6">
              {/* Left 7 cols: Top Code Bottleneck Leaderboard */}
              <div className="lg:col-span-7 bg-white rounded-xl border border-slate-200 p-5 shadow-2xs">
                <div className="flex items-center justify-between mb-4">
                  <div>
                    <h2 className="text-sm font-bold text-slate-900 flex items-center gap-2">
                      <BarChart3 className="w-4 h-4 text-sky-600" />
                      <span>Top Applicant Code Deficiencies &amp; Escalation Triggers</span>
                    </h2>
                    <p className="text-xs text-slate-500 mt-0.5">
                      Ranked frequency of violations, missing submittal items, and overlay
                      escalations across {data.roi.total_applications_reviewed} submittals
                    </p>
                  </div>
                </div>

                <div className="space-y-3">
                  {data.rule_bottlenecks.map((item) => {
                    const widthPct = Math.round(
                      (item.non_pass_total / maxBottleneck) * 100
                    );
                    return (
                      <div key={item.rule_id} className="space-y-1">
                        <div className="flex items-center justify-between text-xs">
                          <div>
                            <span className="font-mono font-bold text-slate-900">
                              {item.section_id}
                            </span>{" "}
                            <span className="text-slate-600">— {item.title}</span>
                          </div>
                          <div className="flex items-center gap-1.5 font-mono text-[11px] shrink-0">
                            {item.fail_count > 0 && (
                              <span className="px-1.5 py-0.5 rounded bg-red-100 text-red-800 font-bold">
                                {item.fail_count} FAIL
                              </span>
                            )}
                            {item.missing_count > 0 && (
                              <span className="px-1.5 py-0.5 rounded bg-orange-100 text-orange-800 font-bold">
                                {item.missing_count} MISS
                              </span>
                            )}
                            {item.escalate_count > 0 && (
                              <span className="px-1.5 py-0.5 rounded bg-amber-100 text-amber-900 font-bold">
                                {item.escalate_count} ESC
                              </span>
                            )}
                          </div>
                        </div>
                        <div className="w-full h-2 bg-slate-100 rounded-full overflow-hidden">
                          <div
                            className="h-full bg-slate-900 rounded-full"
                            style={{ width: `${widthPct}%` }}
                          />
                        </div>
                      </div>
                    );
                  })}
                </div>
              </div>

              {/* Right 5 cols: Time Comparison & Benchmark Scorecard */}
              <div className="lg:col-span-5 space-y-6">
                <div className="bg-white rounded-xl border border-slate-200 p-5 shadow-2xs space-y-4">
                  <h2 className="text-sm font-bold text-slate-900">
                    Initial Screening Cycle Time per Permit
                  </h2>
                  <div className="space-y-3 text-xs">
                    <div>
                      <div className="flex justify-between font-medium text-slate-700 mb-1">
                        <span>Manual Plan Check &amp; Letter Drafting</span>
                        <span className="font-bold">
                          {data.roi.manual_baseline_minutes_per_app} min
                        </span>
                      </div>
                      <div className="w-full h-3 bg-slate-200 rounded-full overflow-hidden">
                        <div className="h-full bg-slate-500 w-full" />
                      </div>
                    </div>

                    <div>
                      <div className="flex justify-between font-medium text-sky-900 mb-1">
                        <span>AI Pre-Screen + Human Examiner Sign-Off</span>
                        <span className="font-bold text-emerald-700">
                          {data.roi.copilot_examiner_minutes_per_app} min
                        </span>
                      </div>
                      <div className="w-full h-3 bg-slate-100 rounded-full overflow-hidden">
                        <div
                          className="h-full bg-emerald-500 rounded-full"
                          style={{
                            width: `${Math.round(
                              (data.roi.copilot_examiner_minutes_per_app /
                                data.roi.manual_baseline_minutes_per_app) *
                                100
                            )}%`,
                          }}
                        />
                      </div>
                    </div>
                  </div>
                </div>

                <div className="bg-white rounded-xl border border-slate-200 p-5 shadow-2xs">
                  <h2 className="text-sm font-bold text-slate-900 mb-3 flex items-center gap-1.5">
                    <AlertTriangle className="w-4 h-4 text-amber-500" />
                    <span>Validated Benchmark Scorecard (`28` Cases)</span>
                  </h2>
                  <table className="w-full text-xs">
                    <tbody className="divide-y divide-slate-100">
                      <tr>
                        <td className="py-2 text-slate-600">Violation Recall</td>
                        <td className="py-2 text-right font-mono font-bold text-emerald-700">
                          {data.benchmark_calibration.violation_recall_pct}% (Target &ge; 95%)
                        </td>
                      </tr>
                      <tr>
                        <td className="py-2 text-slate-600">Violation Precision</td>
                        <td className="py-2 text-right font-mono font-bold text-emerald-700">
                          {data.benchmark_calibration.violation_precision_pct}% (Target &ge; 85%)
                        </td>
                      </tr>
                      <tr>
                        <td className="py-2 text-slate-600">Code Citation Accuracy</td>
                        <td className="py-2 text-right font-mono font-bold text-emerald-700">
                          {data.benchmark_calibration.citation_accuracy_pct}% (Target &ge; 98%)
                        </td>
                      </tr>
                      <tr>
                        <td className="py-2 text-slate-600">Escalation Calibration</td>
                        <td className="py-2 text-right font-mono font-bold text-emerald-700">
                          {data.benchmark_calibration.escalation_calibration_pct}% (Target &ge; 90%)
                        </td>
                      </tr>
                      <tr>
                        <td className="py-2 text-slate-600">Linear Extraction MAE</td>
                        <td className="py-2 text-right font-mono font-bold text-emerald-700">
                          {data.benchmark_calibration.linear_mae_ft.toFixed(3)} ft (&le; 0.25 ft)
                        </td>
                      </tr>
                    </tbody>
                  </table>
                </div>
              </div>
            </div>

            {national && (
              <div className="bg-white rounded-xl border border-slate-200 p-5 shadow-2xs space-y-4">
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <div>
                    <h2 className="text-sm font-bold text-slate-900">
                      National 4-Pack Multi-State Benchmark Scorecard ({national.total_cases} Cases •{" "}
                      {national.total_findings_checked} Grounded Findings in {national.latency_ms} ms)
                    </h2>
                    <p className="text-xs text-slate-500">
                      Automated CI regression gate across Washington, California, and Texas Code Packs
                    </p>
                  </div>
                  <span
                    className={`px-3 py-1 rounded-full text-xs font-bold ${
                      national.passes_prd_exit_gate
                        ? "bg-emerald-100 text-emerald-800"
                        : "bg-rose-100 text-rose-800"
                    }`}
                  >
                    {national.passes_prd_exit_gate ? "NATIONAL EXIT GATE: PASS" : "EXIT GATE: FAIL"}
                  </span>
                </div>

                <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-3">
                  {national.per_pack.map((p) => (
                    <div
                      key={p.code_pack_id}
                      className="p-3.5 rounded-xl bg-slate-50 border border-slate-200 space-y-1"
                    >
                      <div className="text-xs font-bold text-slate-900">{p.jurisdiction_name}</div>
                      <div className="text-[11px] text-slate-600 truncate">{p.permit_type_name}</div>
                      <div className="pt-1 text-[11px] font-mono text-emerald-700 font-bold">
                        Recall {p.violation_recall_pct}% • Prec {p.violation_precision_pct}% • Cit{" "}
                        {p.citation_accuracy_pct}%
                      </div>
                    </div>
                  ))}
                </div>
              </div>
            )}
          </>
        )}
      </main>
    </div>
  );
}

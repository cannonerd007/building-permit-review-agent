export const API_BASE =
  process.env.NEXT_PUBLIC_API_BASE || "http://127.0.0.1:8000";

export type FindingStatus = "PASS" | "FAIL" | "ESCALATE" | "MISSING_INFO";

export type OverallDisposition =
  | "READY_FOR_VERIFICATION"
  | "CORRECTIONS_REQUIRED"
  | "NEEDS_HUMAN_JUDGMENT";

export interface DashboardKPIs {
  total_applications: number;
  needs_human_judgment: number;
  corrections_required: number;
  ready_for_verification: number;
  signed_off_count: number;
  estimated_hours_saved: number;
  mean_agent_latency_seconds: number;
}

export interface ApplicationSummary {
  application_id: string;
  permit_type?: string;
  site_address: string;
  parcel_apn: string;
  zoning_district: string;
  applicant_name: string;
  overall_disposition: OverallDisposition;
  fail_count: number;
  missing_count: number;
  escalate_count: number;
  pass_count: number;
  signed_off: boolean;
  signed_off_by: string | null;
  signed_off_at: string | null;
  latency_seconds: number | null;
  updated_at: string;
}

export interface SheetInfo {
  page_number: number;
  sheet_type: string;
  sheet_code: string | null;
  is_raster_only: boolean;
  vector_char_count: number;
  image_count: number;
  effective_raster_dpi: number | null;
  confidence: number;
}

export interface ComplianceFinding {
  finding_id: string;
  rule_id: string;
  category: string;
  status: FindingStatus;
  severity: string;
  summary: string;
  calculation_trace: Record<string, unknown>;
  citation: {
    section_id: string;
    title: string;
    excerpt: string;
    corpus_file?: string | null;
  };
  evidence: {
    source_doc: string;
    source_page: number;
    bbox: number[];
  } | null;
  recommended_action: string | null;
  human_review: {
    status: string;
    reviewer_id: string | null;
    override_reason: string | null;
  };
}

export interface AuditEventItem {
  event_id: number;
  actor_type: "AGENT" | "HUMAN_REVIEWER";
  actor_id: string;
  event_type: string;
  timestamp_utc: string;
  duration_ms: number | null;
  summary: string;
  details: Record<string, unknown>;
}

export interface ApplicationDetail {
  disclaimer: string;
  application_id: string;
  site_address: string;
  parcel_apn: string;
  zoning_district: string;
  applicant_name: string;
  code_pack_version: string;
  overall_disposition: OverallDisposition;
  counts: Record<FindingStatus, number>;
  signed_off: boolean;
  signed_off_by: string | null;
  signed_off_at: string | null;
  signoff_notes: string | null;
  created_at: string;
  updated_at: string;
  form: Record<string, unknown>;
  sheets: SheetInfo[];
  discrepancies: Array<{
    field: string;
    form_value: unknown;
    plan_value: unknown;
    severity: string;
    note?: string;
  }>;
  review_output: {
    application_id: string;
    overall_disposition: OverallDisposition;
    extracted_facts: Record<string, unknown>;
    findings: ComplianceFinding[];
    correction_letter_markdown: string | null;
    latency_seconds: number | null;
    cost_usd: number | null;
  };
  examiner_memo_markdown: string;
  audit_events: AuditEventItem[];
}

export async function fetchApplications(params?: {
  disposition?: string;
  permit_type?: string;
  signed_off_only?: boolean;
  search?: string;
}): Promise<{ disclaimer: string; kpis: DashboardKPIs; applications: ApplicationSummary[] }> {
  const qs = new URLSearchParams();
  if (params?.disposition && params.disposition !== "ALL") {
    qs.set("disposition", params.disposition);
  }
  if (params?.permit_type && params.permit_type !== "ALL") {
    qs.set("permit_type", params.permit_type);
  }
  if (params?.signed_off_only) {
    qs.set("signed_off_only", "true");
  }
  if (params?.search) {
    qs.set("search", params.search);
  }
  const res = await fetch(`${API_BASE}/api/applications?${qs.toString()}`, {
    cache: "no-store",
  });
  if (!res.ok) throw new Error(`Failed to fetch applications (${res.status})`);
  return res.json();
}

export async function fetchApplicationDetail(id: string): Promise<ApplicationDetail> {
  const res = await fetch(`${API_BASE}/api/applications/${encodeURIComponent(id)}`, {
    cache: "no-store",
  });
  if (!res.ok) throw new Error(`Application '${id}' not found (${res.status})`);
  return res.json();
}

export async function overrideFindingApi(
  appId: string,
  findingId: string,
  payload: {
    new_status: FindingStatus;
    reviewer_id: string;
    reason: string;
    recommended_action?: string;
    regenerate_letter?: boolean;
  }
): Promise<ApplicationDetail> {
  const res = await fetch(
    `${API_BASE}/api/applications/${encodeURIComponent(appId)}/findings/${encodeURIComponent(findingId)}`,
    {
      method: "PATCH",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    }
  );
  if (!res.ok) {
    const err = await res.json().catch(() => ({ detail: "Override failed" }));
    throw new Error(err.detail || "Override failed");
  }
  return res.json();
}

export async function saveCorrectionLetterApi(
  appId: string,
  markdown: string,
  reviewerId: string
): Promise<ApplicationDetail> {
  const res = await fetch(`${API_BASE}/api/applications/${encodeURIComponent(appId)}/letter`, {
    method: "PUT",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ markdown, reviewer_id: reviewerId }),
  });
  if (!res.ok) {
    const err = await res.json().catch(() => ({ detail: "Failed to save letter" }));
    throw new Error(err.detail || "Failed to save letter");
  }
  return res.json();
}

export async function regenerateLetterApi(
  appId: string,
  reviewerId: string
): Promise<ApplicationDetail> {
  const res = await fetch(
    `${API_BASE}/api/applications/${encodeURIComponent(appId)}/letter/regenerate`,
    {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ reviewer_id: reviewerId }),
    }
  );
  if (!res.ok) throw new Error("Failed to regenerate letter");
  return res.json();
}

export async function signOffApplicationApi(
  appId: string,
  reviewerId: string,
  notes: string
): Promise<ApplicationDetail> {
  const res = await fetch(
    `${API_BASE}/api/applications/${encodeURIComponent(appId)}/sign-off`,
    {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ reviewer_id: reviewerId, notes }),
    }
  );
  if (!res.ok) {
    const err = await res.json().catch(() => ({ detail: "Sign-off blocked" }));
    throw new Error(err.detail || "Sign-off blocked");
  }
  return res.json();
}

export interface GISParcelRecord {
  parcel_apn: string;
  site_address: string;
  zoning_district: string;
  raw_zoning: string;
  lot_area_sqft: number;
  existing_house_footprint_sqft: number;
  existing_other_structures_footprint_sqft: number;
  existing_coverage_pct: number;
  existing_adu_count: number;
  abuts_alley: boolean;
  eca_flag: string | null;
  eca_details: string[];
  historic_or_shoreline_overlay: string | null;
  tree_canopy_pct: number | null;
  urban_village: string | null;
  centroid_lat: number | null;
  centroid_lon: number | null;
  data_source: string;
}

export async function searchSeattleGisParcelsApi(
  query: string
): Promise<GISParcelRecord[]> {
  const res = await fetch(
    `${API_BASE}/api/gis/search?q=${encodeURIComponent(query)}&limit=5`,
    { cache: "no-store" }
  );
  if (!res.ok) {
    const err = await res.json().catch(() => ({ detail: "GIS search failed" }));
    throw new Error(err.detail || "GIS search failed");
  }
  const body = await res.json();
  return body.parcels || [];
}

export async function uploadApplicationApi(
  pdfFile: File,
  options: {
    formJsonText?: string;
    permitType?: string;
    codePackId?: string;
    siteAddress?: string;
    parcelApn?: string;
    applicantName?: string;
    applicationId?: string;
    lookupLiveGis?: boolean;
    authToken?: string;
  }
): Promise<ApplicationDetail> {
  const fd = new FormData();
  fd.append("plan_pdf", pdfFile);
  if (options.formJsonText && options.formJsonText.trim()) {
    fd.append("form_json", options.formJsonText);
  }
  if (options.permitType && options.permitType.trim()) {
    fd.append("permit_type", options.permitType.trim());
  }
  if (options.codePackId && options.codePackId.trim()) {
    fd.append("code_pack_id", options.codePackId.trim());
  }
  if (options.siteAddress && options.siteAddress.trim()) {
    fd.append("site_address", options.siteAddress.trim());
  }
  if (options.parcelApn && options.parcelApn.trim()) {
    fd.append("parcel_apn", options.parcelApn.trim());
  }
  if (options.applicantName && options.applicantName.trim()) {
    fd.append("applicant_name", options.applicantName.trim());
  }
  if (options.applicationId && options.applicationId.trim()) {
    fd.append("application_id", options.applicationId.trim());
  }
  if (options.lookupLiveGis) {
    fd.append("lookup_live_gis", "true");
  }
  const headers: Record<string, string> = {};
  if (options.authToken) {
    headers["Authorization"] = `Bearer ${options.authToken}`;
  }
  const res = await fetch(`${API_BASE}/api/applications/upload`, {
    method: "POST",
    headers,
    body: fd,
  });
  if (!res.ok) {
    const err = await res.json().catch(() => ({ detail: "Upload failed" }));
    throw new Error(err.detail || "Upload failed");
  }
  return res.json();
}

export interface PortfolioAnalytics {
  disclaimer: string;
  roi: {
    total_applications_reviewed: number;
    manual_baseline_minutes_per_app: number;
    copilot_examiner_minutes_per_app: number;
    minutes_saved_per_app: number;
    time_reduction_pct: number;
    throughput_multiplier: number;
    total_staff_hours_saved: number;
    loaded_examiner_hourly_rate_usd: number;
    estimated_cost_savings_usd: number;
    mean_agent_runtime_ms: number;
  };
  disposition_breakdown: Record<string, number>;
  zone_breakdown: Record<string, number>;
  rule_bottlenecks: Array<{
    rule_id: string;
    section_id: string;
    title: string;
    category: string;
    fail_count: number;
    missing_count: number;
    escalate_count: number;
    non_pass_total: number;
  }>;
  benchmark_calibration: {
    benchmark_id: string;
    cases_evaluated: number;
    violation_recall_pct: number;
    violation_precision_pct: number;
    citation_accuracy_pct: number;
    escalation_calibration_pct: number;
    linear_mae_ft: number;
    area_mape_pct: number;
  };
}

export interface ResubmissionDiffReport {
  application_id: string;
  cycle1_disposition: OverallDisposition;
  cycle2_disposition: OverallDisposition;
  resolved_items: Array<{
    rule_id: string;
    section_id: string;
    title: string;
    cycle1_status: FindingStatus;
    cycle2_status: FindingStatus;
    cycle1_summary: string;
    cycle2_summary: string;
  }>;
  unresolved_items: Array<{
    rule_id: string;
    section_id: string;
    title: string;
    cycle1_status: FindingStatus;
    cycle2_status: FindingStatus;
    cycle2_summary: string;
  }>;
  new_regressions: Array<{
    rule_id: string;
    section_id: string;
    title: string;
    cycle1_status: FindingStatus;
    cycle2_status: FindingStatus;
    cycle2_summary: string;
  }>;
  fact_deltas: Array<{
    field: string;
    cycle1_value: unknown;
    cycle2_value: unknown;
    numeric_delta: number | null;
  }>;
  all_deficiencies_resolved: boolean;
  summary_markdown: string;
}

export async function fetchAnalytics(): Promise<PortfolioAnalytics> {
  const res = await fetch(`${API_BASE}/api/analytics`, { cache: "no-store" });
  if (!res.ok) throw new Error(`Failed to fetch analytics (${res.status})`);
  return res.json();
}

export async function resubmitApplicationApi(
  appId: string,
  pdfFile: File,
  formJsonText?: string
): Promise<{ application: ApplicationDetail; diff_report: ResubmissionDiffReport }> {
  const fd = new FormData();
  fd.append("plan_pdf", pdfFile);
  if (formJsonText && formJsonText.trim()) {
    fd.append("form_json", formJsonText);
  }
  const res = await fetch(
    `${API_BASE}/api/applications/${encodeURIComponent(appId)}/resubmit`,
    {
      method: "POST",
      body: fd,
    }
  );
  if (!res.ok) {
    const err = await res.json().catch(() => ({ detail: "Resubmission failed" }));
    throw new Error(err.detail || "Resubmission failed");
  }
  return res.json();
}

// ---------------------------------------------------------------------------
// City Hall v2.0 — 311 Triage & Public Records (RCW 42.56) API Client
// ---------------------------------------------------------------------------

export interface Triage311Ticket {
  request_id: string;
  location_address: string;
  reporter_name: string;
  submitted_date: string;
  assigned_department: string;
  category_label: string;
  routing_rule_id: string;
  priority: "EMERGENCY_P0" | "HIGH_P1" | "STANDARD_P2" | "REFERRAL_OUTSIDE_CITY";
  sla_hours: number;
  requires_human_escalation: boolean;
  escalation_reason: string | null;
  citation: {
    section_id: string;
    title: string;
    excerpt: string;
  };
  internal_work_order: string;
  citizen_reply_markdown: string;
  signed_off: boolean;
  signed_off_by: string | null;
  signed_off_at: string | null;
}

export interface PRARequestItem {
  request_id: string;
  requester_name: string;
  requester_org: string | null;
  request_text: string;
  received_date: string;
  five_business_day_deadline: string;
  disposition:
    | "READY_FOR_FULL_DISCLOSURE"
    | "READY_FOR_DISCLOSURE_WITH_REDACTIONS"
    | "NEEDS_LEGAL_ESCALATION";
  requires_human_escalation: boolean;
  escalation_reasons: string[];
  total_redactions: number;
  redacted_documents: Array<{
    doc_id: string;
    title: string;
    original_text: string;
    redacted_text: string;
    redaction_count: number;
    flagged_for_legal_hold: boolean;
    legal_hold_reason: string | null;
  }>;
  exemption_log: Array<{
    entry_id: string;
    doc_id: string;
    exemption_category: string;
    masked_identifier: string;
    replacement_tag: string;
    section_id: string;
    statutory_explanation: string;
  }>;
  citations: Array<{
    section_id: string;
    title: string;
    excerpt: string;
  }>;
  response_letter_markdown: string;
  signed_off: boolean;
  signed_off_by: string | null;
  signed_off_at: string | null;
}

export async function fetch311TicketsApi(): Promise<{
  summary: {
    total: number;
    emergency_p0: number;
    needs_escalation: number;
    signed_off: number;
  };
  tickets: Triage311Ticket[];
}> {
  const res = await fetch(`${API_BASE}/api/cityhall/311`, { cache: "no-store" });
  if (!res.ok) throw new Error(`Failed to fetch 311 tickets (${res.status})`);
  return res.json();
}

export async function submit311RequestApi(payload: {
  description: string;
  location_address: string;
  reporter_name: string;
}): Promise<Triage311Ticket> {
  const res = await fetch(`${API_BASE}/api/cityhall/311`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload),
  });
  if (!res.ok) {
    const err = await res.json().catch(() => ({ detail: "311 triage failed" }));
    throw new Error(err.detail || "311 triage failed");
  }
  const body = await res.json();
  return body.ticket;
}

export async function signOff311TicketApi(
  requestId: string,
  officerId: string,
  notes: string,
  overrideDepartment?: string
): Promise<Triage311Ticket> {
  const res = await fetch(
    `${API_BASE}/api/cityhall/311/${encodeURIComponent(requestId)}/sign-off`,
    {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        officer_id: officerId,
        override_department: overrideDepartment || undefined,
        notes,
      }),
    }
  );
  if (!res.ok) {
    const err = await res.json().catch(() => ({ detail: "311 sign-off failed" }));
    throw new Error(err.detail || "311 sign-off failed");
  }
  const body = await res.json();
  return body.ticket;
}

export async function fetchPRARequestsApi(): Promise<{
  summary: {
    total: number;
    total_redactions: number;
    needs_legal_escalation: number;
    signed_off: number;
  };
  requests: PRARequestItem[];
}> {
  const res = await fetch(`${API_BASE}/api/cityhall/pra`, { cache: "no-store" });
  if (!res.ok) throw new Error(`Failed to fetch PRA requests (${res.status})`);
  return res.json();
}

export async function submitPRARequestApi(payload: {
  requester_name: string;
  requester_org?: string;
  request_text: string;
  declared_commercial_purpose: boolean;
  documents: Array<{ doc_id: string; title: string; content: string }>;
}): Promise<PRARequestItem> {
  const res = await fetch(`${API_BASE}/api/cityhall/pra`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload),
  });
  if (!res.ok) {
    const err = await res.json().catch(() => ({ detail: "PRA redaction failed" }));
    throw new Error(err.detail || "PRA redaction failed");
  }
  const body = await res.json();
  return body.request;
}

export async function signOffPRARequestApi(
  requestId: string,
  officerId: string,
  resolutionNote: string
): Promise<PRARequestItem> {
  const res = await fetch(
    `${API_BASE}/api/cityhall/pra/${encodeURIComponent(requestId)}/sign-off`,
    {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        officer_id: officerId,
        resolution_note: resolutionNote,
      }),
    }
  );
  if (!res.ok) {
    const err = await res.json().catch(() => ({ detail: "PRA sign-off blocked" }));
    throw new Error(err.detail || "PRA sign-off blocked");
  }
  const body = await res.json();
  return body.request;
}

// ---------------------------------------------------------------------------
// Phase 8 (v2.5) — Applicant Pre-Check & Live What-If Compliance Simulator
// ---------------------------------------------------------------------------

export interface WhatIfSimulationInput {
  code_pack_id: string;
  site_address?: string;
  parcel_apn?: string;
  zoning_district?: string;
  applicant_name?: string;
  applicant_signed: boolean;
  include_site_plan: boolean;
  include_floor_plan: boolean;
  include_elevations: boolean;
  has_north_arrow: boolean;
  has_scale: boolean;
  lot_area_sqft: number;
  existing_house_footprint_sqft: number;
  existing_other_structures_footprint_sqft: number;
  existing_adu_count: number;
  proposed_dadu_footprint_sqft: number;
  proposed_dadu_gfa_sqft: number;
  attached_garage_sqft: number;
  bike_storage_sqft: number;
  proposed_base_height_ft: number;
  proposed_ridge_height_ft: number;
  roof_pitch_rise_per_12: number;
  front_setback_ft: number;
  rear_setback_ft: number;
  side_setback_min_ft: number;
  side_setback_avg_ft: number;
  building_separation_ft: number;
  pedestrian_path_width_ft: number;
  off_street_parking_spaces_proposed: number;
  abuts_alley: boolean;
  is_garage_conversion: boolean;
  proposed_deck_area_sqft: number;
  deck_height_above_grade_in: number;
  guardrail_height_in: number | null;
  baluster_spacing_in: number | null;
  deck_is_covered: boolean;
  eca_flag: string | null;
  exceptional_tree_conflict: boolean;
  historic_or_shoreline_overlay: string | null;
  average_grade_method_ambiguous: boolean;
}

export interface WhatIfSimulationResult {
  code_pack_id: string;
  jurisdiction: string;
  jurisdiction_name: string;
  permit_type: string;
  permit_type_name: string;
  zoning_district: string;
  overall_disposition: OverallDisposition;
  readiness_score_pct: number;
  status_counts: Record<string, number>;
  total_rules_checked: number;
  findings: ComplianceFinding[];
  correction_letter_markdown: string;
  latency_ms: number;
  disclaimer: string;
}

export interface EphemeralPdfPrecheckResult {
  ephemeral: boolean;
  code_pack_id: string;
  jurisdiction_name: string;
  permit_type_name: string;
  overall_disposition: OverallDisposition;
  readiness_score_pct: number;
  status_counts: Record<string, number>;
  extracted_facts: Record<string, unknown>;
  findings: ComplianceFinding[];
  correction_letter_markdown: string;
  latency_seconds: number;
  disclaimer: string;
}

export async function simulatePrecheckApi(
  payload: WhatIfSimulationInput
): Promise<WhatIfSimulationResult> {
  const res = await fetch(`${API_BASE}/api/precheck/simulate`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload),
  });
  if (!res.ok) {
    const err = await res.json().catch(() => ({ detail: "Simulation failed" }));
    throw new Error(err.detail || "Simulation failed");
  }
  return res.json();
}

export async function comparePrecheckCitiesApi(
  payload: WhatIfSimulationInput
): Promise<WhatIfSimulationResult[]> {
  const res = await fetch(`${API_BASE}/api/precheck/compare-cities`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload),
  });
  if (!res.ok) {
    const err = await res.json().catch(() => ({ detail: "City comparison failed" }));
    throw new Error(err.detail || "City comparison failed");
  }
  const body = await res.json();
  return body.comparisons || [];
}

export async function runEphemeralPdfPrecheckApi(
  pdfFile: File,
  codePackId: string,
  siteAddress?: string
): Promise<EphemeralPdfPrecheckResult> {
  const fd = new FormData();
  fd.append("plan_pdf", pdfFile);
  fd.append("code_pack_id", codePackId);
  if (siteAddress && siteAddress.trim()) {
    fd.append("site_address", siteAddress.trim());
    fd.append("lookup_live_gis", "true");
  }
  const res = await fetch(`${API_BASE}/api/precheck/pdf`, {
    method: "POST",
    body: fd,
  });
  if (!res.ok) {
    const err = await res.json().catch(() => ({ detail: "PDF pre-check failed" }));
    throw new Error(err.detail || "PDF pre-check failed");
  }
  return res.json();
}

// ---------------------------------------------------------------------------
// Phase 9 (v3.0) — Code Pack Studio, Hybrid RAG Inspector & Ordinance Impact
// ---------------------------------------------------------------------------

export interface CodePackManifestItem {
  pack_id: string;
  jurisdiction: string;
  jurisdiction_name: string;
  permit_type: string;
  permit_type_name: string;
  version: string;
  effective_date: string;
  supported_zones: string[];
  corpus_files: string[];
  rule_count: number;
}

export interface CodePackDetailResponse {
  manifest: CodePackManifestItem;
  rules: Array<{
    rule_id: string;
    category: string;
    title: string;
    description: string;
    section_id: string;
    corpus_file: string;
    excerpt: string;
    severity: string;
    parameters: Record<string, unknown>;
    exceptions: string[];
    escalation_conditions: string[];
  }>;
  sections: Array<{
    section_id: string;
    title: string;
    body: string;
    corpus_file: string;
  }>;
}

export interface RagSearchHit {
  section_id: string;
  title: string;
  body: string;
  corpus_file: string;
  rrf_score: number;
  bm25_score: number;
  vector_score: number;
  associated_rule_ids: string[];
}

export interface OrdinanceImpactReport {
  code_pack_id: string;
  jurisdiction_name: string;
  permit_type_name: string;
  parameter_overrides: Record<string, Record<string, unknown>>;
  applications_evaluated: number;
  baseline_ready_count: number;
  amended_ready_count: number;
  net_newly_compliant_applications: number;
  baseline_total_fail_findings: number;
  amended_total_fail_findings: number;
  net_fail_findings_delta: number;
  estimated_review_cycles_saved: number;
  estimated_examiner_hours_saved: number;
  disposition_shifts: Array<{
    application_id: string;
    site_address: string;
    baseline_disposition: OverallDisposition;
    amended_disposition: OverallDisposition;
  }>;
  rule_transitions: Array<{
    application_id: string;
    site_address: string;
    rule_id: string;
    section_id: string;
    baseline_status: FindingStatus;
    amended_status: FindingStatus;
    direction: string;
    baseline_summary: string;
    amended_summary: string;
  }>;
  latency_ms: number;
}

export async function fetchCodePacksListApi(): Promise<CodePackManifestItem[]> {
  const res = await fetch(`${API_BASE}/api/code-packs`, { cache: "no-store" });
  if (!res.ok) throw new Error("Failed to fetch code packs");
  const body = await res.json();
  return body.code_packs || [];
}

export async function fetchCodePackDetailApi(
  packId: string
): Promise<CodePackDetailResponse> {
  const res = await fetch(
    `${API_BASE}/api/code-packs/${encodeURIComponent(packId)}`,
    { cache: "no-store" }
  );
  if (!res.ok) throw new Error(`Failed to fetch code pack '${packId}'`);
  return res.json();
}

export async function searchCodePackRagApi(
  packId: string,
  query: string,
  topK: number = 5
): Promise<RagSearchHit[]> {
  const res = await fetch(
    `${API_BASE}/api/code-packs/${encodeURIComponent(packId)}/rag-search?q=${encodeURIComponent(query)}&top_k=${topK}`,
    { cache: "no-store" }
  );
  if (!res.ok) throw new Error("Hybrid RAG search failed");
  const body = await res.json();
  return body.results || [];
}

export async function runOrdinanceImpactApi(
  packId: string,
  parameterOverrides: Record<string, Record<string, unknown>>
): Promise<OrdinanceImpactReport> {
  const res = await fetch(
    `${API_BASE}/api/code-packs/${encodeURIComponent(packId)}/impact-analysis`,
    {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ parameter_overrides: parameterOverrides }),
    }
  );
  if (!res.ok) {
    const err = await res.json().catch(() => ({ detail: "Impact simulation failed" }));
    throw new Error(err.detail || "Impact simulation failed");
  }
  return res.json();
}

// ---------------------------------------------------------------------------
// Phase 10 (v3.5) — Cryptographic SHA-256 Audit Ledger & CSV Queue Register
// ---------------------------------------------------------------------------

export interface AuditLedgerVerification {
  ledger_valid: boolean;
  immutability_triggers_active: boolean;
  active_triggers: string[];
  total_audit_events: number;
  genesis_sha256: string;
  head_sha256: string;
  verified_at_utc: string;
}

export async function fetchAuditLedgerVerificationApi(): Promise<AuditLedgerVerification> {
  const res = await fetch(`${API_BASE}/api/audit/verify`, { cache: "no-store" });
  if (!res.ok) throw new Error("Failed to verify audit ledger");
  return res.json();
}

export function getApplicationsCsvExportUrl(): string {
  return `${API_BASE}/api/applications/export-csv`;
}

// ---------------------------------------------------------------------------
// Phase 11 (v4.0) — Redline Plan PDFs, Batch ZIP Intake & Ordinance Compiler
// ---------------------------------------------------------------------------

export function getRedlinePdfExportUrl(appId: string): string {
  return `${API_BASE}/api/applications/${encodeURIComponent(appId)}/redline-pdf?download=true`;
}

export interface BatchTriageReport {
  batch_id: string;
  code_pack_id: string;
  jurisdiction_name: string;
  permit_type_name: string;
  total_pdfs_found: number;
  processed_count: number;
  error_count: number;
  ready_for_verification_count: number;
  corrections_required_count: number;
  needs_human_judgment_count: number;
  total_latency_seconds: number;
  estimated_examiner_hours_saved: number;
  items: Array<{
    source_entry: string;
    application_id: string;
    status: string;
    overall_disposition: string | null;
    fail_count: number;
    escalate_count: number;
    missing_count: number;
    pass_count: number;
    latency_seconds: number;
    error_message: string | null;
  }>;
}

export interface OrdinanceCompilePayload {
  jurisdiction_slug: string;
  jurisdiction_name: string;
  permit_type_name: string;
  ordinance_markdown: string;
}

export interface CompiledCodePackBundle {
  pack_id: string;
  manifest: CodePackManifestItem;
  rules: CodePackDetailResponse["rules"];
  normalized_corpus_markdown: string;
  extracted_parameters_summary: Record<string, unknown>;
  smoke_test_disposition: string;
  smoke_test_pass_count: number;
  smoke_test_total_rules: number;
  grounding_verified: boolean;
  defaulted_parameters?: string[];
  requires_human_review?: boolean;
  review_warnings?: string[];
}

export async function uploadBatchZipApi(
  zipFile: File,
  codePackId: string,
  batchPrefix?: string
): Promise<BatchTriageReport> {
  const fd = new FormData();
  fd.append("batch_zip", zipFile);
  fd.append("code_pack_id", codePackId);
  if (batchPrefix && batchPrefix.trim()) {
    fd.append("batch_prefix", batchPrefix.trim());
  }
  const res = await fetch(`${API_BASE}/api/applications/batch-upload`, {
    method: "POST",
    body: fd,
  });
  if (!res.ok) {
    const err = await res.json().catch(() => ({ detail: "Batch ZIP upload failed" }));
    throw new Error(err.detail || "Batch ZIP upload failed");
  }
  const body = await res.json();
  return body.report;
}

export async function fetchSampleOrdinanceApi(): Promise<OrdinanceCompilePayload> {
  const res = await fetch(`${API_BASE}/api/compiler/sample`, { cache: "no-store" });
  if (!res.ok) throw new Error("Failed to fetch sample ordinance");
  return res.json();
}

export async function compileOrdinanceApi(
  payload: OrdinanceCompilePayload
): Promise<CompiledCodePackBundle> {
  const res = await fetch(`${API_BASE}/api/compiler/compile?format=json`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload),
  });
  if (!res.ok) {
    const err = await res.json().catch(() => ({ detail: "Ordinance compilation failed" }));
    throw new Error(err.detail || "Ordinance compilation failed");
  }
  return res.json();
}

export async function downloadCompiledCodePackZipApi(
  payload: OrdinanceCompilePayload
): Promise<void> {
  const res = await fetch(`${API_BASE}/api/compiler/compile?format=zip`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload),
  });
  if (!res.ok) {
    throw new Error("Failed to download compiled Code Pack ZIP");
  }
  const blob = await res.blob();
  const url = window.URL.createObjectURL(blob);
  const a = document.createElement("a");
  a.href = url;
  a.download = `${payload.jurisdiction_slug}_adu_2026.zip`;
  document.body.appendChild(a);
  a.click();
  a.remove();
  window.URL.revokeObjectURL(url);
}

// ---------------------------------------------------------------------------
// Phase 12 (v4.5) — AutoCAD .DXF Direct Geometry Intake & Live Hot-Install
// ---------------------------------------------------------------------------

export function getSampleDxfDownloadUrl(compliant: boolean = true): string {
  return `${API_BASE}/api/cad/sample-dxf?compliant=${compliant ? "true" : "false"}`;
}

export async function uploadDxfApplicationApi(
  dxfFile: File,
  codePackId: string,
  applicantName?: string,
  applicationId?: string,
  authToken?: string
): Promise<ApplicationDetail> {
  const fd = new FormData();
  fd.append("cad_dxf", dxfFile);
  fd.append("code_pack_id", codePackId);
  if (applicantName && applicantName.trim()) {
    fd.append("applicant_name", applicantName.trim());
  }
  if (applicationId && applicationId.trim()) {
    fd.append("application_id", applicationId.trim());
  }
  const headers: Record<string, string> = {};
  if (authToken) {
    headers["Authorization"] = `Bearer ${authToken}`;
  }
  const res = await fetch(`${API_BASE}/api/applications/upload-dxf`, {
    method: "POST",
    headers,
    body: fd,
  });
  if (!res.ok) {
    const err = await res.json().catch(() => ({ detail: "CAD DXF intake failed" }));
    throw new Error(err.detail || "CAD DXF intake failed");
  }
  return res.json();
}

export async function hotInstallCompiledCodePackApi(
  payload: OrdinanceCompilePayload,
  persistToDisk: boolean = false,
  allowDefaultedParameters: boolean = false
): Promise<{
  installed: boolean;
  pack_id: string;
  registered_code_packs: string[];
  bundle: CompiledCodePackBundle;
}> {
  const res = await fetch(
    `${API_BASE}/api/compiler/install?persist_to_disk=${persistToDisk ? "true" : "false"}&allow_defaulted_parameters=${allowDefaultedParameters ? "true" : "false"}`,
    {
      method: "POST",
      headers: {
        "Content-Type": "application/json",
        "X-Permit-Role": "supervisor",
      },
      body: JSON.stringify(payload),
    }
  );
  if (!res.ok) {
    const err = await res.json().catch(() => ({ detail: "Code Pack hot-install failed" }));
    const d = err.detail;
    if (d && typeof d === "object") {
      const missing = Array.isArray(d.defaulted_parameters)
        ? ` Missing from ordinance text: ${d.defaulted_parameters.join(", ")}.`
        : "";
      throw new Error(`${d.message || "Code Pack hot-install refused."}${missing}`);
    }
    throw new Error(d || "Code Pack hot-install failed");
  }
  return res.json();
}

// ---------------------------------------------------------------------------
// Phase 13 (v5.0) — National Multi-State Benchmark & Public Permit Tracker
// ---------------------------------------------------------------------------

export interface NationalBenchmarkScorecard {
  total_cases: number;
  code_packs_evaluated: number;
  overall_disposition_accuracy_pct: number;
  violation_recall_pct: number;
  violation_precision_pct: number;
  escalation_calibration_pct: number;
  citation_accuracy_pct: number;
  total_findings_checked: number;
  latency_ms: number;
  passes_prd_exit_gate: boolean;
  per_pack: Array<{
    code_pack_id: string;
    jurisdiction_name: string;
    permit_type_name: string;
    cases_count: number;
    disposition_exact_matches: number;
    violation_recall_pct: number;
    violation_precision_pct: number;
    escalation_calibration_pct: number;
    citation_accuracy_pct: number;
  }>;
}

export interface PublicPermitTracker {
  application_id: string;
  jurisdiction: string;
  permit_type: string;
  site_address: string;
  zoning_district: string;
  applicant_initials: string;
  code_pack_version: string;
  overall_disposition: OverallDisposition;
  is_official_determination: boolean;
  signed_off_at: string | null;
  status_banner: string;
  counts: {
    PASS: number;
    ACTION_REQUIRED: number;
    PENDING_SPECIALIST_REVIEW: number;
  };
  milestones: Array<{
    stage: string;
    state: "COMPLETED" | "IN_PROGRESS" | "PENDING";
    detail: string;
  }>;
  actionable_corrections: Array<{
    rule_id: string;
    category: string;
    status: string;
    section_id: string;
    code_title: string;
    summary: string;
    recommended_action: string;
    sheet_page: number | null;
  }>;
  applicant_letter_markdown: string;
  updated_at: string;
}

export async function fetchNationalBenchmarkApi(): Promise<NationalBenchmarkScorecard> {
  const res = await fetch(`${API_BASE}/api/benchmarks/national`, { cache: "no-store" });
  if (!res.ok) throw new Error("Failed to fetch national benchmark scorecard");
  return res.json();
}

export async function fetchPublicPermitTrackerApi(
  applicationId: string
): Promise<PublicPermitTracker> {
  const res = await fetch(
    `${API_BASE}/api/public/track/${encodeURIComponent(applicationId.trim())}`,
    { cache: "no-store" }
  );
  if (!res.ok) {
    const err = await res.json().catch(() => ({ detail: "Permit application not found" }));
    throw new Error(err.detail || "Permit application not found");
  }
  return res.json();
}

// ---------------------------------------------------------------------------
// Phase 14 (v6.0) — Multi-Tenant Architect Studio SaaS Auth & Private Workspace
// ---------------------------------------------------------------------------

export interface StudioUser {
  user_id: string;
  email: string;
  full_name: string;
  studio_name: string;
  role: string;
}

export interface StudioAuthResponse {
  token: string;
  token_type: string;
  expires_in: number;
  user: StudioUser;
}

export interface StudioProjectSummary {
  application_id: string;
  jurisdiction: string;
  permit_type: string;
  site_address: string;
  parcel_apn: string;
  zoning_district: string;
  applicant_name: string;
  code_pack_version: string;
  overall_disposition: OverallDisposition;
  fail_count: number;
  missing_count: number;
  escalate_count: number;
  pass_count: number;
  signed_off: boolean;
  signed_off_at: string | null;
  latency_seconds: number | null;
  updated_at: string;
}

export interface StudioProjectsWorkspaceResponse {
  disclaimer: string;
  studio_name: string;
  user: StudioUser;
  kpis: {
    total_projects: number;
    ready_for_verification: number;
    corrections_required: number;
    needs_human_judgment: number;
    signed_off_count: number;
  };
  projects: StudioProjectSummary[];
}

export interface StudioProjectDetail {
  disclaimer: string;
  application_id: string;
  owner_user_id: string;
  site_address: string;
  parcel_apn: string;
  zoning_district: string;
  applicant_name: string;
  code_pack_version: string;
  overall_disposition: OverallDisposition;
  counts: Record<FindingStatus, number>;
  signed_off: boolean;
  signed_off_at: string | null;
  created_at: string;
  updated_at: string;
  sheets: SheetInfo[];
  discrepancies: Array<{
    field: string;
    form_value: unknown;
    plan_value: unknown;
    severity: string;
    note?: string;
  }>;
  review_output: {
    application_id: string;
    overall_disposition: OverallDisposition;
    extracted_facts: Record<string, unknown>;
    findings: ComplianceFinding[];
    correction_letter_markdown: string | null;
    latency_seconds: number | null;
  };
}

export async function registerStudioAccountApi(payload: {
  email: string;
  password: string;
  full_name: string;
  studio_name: string;
}): Promise<StudioAuthResponse> {
  const res = await fetch(`${API_BASE}/api/auth/register`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload),
  });
  if (!res.ok) {
    const err = await res.json().catch(() => ({ detail: "Registration failed" }));
    throw new Error(err.detail || "Registration failed");
  }
  return res.json();
}

export async function loginStudioAccountApi(payload: {
  email: string;
  password: string;
}): Promise<StudioAuthResponse> {
  const res = await fetch(`${API_BASE}/api/auth/login`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload),
  });
  if (!res.ok) {
    const err = await res.json().catch(() => ({ detail: "Sign-in failed" }));
    throw new Error(err.detail || "Sign-in failed");
  }
  return res.json();
}

export async function fetchMyStudioProjectsApi(
  token: string
): Promise<StudioProjectsWorkspaceResponse> {
  const res = await fetch(`${API_BASE}/api/my/projects`, {
    headers: { Authorization: `Bearer ${token}` },
    cache: "no-store",
  });
  if (!res.ok) {
    const err = await res.json().catch(() => ({ detail: "Session expired" }));
    throw new Error(err.detail || "Failed to load studio workspace");
  }
  return res.json();
}

export async function fetchMyStudioProjectDetailApi(
  token: string,
  applicationId: string
): Promise<StudioProjectDetail> {
  const res = await fetch(
    `${API_BASE}/api/my/projects/${encodeURIComponent(applicationId)}`,
    {
      headers: { Authorization: `Bearer ${token}` },
      cache: "no-store",
    }
  );
  if (!res.ok) {
    const err = await res.json().catch(() => ({ detail: "Access denied" }));
    throw new Error(err.detail || "Failed to load project detail");
  }
  return res.json();
}

export async function downloadMyStudioRedlinePdfApi(
  token: string,
  applicationId: string
): Promise<void> {
  const res = await fetch(
    `${API_BASE}/api/my/projects/${encodeURIComponent(applicationId)}/redline-pdf`,
    {
      headers: { Authorization: `Bearer ${token}` },
    }
  );
  if (!res.ok) {
    const err = await res.json().catch(() => ({ detail: "Redline export failed" }));
    throw new Error(err.detail || "Redline export failed");
  }
  const blob = await res.blob();
  const url = window.URL.createObjectURL(blob);
  const a = document.createElement("a");
  a.href = url;
  a.download = `${applicationId}_studio_redline.pdf`;
  document.body.appendChild(a);
  a.click();
  a.remove();
  window.URL.revokeObjectURL(url);
}

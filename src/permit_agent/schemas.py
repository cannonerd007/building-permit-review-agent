"""Core Pydantic v2 data schemas for the Building Permit Review Agent.

Aligned with PRD Section 6: covers permit applications, extracted facts with
page/bounding-box provenance, structured municipal code rules, compliance
findings, review outputs, and benchmark ground-truth labels.
"""

from __future__ import annotations

from enum import Enum
from typing import Any, Optional

from pydantic import BaseModel, Field


class SheetType(str, Enum):
    COVER_SHEET = "COVER_SHEET"
    SITE_PLAN = "SITE_PLAN"
    FLOOR_PLAN = "FLOOR_PLAN"
    ELEVATIONS = "ELEVATIONS"
    DETAILS = "DETAILS"
    APPLICATION_FORM = "APPLICATION_FORM"
    OTHER = "OTHER"


class ExtractionMethod(str, Enum):
    FORM_STRUCTURED = "form_structured"
    VECTOR_TEXT = "vector_text"
    VLM_CROPPED = "vlm_cropped"
    HYBRID_RECONCILED = "hybrid_reconciled"


class FindingStatus(str, Enum):
    PASS = "PASS"
    FAIL = "FAIL"
    ESCALATE = "ESCALATE"
    MISSING_INFO = "MISSING_INFO"


class RuleCategory(str, Enum):
    COMPLETENESS = "COMPLETENESS"
    ELIGIBILITY = "ELIGIBILITY"
    FLOOR_AREA = "FLOOR_AREA"
    LOT_COVERAGE = "LOT_COVERAGE"
    HEIGHT = "HEIGHT"
    SETBACKS = "SETBACKS"
    SITE_ACCESS = "SITE_ACCESS"
    PARKING = "PARKING"
    OVERLAY_DISCRETIONARY = "OVERLAY_DISCRETIONARY"


class Severity(str, Enum):
    BLOCKING = "BLOCKING"
    WARNING = "WARNING"
    INFO = "INFO"


class OverallDisposition(str, Enum):
    READY_FOR_VERIFICATION = "READY_FOR_VERIFICATION"
    CORRECTIONS_REQUIRED = "CORRECTIONS_REQUIRED"
    NEEDS_HUMAN_JUDGMENT = "NEEDS_HUMAN_JUDGMENT"


# ---------------------------------------------------------------------------
# 1. Application Intake Models
# ---------------------------------------------------------------------------


class ApplicationForm(BaseModel):
    """Structured permit application form submitted alongside the PDF plan set."""

    application_id: str
    jurisdiction: str = "seattle_wa"
    permit_type: str = "detached_adu"
    site_address: str
    parcel_apn: str
    zoning_district: str
    applicant_name: str
    applicant_signed: bool = True

    # Self-reported project metrics on the intake form (may conflict with drawings!)
    lot_area_sqft: float
    existing_house_footprint_sqft: float
    existing_other_structures_footprint_sqft: float = 0.0
    existing_adu_count: int = 0
    proposed_dadu_footprint_sqft: float = 0.0
    proposed_dadu_gfa_sqft: float = 0.0
    attached_garage_sqft: float = 0.0
    bike_storage_sqft: float = 0.0
    proposed_base_height_ft: float = 0.0
    proposed_ridge_height_ft: float = 0.0
    roof_pitch_rise_per_12: float = 0.0
    front_setback_ft: float = 0.0
    rear_setback_ft: float = 0.0
    side_setback_min_ft: float = 0.0
    side_setback_avg_ft: float = 0.0
    building_separation_ft: float = 0.0
    pedestrian_path_width_ft: float = 3.5
    off_street_parking_spaces_proposed: int = 0
    abuts_alley: bool = False
    is_garage_conversion: bool = False

    # Residential Deck metrics (SDCI Tip 312 / SRC R312)
    proposed_deck_area_sqft: float = 0.0
    deck_height_above_grade_in: float = 0.0
    guardrail_height_in: Optional[float] = None
    baluster_spacing_in: Optional[float] = None
    deck_is_covered: bool = False

    # Site overlays / environmental disclosures
    eca_flag: Optional[str] = None
    exceptional_tree_conflict: bool = False
    historic_or_shoreline_overlay: Optional[str] = None
    average_grade_method_ambiguous: bool = False


# ---------------------------------------------------------------------------
# 2. Extracted Plan Facts & Discrepancies
# ---------------------------------------------------------------------------


class FactValue(BaseModel):
    """Single extracted dimension or attribute with visual provenance."""

    value: Any
    unit: Optional[str] = None
    source_doc: str
    source_page: int = Field(ge=1)
    bbox: list[float] = Field(
        default_factory=lambda: [0.0, 0.0, 1.0, 1.0],
        min_length=4,
        max_length=4,
        description="Normalized [x0, y0, x1, y1] coordinates on source_page.",
    )
    extraction_method: ExtractionMethod
    confidence: float = Field(ge=0.0, le=1.0)
    raw_text: Optional[str] = None


class Discrepancy(BaseModel):
    """Material conflict between application form and architectural drawings."""

    field: str
    form_value: Any
    plan_value: Any
    severity: str = "HIGH"
    note: Optional[str] = None


class ExtractedPlanFacts(BaseModel):
    """Structured extraction output produced prior to deterministic compliance checks."""

    application_id: str
    jurisdiction: str
    permit_type: str
    zoning_district: Optional[str] = None
    detected_sheets: list[SheetType] = Field(default_factory=list)
    facts: dict[str, FactValue] = Field(default_factory=dict)
    discrepancies: list[Discrepancy] = Field(default_factory=list)


# ---------------------------------------------------------------------------
# 3. Code Pack & Rule Models
# ---------------------------------------------------------------------------


class CodeCitation(BaseModel):
    section_id: str
    title: str
    excerpt: str
    corpus_file: Optional[str] = None


class CodeRule(BaseModel):
    """Structured rule card linking deterministic parameters to legal code citations."""

    rule_id: str
    category: RuleCategory
    title: str
    description: str
    section_id: str
    corpus_file: str
    excerpt: str
    severity: Severity = Severity.BLOCKING
    parameters: dict[str, Any] = Field(default_factory=dict)
    exceptions: list[str] = Field(default_factory=list)
    escalation_conditions: list[str] = Field(default_factory=list)


class CodePackManifest(BaseModel):
    pack_id: str
    jurisdiction: str
    jurisdiction_name: str
    permit_type: str
    permit_type_name: str
    version: str
    effective_date: str
    supported_zones: list[str]
    corpus_files: list[str]
    rule_count: int


# ---------------------------------------------------------------------------
# 4. Compliance Findings & Review Output
# ---------------------------------------------------------------------------


class EvidenceRef(BaseModel):
    source_doc: str
    source_page: int = Field(ge=1)
    bbox: list[float] = Field(default_factory=lambda: [0.0, 0.0, 1.0, 1.0])


class HumanReviewState(BaseModel):
    status: str = "PENDING"
    reviewer_id: Optional[str] = None
    override_reason: Optional[str] = None


class ComplianceFinding(BaseModel):
    finding_id: str
    rule_id: str
    category: RuleCategory
    status: FindingStatus
    severity: Severity = Severity.BLOCKING
    summary: str
    calculation_trace: dict[str, Any] = Field(default_factory=dict)
    citation: CodeCitation
    evidence: Optional[EvidenceRef] = None
    recommended_action: Optional[str] = None
    human_review: HumanReviewState = Field(default_factory=HumanReviewState)


class ReviewOutput(BaseModel):
    """Standardized output produced by the Permit Review Agent for evaluation & UI."""

    application_id: str
    jurisdiction: str = "seattle_wa"
    permit_type: str = "detached_adu"
    overall_disposition: OverallDisposition
    extracted_facts: dict[str, float | int | bool | str | None] = Field(
        default_factory=dict,
        description="Flat map of final numeric/boolean facts used for MAE scoring.",
    )
    findings: list[ComplianceFinding] = Field(default_factory=list)
    correction_letter_markdown: Optional[str] = None
    latency_seconds: Optional[float] = None
    cost_usd: Optional[float] = None


# ---------------------------------------------------------------------------
# 5. Benchmark Ground-Truth Labels
# ---------------------------------------------------------------------------


class ExpectedFindingLabel(BaseModel):
    """Ground-truth expectation for a specific rule violation, missing item, or escalation."""

    rule_id: str
    expected_status: FindingStatus
    expected_section_id: str
    reason: str


class GroundTruthCase(BaseModel):
    """Authoritative ground truth for one benchmark test application."""

    case_id: str
    cohort: str = Field(
        description="One of: compliant, single_violation, multi_violation, edge_escalation"
    )
    title: str
    description: str
    expected_disposition: OverallDisposition
    true_plan_facts: dict[str, float | int | bool | str | None] = Field(
        description="Exact ground-truth values drawn on the architectural plans (None if omitted/illegible)."
    )
    expected_non_pass_findings: list[ExpectedFindingLabel] = Field(
        default_factory=list,
        description="Every rule expected to produce FAIL, MISSING_INFO, or ESCALATE. All other rules must PASS.",
    )
    planted_discrepancies: list[str] = Field(default_factory=list)

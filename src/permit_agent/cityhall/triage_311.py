"""Seattle 311 ('Find It, Fix It') Citizen Request Triage & Dispatch Agent.

Reuses the shared `CodePack` + `HybridCodeRetriever` + strict citation grounding
architecture to classify 311 requests, escalate active life-safety hazards,
detect state-highway / non-Seattle jurisdictional boundaries, assign municipal
SLAs, and draft citizen acknowledgment responses.
"""

from __future__ import annotations

import re
from datetime import date
from typing import Literal

from pydantic import BaseModel, Field

from permit_agent.code_pack import CodePack, get_code_pack_for_permit_type
from permit_agent.rag.retriever import HybridCodeRetriever
from permit_agent.schemas import CodeCitation

Priority311 = Literal[
    "EMERGENCY_P0",
    "HIGH_P1",
    "STANDARD_P2",
    "REFERRAL_OUTSIDE_CITY",
]


class Citizen311Request(BaseModel):
    request_id: str
    description: str = Field(min_length=5)
    location_address: str = Field(min_length=3)
    reporter_name: str = "Seattle Resident"
    submitted_date: str | None = None


class Triage311Output(BaseModel):
    request_id: str
    location_address: str
    reporter_name: str
    submitted_date: str
    assigned_department: str
    category_label: str
    routing_rule_id: str
    priority: Priority311
    sla_hours: int
    requires_human_escalation: bool
    escalation_reason: str | None = None
    citation: CodeCitation
    internal_work_order: str
    citizen_reply_markdown: str
    signed_off: bool = False
    signed_off_by: str | None = None
    signed_off_at: str | None = None


EMERGENCY_PATTERNS = [
    r"\b(?:downed|sparking|live)\s+(?:power|electric(?:al)?|utility)\s+line",
    r"\bgas\s+(?:leak|odor|smell)\b",
    r"\bwater\s+main\s+(?:break|burst|geyser)",
    r"\b(?:active\s+)?(?:sinkhole|mudslide|landslide)\b",
    r"\btraffic\s+(?:light|signal)s?\s+(?:completely\s+)?(?:out|dark|dead)\b",
]

OUTSIDE_JURISDICTION_PATTERNS = [
    (r"\b(?:I-5|INTERSTATE\s*5|I-90|SR-?99|SR-?520|HIGHWAY\s*99)\b", "Washington State Department of Transportation (WSDOT)"),
    (r"\b(?:BELLEVUE|KIRKLAND|REDMOND|RENTON|TACOMA|SHORELINE|BURIEN)\b", "Neighboring Municipal Jurisdiction"),
]


class Service311TriageAgent:
    """Deterministic + Hybrid-RAG 311 triage copilot grounded in `seattle_wa_cityhall_v2`."""

    def __init__(self, code_pack: CodePack | None = None) -> None:
        self.code_pack = code_pack or get_code_pack_for_permit_type("cityhall_311_pra")
        self.retriever = HybridCodeRetriever(self.code_pack)

    def triage_request(self, req: Citizen311Request) -> Triage311Output:
        s_date = req.submitted_date or date.today().isoformat()
        combined_text = f"{req.description} {req.location_address}"

        # 1. Check Immediate Life-Safety Emergency (P0)
        for pat in EMERGENCY_PATTERNS:
            if re.search(pat, combined_text, flags=re.IGNORECASE):
                _, cit = self.retriever.retrieve_for_rule("CH_311_EMERGENCY_ESCALATION")
                self._assert_valid_citation(cit)
                esc_reason = (
                    "Active life-safety hazard detected in citizen report; immediate 24/7 Emergency "
                    "Operations / 911 dispatch confirmation required."
                )
                return self._build_output(
                    req=req,
                    s_date=s_date,
                    dept="24/7 Emergency Operations / Seattle City Light / SPU Dispatch",
                    category="Life-Safety Emergency Hazard",
                    rule_id="CH_311_EMERGENCY_ESCALATION",
                    priority="EMERGENCY_P0",
                    sla_hours=1,
                    escalate=True,
                    esc_reason=esc_reason,
                    cit=cit,
                )

        # 2. Check State Highway / Outside City Limits Boundary
        for pat, external_agency in OUTSIDE_JURISDICTION_PATTERNS:
            if re.search(pat, combined_text, flags=re.IGNORECASE):
                _, cit = self.retriever.retrieve_for_rule("CH_311_JURISDICTION_BOUNDARY")
                self._assert_valid_citation(cit)
                return self._build_output(
                    req=req,
                    s_date=s_date,
                    dept=f"Intergovernmental Referral -> {external_agency}",
                    category="Outside City Right-of-Way Referral",
                    rule_id="CH_311_JURISDICTION_BOUNDARY",
                    priority="REFERRAL_OUTSIDE_CITY",
                    sla_hours=24,
                    escalate=False,
                    esc_reason=None,
                    cit=cit,
                )

        # 3. Departmental Routing via Deterministic Keyword Signals + Hybrid RAG Fallback
        text_lower = combined_text.lower()
        if any(
            kw in text_lower
            for kw in (
                "unpermitted",
                "without a permit",
                "dadu",
                "construction noise",
                "jackhammer",
                "zoning violation",
                "vacant building",
                "deck without",
            )
        ):
            rule_id = "CH_311_SDCI_CODE"
            dept = "SDCI Code Compliance"
            cat = "Land Use / Unpermitted Construction & Noise"
            prio: Priority311 = "STANDARD_P2"
            sla = 120
        elif any(
            kw in text_lower
            for kw in (
                "tree",
                "limb",
                "branch",
                "arborist",
                "park trail",
            )
        ):
            rule_id = "CH_311_PARKS_TREES"
            dept = "SDOT / SDCI Urban Forestry & Seattle Parks (SPR)"
            cat = "Hazardous Tree / Park Maintenance"
            prio = "HIGH_P1"
            sla = 48
        elif any(
            kw in text_lower
            for kw in (
                "dumping",
                "mattress",
                "graffiti",
                "garbage",
                "compost",
                "storm drain",
                "catch basin",
                "clogged drain",
            )
        ):
            rule_id = "CH_311_SPU_UTILITIES"
            dept = "Seattle Public Utilities (SPU)"
            cat = "Illegal Dumping, Graffiti & Drainage"
            prio = "HIGH_P1" if "drain" in text_lower or "basin" in text_lower else "STANDARD_P2"
            sla = 72
        elif any(
            kw in text_lower
            for kw in (
                "pothole",
                "streetlight",
                "stop sign",
                "street sign",
                "sidewalk",
                "bike lane",
                "crosswalk",
            )
        ):
            rule_id = "CH_311_SDOT_ROW"
            dept = "Seattle Department of Transportation (SDOT)"
            cat = "Street, Sidewalk & Signal Maintenance"
            prio = "HIGH_P1" if "stop sign" in text_lower else "STANDARD_P2"
            sla = 72
        else:
            # Ambiguous multi-department request: use Hybrid RAG top match and escalate for human dispatcher verification
            hits = self.retriever.search(req.description, top_k=2)
            top = hits[0] if hits else None
            matched_rule = (
                top.associated_rule_ids[0]
                if top and top.associated_rule_ids
                else "CH_311_SDOT_ROW"
            )
            _, cit = self.retriever.retrieve_for_rule(matched_rule)
            self._assert_valid_citation(cit)
            return self._build_output(
                req=req,
                s_date=s_date,
                dept="Customer Service Bureau (Manual Dispatch Review)",
                category="Ambiguous Multi-Department Request",
                rule_id=matched_rule,
                priority="STANDARD_P2",
                sla_hours=72,
                escalate=True,
                esc_reason="Request text does not unambiguously match a single department; routed to human 311 coordinator.",
                cit=cit,
            )

        _, cit = self.retriever.retrieve_for_rule(rule_id)
        self._assert_valid_citation(cit)
        return self._build_output(
            req=req,
            s_date=s_date,
            dept=dept,
            category=cat,
            rule_id=rule_id,
            priority=prio,
            sla_hours=sla,
            escalate=False,
            esc_reason=None,
            cit=cit,
        )

    def _assert_valid_citation(self, cit: CodeCitation) -> None:
        if not self.code_pack.is_valid_citation(cit.section_id):
            raise ValueError(f"Ungrounded 311 policy citation: {cit.section_id}")

    def _build_output(
        self,
        *,
        req: Citizen311Request,
        s_date: str,
        dept: str,
        category: str,
        rule_id: str,
        priority: Priority311,
        sla_hours: int,
        escalate: bool,
        esc_reason: str | None,
        cit: CodeCitation,
    ) -> Triage311Output:
        work_order = (
            f"[{priority}] Dispatch {dept} to {req.location_address} within {sla_hours}h SLA. "
            f"Issue: {req.description}"
        )
        emergency_notice = (
            "\n> **URGENT SAFETY NOTICE:** Because your report describes a potential life-safety hazard, "
            "this ticket has been escalated to 24/7 Emergency Dispatch (`< 1 hour` target). **If anyone is in "
            "immediate danger, please call 911 immediately.**\n"
            if priority == "EMERGENCY_P0"
            else ""
        )
        reply_md = "\n".join(
            [
                "> **AI-Assisted 311 Triage Draft — Pending Customer Service Bureau Verification**",
                emergency_notice,
                f"## City of Seattle 311 Service Acknowledgment — `{req.request_id}`",
                "",
                f"Hello {req.reporter_name},",
                "",
                f"Thank you for submitting your report regarding **{req.location_address}** on `{s_date}`.",
                f"- **Assigned Agency / Queue:** **{dept}**",
                f"- **Service Category:** {category}",
                f"- **Priority & Target SLA:** `{priority}` (Target initial action within **{sla_hours} hour(s)**)",
                f"- **Routing Policy Citation:** **{cit.section_id}** — *\"{cit.excerpt}\"*",
                "",
                "We will update this service ticket as field staff inspect or resolve the issue.",
            ]
        )
        return Triage311Output(
            request_id=req.request_id,
            location_address=req.location_address,
            reporter_name=req.reporter_name,
            submitted_date=s_date,
            assigned_department=dept,
            category_label=category,
            routing_rule_id=rule_id,
            priority=priority,
            sla_hours=sla_hours,
            requires_human_escalation=escalate,
            escalation_reason=esc_reason,
            citation=cit,
            internal_work_order=work_order,
            citizen_reply_markdown=reply_md,
        )


def build_sample_311_requests() -> list[Citizen311Request]:
    return [
        Citizen311Request(
            request_id="311-2026-0101",
            location_address="4500 Stone Way N, Seattle, WA 98103",
            reporter_name="Elena Vance",
            description="Sparking downed power line lying across the wet sidewalk after windstorm.",
            submitted_date="2026-12-19",
        ),
        Citizen311Request(
            request_id="311-2026-0102",
            location_address="5214 36th Ave NE, Seattle, WA 98105",
            reporter_name="Marcus Rivera",
            description="Neighbor is framing a two-story backyard DADU 2 feet from our fence without a permit posted and running power saws at 10:30 PM.",
            submitted_date="2026-12-19",
        ),
        Citizen311Request(
            request_id="311-2026-0103",
            location_address="15th Ave NW & NW Market St, Seattle, WA 98107",
            reporter_name="D. Takahashi",
            description="Deep pothole in the right bike lane causing cyclists to swerve into traffic.",
            submitted_date="2026-12-19",
        ),
        Citizen311Request(
            request_id="311-2026-0104",
            location_address="Alley behind 3109 E Harrison St, Seattle, WA 98112",
            reporter_name="S. Patel",
            description="Illegal dumping of mattresses and construction debris blocking clogged storm drain in public alley.",
            submitted_date="2026-12-19",
        ),
        Citizen311Request(
            request_id="311-2026-0105",
            location_address="2419 Queen Anne Ave N, Seattle, WA 98109",
            reporter_name="C. Lindqvist",
            description="Large split Douglas Fir street tree branch hanging precariously over pedestrian walkway.",
            submitted_date="2026-12-19",
        ),
        Citizen311Request(
            request_id="311-2026-0106",
            location_address="I-5 Northbound Express Lanes near Mercer St On-Ramp",
            reporter_name="T. Nguyen",
            description="Large pothole and damaged highway sign in center lane of I-5 Northbound.",
            submitted_date="2026-12-19",
        ),
    ]

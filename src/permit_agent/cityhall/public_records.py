"""Washington Public Records Act (RCW 42.56 / FOIA) Redaction & Fulfillment Copilot.

1. Computes mandatory 5-business-day statutory deadline under `RCW 42.56.520`.
2. Scans responsive municipal records and deterministically redacts exempt PII:
   - Social Security Numbers (`RCW 42.56.230(5)`)
   - Bank / Credit Card / Financial Account Numbers (`RCW 42.56.230(5)`)
   - WA Driver's License Numbers (`RCW 42.56.230(5)`)
   - Private Citizen Personal Emails & Phones (`RCW 42.56.230(3)`), while
     preserving `@seattle.gov` public official emails unredacted!
3. Generates the legally required Washington PRA Itemized Exemption Log.
4. Escalates (`NEEDS_LEGAL_ESCALATION`) records involving Attorney-Client
   Privilege (`RCW 5.60.060(2)(a)` / `RCW 42.56.290`), Confidential Complainant
   Identities (`RCW 42.56.240(2)`), or Commercial Solicitation Lists
   (`RCW 42.56.070(8)`)—blocking release until Public Disclosure Officer sign-off.
"""

from __future__ import annotations

import re
from datetime import date, timedelta
from typing import Literal

from pydantic import BaseModel, Field

from permit_agent.code_pack import CodePack, get_code_pack_for_permit_type
from permit_agent.rag.retriever import HybridCodeRetriever
from permit_agent.schemas import CodeCitation

PRADisposition = Literal[
    "READY_FOR_FULL_DISCLOSURE",
    "READY_FOR_DISCLOSURE_WITH_REDACTIONS",
    "NEEDS_LEGAL_ESCALATION",
]


class CandidateRecordDoc(BaseModel):
    doc_id: str
    title: str
    content: str


class PublicRecordsRequest(BaseModel):
    request_id: str
    requester_name: str
    requester_org: str | None = None
    request_text: str = Field(min_length=5)
    declared_commercial_purpose: bool = False
    received_date: str = "2026-12-18"
    documents: list[CandidateRecordDoc] = Field(default_factory=list)


class RedactionEntry(BaseModel):
    entry_id: str
    doc_id: str
    exemption_category: str
    masked_identifier: str
    replacement_tag: str
    section_id: str
    statutory_explanation: str


class RedactedDocumentOutput(BaseModel):
    doc_id: str
    title: str
    original_text: str
    redacted_text: str
    redaction_count: int
    flagged_for_legal_hold: bool = False
    legal_hold_reason: str | None = None


class PublicRecordsOutput(BaseModel):
    request_id: str
    requester_name: str
    requester_org: str | None = None
    request_text: str
    received_date: str
    five_business_day_deadline: str
    disposition: PRADisposition
    requires_human_escalation: bool
    escalation_reasons: list[str] = Field(default_factory=list)
    total_redactions: int
    redacted_documents: list[RedactedDocumentOutput]
    exemption_log: list[RedactionEntry]
    citations: list[CodeCitation]
    response_letter_markdown: str
    signed_off: bool = False
    signed_off_by: str | None = None
    signed_off_at: str | None = None


def add_business_days(start_iso: str, business_days: int = 5) -> str:
    """Compute statutory response deadline skipping Saturdays and Sundays."""
    dt = date.fromisoformat(start_iso)
    added = 0
    while added < business_days:
        dt += timedelta(days=1)
        if dt.weekday() < 5:
            added += 1
    return dt.isoformat()


SSN_RE = re.compile(r"\b\d{3}-\d{2}-(\d{4})\b")
FIN_ACCT_RE = re.compile(
    r"((?:Bank\s+Acct|Acct|Account|Card|Routing)\s*(?:No\.?\s*:?|#\s*:?|:)\s*)([\d-]{8,19})\b",
    re.IGNORECASE,
)
WA_DL_RE = re.compile(
    r"((?:WA\s*DL|Driver'?s?\s*License)\s*(?:No\.?\s*:?|#\s*:?|:)\s*)([A-Z0-9*]{7,14})\b",
    re.IGNORECASE,
)
PRIVATE_EMAIL_RE = re.compile(
    r"\b([a-zA-Z0-9._%+-]+@(?!seattle\.gov\b|wa\.gov\b)[a-zA-Z0-9.-]+\.[a-zA-Z]{2,})\b"
)
PRIVATE_PHONE_RE = re.compile(
    r"((?:Personal|Resident|Home|Cell|Private)\s*(?:Phone|Tel|Mobile)\s*:?\s*)(\(?\d{3}\)?[-.\s]?\d{3}[-.\s]?\d{4})",
    re.IGNORECASE,
)

PRIVILEGE_HOLD_RE = re.compile(
    r"ATTORNEY-CLIENT\s+PRIVILEGED|CONFIDENTIAL\s+LEGAL\s+ADVICE|LITIGATION\s+WORK\s+PRODUCT",
    re.IGNORECASE,
)
CONFIDENTIAL_COMPLAINANT_RE = re.compile(
    r"CONFIDENTIAL\s+COMPLAINANT|NON-DISCLOSURE\s+REQUESTED\s+BY\s+WITNESS|FEAR\s+OF\s+RETALIATION",
    re.IGNORECASE,
)
COMMERCIAL_LIST_RE = re.compile(
    r"(?:commercial\s+(?:marketing|solicitation|purpose)|sales\s+lead\s+list|mail(?:ing)?\s+list\s+of\s+all\s+(?:homeowners|applicants))",
    re.IGNORECASE,
)


class PublicRecordsCopilot:
    """Deterministic PII redactor, Exemption Log builder & legal-hold escalator for RCW 42.56."""

    def __init__(self, code_pack: CodePack | None = None) -> None:
        self.code_pack = code_pack or get_code_pack_for_permit_type("cityhall_311_pra")
        self.retriever = HybridCodeRetriever(self.code_pack)

    def process_request(self, req: PublicRecordsRequest) -> PublicRecordsOutput:
        deadline = add_business_days(req.received_date, business_days=5)
        used_rules: list[str] = ["CH_PRA_5DAY_DEADLINE"]
        escalation_reasons: list[str] = []

        # 1. Check Commercial Purpose List Prohibition (RCW 42.56.070(8))
        if req.declared_commercial_purpose or COMMERCIAL_LIST_RE.search(req.request_text):
            used_rules.append("CH_PRA_COMMERCIAL_AND_COMPLAINANT")
            escalation_reasons.append(
                "Request indicates a commercial solicitation / lead-generation list of individuals, "
                "prohibited under RCW 42.56.070(8); requires Public Disclosure Officer commercial-purpose affidavit/denial."
            )

        redacted_docs: list[RedactedDocumentOutput] = []
        exemption_log: list[RedactionEntry] = []
        entry_counter = 0

        for doc in req.documents:
            # 2. Check Attorney-Client Privilege / Work Product Hold
            if PRIVILEGE_HOLD_RE.search(doc.content) or PRIVILEGE_HOLD_RE.search(doc.title):
                used_rules.append("CH_PRA_ATTORNEY_PRIVILEGE")
                hold_msg = (
                    f"Document '{doc.doc_id}' ({doc.title}) contains Attorney-Client Privileged / "
                    "Litigation Work Product markers; routed to Seattle City Attorney's Office."
                )
                escalation_reasons.append(hold_msg)
                entry_counter += 1
                exemption_log.append(
                    RedactionEntry(
                        entry_id=f"EX-{entry_counter:03d}",
                        doc_id=doc.doc_id,
                        exemption_category="Attorney-Client Privilege / Work Product",
                        masked_identifier=f"Entire Document ({doc.doc_id})",
                        replacement_tag="[WITHHELD PENDING LEGAL REVIEW — RCW 5.60.060(2)(a) & RCW 42.56.290]",
                        section_id="RCW 5.60.060(2)(a) & RCW 42.56.290",
                        statutory_explanation="Confidential legal advice between SDCI and City Attorney's Office.",
                    )
                )
                redacted_docs.append(
                    RedactedDocumentOutput(
                        doc_id=doc.doc_id,
                        title=doc.title,
                        original_text=doc.content,
                        redacted_text="[ENTIRE RECORD HELD FOR CITY ATTORNEY PRIVILEGE REVIEW — RCW 5.60.060(2)(a) & RCW 42.56.290]",
                        redaction_count=1,
                        flagged_for_legal_hold=True,
                        legal_hold_reason=hold_msg,
                    )
                )
                continue

            # 3. Check Confidential Whistleblower / Code Complainant Flag
            doc_hold = False
            doc_hold_reason: str | None = None
            if CONFIDENTIAL_COMPLAINANT_RE.search(doc.content):
                used_rules.append("CH_PRA_COMMERCIAL_AND_COMPLAINANT")
                doc_hold = True
                doc_hold_reason = (
                    f"Document '{doc.doc_id}' involves a confidential code-enforcement complainant "
                    "requesting non-disclosure due to retaliation risk (RCW 42.56.240(2))."
                )
                escalation_reasons.append(doc_hold_reason)

            # 4. Apply Span-Level Deterministic PII Redactions
            working = doc.content
            doc_redactions = 0

            # 4a. SSNs
            for m in SSN_RE.finditer(doc.content):
                entry_counter += 1
                doc_redactions += 1
                used_rules.append("CH_PRA_FINANCIAL_SSN_PII")
                exemption_log.append(
                    RedactionEntry(
                        entry_id=f"EX-{entry_counter:03d}",
                        doc_id=doc.doc_id,
                        exemption_category="Social Security Number",
                        masked_identifier=f"***-**-{m.group(1)}",
                        replacement_tag="[REDACTED SSN — RCW 42.56.230(5)]",
                        section_id="RCW 42.56.230(5)",
                        statutory_explanation="Social Security Numbers are categorically exempt financial/identification records.",
                    )
                )
            working = SSN_RE.sub("[REDACTED SSN — RCW 42.56.230(5)]", working)

            # 4b. Financial / Bank / Card Account Numbers
            for m in FIN_ACCT_RE.finditer(working):
                acct_raw = m.group(2)
                entry_counter += 1
                doc_redactions += 1
                used_rules.append("CH_PRA_FINANCIAL_SSN_PII")
                exemption_log.append(
                    RedactionEntry(
                        entry_id=f"EX-{entry_counter:03d}",
                        doc_id=doc.doc_id,
                        exemption_category="Financial / Bank Account Number",
                        masked_identifier=f"Ending in {acct_raw[-4:]}",
                        replacement_tag="[REDACTED FINANCIAL ACCT — RCW 42.56.230(5)]",
                        section_id="RCW 42.56.230(5)",
                        statutory_explanation="Financial account and payment instrument numbers exempt under RCW 42.56.230(5).",
                    )
                )
            working = FIN_ACCT_RE.sub(
                r"\1[REDACTED FINANCIAL ACCT — RCW 42.56.230(5)]",
                working,
            )

            # 4c. WA Driver's License Numbers
            for m in WA_DL_RE.finditer(working):
                dl_raw = m.group(2)
                entry_counter += 1
                doc_redactions += 1
                used_rules.append("CH_PRA_FINANCIAL_SSN_PII")
                exemption_log.append(
                    RedactionEntry(
                        entry_id=f"EX-{entry_counter:03d}",
                        doc_id=doc.doc_id,
                        exemption_category="Driver's License / State ID",
                        masked_identifier=f"DL ***{dl_raw[-3:]}",
                        replacement_tag="[REDACTED WA DL — RCW 42.56.230(5)]",
                        section_id="RCW 42.56.230(5)",
                        statutory_explanation="Driver's license and state ID numbers exempt under RCW 42.56.230(5).",
                    )
                )
            working = WA_DL_RE.sub(
                r"\1[REDACTED WA DL — RCW 42.56.230(5)]",
                working,
            )

            # 4d. Private Non-Government Emails (preserves @seattle.gov / @wa.gov!)
            for m in PRIVATE_EMAIL_RE.finditer(working):
                em = m.group(1)
                domain = em.split("@")[-1]
                entry_counter += 1
                doc_redactions += 1
                used_rules.append("CH_PRA_PERSONAL_PRIVACY")
                exemption_log.append(
                    RedactionEntry(
                        entry_id=f"EX-{entry_counter:03d}",
                        doc_id=doc.doc_id,
                        exemption_category="Personal Non-Agency Email Address",
                        masked_identifier=f"{em[0]}***@{domain}",
                        replacement_tag="[REDACTED PERSONAL EMAIL — RCW 42.56.230(3)]",
                        section_id="RCW 42.56.230(2) & (3)",
                        statutory_explanation="Personal non-government email address redacted to protect individual privacy.",
                    )
                )
            working = PRIVATE_EMAIL_RE.sub("[REDACTED PERSONAL EMAIL — RCW 42.56.230(3)]", working)

            # 4e. Tagged Personal / Resident Phone Numbers
            for m in PRIVATE_PHONE_RE.finditer(working):
                ph = m.group(2)
                entry_counter += 1
                doc_redactions += 1
                used_rules.append("CH_PRA_PERSONAL_PRIVACY")
                exemption_log.append(
                    RedactionEntry(
                        entry_id=f"EX-{entry_counter:03d}",
                        doc_id=doc.doc_id,
                        exemption_category="Personal Residential Phone Number",
                        masked_identifier=f"***-***-{ph[-4:]}",
                        replacement_tag="[REDACTED PERSONAL PHONE — RCW 42.56.230(3)]",
                        section_id="RCW 42.56.230(2) & (3)",
                        statutory_explanation="Personal residential/mobile telephone number exempt under privacy standards.",
                    )
                )
            working = PRIVATE_PHONE_RE.sub(
                r"\1[REDACTED PERSONAL PHONE — RCW 42.56.230(3)]",
                working,
            )

            redacted_docs.append(
                RedactedDocumentOutput(
                    doc_id=doc.doc_id,
                    title=doc.title,
                    original_text=doc.content,
                    redacted_text=working,
                    redaction_count=doc_redactions,
                    flagged_for_legal_hold=doc_hold,
                    legal_hold_reason=doc_hold_reason,
                )
            )

        # Ground all citations strictly against seattle_wa_cityhall_v2 corpus
        unique_rules = list(dict.fromkeys(used_rules))
        citations: list[CodeCitation] = []
        for r_id in unique_rules:
            _, cit = self.retriever.retrieve_for_rule(r_id)
            if not self.code_pack.is_valid_citation(cit.section_id):
                raise ValueError(f"Ungrounded PRA statutory citation: {cit.section_id}")
            citations.append(cit)

        requires_esc = len(escalation_reasons) > 0
        total_reds = len(exemption_log)
        if requires_esc:
            disp: PRADisposition = "NEEDS_LEGAL_ESCALATION"
        elif total_reds > 0:
            disp = "READY_FOR_DISCLOSURE_WITH_REDACTIONS"
        else:
            disp = "READY_FOR_FULL_DISCLOSURE"

        letter_md = self._draft_pra_response_letter(
            req=req,
            deadline=deadline,
            disp=disp,
            exemption_log=exemption_log,
            escalation_reasons=escalation_reasons,
        )

        return PublicRecordsOutput(
            request_id=req.request_id,
            requester_name=req.requester_name,
            requester_org=req.requester_org,
            request_text=req.request_text,
            received_date=req.received_date,
            five_business_day_deadline=deadline,
            disposition=disp,
            requires_human_escalation=requires_esc,
            escalation_reasons=escalation_reasons,
            total_redactions=total_reds,
            redacted_documents=redacted_docs,
            exemption_log=exemption_log,
            citations=citations,
            response_letter_markdown=letter_md,
        )

    def _draft_pra_response_letter(
        self,
        *,
        req: PublicRecordsRequest,
        deadline: str,
        disp: PRADisposition,
        exemption_log: list[RedactionEntry],
        escalation_reasons: list[str],
    ) -> str:
        lines = [
            "> **AI-Assisted Public Records Fulfillment Draft — Requires Public Disclosure Officer Sign-Off**",
            "",
            "# CITY OF SEATTLE — PUBLIC RECORDS ACT (`RCW 42.56`) RESPONSE",
            "",
            f"- **Request ID:** `{req.request_id}`",
            f"- **Requester:** {req.requester_name}" + (f" ({req.requester_org})" if req.requester_org else ""),
            f"- **Date Received:** `{req.received_date}`  |  **5-Business-Day Statutory Deadline (`RCW 42.56.520`):** **`{deadline}`**",
            f"- **Review Disposition:** **`{disp}`**",
            "",
            f"Dear {req.requester_name},",
            "",
            f"Pursuant to the Washington State Public Records Act (`RCW 42.56.520`), the City of Seattle acknowledges your public records request seeking: *\"{req.request_text}\"*.",
            "",
        ]

        if escalation_reasons:
            lines.extend(
                [
                    "## Statutory Five-Day Acknowledgment & Legal Review Notice",
                    "Responsive records have been located and are currently undergoing mandatory legal / exemption review by the Public Disclosure Officer and/or Seattle City Attorney's Office prior to installment release.",
                    "",
                ]
            )

        if exemption_log:
            lines.extend(
                [
                    "## Statutory Exemption & Redaction Log (`RCW 42.56.210(3)`)",
                    "",
                    "| Log ID | Document | Exempt Information | Statutory Authority | Brief Explanation |",
                    "| :--- | :--- | :--- | :--- | :--- |",
                ]
            )
            for ex in exemption_log:
                lines.append(
                    f"| `{ex.entry_id}` | `{ex.doc_id}` | {ex.exemption_category} (`{ex.masked_identifier}`) | **{ex.section_id}** | {ex.statutory_explanation} |"
                )
            lines.append("")
        else:
            lines.extend(
                [
                    "## Disclosure Determination",
                    "All located responsive records contain zero exempt personal or privileged information and are prepared for full unredacted release upon Public Disclosure Officer sign-off.",
                    "",
                ]
            )

        return "\n".join(lines) + "\n"


def build_sample_pra_requests() -> list[PublicRecordsRequest]:
    return [
        PublicRecordsRequest(
            request_id="PRA-2026-0201",
            requester_name="Jordan Blake",
            requester_org="Puget Sound Housing Watch",
            request_text="Permit fee payment receipt and intake correspondence for DADU application 4218 Bagley Ave N.",
            received_date="2026-12-18",
            documents=[
                CandidateRecordDoc(
                    doc_id="DOC-01",
                    title="SDCI Fee Intake & Applicant Correspondence",
                    content=(
                        "Reviewed by SDCI Planner Sarah Lin (sarah.lin@seattle.gov). "
                        "Homeowner Applicant: Alex Mercer, Personal Email: alex.mercer88@gmail.com, "
                        "Personal Phone: (206) 555-0194. Tax Verification SSN: 123-45-6789. "
                        "Permit Fee eCheck Bank Acct #: 998877665544. WA DL #: WDL994812B."
                    ),
                )
            ],
        ),
        PublicRecordsRequest(
            request_id="PRA-2026-0202",
            requester_name="Casey Morgan",
            requester_org="Neighborhood Civic Coalition",
            request_text="All emails and legal memos regarding the Perkins Lane steep-slope DADU variance appeal.",
            received_date="2026-12-18",
            documents=[
                CandidateRecordDoc(
                    doc_id="DOC-02A",
                    title="Public Hearing Notice — 3417 Perkins Ln W",
                    content="Public notice issued by SDCI Land Use Planner mark.chen@seattle.gov on 2026-12-10 regarding ECA variance review.",
                ),
                CandidateRecordDoc(
                    doc_id="DOC-02B",
                    title="ATTORNEY-CLIENT PRIVILEGED — City Attorney Litigation Strategy Memo",
                    content="CONFIDENTIAL LEGAL ADVICE from Assistant City Attorney to SDCI Director evaluating Land Use Petition Act (LUPA) litigation risk.",
                ),
            ],
        ),
        PublicRecordsRequest(
            request_id="PRA-2026-0203",
            requester_name="Apex Solar LeadGen Marketing Inc.",
            requester_org="Apex Solar Marketing",
            request_text="Provide a mailing list of all homeowners and applicants who applied for ADU or deck permits in 2026 for commercial marketing outreach.",
            declared_commercial_purpose=True,
            received_date="2026-12-18",
            documents=[],
        ),
        PublicRecordsRequest(
            request_id="PRA-2026-0204",
            requester_name="Dr. Priya Nair",
            requester_org="University of Washington Urban Lab",
            request_text="Published aggregate quarterly ADU permit turnaround statistics and SDCI Tip 116A checklist.",
            received_date="2026-12-18",
            documents=[
                CandidateRecordDoc(
                    doc_id="DOC-04",
                    title="Q4 2026 SDCI Detached ADU Aggregate Turnaround Summary",
                    content="Prepared by sdci.stats@seattle.gov: 412 Detached ADU permits issued in Q4 2026; median zoning review cycle 14 days.",
                )
            ],
        ),
    ]

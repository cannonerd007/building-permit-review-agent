"""Bluebeam-Style Visual Redlined Architectural Plan Set PDF Exporter (v4.0).

Overlays color-coded municipal plan-check callout boxes, citation tags, native PDF
popup annotations (compatible with Bluebeam Revu, Adobe Acrobat, and macOS Preview),
governance header stamps, and an itemized Redline Summary Sheet directly onto a copy
of the submitted architectural PDF plan set.
"""

from __future__ import annotations

from pathlib import Path
import textwrap
from typing import Any

import pymupdf as fitz

from permit_agent.letter.exporter import _sanitize_pdf_base14_text

STATUS_COLORS: dict[str, tuple[float, float, float]] = {
    "FAIL": (0.82, 0.11, 0.18),        # Municipal Crimson Redline
    "ESCALATE": (0.84, 0.47, 0.03),    # Examiner Amber Hold
    "MISSING_INFO": (0.20, 0.36, 0.78),  # Completeness Cobalt Callout
}


def export_redlined_plan_set_pdf(
    pdf_path: str | Path,
    application_id: str,
    site_address: str,
    overall_disposition: str,
    findings: list[dict[str, Any]],
    signed_off: bool = False,
    signed_off_by: str | None = None,
) -> bytes:
    """Return an annotated, redlined PDF byte stream without mutating `pdf_path`."""
    src_path = Path(pdf_path)
    if not src_path.exists():
        raise FileNotFoundError(f"Architectural plan set PDF not found: {src_path}")

    doc = fitz.open(str(src_path))
    try:
        actionable = [f for f in findings if f.get("status") != "PASS"]
        by_page: dict[int, list[tuple[int, dict[str, Any]]]] = {}
        for idx, f in enumerate(actionable, start=1):
            ev = f.get("evidence") or {}
            pno = int(ev.get("source_page") or 1)
            if pno < 1 or pno > len(doc):
                pno = 1
            by_page.setdefault(pno, []).append((idx, f))

        banner_text = _sanitize_pdf_base14_text(
            f"EXAMINER-VERIFIED PLAN CHECK REDLINE ({application_id}) -- SIGNED BY: {signed_off_by or 'Authorized Examiner'}"
            if signed_off
            else f"AI-ASSISTED PRE-CHECK REDLINE ({application_id}) -- NOT AN OFFICIAL PERMIT STAMP"
        )
        banner_bg = (0.06, 0.38, 0.24) if signed_off else (0.10, 0.15, 0.26)

        for page_idx in range(len(doc)):
            page = doc[page_idx]
            pno = page_idx + 1
            pw, ph = page.rect.width, page.rect.height

            # 1. Top governance stamp bar on every architectural sheet
            bar_h = 20.0
            bar_rect = fitz.Rect(0, 0, pw, bar_h)
            page.draw_rect(bar_rect, color=banner_bg, fill=banner_bg, overlay=True)
            page.insert_text(
                (10, 13.5),
                banner_text,
                fontsize=8.5,
                fontname="helv",
                color=(1.0, 1.0, 1.0),
                overlay=True,
            )

            page_items = by_page.get(pno, [])
            unanchored_slot = 0
            for tag_no, f in page_items:
                st = str(f.get("status", "FAIL"))
                rgb = STATUS_COLORS.get(st, STATUS_COLORS["FAIL"])
                rule_id = str(f.get("rule_id", "RULE"))
                cit = f.get("citation") or {}
                sec_id = str(cit.get("section_id", ""))
                summary = _sanitize_pdf_base14_text(str(f.get("summary", "")))
                rec_action = _sanitize_pdf_base14_text(
                    str(f.get("recommended_action") or "Verify compliance on revised plan sheet.")
                )

                ev = f.get("evidence") or {}
                bbox = ev.get("bbox")
                has_specific_bbox = (
                    isinstance(bbox, list)
                    and len(bbox) == 4
                    and not (
                        bbox[0] <= 0.01
                        and bbox[1] <= 0.01
                        and bbox[2] >= 0.99
                        and bbox[3] >= 0.99
                    )
                )

                if has_specific_bbox:
                    x0 = max(8.0, float(bbox[0]) * pw - 4.0)
                    y0 = max(bar_h + 6.0, float(bbox[1]) * ph - 4.0)
                    x1 = min(pw - 8.0, float(bbox[2]) * pw + 4.0)
                    y1 = min(ph - 8.0, float(bbox[3]) * ph + 4.0)
                else:
                    # Place general sheet-level callout box cleanly in right-hand margin stack
                    box_w = min(230.0, pw * 0.36)
                    x1 = pw - 12.0
                    x0 = max(12.0, x1 - box_w)
                    y0 = bar_h + 14.0 + (unanchored_slot * 34.0)
                    y1 = min(ph - 12.0, y0 + 26.0)
                    unanchored_slot += 1

                if x1 <= x0 + 10.0:
                    x1 = min(pw - 6.0, x0 + 60.0)
                if y1 <= y0 + 8.0:
                    y1 = min(ph - 6.0, y0 + 18.0)

                hl_rect = fitz.Rect(x0, y0, x1, y1)
                page.draw_rect(
                    hl_rect,
                    color=rgb,
                    fill=rgb,
                    width=1.8,
                    fill_opacity=0.11,
                    stroke_opacity=0.95,
                    overlay=True,
                )

                # Callout badge label above/inside highlight box
                label = _sanitize_pdf_base14_text(f"#{tag_no} [{st}] {rule_id} ({sec_id})")
                label_w = min(pw - x0 - 6.0, max(125.0, len(label) * 4.6 + 10.0))
                tag_y0 = y0 - 13.0 if y0 - 13.0 > bar_h + 2.0 else y0 + 1.0
                tag_rect = fitz.Rect(x0, tag_y0, x0 + label_w, tag_y0 + 12.5)
                page.draw_rect(tag_rect, color=rgb, fill=rgb, overlay=True)
                page.insert_text(
                    (x0 + 4.0, tag_y0 + 9.2),
                    label[:58],
                    fontsize=7.2,
                    fontname="helv",
                    color=(1.0, 1.0, 1.0),
                    overlay=True,
                )

                # Native PDF Annotation popup for Bluebeam Revu / Acrobat / macOS Preview
                annot = page.add_rect_annot(hl_rect)
                annot.set_colors(stroke=rgb)
                annot.set_border(width=1.5)
                annot.set_info(
                    title=f"#{tag_no} {st}: {rule_id}",
                    subject=sec_id,
                    content=f"[{sec_id}] {summary}\n\nRequired Action: {rec_action}",
                )
                annot.update()

        # 2. Append itemized Redline Correction Schedule sheet at the end of the plan set
        sched = doc.new_page(width=612, height=792)
        sched.draw_rect(fitz.Rect(0, 0, 612, 54), color=banner_bg, fill=banner_bg)
        sched.insert_text(
            (32, 24),
            _sanitize_pdf_base14_text(f"MUNICIPAL PLAN REVIEW REDLINE SCHEDULE -- {application_id}"),
            fontsize=11.5,
            fontname="helv",
            color=(1.0, 1.0, 1.0),
        )
        sched.insert_text(
            (32, 40),
            _sanitize_pdf_base14_text(
                f"Site: {site_address}  |  Disposition: {overall_disposition}  |  Redline Items: {len(actionable)}"
            ),
            fontsize=8.5,
            fontname="helv",
            color=(0.86, 0.92, 1.0),
        )

        cursor_y = 78.0
        if not actionable:
            sched.insert_text(
                (32, cursor_y),
                "0 code violations or escalations detected. All automated checks passed.",
                fontsize=10.0,
                fontname="helv",
                color=(0.06, 0.42, 0.24),
            )
        else:
            for idx, f in enumerate(actionable, start=1):
                if cursor_y > 725.0:
                    sched = doc.new_page(width=612, height=792)
                    cursor_y = 48.0
                st = str(f.get("status", "FAIL"))
                rgb = STATUS_COLORS.get(st, STATUS_COLORS["FAIL"])
                cit = f.get("citation") or {}
                ev = f.get("evidence") or {}
                pno = int(ev.get("source_page") or 1)
                header_line = _sanitize_pdf_base14_text(
                    f"#{idx} [{st}] {f.get('rule_id')} -- {cit.get('section_id', '')} (Sheet Page {pno})"
                )
                sched.insert_text(
                    (32, cursor_y),
                    header_line,
                    fontsize=9.2,
                    fontname="helv",
                    color=rgb,
                )
                cursor_y += 13.0
                body = _sanitize_pdf_base14_text(str(f.get("summary", "")))
                for wrapped in textwrap.wrap(body, width=88)[:3]:
                    sched.insert_text(
                        (42, cursor_y),
                        wrapped,
                        fontsize=8.2,
                        fontname="helv",
                        color=(0.15, 0.18, 0.24),
                    )
                    cursor_y += 11.0
                cursor_y += 6.0

        return doc.tobytes(garbage=3, deflate=True)
    finally:
        doc.close()

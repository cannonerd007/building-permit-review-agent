"""Multi-format Municipal Correction Letter Exporter (FR-7).

Renders the (optionally human-edited) Correction Letter Markdown into:
1. Official Municipal Letterhead PDF (`export_letter_pdf` via PyMuPDF)
2. Formatted Microsoft Word Document (`export_letter_docx` via python-docx)
3. Clean UTF-8 Markdown (`export_letter_markdown`)
"""

from __future__ import annotations

import io
import re
import textwrap

import pymupdf as fitz
from docx import Document
from docx.shared import Inches, Pt, RGBColor


def _strip_md_inline(text: str) -> str:
    """Strip common inline Markdown markers (`**`, `*`, `` ` ``) for plain-text layout."""
    s = re.sub(r"\*\*(.+?)\*\*", r"\1", text)
    s = re.sub(r"\*(.+?)\*", r"\1", s)
    s = re.sub(r"`(.+?)`", r"\1", s)
    return s.strip()


def _sanitize_pdf_base14_text(text: str) -> str:
    """Normalize non-Latin1 Unicode punctuation/math symbols for PyMuPDF Base-14 Helvetica."""
    replacements = {
        "\u2192": "->",
        "\u2190": "<-",
        "\u2265": ">=",
        "\u2264": "<=",
        "\u2260": "!=",
        "\u2014": "--",
        "\u2013": "-",
        "\u201c": '"',
        "\u201d": '"',
        "\u2018": "'",
        "\u2019": "'",
        "\u2022": "-",
        "\u00b7": "-",
    }
    out = text
    for src, dst in replacements.items():
        out = out.replace(src, dst)
    return out


def export_letter_markdown(markdown_text: str) -> bytes:
    return (markdown_text.rstrip() + "\n").encode("utf-8")


def export_letter_docx(
    markdown_text: str,
    application_id: str,
    signed_off: bool = False,
    signed_off_by: str | None = None,
) -> bytes:
    """Convert Correction Letter Markdown into a styled municipal `.docx` file."""
    doc = Document()
    for section in doc.sections:
        section.top_margin = Inches(0.75)
        section.bottom_margin = Inches(0.75)
        section.left_margin = Inches(0.8)
        section.right_margin = Inches(0.8)

    # Governance status banner
    banner_p = doc.add_paragraph()
    banner_run = banner_p.add_run(
        f"OFFICIAL EXAMINER-VERIFIED REVIEW — Signed Off by {signed_off_by}"
        if signed_off and signed_off_by
        else "AI-ASSISTED PRE-CHECK DRAFT — NOT AN OFFICIAL PERMIT DETERMINATION"
    )
    banner_run.bold = True
    banner_run.font.size = Pt(9.5)
    banner_run.font.color.rgb = (
        RGBColor(0x0F, 0x6B, 0x38) if signed_off else RGBColor(0xB4, 0x4C, 0x08)
    )

    lines = markdown_text.splitlines()
    table_rows: list[list[str]] = []

    def flush_table() -> None:
        nonlocal table_rows
        if not table_rows:
            return
        cols = max(len(r) for r in table_rows)
        tbl = doc.add_table(rows=len(table_rows), cols=cols)
        tbl.style = "Table Grid"
        for r_idx, row_cells in enumerate(table_rows):
            for c_idx, val in enumerate(row_cells):
                cell = tbl.cell(r_idx, c_idx)
                cell.text = _strip_md_inline(val)
                for p in cell.paragraphs:
                    for run in p.runs:
                        run.font.size = Pt(9.5)
                        if r_idx == 0 or c_idx == 0:
                            run.bold = True
        doc.add_paragraph()
        table_rows = []

    for raw_line in lines:
        line = raw_line.strip()
        if line.startswith("|") and line.endswith("|"):
            cells = [c.strip() for c in line.strip("|").split("|")]
            if all(set(c) <= {"-", ":", " "} for c in cells):
                continue
            table_rows.append(cells)
            continue
        else:
            flush_table()

        if not line or line == "---":
            continue
        if line.startswith(">"):
            # Skip duplicate blockquote disclaimer since top governance banner is rendered
            continue
        if line.startswith("# "):
            h = doc.add_heading(_strip_md_inline(line[2:]), level=1)
            for run in h.runs:
                run.font.color.rgb = RGBColor(0x12, 0x28, 0x48)
        elif line.startswith("## "):
            h = doc.add_heading(_strip_md_inline(line[3:]), level=2)
            for run in h.runs:
                run.font.color.rgb = RGBColor(0x12, 0x28, 0x48)
        elif line.startswith("### "):
            doc.add_heading(_strip_md_inline(line[4:]), level=3)
        elif line.startswith("- "):
            p = doc.add_paragraph(_strip_md_inline(line[2:]), style="List Bullet")
            for run in p.runs:
                run.font.size = Pt(10)
        else:
            p = doc.add_paragraph(_strip_md_inline(line))
            for run in p.runs:
                run.font.size = Pt(10)

    flush_table()

    buf = io.BytesIO()
    doc.save(buf)
    return buf.getvalue()


def export_letter_pdf(
    markdown_text: str,
    application_id: str,
    signed_off: bool = False,
    signed_off_by: str | None = None,
) -> bytes:
    """Render Correction Letter Markdown into a multi-page municipal letterhead PDF."""
    doc = fitz.open()
    page_w, page_h = 612.0, 792.0  # US Letter portrait
    margin_x = 48.0
    bottom_limit = page_h - 52.0
    navy = (0.08, 0.16, 0.28)

    page_num = 0
    page: fitz.Page
    cursor_y = 0.0

    def new_letter_page() -> None:
        nonlocal page, cursor_y, page_num
        page_num += 1
        page = doc.new_page(width=page_w, height=page_h)

        # Header banner
        banner_fill = (0.88, 0.96, 0.90) if signed_off else (0.99, 0.94, 0.86)
        banner_color = (0.06, 0.42, 0.20) if signed_off else (0.68, 0.30, 0.04)
        banner_text = _sanitize_pdf_base14_text(
            f"EXAMINER-VERIFIED REVIEW -- SIGNED OFF BY: {signed_off_by}"
            if signed_off and signed_off_by
            else "AI-ASSISTED PRE-CHECK DRAFT -- NOT AN OFFICIAL PERMIT DETERMINATION"
        )
        page.draw_rect(fitz.Rect(margin_x, 28, page_w - margin_x, 48), color=banner_color, fill=banner_fill, width=0.8)
        page.insert_text((margin_x + 10, 41), banner_text, fontsize=8.2, color=banner_color)

        # Footer (derive agency header dynamically from first H1 in markdown if present)
        h1_match = re.search(r"^#\s+(.+)$", markdown_text, flags=re.MULTILINE)
        agency_footer = _sanitize_pdf_base14_text(
            h1_match.group(1).split("—")[0].split("--")[0].strip()
            if h1_match
            else "Municipal Building Department"
        )
        page.draw_line((margin_x, page_h - 36), (page_w - margin_x, page_h - 36), color=(0.8, 0.82, 0.85), width=0.6)
        page.insert_text(
            (margin_x, page_h - 22),
            f"{agency_footer} -- Application {application_id}  |  Page {page_num}",
            fontsize=8.0,
            color=(0.45, 0.45, 0.45),
        )
        cursor_y = 68.0

    new_letter_page()

    def write_wrapped(
        text: str,
        fontsize: float = 9.5,
        color: tuple[float, float, float] = (0.1, 0.1, 0.1),
        indent: float = 0.0,
        line_gap: float = 13.5,
        width_chars: int = 86,
    ) -> None:
        nonlocal cursor_y
        clean_text = _sanitize_pdf_base14_text(text)
        wrapped = textwrap.wrap(clean_text, width=width_chars) or [""]
        for wline in wrapped:
            if cursor_y + line_gap > bottom_limit:
                new_letter_page()
            page.insert_text((margin_x + indent, cursor_y), wline, fontsize=fontsize, color=color)
            cursor_y += line_gap

    for raw_line in markdown_text.splitlines():
        line = raw_line.strip()
        if not line:
            cursor_y += 5.0
            continue
        if line.startswith(">"):
            continue
        if line == "---":
            if cursor_y + 12 < bottom_limit:
                page.draw_line((margin_x, cursor_y), (page_w - margin_x, cursor_y), color=(0.78, 0.81, 0.85), width=0.7)
                cursor_y += 12.0
            continue
        if line.startswith("|") and line.endswith("|"):
            cells = [_strip_md_inline(c) for c in line.strip("|").split("|")]
            if all(set(c) <= {"-", ":", " "} for c in cells) or cells[0].lower() == "field":
                continue
            if len(cells) >= 2:
                write_wrapped(f"{cells[0]}:  {cells[1]}", fontsize=9.0, color=(0.12, 0.15, 0.2), indent=6.0, line_gap=12.5)
            continue
        if line.startswith("# "):
            cursor_y += 4.0
            write_wrapped(_strip_md_inline(line[2:]), fontsize=12.5, color=navy, line_gap=16.0, width_chars=66)
        elif line.startswith("## "):
            cursor_y += 6.0
            write_wrapped(_strip_md_inline(line[3:]), fontsize=11.0, color=navy, line_gap=15.0, width_chars=74)
        elif line.startswith("### "):
            cursor_y += 4.0
            write_wrapped(_strip_md_inline(line[4:]), fontsize=10.0, color=(0.12, 0.24, 0.42), line_gap=14.0, width_chars=78)
        elif line.startswith("- "):
            write_wrapped("• " + _strip_md_inline(line[2:]), fontsize=9.2, indent=10.0, line_gap=13.0, width_chars=82)
        else:
            write_wrapped(_strip_md_inline(line), fontsize=9.3, line_gap=13.0, width_chars=86)

    out_bytes = doc.tobytes(deflate=True)
    doc.close()
    return out_bytes

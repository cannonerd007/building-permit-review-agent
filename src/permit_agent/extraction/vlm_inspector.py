"""Zoomed high-DPI crop inspector & Vision LLM adapter (FR-2 & FR-5).

Provides:
1. High-DPI cropped rendering of targeted regions on architectural PDF sheets.
2. Deterministic image-legibility diagnostics (effective scan DPI, impulse-noise
   ratio, and post-median-filter Laplacian edge sharpness) so degraded/illegible
   scans are caught reliably and never guessed.
3. Optional live Vision LLM extraction via Gemini (`GEMINI_API_KEY` /
   `GOOGLE_API_KEY`) or OpenAI (`OPENAI_API_KEY`) when configured, with seamless
   offline operation when running locally or in CI without external API keys.
"""

from __future__ import annotations

import base64
import io
import json
import os
import urllib.request
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Protocol

import numpy as np
import pymupdf as fitz
from PIL import Image, ImageFilter

from permit_agent.extraction.pii_guard import (
    apply_pii_mask_to_crop,
    detect_pdf_page_pii_bboxes,
)


@dataclass
class CropInspectionResult:
    page_number: int
    crop_bbox: list[float]
    render_dpi: int
    effective_source_dpi: float | None
    legibility_score: float
    is_legible: bool
    inspector_backend: str
    extracted_values: dict[str, Any] = field(default_factory=dict)
    confidence: float = 0.0
    diagnostic_note: str = ""
    pii_regions_masked: int = 0


class VisionInspector(Protocol):
    def inspect_crop(
        self,
        pdf_path: Path,
        page_number: int,
        crop_bbox: list[float],
        target_fields: list[str],
        effective_source_dpi: float | None = None,
        render_dpi: int = 300,
    ) -> CropInspectionResult: ...


def render_pdf_crop(
    pdf_path: Path,
    page_number: int,
    crop_bbox: list[float],
    dpi: int = 300,
) -> Image.Image:
    """Render normalized `[x0, y0, x1, y1]` region of 1-indexed `page_number` at `dpi`."""
    doc = fitz.open(str(pdf_path))
    try:
        page = doc[page_number - 1]
        pw, ph = page.rect.width, page.rect.height
        clip = fitz.Rect(
            crop_bbox[0] * pw,
            crop_bbox[1] * ph,
            crop_bbox[2] * pw,
            crop_bbox[3] * ph,
        )
        pix = page.get_pixmap(dpi=dpi, clip=clip)
        return Image.frombytes("RGB", [pix.width, pix.height], pix.samples)
    finally:
        doc.close()


def compute_crop_legibility(
    img: Image.Image, effective_source_dpi: float | None
) -> tuple[float, str]:
    """Compute a `[0.0, 1.0]` legibility score for an architectural drawing crop.

    Combines source raster DPI, impulse/speckle noise estimation, and denoised
    Laplacian edge sharpness.
    """
    gray_img = img.convert("L")
    denoised_img = gray_img.filter(ImageFilter.MedianFilter(size=3))

    arr = np.asarray(gray_img, dtype=np.float32)
    den = np.asarray(denoised_img, dtype=np.float32)

    # 1. Impulse / salt-and-pepper noise ratio
    impulse_ratio = float(np.mean(np.abs(arr - den) > 22.0))

    # 2. 2D discrete Laplacian variance on denoised image (text/CAD line sharpness)
    if den.shape[0] >= 3 and den.shape[1] >= 3:
        lap = (
            -4.0 * den[1:-1, 1:-1]
            + den[:-2, 1:-1]
            + den[2:, 1:-1]
            + den[1:-1, :-2]
            + den[1:-1, 2:]
        )
        lap_var = float(np.var(lap))
    else:
        lap_var = 0.0

    # Normalize components
    sharpness_norm = min(lap_var / 450.0, 1.0)
    noise_penalty = min(impulse_ratio * 6.0, 0.75)

    dpi_factor = 1.0
    notes: list[str] = []
    if effective_source_dpi is not None:
        if effective_source_dpi < 75.0:
            dpi_factor = 0.25
            notes.append(f"low source scan resolution ({effective_source_dpi:.0f} DPI < 150 DPI minimum)")
        elif effective_source_dpi < 130.0:
            dpi_factor = 0.65
            notes.append(f"marginal scan resolution ({effective_source_dpi:.0f} DPI)")

    if impulse_ratio > 0.03:
        notes.append(f"high scan speckle/compression noise ({impulse_ratio * 100:.1f}%)")
    if sharpness_norm < 0.35:
        notes.append(f"blurred linework/text (Laplacian var={lap_var:.1f})")

    score = max(0.0, min(1.0, (sharpness_norm - noise_penalty) * dpi_factor))
    if not notes:
        notes.append(f"crisp drawing crop (Laplacian var={lap_var:.1f})")

    return round(score, 3), "; ".join(notes)


class HybridVisionInspector:
    """Inspects zoomed high-DPI crops with legibility gating and optional Gemini/OpenAI VLM."""

    def __init__(self, min_legibility: float = 0.65) -> None:
        self.min_legibility = min_legibility
        self.gemini_key = os.environ.get("GEMINI_API_KEY") or os.environ.get("GOOGLE_API_KEY")
        self.openai_key = os.environ.get("OPENAI_API_KEY")

    def inspect_crop(
        self,
        pdf_path: Path,
        page_number: int,
        crop_bbox: list[float],
        target_fields: list[str],
        effective_source_dpi: float | None = None,
        render_dpi: int = 300,
    ) -> CropInspectionResult:
        img = render_pdf_crop(pdf_path, page_number, crop_bbox, dpi=render_dpi)
        legibility, note = compute_crop_legibility(img, effective_source_dpi)
        is_legible = legibility >= self.min_legibility

        # Safety gate: never ask a VLM to guess numbers from an illegible low-DPI scan
        if not is_legible:
            return CropInspectionResult(
                page_number=page_number,
                crop_bbox=crop_bbox,
                render_dpi=render_dpi,
                effective_source_dpi=effective_source_dpi,
                legibility_score=legibility,
                is_legible=False,
                inspector_backend="local_legibility_gate",
                extracted_values={},
                confidence=legibility,
                diagnostic_note=f"Crop failed legibility threshold ({legibility:.2f} < {self.min_legibility:.2f}): {note}",
            )

        # PRD Section 9 Privacy Guardrail: mask title-block applicant PII before external VLM calls
        pii_bboxes = detect_pdf_page_pii_bboxes(pdf_path, page_number)
        sanitized_img, masked_count = apply_pii_mask_to_crop(img, crop_bbox, pii_bboxes)

        if self.gemini_key and target_fields:
            values, conf = self._call_gemini_vlm(sanitized_img, target_fields)
            return CropInspectionResult(
                page_number=page_number,
                crop_bbox=crop_bbox,
                render_dpi=render_dpi,
                effective_source_dpi=effective_source_dpi,
                legibility_score=legibility,
                is_legible=True,
                inspector_backend="gemini_vlm",
                extracted_values=values,
                confidence=round(min(conf, legibility), 3),
                diagnostic_note=note,
                pii_regions_masked=masked_count,
            )

        if self.openai_key and target_fields:
            values, conf = self._call_openai_vlm(sanitized_img, target_fields)
            return CropInspectionResult(
                page_number=page_number,
                crop_bbox=crop_bbox,
                render_dpi=render_dpi,
                effective_source_dpi=effective_source_dpi,
                legibility_score=legibility,
                is_legible=True,
                inspector_backend="openai_vlm",
                extracted_values=values,
                confidence=round(min(conf, legibility), 3),
                diagnostic_note=note,
                pii_regions_masked=masked_count,
            )

        return CropInspectionResult(
            page_number=page_number,
            crop_bbox=crop_bbox,
            render_dpi=render_dpi,
            effective_source_dpi=effective_source_dpi,
            legibility_score=legibility,
            is_legible=True,
            inspector_backend="local_crop_verifier",
            extracted_values={},
            confidence=legibility,
            diagnostic_note=f"Legible crop verified ({note}); no external VLM API key configured.",
            pii_regions_masked=masked_count,
        )

    def _call_gemini_vlm(
        self, img: Image.Image, target_fields: list[str]
    ) -> tuple[dict[str, Any], float]:
        buf = io.BytesIO()
        img.save(buf, format="PNG")
        b64_png = base64.b64encode(buf.getvalue()).decode("ascii")
        prompt = (
            "Extract only explicitly printed architectural dimensions/booleans from this plan crop "
            f"for fields: {target_fields}. Return JSON object with keys 'values' (map of field->number/bool, "
            "omit any field not clearly readable) and 'confidence' (0.0 to 1.0). Never guess."
        )
        url = (
            "https://generativelanguage.googleapis.com/v1beta/models/"
            f"gemini-2.5-flash:generateContent?key={self.gemini_key}"
        )
        payload = {
            "contents": [
                {
                    "parts": [
                        {"text": prompt},
                        {"inline_data": {"mime_type": "image/png", "data": b64_png}},
                    ]
                }
            ],
            "generationConfig": {"responseMimeType": "application/json", "temperature": 0.0},
        }
        try:
            req = urllib.request.Request(
                url,
                data=json.dumps(payload).encode("utf-8"),
                headers={"Content-Type": "application/json"},
                method="POST",
            )
            with urllib.request.urlopen(req, timeout=25) as resp:
                body = json.loads(resp.read().decode("utf-8"))
            txt = body["candidates"][0]["content"]["parts"][0]["text"]
            parsed = json.loads(txt)
            return dict(parsed.get("values", {})), float(parsed.get("confidence", 0.85))
        except Exception:
            return {}, 0.0

    def _call_openai_vlm(
        self, img: Image.Image, target_fields: list[str]
    ) -> tuple[dict[str, Any], float]:
        buf = io.BytesIO()
        img.save(buf, format="PNG")
        b64_png = base64.b64encode(buf.getvalue()).decode("ascii")
        prompt = (
            "Extract only explicitly printed architectural dimensions/booleans from this plan crop "
            f"for fields: {target_fields}. Return JSON with 'values' and 'confidence' (0.0-1.0). Never guess."
        )
        payload = {
            "model": "gpt-4o-mini",
            "response_format": {"type": "json_object"},
            "temperature": 0.0,
            "messages": [
                {
                    "role": "user",
                    "content": [
                        {"type": "text", "text": prompt},
                        {
                            "type": "image_url",
                            "image_url": {"url": f"data:image/png;base64,{b64_png}"},
                        },
                    ],
                }
            ],
        }
        try:
            req = urllib.request.Request(
                "https://api.openai.com/v1/chat/completions",
                data=json.dumps(payload).encode("utf-8"),
                headers={
                    "Content-Type": "application/json",
                    "Authorization": f"Bearer {self.openai_key}",
                },
                method="POST",
            )
            with urllib.request.urlopen(req, timeout=25) as resp:
                body = json.loads(resp.read().decode("utf-8"))
            parsed = json.loads(body["choices"][0]["message"]["content"])
            return dict(parsed.get("values", {})), float(parsed.get("confidence", 0.85))
        except Exception:
            return {}, 0.0


def build_default_vision_inspector() -> HybridVisionInspector:
    return HybridVisionInspector()

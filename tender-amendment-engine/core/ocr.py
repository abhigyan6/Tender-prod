"""
Pluggable OCR fallback for scanned or image-only PDF pages.

Compatibility notes (checked on Python 3.13 / Windows):
- PaddleOCR 3.x + PaddlePaddle 3.0+ supports Python 3.13 Windows (heavy install, optional).
- `rapidocr-onnxruntime` currently restricts metadata to Python <3.13.
- Tesseract (`pytesseract` + system `tesseract` binary or PyMuPDF's built-in Tesseract
  integration via `get_textpage_ocr()`) is lightweight and works cross-platform.
- EasyOCR is supported as a final optional backend if installed.

No backend is fabricated: when no OCR engine is installed or OCR fails, this module
returns an explicit error/unavailable result so callers flag the page honestly instead
of inventing text.
"""

from __future__ import annotations

import base64
import logging
import os
import shutil
from pathlib import Path
import threading
from dataclasses import dataclass, field
from typing import Callable, Optional

import pymupdf
import requests

logger = logging.getLogger(__name__)

# Custom OCR function signature: (page_image_png_bytes, language) -> OcrResult
OcrCallable = Callable[[bytes, str], "OcrResult"]

_BACKEND_LOCK = threading.Lock()
_CACHED_BACKEND: Optional["OcrBackend"] = None
_BACKEND_INITIALIZED = False


@dataclass
class OcrResult:
    text: str = ""
    confidence: Optional[float] = None
    engine: Optional[str] = None
    success: bool = False
    error: Optional[str] = None
    warnings: list[str] = field(default_factory=list)


class OcrBackend:
    """Base interface for optional OCR engines."""

    name: str = "none"
    available: bool = False

    def extract_text(self, image_bytes: bytes, lang: str = "en") -> OcrResult:
        raise NotImplementedError


class PaddleOcrBackend(OcrBackend):
    """Optional PaddleOCR backend supporting both 3.x (`predict`) and 2.x (`ocr`) APIs."""

    name = "paddleocr"

    def __init__(self, lang: str = "en") -> None:
        self._lang = lang
        self._engine = None
        self._lock = threading.Lock()
        self.available = False
        try:
            import importlib.util

            if importlib.util.find_spec("paddleocr") is not None:
                self.available = True
        except Exception:
            self.available = False

    def _get_engine(self):
        with self._lock:
            if self._engine is not None:
                return self._engine
            from paddleocr import PaddleOCR  # type: ignore

            try:
                # PaddleOCR 3.x style
                self._engine = PaddleOCR(
                    use_textline_orientation=True,
                    lang=self._lang,
                )
            except TypeError:
                # PaddleOCR 2.x fallback
                self._engine = PaddleOCR(
                    use_angle_cls=True,
                    lang=self._lang,
                    show_log=False,
                )
            return self._engine

    def extract_text(self, image_bytes: bytes, lang: str = "en") -> OcrResult:
        if not self.available:
            return OcrResult(engine=self.name, success=False, error="PaddleOCR is not installed.")
        try:
            import io

            import numpy as np
            from PIL import Image

            img = Image.open(io.BytesIO(image_bytes)).convert("RGB")
            arr = np.asarray(img)
            engine = self._get_engine()

            lines: list[str] = []
            confs: list[float] = []

            if hasattr(engine, "predict"):
                results = engine.predict(arr)
                for res in results or []:
                    if isinstance(res, dict):
                        texts = res.get("rec_texts") or []
                        scores = res.get("rec_scores") or []
                        for idx, txt in enumerate(texts):
                            t = str(txt).strip()
                            if t:
                                lines.append(t)
                                if idx < len(scores):
                                    confs.append(float(scores[idx]))
                    elif hasattr(res, "json"):
                        payload = res.json if isinstance(res.json, dict) else {}
                        rec = payload.get("res", payload)
                        for idx, txt in enumerate(rec.get("rec_texts") or []):
                            t = str(txt).strip()
                            if t:
                                lines.append(t)
                                scores = rec.get("rec_scores") or []
                                if idx < len(scores):
                                    confs.append(float(scores[idx]))
            else:
                raw = engine.ocr(arr, cls=True)
                for block in raw or []:
                    for entry in block or []:
                        if len(entry) >= 2 and isinstance(entry[1], (list, tuple)) and len(entry[1]) >= 2:
                            txt, score = str(entry[1][0]).strip(), float(entry[1][1])
                            if txt:
                                lines.append(txt)
                                confs.append(score)

            text = "\n".join(lines).strip()
            avg_conf = round(sum(confs) / len(confs), 3) if confs else None
            warnings: list[str] = []
            if avg_conf is not None and avg_conf < 0.70:
                warnings.append(
                    f"Low OCR confidence ({avg_conf:.2f}) from PaddleOCR; verify against scanned original."
                )
            return OcrResult(
                text=text,
                confidence=avg_conf,
                engine=self.name,
                success=bool(text),
                error=None if text else "OCR detected no readable text on page.",
                warnings=warnings,
            )
        except Exception as exc:
            logger.warning("PaddleOCR extraction failed: %s", exc)
            return OcrResult(engine=self.name, success=False, error=f"PaddleOCR failed: {exc}")


class TesseractOcrBackend(OcrBackend):
    """Lightweight Tesseract backend using `pytesseract` when installed alongside binary."""

    name = "tesseract"

    def __init__(self) -> None:
        self._has_pytesseract = False
        self._binary = shutil.which("tesseract")
        try:
            import importlib.util

            self._has_pytesseract = importlib.util.find_spec("pytesseract") is not None
        except Exception:
            self._has_pytesseract = False
        self.available = bool(self._has_pytesseract and self._binary)

    def extract_text(self, image_bytes: bytes, lang: str = "en") -> OcrResult:
        if not self.available:
            return OcrResult(
                engine=self.name,
                success=False,
                error="Tesseract binary or pytesseract package is not installed.",
            )
        try:
            import io

            import pytesseract  # type: ignore
            from PIL import Image

            tess_lang = "eng" if lang in ("en", "eng") else lang
            img = Image.open(io.BytesIO(image_bytes)).convert("RGB")
            data = pytesseract.image_to_data(
                img,
                lang=tess_lang,
                output_type=pytesseract.Output.DICT,
            )
            lines_map: dict[tuple[int, int, int], list[str]] = {}
            confs: list[float] = []
            n = len(data.get("text", []))
            for i in range(n):
                txt = (data["text"][i] or "").strip()
                if not txt:
                    continue
                key = (
                    int(data.get("block_num", [0] * n)[i]),
                    int(data.get("par_num", [0] * n)[i]),
                    int(data.get("line_num", [0] * n)[i]),
                )
                lines_map.setdefault(key, []).append(txt)
                try:
                    c = float(data["conf"][i])
                    if c >= 0:
                        confs.append(c / 100.0)
                except Exception:
                    pass

            text = "\n".join(" ".join(words) for words in lines_map.values()).strip()
            avg_conf = round(sum(confs) / len(confs), 3) if confs else None
            warnings: list[str] = []
            if avg_conf is not None and avg_conf < 0.70:
                warnings.append(
                    f"Low OCR confidence ({avg_conf:.2f}) from Tesseract; verify against scanned original."
                )
            return OcrResult(
                text=text,
                confidence=avg_conf,
                engine=self.name,
                success=bool(text),
                error=None if text else "OCR detected no readable text on page.",
                warnings=warnings,
            )
        except Exception as exc:
            logger.warning("Tesseract OCR extraction failed: %s", exc)
            return OcrResult(engine=self.name, success=False, error=f"Tesseract failed: {exc}")


class EasyOcrBackend(OcrBackend):
    """Optional EasyOCR fallback when installed."""

    name = "easyocr"

    def __init__(self, lang: str = "en") -> None:
        self._lang = lang
        self._reader = None
        self._lock = threading.Lock()
        self.available = False
        try:
            import importlib.util

            self.available = importlib.util.find_spec("easyocr") is not None
        except Exception:
            self.available = False

    def _get_reader(self):
        with self._lock:
            if self._reader is None:
                import easyocr  # type: ignore

                self._reader = easyocr.Reader([self._lang], gpu=False)
            return self._reader

    def extract_text(self, image_bytes: bytes, lang: str = "en") -> OcrResult:
        if not self.available:
            return OcrResult(engine=self.name, success=False, error="EasyOCR is not installed.")
        try:
            reader = self._get_reader()
            items = reader.readtext(image_bytes, detail=1, paragraph=True)
            lines: list[str] = []
            confs: list[float] = []
            for entry in items or []:
                if len(entry) >= 2:
                    txt = str(entry[1]).strip()
                    if txt:
                        lines.append(txt)
                    if len(entry) >= 3 and isinstance(entry[2], (int, float)):
                        confs.append(float(entry[2]))
            text = "\n".join(lines).strip()
            avg_conf = round(sum(confs) / len(confs), 3) if confs else None
            warnings: list[str] = []
            if avg_conf is not None and avg_conf < 0.70:
                warnings.append(
                    f"Low OCR confidence ({avg_conf:.2f}) from EasyOCR; verify against scanned original."
                )
            return OcrResult(
                text=text,
                confidence=avg_conf,
                engine=self.name,
                success=bool(text),
                error=None if text else "OCR detected no readable text on page.",
                warnings=warnings,
            )
        except Exception as exc:
            logger.warning("EasyOCR extraction failed: %s", exc)
            return OcrResult(engine=self.name, success=False, error=f"EasyOCR failed: {exc}")


class CallableOcrBackend(OcrBackend):
    """Adapter allowing injected OCR callables (useful for tests or cloud OCR hooks)."""

    def __init__(self, fn: OcrCallable, name: str = "custom") -> None:
        self._fn = fn
        self.name = name
        self.available = True

    def extract_text(self, image_bytes: bytes, lang: str = "en") -> OcrResult:
        return self._fn(image_bytes, lang)


class GeminiVisionOcrBackend(OcrBackend):
    """Cloud OCR backend powered by Gemini Vision REST API (zero binary/bundle bloat)."""

    name = "gemini_vision"

    def __init__(self) -> None:
        self._api_key = os.environ.get("GEMINI_API_KEY", "").strip()
        self._model = (
            os.environ.get("GEMINI_OCR_MODEL", "").strip()
            or os.environ.get("GEMINI_MODEL", "").strip()
            or "gemini-flash-lite-latest"
        )
        self.available = bool(self._api_key)

    def extract_text(self, image_bytes: bytes, lang: str = "en") -> OcrResult:
        if not self._api_key:
            return OcrResult(
                engine=self.name,
                success=False,
                error="GEMINI_API_KEY is not configured.",
            )
        if not image_bytes:
            return OcrResult(engine=self.name, success=False, error="Empty page image.")

        prompt = (
            "Transcribe ALL visible text on this scanned tender document page verbatim. "
            "Preserve clause numbers, headings, dates, currency amounts, units, and tables "
            "(render tables using pipe-separated rows). Do NOT summarize, explain, or invent text. "
            "Return only the transcribed text."
        )
        candidates = [self._model]
        if "gemini-flash-lite-latest" not in candidates:
            candidates.append("gemini-flash-lite-latest")
        last_status = None
        try:
            for candidate in candidates:
                url = f"https://generativelanguage.googleapis.com/v1beta/models/{candidate}:generateContent?key={self._api_key}"
                resp = requests.post(
                    url,
                    headers={"Content-Type": "application/json"},
                    json={
                        "contents": [
                            {
                                "parts": [
                                    {"text": prompt},
                                    {
                                        "inline_data": {
                                            "mime_type": "image/png",
                                            "data": base64.b64encode(image_bytes).decode("ascii"),
                                        }
                                    },
                                ]
                            }
                        ],
                        "generationConfig": {"temperature": 0.0},
                    },
                    timeout=12,
                )
                last_status = resp.status_code
                if resp.status_code in (404, 429):
                    continue
                if resp.status_code != 200:
                    return OcrResult(
                        engine=self.name,
                        success=False,
                        error=f"Gemini Vision OCR returned HTTP {resp.status_code}.",
                    )
                data = resp.json()
                parts = data.get("candidates", [{}])[0].get("content", {}).get("parts", [])
                text = "\n".join(str(p.get("text", "")) for p in parts if isinstance(p, dict)).strip()
                if not text:
                    return OcrResult(
                        engine=self.name,
                        success=False,
                        error="Gemini Vision OCR returned empty text.",
                    )
                return OcrResult(
                    text=text,
                    confidence=None,
                    engine=self.name,
                    success=True,
                    warnings=["Page text recovered via Gemini Vision OCR; verify critical numbers against the original scan."],
                )
            return OcrResult(
                engine=self.name,
                success=False,
                error=f"Gemini Vision OCR failed across fallback models (last HTTP {last_status}).",
            )
        except Exception as exc:
            logger.warning("Gemini Vision OCR failed: %s", exc)
            return OcrResult(engine=self.name, success=False, error=str(exc))


class UnavailableOcrBackend(OcrBackend):
    name = "none"
    available = False

    def extract_text(self, image_bytes: bytes, lang: str = "en") -> OcrResult:
        return OcrResult(
            engine=None,
            success=False,
            error=(
                "No OCR engine is available in this environment. "
                "Set GEMINI_API_KEY for Gemini Vision OCR, or install optional local OCR "
                "(paddleocr + paddlepaddle, or Tesseract + pytesseract)."
            ),
        )


class EmbeddedEnglishOCR(OcrBackend):
    """Read scans in-process without sending a request for every page."""
    name = "pymupdf_tesseract"
    data = Path(__file__).resolve().parent / "tessdata"
    available = (data / "eng.traineddata").is_file()

    def read_page(self, page, dpi):
        # Bound raster size even for large-format pages.
        dpi = min(dpi, int(3000 * 72 / max(page.rect.width, page.rect.height)))
        best = ""
        for resolution in dict.fromkeys((min(160, dpi), dpi)):
            try:
                tp = page.get_textpage_ocr(language="eng", full=True, dpi=resolution,
                                           tessdata=str(self.data))
                text = page.get_text(textpage=tp).strip()
                if len(text) > len(best):
                    best = text
                if len(best) >= 500 or (resolution == dpi and sum(c.isalnum() for c in best) >= 20):
                    return OcrResult(text=best, engine=self.name, success=True,
                                     warnings=["Check OCR text and numbers against the scan."])
            except Exception as exc:
                logger.warning("Embedded OCR failed: %s", exc)
        return OcrResult(engine=self.name, error="Could not read this scan.")


def detect_ocr_capabilities() -> dict[str, bool]:
    """Inspect which optional OCR backends are available in the current runtime."""
    return {
        "gemini_vision": GeminiVisionOcrBackend().available,
        "paddleocr": PaddleOcrBackend().available,
        "tesseract": TesseractOcrBackend().available,
        "easyocr": EasyOcrBackend().available,
        "pymupdf_tessdata": EmbeddedEnglishOCR.available or bool(os.environ.get("TESSDATA_PREFIX")),
    }


def get_ocr_backend(preferred: Optional[str] = None, force_refresh: bool = False) -> OcrBackend:
    """
    Resolve the best available OCR backend.

    Respects `OCR_ENGINE` env var (`gemini_vision`, `paddleocr`, `tesseract`, `easyocr`, `auto`, `none`).
    """
    global _CACHED_BACKEND, _BACKEND_INITIALIZED
    choice = (preferred or os.environ.get("OCR_ENGINE") or "auto").strip().lower()

    if choice == "none":
        return UnavailableOcrBackend()

    if preferred is None and not force_refresh and _BACKEND_INITIALIZED and _CACHED_BACKEND is not None:
        return _CACHED_BACKEND

    with _BACKEND_LOCK:
        candidates: list[OcrBackend]
        if choice == "gemini_vision":
            candidates = [GeminiVisionOcrBackend()]
        elif choice == "paddleocr":
            candidates = [PaddleOcrBackend()]
        elif choice == "tesseract":
            candidates = [TesseractOcrBackend()]
        elif choice == "easyocr":
            candidates = [EasyOcrBackend()]
        else:
            candidates = [
                PaddleOcrBackend(),
                TesseractOcrBackend(),
                EasyOcrBackend(),
                GeminiVisionOcrBackend(),
            ]

        selected: OcrBackend = next((b for b in candidates if b.available), UnavailableOcrBackend())
        if preferred is None:
            _CACHED_BACKEND = selected
            _BACKEND_INITIALIZED = True
        return selected


def render_page_png(page: pymupdf.Page, dpi: int = 200) -> bytes:
    """Render a PyMuPDF page to PNG bytes for OCR processing."""
    zoom = dpi / 72.0
    pix = page.get_pixmap(matrix=pymupdf.Matrix(zoom, zoom), alpha=False)
    return pix.tobytes("png")


def ocr_pdf_page(
    page: pymupdf.Page,
    backend: Optional[OcrBackend] = None,
    dpi: int = 200,
    lang: str = "en",
) -> OcrResult:
    """Run OCR on a single PyMuPDF page, falling back cleanly if unavailable or failing."""
    active_backend = backend or get_ocr_backend()

    if isinstance(active_backend, EmbeddedEnglishOCR):
        return active_backend.read_page(page, dpi)
    if not active_backend.available:
        # Optional built-in PyMuPDF Tesseract path if TESSDATA_PREFIX is configured
        tessdata = os.environ.get("TESSDATA_PREFIX")
        if tessdata and shutil.which("tesseract"):
            try:
                tp = page.get_textpage_ocr(language="eng", dpi=dpi, full=True, tessdata=tessdata)
                text = (page.get_text("text", textpage=tp) or "").strip()
                if text:
                    return OcrResult(
                        text=text,
                        confidence=None,
                        engine="pymupdf_tesseract",
                        success=True,
                        warnings=[
                            "Page text recovered via PyMuPDF Tesseract OCR without per-word confidence."
                        ],
                    )
            except Exception as exc:
                logger.warning("PyMuPDF OCR failed on page: %s", exc)
        return active_backend.extract_text(b"", lang=lang)

    try:
        png_bytes = render_page_png(page, dpi=dpi)
    except Exception as exc:
        logger.warning("Failed to render PDF page for OCR: %s", exc)
        return OcrResult(engine=active_backend.name, success=False, error=f"Render failed: {exc}")

    return active_backend.extract_text(png_bytes, lang=lang)

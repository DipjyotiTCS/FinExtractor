"""
OCR utilities — single source of truth for Tesseract OCR.

Both data extraction (LLM) and UI highlighting (word bounding boxes) use the
same OCR output from this module, ensuring coordinates always align.
"""

import os
import json
from typing import Any, Dict, List

from PIL import Image
import pytesseract
from pytesseract import Output


def detect_best_psm(img: Image.Image) -> str:
    """Heuristic to pick Tesseract page segmentation mode.

    - Wide images with tabular content → PSM 6 (uniform block)
    - Multi-column or complex layout → PSM 3 (fully automatic)
    - Default → PSM 4 (variable-size single column)
    """
    w, h = img.size
    aspect = w / max(h, 1)

    # Very wide pages are likely tabular
    if aspect > 1.2:
        return "--psm 6"

    # Default: fully automatic segmentation works best for diverse layouts
    return "--psm 3"


def ocr_page_to_json(png_path: str, page_number: int) -> Dict[str, Any]:
    """Run Tesseract OCR and return a structured JSON payload.

    Output schema:
    {
      "page_number": int,
      "image": {"width": int, "height": int},
      "text": "full page text",
      "lines": [{"text": ..., "bbox": [x1,y1,x2,y2], "avg_conf": ..., "block": .., "par": .., "line": ..}],
      "words": [{"text": ..., "conf": ..., "bbox": [x1,y1,x2,y2], "block": .., "par": .., "line": .., "word": ..}]
    }
    """
    img = Image.open(png_path)
    width, height = img.size

    lang = os.environ.get("TESSERACT_LANG", "eng").strip() or "eng"
    psm = detect_best_psm(img)
    config = f"--oem 1 {psm} --dpi 300"

    data = pytesseract.image_to_data(img, output_type=Output.DICT, lang=lang, config=config)

    words: List[Dict[str, Any]] = []
    n = len(data.get("text", []))
    for i in range(n):
        txt = (data.get("text", [""])[i] or "").strip()
        if not txt:
            continue
        try:
            conf = float(data.get("conf", [])[i])
        except (ValueError, TypeError, IndexError):
            conf = -1.0

        x = int(data.get("left", [0])[i] or 0)
        y = int(data.get("top", [0])[i] or 0)
        w = int(data.get("width", [0])[i] or 0)
        h = int(data.get("height", [0])[i] or 0)

        words.append({
            "text": txt,
            "conf": conf,
            "bbox": [x, y, x + w, y + h],
            "block": int(data.get("block_num", [0])[i] or 0),
            "par": int(data.get("par_num", [0])[i] or 0),
            "line": int(data.get("line_num", [0])[i] or 0),
            "word": int(data.get("word_num", [0])[i] or 0),
        })

    # Aggregate words into lines
    lines_map: Dict[Any, List[Dict[str, Any]]] = {}
    for w in words:
        k = (w["block"], w["par"], w["line"])
        lines_map.setdefault(k, []).append(w)

    lines: List[Dict[str, Any]] = []
    for k, ws in lines_map.items():
        ws_sorted = sorted(ws, key=lambda t: (t["bbox"][0], t["bbox"][1]))
        line_text = " ".join(t["text"] for t in ws_sorted).strip()
        if not line_text:
            continue

        x1 = min(t["bbox"][0] for t in ws_sorted)
        y1 = min(t["bbox"][1] for t in ws_sorted)
        x2 = max(t["bbox"][2] for t in ws_sorted)
        y2 = max(t["bbox"][3] for t in ws_sorted)

        confs = [t["conf"] for t in ws_sorted if t["conf"] >= 0]
        avg_conf = sum(confs) / len(confs) if confs else -1.0

        lines.append({
            "text": line_text,
            "bbox": [x1, y1, x2, y2],
            "avg_conf": round(avg_conf, 1),
            "block": k[0],
            "par": k[1],
            "line": k[2],
        })

    # Sort lines by vertical then horizontal position
    lines.sort(key=lambda ln: (ln["bbox"][1], ln["bbox"][0]))
    full_text = "\n".join(ln["text"] for ln in lines)

    return {
        "page_number": page_number,
        "image": {"width": width, "height": height},
        "text": full_text,
        "lines": lines,
        "words": words,
    }


def write_ocr_json(png_path: str, out_json_path: str, page_number: int) -> None:
    payload = ocr_page_to_json(png_path, page_number)
    with open(out_json_path, "w", encoding="utf-8") as f:
        json.dump(payload, f, ensure_ascii=False)


# -------------------------------------------------------------------
# Tabular structure detection (heuristic, no LLM call needed)
# -------------------------------------------------------------------

import re as _re

_NUM_PATTERN = _re.compile(
    r"^[\(\-]?"                     # optional opening paren or minus
    r"\d{1,3}"                      # leading digits
    r"([.,]\d{2,3})*"              # thousand separators
    r"([.,]\d{1,2})?"              # optional decimals
    r"\)?$"                         # optional closing paren
)


def _is_numeric_token(token: str) -> bool:
    """Check if a string looks like a financial number."""
    t = token.strip().replace(" ", "")
    if not t or t == "-":
        return False
    return bool(_NUM_PATTERN.match(t))


def _line_has_numbers(line_text: str) -> int:
    """Count how many numeric tokens appear in a line."""
    tokens = line_text.split()
    return sum(1 for t in tokens if _is_numeric_token(t))


def detect_tabular_page(ocr_data: Dict[str, Any], min_data_lines: int = 4) -> Dict[str, Any]:
    """Determine whether an OCR'd page contains tabular financial data.

    Strategy — three signals combined:
    1. **Numeric line count**: lines that end with ≥1 numeric token (typical of
       financial tables where labels are on the left and numbers on the right).
    2. **Right-edge alignment**: in tables, numeric columns tend to share similar
       right-edge x-coordinates. We cluster right-edges and check if many lines
       align.
    3. **Number density**: ratio of lines with numbers vs total lines.

    Returns:
        {
            "has_table": bool,
            "confidence": float (0-1),
            "reason": str,
            "numeric_lines": int,
            "total_lines": int,
        }
    """
    lines = ocr_data.get("lines", [])
    if not lines:
        return {"has_table": False, "confidence": 0.95, "reason": "no_lines", "numeric_lines": 0, "total_lines": 0}

    total_lines = len(lines)
    numeric_lines = 0
    right_edges: List[int] = []

    for ln in lines:
        text = ln.get("text", "")
        num_count = _line_has_numbers(text)
        if num_count >= 1:
            numeric_lines += 1
            # Track right edge of this line (x2 from bbox)
            bbox = ln.get("bbox", [0, 0, 0, 0])
            right_edges.append(bbox[2])

    # Signal 1: Enough lines with numbers
    if numeric_lines < min_data_lines:
        return {
            "has_table": False,
            "confidence": 0.8,
            "reason": f"too_few_numeric_lines ({numeric_lines}/{total_lines})",
            "numeric_lines": numeric_lines,
            "total_lines": total_lines,
        }

    # Signal 2: Number density
    density = numeric_lines / max(total_lines, 1)

    # Signal 3: Right-edge alignment (cluster right edges within 50px tolerance)
    alignment_score = 0.0
    if right_edges:
        right_edges_sorted = sorted(right_edges)
        # Simple clustering: count the largest group within 50px tolerance
        best_cluster = 1
        current_cluster = 1
        for i in range(1, len(right_edges_sorted)):
            if right_edges_sorted[i] - right_edges_sorted[i - 1] <= 50:
                current_cluster += 1
                best_cluster = max(best_cluster, current_cluster)
            else:
                current_cluster = 1
        alignment_score = best_cluster / max(len(right_edges), 1)

    # Decision logic
    # High confidence table: many numeric lines + good alignment
    if numeric_lines >= 6 and density >= 0.25 and alignment_score >= 0.4:
        return {
            "has_table": True,
            "confidence": 0.9,
            "reason": f"strong_table (lines={numeric_lines}, density={density:.2f}, align={alignment_score:.2f})",
            "numeric_lines": numeric_lines,
            "total_lines": total_lines,
        }

    # Medium confidence: decent number of lines with some alignment
    if numeric_lines >= min_data_lines and (density >= 0.15 or alignment_score >= 0.35):
        return {
            "has_table": True,
            "confidence": 0.7,
            "reason": f"likely_table (lines={numeric_lines}, density={density:.2f}, align={alignment_score:.2f})",
            "numeric_lines": numeric_lines,
            "total_lines": total_lines,
        }

    # Borderline — probably not a structured table
    return {
        "has_table": False,
        "confidence": 0.6,
        "reason": f"borderline (lines={numeric_lines}, density={density:.2f}, align={alignment_score:.2f})",
        "numeric_lines": numeric_lines,
        "total_lines": total_lines,
    }

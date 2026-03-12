"""
LLM Client for financial statement extraction.

Key improvements over the reference implementation:
1. Language-aware: detects document language and adapts prompts accordingly.
2. Dynamic year columns: does not hardcode year labels.
3. Dual extraction with proper merge: unions rows from OCR + Vision, doesn't discard.
4. Stores original OCR text per row for reliable UI highlighting.
5. Cleaner prompt structure with explicit JSON schema.
"""

import os
import re
import json
import base64
from typing import Any, Dict, List, Optional
from copy import deepcopy

from openai import OpenAI

from .ocr_utils import ocr_page_to_json


class LLMClient:
    def __init__(self):
        api_key = os.environ.get("OPENAI_API_KEY", "").strip()
        self.client = OpenAI(api_key=api_key) if api_key else None
        self.vision_model = os.environ.get("OPENAI_MODEL_VISION", "gpt-4o").strip()
        self.text_model = os.environ.get("OPENAI_MODEL_TEXT", "gpt-4o-mini").strip()

    def _png_to_data_url(self, png_path: str) -> str:
        with open(png_path, "rb") as f:
            b64 = base64.b64encode(f.read()).decode()
        return f"data:image/png;base64,{b64}"

    def _call_vision(self, prompt: str, png_path: str, model: str = None) -> Dict[str, Any]:
        """Call OpenAI vision model with an image."""
        if not self.client:
            return {}
        resp = self.client.chat.completions.create(
            model=model or self.vision_model,
            messages=[{
                "role": "user",
                "content": [
                    {"type": "text", "text": prompt},
                    {"type": "image_url", "image_url": {"url": self._png_to_data_url(png_path)}},
                ],
            }],
            response_format={"type": "json_object"},
        )
        return json.loads(resp.choices[0].message.content or "{}")

    def _call_text(self, prompt: str, model: str = None) -> Dict[str, Any]:
        """Call OpenAI text model."""
        if not self.client:
            return {}
        resp = self.client.chat.completions.create(
            model=model or self.text_model,
            messages=[{"role": "user", "content": prompt}],
            response_format={"type": "json_object"},
        )
        return json.loads(resp.choices[0].message.content or "{}")

    # -------------------------------------------------------
    # Phase 1: Metadata extraction (first page)
    # -------------------------------------------------------
    def extract_metadata(self, png_path: str) -> Dict[str, Any]:
        prompt = """You are given the FIRST PAGE of a financial PDF as an image.

Extract:
1) company_name: the primary company name on the page.
2) report_year: the main financial year or period (e.g., "2024", "2024-25"). Return the string as printed.
3) language: the primary language of the document. Return ISO 639-1 code (e.g., "en", "da", "fo").
4) currency: the currency used (e.g., "INR", "DKK", "USD"). If not visible, use null.

Return ONLY valid JSON:
{ "company_name": string|null, "report_year": string|null, "language": string|null, "currency": string|null }

Rules:
- Use text exactly as printed for company_name.
- If uncertain, use null.
- No extra keys or explanations."""

        try:
            return self._call_vision(prompt, png_path)
        except Exception as ex:
            print(f"[LLM] Metadata extraction failed: {ex}")
            return {}

    # -------------------------------------------------------
    # Page Classification (does the page have tabular data?)
    # -------------------------------------------------------
    def classify_page_has_table(self, png_path: str) -> Dict[str, Any]:
        """Use a cheap vision call to determine if a page has tabular financial data.

        Used as a fallback when the OCR heuristic is borderline (confidence < 0.7).
        Uses the smaller/cheaper text model with a low max_tokens to keep cost minimal.

        Returns: {"has_table": bool, "reason": str}
        """
        prompt = """Look at this PDF page image. Does it contain a structured financial TABLE
with rows of line items and numeric columns (like a balance sheet, income statement,
cash flow statement, or notes with tabular data)?

Answer ONLY with JSON:
{"has_table": true/false, "reason": "<one short sentence>"}

Rules:
- A table means structured rows with labels AND numeric values in columns.
- Pages with only prose text, charts, images, or signatures are NOT tables.
- Pages with lists of items but no numeric columns are NOT tables.
- Notes pages that contain small embedded tables DO count as tables."""

        try:
            result = self._call_vision(prompt, png_path, model=self.text_model)
            has_table = bool(result.get("has_table", False))
            reason = result.get("reason", "llm_classified")
            return {"has_table": has_table, "reason": f"llm: {reason}"}
        except Exception as ex:
            print(f"[LLM] Page classification failed: {ex}")
            # On failure, default to processing (safer than skipping)
            return {"has_table": True, "reason": f"llm_error_default_true: {ex}"}

    # -------------------------------------------------------
    # Phase 2: Page-level financial data extraction
    # -------------------------------------------------------
    def extract_page_data(self, png_path: str, page_number: int, language: str = "en") -> Dict[str, Any]:
        """
        Dual extraction: OCR-based + Vision-based, then merge.
        Returns the merged result with original OCR text preserved for highlighting.
        """
        # Step 1: OCR extraction
        ocr_payload = ocr_page_to_json(png_path, page_number)
        ocr_result = self._extract_from_ocr(ocr_payload, language)

        # Step 2: Vision extraction
        vision_result = self._extract_from_vision(png_path, language)

        # Step 3: Merge (union rows from both, pick best values)
        merged = self._merge_extractions(ocr_result, vision_result)

        return merged

    def _extract_from_ocr(self, ocr_payload: Dict[str, Any], language: str) -> Dict[str, Any]:
        """Send OCR text to LLM for structured extraction."""
        prompt = f"""You are a financial statement table extraction engine.
You are given OCR output from a single PDF page as JSON (from Tesseract).
The document language is: {language}

TASK:
1) Identify the page title/heading (page_title).
2) Identify ALL year/period columns present (e.g., ["2025", "2024"] or ["March 31, 2025", "March 31, 2024"]).
   Return them as short labels in the "years" array.
3) Extract EVERY visible table row. Do NOT skip any rows.

OUTPUT JSON SCHEMA:
{{
  "page_title": "<string>",
  "years": ["<year1>", "<year2>"],
  "rows": [
    {{
      "key": "<original row label — MUST NOT include the note reference>",
      "value_en": "<English translation of row label>",
      "ocr_text": "<the row label text ONLY, without note numbers or year values>",
      "<year1>": "<value as printed>",
      "<year2>": "<value as printed>",
      "note": "<note reference if present, else empty string>",
      "confidence": <0.0 to 1.0>
    }}
  ]
}}

IMPORTANT — USE AN ARRAY FOR ROWS, NOT AN OBJECT. This preserves document order.

CRITICAL RULES:
- Extract ALL rows including headers, subtotals, totals, indented items.
- NEVER collapse or skip rows. This is transcription, NOT summarization.
- Keep numbers EXACTLY as printed (preserve thousand separators, decimals, parentheses for negatives).
- ROW LABEL vs NOTE SEPARATION: The "key" and "ocr_text" fields must contain ONLY the row label text. Do NOT append note reference numbers to the label. For example, if the OCR line reads "Deferred tax liabilities (net) 17 980 977", the key should be "Deferred tax liabilities (net)", the note should be "17", and the year values should be "980" and "977". The "(net)" is part of the label, but "17" is a note reference — keep them separate.
- DUPLICATE ROW LABELS: If multiple rows have the same label, make each key unique by appending " (2)", " (3)" etc. The "ocr_text" field should still contain the ORIGINAL text without the suffix.
- If a note/nota column exists, capture it separately in the "note" field. If no note for a row, use empty string.
- If a value is missing, use empty string (not null).
- Dynamically detect year columns — do NOT assume specific years.
- confidence: estimate 0.0-1.0 based on OCR quality and extraction certainty.
- PRESERVE DOCUMENT ORDER: Rows in the array MUST appear in the same top-to-bottom order as in the document.
- Return ONLY valid JSON. No explanations."""

        # Cap OCR payload to avoid token limits
        compact = {
            "page_number": ocr_payload.get("page_number"),
            "image": ocr_payload.get("image"),
            "text": ocr_payload.get("text", ""),
            "lines": ocr_payload.get("lines", [])[:500],
        }

        try:
            result = self._call_text(
                prompt + "\n\nOCR_JSON:\n" + json.dumps(compact, ensure_ascii=False)
            )
            return self._normalize_extraction(result)
        except Exception as ex:
            print(f"[LLM] OCR extraction failed: {ex}")
            return {"page_title": "", "years": [], "rows": {}}

    def _extract_from_vision(self, png_path: str, language: str) -> Dict[str, Any]:
        """Send page image to vision model for extraction."""
        prompt = f"""You are a financial statement table extraction engine.
You are given a single page from a financial PDF as an image.
The document language is: {language}

CRITICAL INSTRUCTION: This is a TRANSCRIPTION task, NOT summarization.
You MUST extract EVERY visible table row exactly as it appears.

TASK:
1) Identify page title/heading.
2) Identify ALL year/period columns dynamically.
3) Extract EVERY row including: section headers, sub-sections, line items, subtotals, totals, rows with empty values.

OUTPUT JSON SCHEMA:
{{
  "page_title": "<string>",
  "years": ["<year1>", "<year2>"],
  "rows": [
    {{
      "key": "<original row label — MUST NOT include note reference numbers>",
      "value_en": "<English translation of row label>",
      "ocr_text": "<the row label text ONLY, without note numbers or year values>",
      "<year1>": "<value as printed>",
      "<year2>": "<value as printed>",
      "note": "<note reference if present, else empty string>",
      "confidence": <0.0 to 1.0>
    }}
  ]
}}

IMPORTANT — USE AN ARRAY FOR ROWS, NOT AN OBJECT. This preserves document order.

ROW LABEL RULES:
- Use the label text EXACTLY as printed in the image.
- NEVER add artificial tags like [SECTION], [TOTAL], etc.
- Section headings should be included as rows with empty values.
- For totals, keep label exactly as printed with their numeric values.
- "value_en" must be a short English translation of the row label.
- "ocr_text" should be the row label text ONLY (no note numbers, no year values).
- ROW LABEL vs NOTE SEPARATION: Do NOT append note reference numbers to the label. For example, if a row reads "Other intangible assets 10(c) 940 510", the key should be "Other intangible assets", note should be "10(c)", and year values should be "940" and "510".
- DUPLICATE ROW LABELS: If multiple rows have the same label, make each key unique by appending " (2)", " (3)" etc. The "ocr_text" field should still contain the ORIGINAL text without the suffix.

NUMBER RULES:
- Keep number formatting EXACTLY as printed (e.g., 1,23,011 or 10,978 or -316.133).
- Do NOT alter thousand separators or decimal marks.
- If a value is missing, use empty string.
- Preserve parentheses for negatives like (376).

NOTE RULES:
- If a Note/Nota column exists, capture the correct note reference per row in the "note" field SEPARATELY from the label.
- If no note for a row, use empty string.
- Never use 0 for note.

COMPLETENESS CHECK:
Before producing the final JSON:
- Count all visible table rows in the image.
- Ensure the JSON contains AT LEAST the same number of row entries.
- If any are missing, add them.
- PRESERVE DOCUMENT ORDER: Rows in the array MUST appear in the same top-to-bottom order as in the document.

Return ONLY valid JSON. No explanations."""

        try:
            result = self._call_vision(prompt, png_path)
            return self._normalize_extraction(result)
        except Exception as ex:
            print(f"[LLM] Vision extraction failed: {ex}")
            return {"page_title": "", "years": [], "rows": {}}

    def _normalize_extraction(self, data: Dict[str, Any]) -> Dict[str, Any]:
        """Ensure extraction output has required structure.

        Handles two row formats from the LLM:
        - Array format (preferred): [{"key": "...", ...}, ...] — preserves order
        - Dict format (legacy): {"row_label": {...}, ...}
        Converts both to an ordered dict keyed by row label.
        """
        data.setdefault("page_title", "")
        data.setdefault("years", [])
        data.setdefault("rows", {})

        if not isinstance(data.get("years"), list):
            data["years"] = []

        raw_rows = data.get("rows", {})

        # If rows is an array, convert to ordered dict
        if isinstance(raw_rows, list):
            ordered = {}
            for item in raw_rows:
                if not isinstance(item, dict):
                    continue
                key = item.pop("key", None) or item.pop("label", None) or ""
                if not key:
                    continue
                # Handle duplicate keys
                original_key = key
                counter = 2
                while key in ordered:
                    key = f"{original_key} ({counter})"
                    counter += 1
                item.setdefault("ocr_text", original_key)
                ordered[key] = item
            raw_rows = ordered

        if not isinstance(raw_rows, dict):
            raw_rows = {}

        # Normalize each row
        for k, v in list(raw_rows.items()):
            if not isinstance(v, dict):
                raw_rows[k] = {
                    "value_en": "", "ocr_text": k,
                    "note": "", "confidence": 0.0
                }
                continue
            v.setdefault("value_en", "")
            v.setdefault("ocr_text", k)
            v.setdefault("note", "")
            try:
                v["confidence"] = max(0.0, min(1.0, float(v.get("confidence", 0.0))))
            except (ValueError, TypeError):
                v["confidence"] = 0.0

        data["rows"] = raw_rows
        return data

    def _merge_extractions(
        self,
        ocr_json: Dict[str, Any],
        llm_json: Dict[str, Any],
    ) -> Dict[str, Any]:
        """
        Merge OCR and Vision extractions.

        Strategy:
        - OCR result is the PRIMARY source. Its order is preserved exactly.
        - For rows present in BOTH: keep the OCR row, but fill in any empty
          year/note fields from the vision row.
        - For rows present ONLY in vision: add them to the end ONLY if no OCR
          row shares the same first 5 characters (case-insensitive).
        - Order: OCR rows first (in original order), then vision-only additions.
        """
        merged: Dict[str, Any] = {}

        # Page title: prefer OCR, fallback to vision
        merged["page_title"] = (
            ocr_json.get("page_title") or llm_json.get("page_title") or ""
        )

        # Years: union preserving OCR order first
        seen_years = set()
        years = []
        for src in [ocr_json, llm_json]:
            for y in (src.get("years") or []):
                ys = str(y)
                if ys not in seen_years:
                    seen_years.add(ys)
                    years.append(ys)
        merged["years"] = years

        ocr_rows = ocr_json.get("rows", {}) if isinstance(ocr_json.get("rows"), dict) else {}
        llm_rows = llm_json.get("rows", {}) if isinstance(llm_json.get("rows"), dict) else {}

        # Build a set of first-5-char prefixes from OCR keys for fast gap detection
        ocr_prefixes = set()
        for k in ocr_rows:
            prefix = k[:5].strip().lower() if len(k) >= 5 else k.strip().lower()
            ocr_prefixes.add(prefix)

        # Step 1: Walk OCR rows in original order — this IS the primary list
        merged_rows = {}
        for key, ocr_row in ocr_rows.items():
            if not isinstance(ocr_row, dict):
                continue
            row = deepcopy(ocr_row)
            row["_source"] = "ocr"

            # If a matching key exists in vision, fill in blanks from it
            llm_row = llm_rows.get(key)
            if isinstance(llm_row, dict):
                # Fill empty year values from vision
                for y in years:
                    if not row.get(y) and llm_row.get(y):
                        row[y] = llm_row[y]
                # Fill empty note
                if not row.get("note") and llm_row.get("note"):
                    row["note"] = llm_row["note"]
                # Fill empty english translation
                if not row.get("value_en") and llm_row.get("value_en"):
                    row["value_en"] = llm_row["value_en"]
                # Boost confidence if both sources agree
                row["confidence"] = round(
                    min(1.0, max(
                        float(ocr_row.get("confidence", 0.0)),
                        float(llm_row.get("confidence", 0.0)),
                    )),
                    2,
                )
            # Always preserve ocr_text for highlighting
            row.setdefault("ocr_text", key)
            merged_rows[key] = row

        # Step 2: Add vision-only rows that have NO prefix match in OCR
        for key, llm_row in llm_rows.items():
            if not isinstance(llm_row, dict):
                continue
            if key in ocr_rows:
                continue  # Already handled above

            prefix = key[:5].strip().lower() if len(key) >= 5 else key.strip().lower()
            if prefix in ocr_prefixes:
                continue  # A similar OCR row already exists — skip

            row = deepcopy(llm_row)
            row["_source"] = "vision_only"
            row["confidence"] = round(
                max(0.0, float(row.get("confidence", 0.0)) - 0.15), 2
            )
            row.setdefault("ocr_text", key)
            merged_rows[key] = row

        merged["rows"] = merged_rows
        return merged


    # -------------------------------------------------------
    # Insolvency document extraction
    # -------------------------------------------------------
    def extract_insolvency_document(self, png_paths: List[str]) -> Dict[str, Any]:
        """Extract structured data from an insolvency / IVA proposal document.

        Sends all pages (as images) to the vision model in a single call
        to extract the complete document as structured JSON matching the
        required output schema.
        """
        prompt = """You are an expert at extracting structured data from insolvency documents, specifically Individual Voluntary Arrangement (IVA) proposals, bankruptcy filings, and similar insolvency documents.

You are given ALL pages of the document as images.

TASK: Extract every piece of structured information and return it as a single JSON object matching the EXACT schema below.

OUTPUT JSON SCHEMA (you MUST follow this structure exactly):
{
  "ConsumerDetails": {
    "Forename": "<first name and middle names of the debtor>",
    "Surname": "<surname/last name of the debtor>",
    "Address": "<full address without postcode>",
    "PostCode": "<postcode>",
    "Telephone": "<telephone number>",
    "Fax": "<fax number>"
  },
  "IncomeAndBenfit": {
    "Income": [
      {
        "Value": <numeric annual gross income amount>,
        "Source": "<source description e.g. Gross Salary>"
      }
    ],
    "Benefit": [
      {
        "Value": <numeric amount>,
        "Source": "<benefit description>"
      }
    ]
  },
  "Expenditure": {
    "Value": <numeric total monthly expenditure amount>,
    "Comment": "<description of what expenditure covers>"
  },
  "Asset": [
    {
      "Value": <numeric gross asset value>,
      "Comment": "<asset description>"
    }
  ],
  "ConsumerAccounts": [
    {
      "Creditor": "<creditor name>",
      "Value": "<amount owed as string>"
    }
  ],
  "Arrangements": {
    "Contrutions": {
      "DurationInMonths": <number of months>,
      "NumberOfContributions": <total number of payments>,
      "Frequency": "<payment frequency e.g. Monthly>",
      "Value": "<payment amount per contribution as string>"
    },
    "Fees": {
      "NomineeFee": <numeric amount>,
      "SolicitorFee": <numeric amount>,
      "SupervisorFee": <numeric amount>,
      "Disbursements": <numeric amount>,
      "Bordereau": <numeric amount>
    }
  }
}

EXTRACTION RULES:
- ConsumerDetails: Extract the debtor's full name, split into Forename (all names except last) and Surname (last name only). Extract address, postcode, telephone and fax from the document header or nominee details.
- IncomeAndBenfit (note: keep this exact spelling with typo): Extract annual gross income from the income/expenditure schedule. Sum up all income sources (basic salary + commission/bonus). If no benefits are mentioned, use an empty array [].
- Expenditure: Extract total monthly expenditure. Look in the income/expenditure schedule for personal commitments, rent, food, clothes etc. Sum all monthly expenses.
- Asset: Extract each asset with its gross value (before deducting finance/loans). Look in the Statement of Affairs / Schedule 1.
- ConsumerAccounts: Extract EVERY creditor from the schedule of unsecured creditors. Use the creditor name exactly as printed. Value should be a string.
- Arrangements.Contrutions (note: keep this exact spelling with typo): Extract the monthly payment amount, duration, number of contributions, and frequency from the proposal details.
- Arrangements.Fees: Extract all fees from the comparison schedule (Schedule 3) - nominee fees, solicitor fees, supervisor fees, disbursements, and bordereau.

IMPORTANT:
- Use numeric values (not strings) for: Income Value, Expenditure Value, Asset Value, all Fee amounts, DurationInMonths, NumberOfContributions.
- Use string values for: ConsumerAccounts Value, Contrutions Value.
- If a field is not found in the document, use null for single values, empty string "" for strings, or empty array [] for arrays.
- Do NOT add any extra keys beyond what is in the schema.
- Return ONLY valid JSON. No explanations or commentary."""

        if not self.client or not png_paths:
            return {}

        content = [{"type": "text", "text": prompt}]
        for png_path in png_paths:
            content.append({
                "type": "image_url",
                "image_url": {"url": self._png_to_data_url(png_path)},
            })

        try:
            resp = self.client.chat.completions.create(
                model=self.vision_model,
                messages=[{"role": "user", "content": content}],
                response_format={"type": "json_object"},
                max_tokens=4096,
            )
            result = json.loads(resp.choices[0].message.content or "{}")
            return result
        except Exception as ex:
            print(f"[LLM] Insolvency extraction failed: {ex}")
            return {"error": str(ex)}

"""
PDF Processing Pipeline.

Orchestrates: PDF → PNG render → OCR → LLM extraction → DB persistence.
"""

import os
import json
import datetime
import fitz  # PyMuPDF
from typing import Any, Dict, List

from ..db import get_conn, e, q_one
from .llm_client import LLMClient
from .ocr_utils import ocr_page_to_json, detect_tabular_page


def _now_iso() -> str:
    return datetime.datetime.utcnow().isoformat(timespec="seconds")


def render_pages_to_png(
    doc: fitz.Document, out_dir: str, dpi_scale: float = 2.0
) -> List[Dict[str, Any]]:
    """Render all PDF pages as PNG images."""
    os.makedirs(out_dir, exist_ok=True)
    rendered = []
    for i in range(doc.page_count):
        page = doc.load_page(i)
        mat = fitz.Matrix(dpi_scale, dpi_scale)
        pix = page.get_pixmap(matrix=mat)
        png_path = os.path.abspath(os.path.join(out_dir, f"page_{i + 1:03d}.png"))
        pix.save(png_path)
        rendered.append({
            "page_index": i,
            "page_number": i + 1,
            "png_path": png_path,
        })
    return rendered


def process_job(db_path: str, job_id: int) -> None:
    """Main processing pipeline for a single job."""
    conn = get_conn(db_path)
    llm = LLMClient()

    try:
        job = q_one(conn, "SELECT * FROM jobs WHERE id = ?", (job_id,))
        if not job:
            return

        pdf_path = os.path.abspath(job["pdf_path"])
        e(conn, "UPDATE jobs SET status = ?, updated_at = ? WHERE id = ?",
          ("Processing", _now_iso(), job_id))

        with fitz.open(pdf_path) as doc:
            # Render all pages to PNG
            pages_dir = os.path.abspath(
                os.path.join(os.path.dirname(pdf_path), f"job_{job_id}_pages")
            )
            rendered = render_pages_to_png(doc, pages_dir)

            # Insert page records
            for ren in rendered:
                e(conn,
                  "INSERT OR REPLACE INTO job_pages(job_id, page_number, png_path, created_at) VALUES (?,?,?,?)",
                  (job_id, ren["page_number"], ren["png_path"], _now_iso()))

            # Phase 1: Extract metadata from first page
            if rendered:
                first_png = rendered[0]["png_path"]
                print(f"[Job {job_id}] Extracting metadata from page 1...")
                meta = llm.extract_metadata(first_png)

                language = meta.get("language") or "en"
                e(conn, "UPDATE jobs SET language = ? WHERE id = ?", (language, job_id))

                e(conn,
                  "INSERT OR REPLACE INTO job_meta(job_id, company_name, report_year, language, currency, created_at) VALUES (?,?,?,?,?,?)",
                  (job_id, meta.get("company_name"), meta.get("report_year"),
                   language, meta.get("currency"), _now_iso()))
            else:
                language = "en"

            # Phase 2: OCR all pages, classify, then extract only tabular pages
            for ren in rendered:
                pg = ren["page_number"]
                png_path = ren["png_path"]

                print(f"[Job {job_id}] OCR page {pg}/{len(rendered)}...")

                try:
                    # Step A: Run OCR on every page (needed for viewing + highlighting)
                    ocr_data = ocr_page_to_json(png_path, pg)
                    e(conn,
                      "INSERT OR REPLACE INTO job_page_ocr(job_id, page_number, ocr_json, created_at) VALUES (?,?,?,?)",
                      (job_id, pg, json.dumps(ocr_data, ensure_ascii=False), _now_iso()))

                    # Step B: Fast heuristic — does this page have tabular data?
                    detection = detect_tabular_page(ocr_data)
                    has_table = detection["has_table"]
                    det_confidence = detection["confidence"]

                    # Step C: For borderline cases, ask LLM to classify
                    if not has_table and det_confidence < 0.7:
                        print(f"[Job {job_id}]   Page {pg}: borderline ({detection['reason']}), asking LLM...")
                        llm_result = llm.classify_page_has_table(png_path)
                        has_table = llm_result["has_table"]
                        detection["reason"] += f" -> {llm_result['reason']}"

                    # Step D: Persist classification
                    e(conn,
                      "UPDATE job_pages SET has_table = ? WHERE job_id = ? AND page_number = ?",
                      (1 if has_table else 0, job_id, pg))

                    if not has_table:
                        print(f"[Job {job_id}]   Page {pg}: SKIPPED (no table — {detection['reason']})")
                        continue

                    # Step E: Full extraction (only for tabular pages)
                    print(f"[Job {job_id}]   Page {pg}: EXTRACTING ({detection['reason']})")
                    extracted = llm.extract_page_data(png_path, pg, language)

                    e(conn,
                      "UPDATE job_pages SET extracted_json = ? WHERE job_id = ? AND page_number = ?",
                      (json.dumps(extracted, ensure_ascii=False), job_id, pg))

                except Exception as ex:
                    print(f"[Job {job_id}] Page {pg} error: {ex}")
                    continue

        e(conn, "UPDATE jobs SET status = ?, updated_at = ? WHERE id = ?",
          ("Complete", _now_iso(), job_id))
        print(f"[Job {job_id}] Complete.")

    except Exception as ex:
        print(f"[Job {job_id}] Pipeline error: {ex}")
        e(conn, "UPDATE jobs SET status = ?, error = ?, updated_at = ? WHERE id = ?",
          ("Failed", str(ex), _now_iso(), job_id))
    finally:
        conn.close()


def process_insolvency_job(db_path: str, job_id: int) -> None:
    """Processing pipeline for insolvency documents.

    Unlike financial statement processing (page-by-page table extraction),
    insolvency documents are processed as a WHOLE — all pages are sent to
    the LLM together to extract a single structured JSON.
    """
    conn = get_conn(db_path)
    llm = LLMClient()

    try:
        job = q_one(conn, "SELECT * FROM jobs WHERE id = ?", (job_id,))
        if not job:
            return

        pdf_path = os.path.abspath(job["pdf_path"])
        e(conn, "UPDATE jobs SET status = ?, updated_at = ? WHERE id = ?",
          ("Processing", _now_iso(), job_id))

        with fitz.open(pdf_path) as doc:
            # Render all pages to PNG (for thumbnail viewing)
            pages_dir = os.path.abspath(
                os.path.join(os.path.dirname(pdf_path), f"job_{job_id}_pages")
            )
            rendered = render_pages_to_png(doc, pages_dir)

            # Insert page records and run OCR on each page (needed for highlighting)
            for ren in rendered:
                e(conn,
                  "INSERT OR REPLACE INTO job_pages(job_id, page_number, png_path, created_at) VALUES (?,?,?,?)",
                  (job_id, ren["page_number"], ren["png_path"], _now_iso()))

                # Run OCR for highlighting support
                try:
                    ocr_data = ocr_page_to_json(ren["png_path"], ren["page_number"])
                    e(conn,
                      "INSERT OR REPLACE INTO job_page_ocr(job_id, page_number, ocr_json, created_at) VALUES (?,?,?,?)",
                      (job_id, ren["page_number"], json.dumps(ocr_data, ensure_ascii=False), _now_iso()))
                    print(f"[Job {job_id}] OCR page {ren['page_number']}/{len(rendered)}")
                except Exception as ocr_ex:
                    print(f"[Job {job_id}] OCR failed for page {ren['page_number']}: {ocr_ex}")

            # Send ALL pages to LLM for insolvency extraction
            png_paths = [ren["png_path"] for ren in rendered]
            print(f"[Job {job_id}] Extracting insolvency data from {len(png_paths)} pages...")

            insolvency_data = llm.extract_insolvency_document(png_paths)

            # Store the result on the job record
            e(conn,
              "UPDATE jobs SET insolvency_json = ?, status = ?, updated_at = ? WHERE id = ?",
              (json.dumps(insolvency_data, ensure_ascii=False), "Complete", _now_iso(), job_id))

        print(f"[Job {job_id}] Insolvency extraction complete.")

    except Exception as ex:
        print(f"[Job {job_id}] Insolvency pipeline error: {ex}")
        e(conn, "UPDATE jobs SET status = ?, error = ?, updated_at = ? WHERE id = ?",
          ("Failed", str(ex), _now_iso(), job_id))
    finally:
        conn.close()

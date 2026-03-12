"""
API Routes for FinExtract.
"""

import os
import json
import threading

from flask import Blueprint, request, jsonify, send_file, current_app

from .db import get_conn, q, q_one, e
from .services.pdf_processor import process_job, process_insolvency_job

api_bp = Blueprint("api", __name__, url_prefix="/api")


def _db():
    return current_app.config["DB_PATH"]


# ----------------------------
# Jobs
# ----------------------------

@api_bp.route("/jobs", methods=["GET"])
def list_jobs():
    conn = get_conn(_db())
    try:
        jobs = q(conn, "SELECT * FROM jobs ORDER BY id DESC")
        return jsonify(jobs)
    finally:
        conn.close()


@api_bp.route("/jobs", methods=["POST"])
def create_job():
    if "file" not in request.files:
        return jsonify({"error": "No file uploaded"}), 400

    f = request.files["file"]
    if not f.filename or not f.filename.lower().endswith(".pdf"):
        return jsonify({"error": "Only PDF files are accepted"}), 400

    is_insolvency = request.form.get("is_insolvency", "false").lower() in ("true", "1", "yes")
    job_type = "insolvency" if is_insolvency else "financial"

    upload_dir = current_app.config["UPLOAD_FOLDER"]
    os.makedirs(upload_dir, exist_ok=True)

    safe_name = f.filename.replace("/", "_").replace("\\", "_")
    pdf_path = os.path.abspath(os.path.join(upload_dir, safe_name))
    f.save(pdf_path)

    conn = get_conn(_db())
    try:
        job_id = e(conn,
            "INSERT INTO jobs(pdf_filename, pdf_path, job_type, status) VALUES (?,?,?,?)",
            (safe_name, pdf_path, job_type, "Pending"))
    finally:
        conn.close()

    db_path = _db()
    if is_insolvency:
        thread = threading.Thread(target=process_insolvency_job, args=(db_path, job_id), daemon=True)
    else:
        thread = threading.Thread(target=process_job, args=(db_path, job_id), daemon=True)
    thread.start()

    return jsonify({"id": job_id, "status": "Pending", "job_type": job_type, "pdf_filename": safe_name}), 201


@api_bp.route("/jobs/<int:job_id>", methods=["GET"])
def get_job(job_id):
    conn = get_conn(_db())
    try:
        job = q_one(conn, "SELECT * FROM jobs WHERE id = ?", (job_id,))
        if not job:
            return jsonify({"error": "Job not found"}), 404

        pages = q(conn,
            "SELECT page_number, png_path, has_table FROM job_pages WHERE job_id = ? ORDER BY page_number",
            (job_id,))

        meta = q_one(conn, "SELECT * FROM job_meta WHERE job_id = ?", (job_id,))

        result = {"job": job, "pages": pages, "meta": meta}

        if job.get("job_type") == "insolvency" and job.get("insolvency_json"):
            try:
                result["insolvency_data"] = json.loads(job["insolvency_json"])
            except (json.JSONDecodeError, TypeError):
                result["insolvency_data"] = None

        return jsonify(result)
    finally:
        conn.close()


@api_bp.route("/jobs/<int:job_id>", methods=["DELETE"])
def delete_job(job_id):
    conn = get_conn(_db())
    try:
        e(conn, "DELETE FROM jobs WHERE id = ?", (job_id,))
        return jsonify({"deleted": True})
    finally:
        conn.close()


# ----------------------------
# Pages
# ----------------------------

@api_bp.route("/jobs/<int:job_id>/pages/<int:page_number>/png", methods=["GET"])
def get_page_png(job_id, page_number):
    conn = get_conn(_db())
    try:
        page = q_one(conn,
            "SELECT png_path FROM job_pages WHERE job_id = ? AND page_number = ?",
            (job_id, page_number))
        if not page or not page["png_path"]:
            return jsonify({"error": "Page not found"}), 404
        png_path = os.path.abspath(page["png_path"])
        if not os.path.exists(png_path):
            return jsonify({"error": "PNG file not found on disk"}), 404
        return send_file(png_path, mimetype="image/png")
    finally:
        conn.close()


@api_bp.route("/jobs/<int:job_id>/pages/<int:page_number>/extracted", methods=["GET"])
def get_page_extracted(job_id, page_number):
    conn = get_conn(_db())
    try:
        page = q_one(conn,
            "SELECT extracted_json FROM job_pages WHERE job_id = ? AND page_number = ?",
            (job_id, page_number))
        if not page:
            return jsonify({"error": "Page not found"}), 404

        extracted = page.get("extracted_json") or "{}"
        try:
            data = json.loads(extracted)
        except (json.JSONDecodeError, TypeError):
            data = {}

        return jsonify(data)
    finally:
        conn.close()


@api_bp.route("/jobs/<int:job_id>/pages/<int:page_number>/ocr", methods=["GET"])
def get_page_ocr(job_id, page_number):
    conn = get_conn(_db())
    try:
        ocr = q_one(conn,
            "SELECT ocr_json FROM job_page_ocr WHERE job_id = ? AND page_number = ?",
            (job_id, page_number))
        if not ocr:
            return jsonify({"words": [], "image": None})

        data = json.loads(ocr.get("ocr_json") or "{}")
        return jsonify({
            "words": data.get("words", []),
            "lines": data.get("lines", []),
            "image": data.get("image"),
        })
    finally:
        conn.close()


@api_bp.route("/jobs/<int:job_id>/pages/<int:page_number>/item", methods=["POST"])
def update_page_item(job_id, page_number):
    body = request.get_json(force=True) or {}
    item_key = body.get("item")
    if not item_key:
        return jsonify({"error": "Missing 'item' key"}), 400

    conn = get_conn(_db())
    try:
        page = q_one(conn,
            "SELECT extracted_json FROM job_pages WHERE job_id = ? AND page_number = ?",
            (job_id, page_number))
        if not page:
            return jsonify({"error": "Page not found"}), 404

        extracted = json.loads(page.get("extracted_json") or "{}")
        rows = extracted.get("rows", {})
        if item_key not in rows:
            rows[item_key] = {}
        row = rows[item_key]

        for field in ["value_en", "note", "confidence"]:
            if field in body:
                row[field] = body[field]
        for y in extracted.get("years", []):
            if y in body:
                row[y] = body[y]

        extracted["rows"] = rows
        e(conn,
          "UPDATE job_pages SET extracted_json = ? WHERE job_id = ? AND page_number = ?",
          (json.dumps(extracted, ensure_ascii=False), job_id, page_number))

        return jsonify({"updated": row})
    finally:
        conn.close()

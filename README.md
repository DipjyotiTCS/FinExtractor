# FinExtract — Financial Statement Analyzer

A Python Flask + React application that extracts structured financial data from PDF documents with interactive highlighting.

## Features

- **PDF Upload & Processing** — Upload financial PDFs; pages are rendered as PNG images
- **Dual Extraction** — OCR (Tesseract) + Vision LLM (GPT-4o) with intelligent merge
- **Language-Aware** — Auto-detects document language and adapts extraction prompts
- **Dynamic Year Detection** — No hardcoded year columns; adapts to any financial period
- **Interactive Highlighting** — Hover over extracted values to see the original source highlighted on the PDF
- **Confidence Scoring** — Each extracted value has a confidence score with visual indicators
- **Inline Editing** — Edit extracted values directly in the table

## Architecture

```
finextract/
├── app/                        # Flask backend
│   ├── __init__.py             # App factory
│   ├── db.py                   # SQLite database layer
│   ├── routes.py               # API endpoints
│   └── services/
│       ├── llm_client.py       # OpenAI integration (OCR + Vision extraction + merge)
│       ├── ocr_utils.py        # Tesseract OCR (single source of truth)
│       └── pdf_processor.py    # Processing pipeline orchestrator
├── frontend/                   # React frontend
│   ├── src/
│   │   ├── App.js              # Main app with routing
│   │   ├── App.css             # Global styles
│   │   ├── components/
│   │   │   ├── JobList.js      # Upload + job list
│   │   │   └── JobViewer.js    # Side-by-side viewer with highlighting
│   │   └── utils/
│   │       ├── api.js          # API client
│   │       └── highlight.js    # OCR word matching for highlighting
├── data/                       # SQLite DB + uploads (gitignored)
├── run.py                      # Entry point
├── requirements.txt
├── .env.example
└── README.md
```

## Key Design Decisions (Improvements over Reference App)

### 1. No Hardcoded Years
The original app forced `["2024", "2023"]` columns. This app detects year/period columns dynamically from each page.

### 2. Dual Extraction with Proper Merge
Instead of using OCR-only as the base (discarding vision-only rows), this app **unions rows from both sources** and picks the higher-confidence value for conflicts.

### 3. Language Detection
First-page metadata extraction includes language detection. Extraction prompts are parameterized with the detected language.

### 4. OCR Text Preserved for Highlighting
Each extracted row stores `ocr_text` — the original text as seen by OCR — which is used for UI highlighting. This prevents mismatches when the LLM normalizes/translates labels.

### 5. Adaptive Tesseract PSM
OCR utility auto-selects page segmentation mode based on image dimensions, improving extraction quality for diverse layouts.

### 6. Clean Prompt Architecture
- No taxonomy terms embedded in extraction prompts (avoids confusing the LLM)
- Explicit JSON schema in every prompt
- Completeness check instructions
- Language context provided

## Setup

### Prerequisites
- Python 3.10+
- Node.js 18+
- Tesseract OCR (`sudo apt install tesseract-ocr`)
- OpenAI API key

### Installation

```bash
# 1. Clone and setup
cd finextract
cp .env.example .env
# Edit .env and add your OPENAI_API_KEY

# 2. Install Python dependencies
pip install -r requirements.txt

# 3. Install and build frontend
cd frontend
npm install
npm run build
cd ..

# 4. Run
python run.py
```

Open http://localhost:5000 in your browser.

### Development Mode

Run backend and frontend separately:

```bash
# Terminal 1: Flask backend
python run.py

# Terminal 2: React dev server (with proxy to Flask)
cd frontend
npm start
```

React dev server runs on port 3000 and proxies API calls to Flask on port 5000.

## API Endpoints

| Method | Endpoint | Description |
|--------|----------|-------------|
| GET | `/api/jobs` | List all jobs |
| POST | `/api/jobs` | Upload PDF (multipart form: `file`) |
| GET | `/api/jobs/:id` | Get job details + pages + metadata |
| DELETE | `/api/jobs/:id` | Delete a job |
| GET | `/api/jobs/:id/pages/:pg/png` | Get page PNG image |
| GET | `/api/jobs/:id/pages/:pg/extracted` | Get extracted JSON |
| GET | `/api/jobs/:id/pages/:pg/ocr` | Get OCR word data |
| POST | `/api/jobs/:id/pages/:pg/item` | Update an extracted item |

## Environment Variables

| Variable | Default | Description |
|----------|---------|-------------|
| `OPENAI_API_KEY` | (required) | OpenAI API key |
| `OPENAI_MODEL_VISION` | `gpt-4o` | Model for vision extraction |
| `OPENAI_MODEL_TEXT` | `gpt-4o-mini` | Model for OCR text extraction |
| `TESSERACT_LANG` | `eng` | Tesseract language packs |
| `FLASK_PORT` | `5000` | Server port |
| `FLASK_DEBUG` | `true` | Debug mode |
| `DB_PATH` | `data/app.db` | SQLite database path |
| `UPLOAD_FOLDER` | `data/uploads` | PDF upload directory |

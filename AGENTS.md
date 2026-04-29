# SpecMatch — Agent Context Document

## Project Overview

**SpecMatch** is a Flask-based desktop/web application for matching industrial equipment specifications against supplier price lists (ПСЦ). It parses PDFs (both text-based and scanned), extracts tabular data, performs fuzzy matching, and exports comparison reports to Excel with historical minimum prices from 1C.

**Language:** Russian (UI and data), Python backend  
**Platform:** Windows (local Flask server)  
**Database:** SQLite (`spec_app.db`)  
**Key deps:** Flask, pdfplumber, openpyxl, pytesseract (OCR), poppler

---

## Architecture

```
Frontend ( Vanilla JS + HTML )  <--HTTP-->  Flask API (app.py)
                                                    |
                    +-------------------------------+------------------+
                    |                               |                  |
            PDF Parsing                 Matching & Compare     Excel Export
       (core/extractors.py)          (core/matcher.py)      (core/exporter.py)
                    |                               |                  |
            Name Parsing            History Search (1C)       SQLite Storage
         (core/parser.py)         (core/history_search.py)   (core/storage.py)
                    |
            Normalization
          (core/normalize.py)
```

---

## Key Files & Their Roles

### 1. `app.py` — Flask Application Entry Point
**Lines:** ~408  
**Role:** HTTP API, session management, file upload handling

**Main routes:**
- `GET /` — renders `index.html`
- `POST /api/analyze` — accepts `spec` (PDF) + `psc` (PDF, optional) + optional `history` (xlsx). Parses both, runs matcher, creates session
- `POST /api/manual-analyze` — accepts JSON `{spec: [...], psc: {name, rows}}`. For manual entry when PDF parsing fails. PSC is optional
- `GET /api/sessions` — list all saved sessions
- `GET /api/sessions/<id>` — get session data
- `GET /api/sessions/<id>/export` — export to Excel
- `GET/POST/DELETE /api/psc-catalog/*` — reusable PSC catalog CRUD

**Important logic:**
- Files saved to `user_data/uploads/` with sanitized names (encoding-safe)
- Reports saved to `user_data/reports/`
- Default 1C history loaded from `data/default_history.xlsx`
- Auto-saves parsed PSCs to catalog for reuse

### 2. `core/extractors.py` — PDF Parsing Engine
**Lines:** ~751  
**Role:** Parses specification PDFs and PSC PDFs. Handles text-layer, tables, and OCR fallback.

**Key functions:**
- `parse_spec(pdf_path)` — main spec parser. Tries: pdfplumber tables → text layer → OCR
- `parse_spec_text(text)` — text-based spec parsing with multi-strategy logic
- `_parse_spec_tables(tables)` — parses pdfplumber extracted tables
- `parse_psc(pdf_path)` — PSC parser. Text layer first, then OCR
- `_parse_psc_text(text)` — text-based PSC parsing
- `_ocr_pdf_to_text(pdf_path)` — OCR via `pdftoppm` + `tesseract` (rus+eng)
- `load_history(xlsx_path)` — loads 1C minimum-price history Excel

**Spec parsing strategy (critical):**
1. **Format detection:** 2-column (price|amount), 4-column (price_no_vat|sum_no_vat|vat|sum_with_vat), or single-value
2. **Strategy 0:** Split "qty price" in one token: `20 271,00` → qty=20, price=271. Uses regex `^(\d{1,3})[\s\xa0]+(\d{1,3}(?:[\s\xa0]\d{3})*[,.]\d{2})$`
3. **Format 4:** Derives qty from `sum_no_vat / price_no_vat`. `price` = without VAT, `amount` = with VAT
4. **Format 2-3:** Finds explicit qty integer, validates `qty * price ≈ amount`
5. **Fallbacks:** qty=1 if `price ≈ amount`, or derive `qty = round(amount/price)`

**Output row format:**
```python
{'pos': int, 'name': str, 'unit': str, 'qty': float, 'price': float, 'amount': float, 'price_no_vat': float|None}
```

### 3. `core/matcher.py` — Matching Algorithm
**Lines:** ~251  
**Role:** Matches spec positions against PSC positions using 3-level fuzzy logic.

**Key functions:**
- `match_spec_to_psc(spec_rows, psc_rows)` — main matcher
- `_find_match(p, sp, psc_rows)` — 3-level matching
- `evaluate_match_with_fuzzy(p, sp, match, reason)` — determines status with fuzzy fallback
- `merge_psc_results(results_by_source)` — merges multiple PSC sources
- `_aggregate_status(per_source)` — overall status from multiple PSCs

**Matching levels:**
1. **L1:** Exact `main_code` match (e.g., "45717.26.310")
2. **L2:** Token set overlap ≥ 80% on normalized name tokens
3. **L3:** Fuzzy — 30% token overlap OR partial code match → status `"Нужна ручная проверка"`

**Status values:**
- `"Без расхождений"` — price match within ±15%
- `"Расхождение цены"` — matched but price differs > 15%
- `"Нужна ручная проверка"` — fuzzy match (partial similarity)
- `"Нет в ПСЦ"` — no match found
- `"Без расхождений, но нужна проверка вручную"` — exact match but from fuzzy path
- `"Расхождение по некоторым ПСЦ"` — multiple PSCs with mixed results

### 4. `core/exporter.py` — Excel Report Generator
**Lines:** ~262  
**Role:** Creates multi-sheet Excel reports.

**Sheets:**
1. **"Внутренний анализ цен"** (Main) — primary comparison sheet
2. **"Сводка"** (Summary) — statistics, totals, missing items
3. **"Детали сопоставления"** (Details) — full match details per PSC source

**Main sheet columns:**
- A: № | B: Наименование | C: Ед. | D: Кол-во | E: Цена спец. | F: Цена без НДС | G: Сумма с НДС
- H..K: PSC prices (up to 4 sources)
- L: Статус
- M-N: Контрагент 2026 | Цена 2026
- O-P: Контрагент 2025 | Цена 2025
- Q-R: Контрагент 2024 | Цена 2024
- S-T: Контрагент 2023 | Цена 2023
- U-V: Отклонение % (2026, 2025-24)

**Important:** Uses `_export_plain()` always (template.xlsx is deprecated). Values are computed numbers, not formulas (openpyxl doesn't calculate formulas).

### 5. `core/storage.py` — SQLite Session Storage
**Role:** Persists analysis sessions and PSC catalog.

**Tables:**
- `sessions` — analysis results, metadata, JSON data blob
- `psc_catalog` — reusable PSCs (name UNIQUE, rows JSON, created_at)

**Key methods:**
- `create(title, spec_filename, psc_sources, history_filename, data)` → session ID
- `get(sid)`, `list()`, `delete(sid)`
- `psc_catalog_add(name, rows)`, `psc_catalog_list()`, `psc_catalog_get()`, `psc_catalog_delete()`

### 6. `core/normalize.py` — Text & Number Normalization
**Role:** Normalizes product names and parses numbers.

**Key functions:**
- `num(s)` — parses Russian number format: `"1 234,56"` → 1234.56, handles comma and period as decimal
- `norm_name_tokens(name)` — extracts searchable tokens, removes units
- `norm_code(code)` — normalizes article codes
- `uc(s)` — Unicode case folding

### 7. `core/parser.py` — Product Name Parser
**Role:** Parses product names to extract codes and tokens for matching.

**Output format:**
```python
{'main_code': str, 'mod_suffix': str, 'tokens': set, 'raw': str}
```

### 8. `core/history_search.py` — 1C History Search
**Role:** Finds minimum prices from 1C purchase history.

**Key function:**
- `find_mins_for_spec(spec_name, history_records)` → `(mins_by_year, name_1c)`

Searches by normalized token overlap. Returns best match name and min prices per year with counterparty info.

**History record format:**
```python
{'name': str, 'norm': str, 'unit': str, 'price': float, 'counterparty': str, 'year': int, 'date': str}
```

### 9. `templates/index.html` — Frontend UI
**Role:** Single-page application with tab navigation.

**Tabs:**
- **"Загрузить PDF"** — drag-and-drop file upload, auto-detect spec vs PSC
- **"Ручная сверка"** — manual input tables for spec and PSC rows, PSC catalog dropdown
- **"История сверок"** — list of saved sessions

### 10. `static/app.js` — Frontend Logic
**Role:** Client-side JavaScript for UI interactions and API calls.

**Key features:**
- Drag-and-drop file handling with auto-detection (spec vs PSC by content keywords)
- Dynamic tables for manual input with auto-numbering
- Focus-safe rendering (uses `data-id` to prevent focus loss during typing)
- PSC catalog load/save/delete
- Session list rendering
- Export button handler

### 11. `static/app.css` — Styling
**Role:** CSS styles for all UI components, status colors.

### 12. `data/default_history.xlsx` — 1C Minimum Price History
**Role:** Default historical purchase data. Two formats supported:
- Hierarchical: counterparty row → year row → product rows
- Flat: year in column 11, counterparty in column 7/10

---

## Data Flow

### Full Analysis Flow
```
1. User uploads Spec PDF + PSC PDF (+ optional History xlsx)
   ↓
2. app.py saves files, calls parse_spec() + parse_psc()
   ↓
3. extractors.py returns list of rows for each document
   ↓
4. app.py calls match_spec_to_psc(spec_rows, psc_rows)
   ↓
5. matcher.py returns per-position match results
   ↓
6. app.py calls merge_psc_results() if multiple PSCs
   ↓
7. app.py calls find_mins_for_spec() for each position against history
   ↓
8. Session data saved to SQLite via storage.py
   ↓
9. User clicks Export → export_report() creates Excel
   ↓
10. Excel downloaded with 3 sheets
```

### Manual Analysis Flow
```
1. User enters spec rows (and optionally PSC rows) in manual tables
   ↓
2. Clicks "Выполнить сверку"
   ↓
3. Frontend sends JSON to /api/manual-analyze
   ↓
4. If no PSC provided: all positions get "Нет в ПСЦ" + history prices only
   ↓
5. Results rendered, can be exported to Excel
```

---

## Current State & Known Issues

### Working Features
- PDF parsing for text-based and scanned documents (via OCR)
- Multi-strategy spec parsing (2-col, 4-col, single-value, split qty+price)
- Fuzzy matching with 3 levels + "Нужна ручная проверка" status
- PSC catalog with duplicate prevention
- Manual input mode without PSC (history-only)
- Excel export with counterparty+price pairs per year
- Session persistence in SQLite

### Known Limitations
1. **OCR dependency:** Requires `poppler` (pdftoppm) and `tesseract` installed on Windows PATH
2. **Encoding issues:** Some PDF filenames with Russian characters cause save errors (fixed with sanitization)
3. **Template deprecated:** `data/template.xlsx` exists but is not used; `_export_plain()` generates everything
4. **Qty parsing edge cases:** `1 351 639,34` vs `qty=1, price=351639.34` — split strategy handles this but needs careful regex tuning
5. **Sum calculation:** Excel uses pre-computed numbers, not formulas (openpyxl limitation)

### File Locations
```
spec_app/
├── app.py                    # Flask app
├── core/
│   ├── extractors.py         # PDF parsing
│   ├── matcher.py            # Matching algorithm
│   ├── exporter.py           # Excel export
│   ├── storage.py            # SQLite DB
│   ├── normalize.py          # Text/number normalization
│   ├── parser.py             # Product name parser
│   └── history_search.py     # 1C history search
├── templates/
│   └── index.html            # Main UI
├── static/
│   ├── app.js                # Frontend logic
│   └── app.css               # Styles
├── data/
│   ├── default_history.xlsx  # 1C price history
│   └── template.xlsx         # Deprecated Excel template
├── user_data/                # Runtime data (created automatically)
│   ├── uploads/              # Uploaded PDFs
│   ├── reports/              # Generated Excel files
│   └── spec_app.db           # SQLite database
└── Пример/                   # Example files for testing
```

---

## How to Run

```bash
# Activate virtual environment
venv\Scripts\activate

# Install deps
pip install -r requirements.txt

# Run Flask
python app.py
# Opens http://127.0.0.1:5000/ in browser automatically
```

**Required external tools for OCR:**
- Poppler (pdftoppm): https://github.com/oschwartz10612/poppler-windows/releases/
- Tesseract OCR: https://github.com/UB-Mannheim/tesseract/wiki

---

## API Endpoints Summary

| Endpoint | Method | Description |
|----------|--------|-------------|
| `/` | GET | Main UI page |
| `/api/analyze` | POST | Upload spec+psc PDFs, run analysis |
| `/api/manual-analyze` | POST | JSON spec (+optional psc), run analysis |
| `/api/sessions` | GET | List all sessions |
| `/api/sessions/<id>` | GET | Get session data |
| `/api/sessions/<id>/export` | GET | Export session to Excel |
| `/api/psc-catalog` | GET/POST | List / save PSC to catalog |
| `/api/psc-catalog/<id>` | GET/DELETE | Get / delete PSC |
| `/api/psc-catalog/upload` | POST | Upload PDF, parse, save to catalog |

---

## Data Formats

### Spec Row (internal)
```python
{'pos': int, 'name': str, 'unit': str, 'qty': float, 'price': float, 'amount': float, 'price_no_vat': float|None}
```

### PSC Row (internal)
```python
{'pos': int, 'name': str, 'unit': str, 'price': float}
```

### Match Result (internal)
```python
{'pos': int, 'spec_name': str, 'unit': str, 'qty': float, 'spec_price': float, 'amount': float,
 'psc_name': str|None, 'psc_price': float|None, 'psc_pos': int|None,
 'status': str, 'reason': str, 'diff': float|None, 'parsed': dict}
```

### Session Data (stored in SQLite)
```python
{'id': int, 'title': str, 'spec_filename': str, 'psc_sources': [str],
 'history_filename': str|None, 'results': [Match Result], 'history_info': [History Info],
 'created_at': str}
```

---

*Document version: 2026-04-27*  
*For next agent: read `core/extractors.py` carefully before changing parsing logic — it has multiple interdependent strategies.*

# SAP MM Procurement & Inventory Co-Pilot

An AI-assisted **SAP Materials Management (MM)** co-pilot built with Python, SQLite, Google Gemini (`google-genai` tool calling), and Streamlit with Human-in-the-Loop governance.

It demonstrates two high-impact procurement workflows inside a single two-tab web application:
1. **Invoice 3-Way Match Auditor** — catches quantity/price mismatches and damaged deliveries before vendor payment.
2. **Inventory Shortage Co-Pilot** — identifies stockout risks before production stops and drafts formal supplier expedite emails.

---

## Business Problem

Manufacturing procurement and accounts payable teams routinely lose money and line uptime to two manual bottlenecks:

- **Over-billing on partial or damaged deliveries (SAP MM Invoice Verification):** Manually cross-checking Purchase Orders (`PO`), Goods Receipts (`GR`), and incoming Vendor Invoices (`IR`) across ERP screens leads to missed shortages (e.g., billing 50 bearings when only 45 passed inspection), resulting in overpayments and costly recovery cycles.
- **Preventable stockouts on critical plant spares (MRP & Expediting):** Planners need to compare current stock against daily consumption, reorder points, supplier lead times, and open POs continuously. Delayed escalations on critical items (e.g., a CNC spindle shaft with 4 days of cover and a 21-day lead time and no open PO) trigger unplanned downtime.

---

## System Architecture

```text
+-------------------------------------------------------------------+
|                   Streamlit Two-Tab Web UI (app.py)               |
|  Tab 1: Invoice 3-Way Match    |  Tab 2: Inventory Shortage       |
|  - ERP PO/GR viewer            |  - Live inventory & risk status  |
|  - Editable invoice input      |  - Audit scope selector          |
|  - HITL: Approve / Block       |  - HITL: Approve & Log Expedite  |
+---------------+----------------+----------------+-----------------+
                |                                 |
                v                                 v
+-------------------------------+ +---------------------------------+
|  invoice_agent.py             | |  inventory_agent.py             |
|  Model: gemini-3.5-flash-lite | |  Model: gemini-3.5-flash-lite   |
|  Tools:                       | |  Tools:                         |
|  - get_purchase_order(po)     | |  - get_inventory_status(mat)    |
|  - get_goods_receipt(po)      | |  - get_open_purchase_orders(m)  |
+---------------+---------------+ +---------------+-----------------+
                |                                 |
                +----------------+----------------+
                                 |
                                 v
+-------------------------------------------------------------------+
|                     SQLite Database (factory.db)                  |
|  - purchase_orders  (seeded PO_1001, PO_1002)                     |
|  - goods_receipts   (seeded GR_5001 partial, GR_5002 accepted)    |
|  - audit_logs       (Human-in-the-Loop payment decisions)         |
|  - inventory        (seeded Bearing_6205, Valve, Spindle Shaft)   |
|  - expedite_logs    (Human-in-the-Loop expedite alerts)           |
+-------------------------------------------------------------------+
```

### Key Technical Highlights
- **Deterministic Tool Calling:** Agents do not hallucinate ERP data—they query `factory.db` via parameterized SQLite Python functions registered as tools in `google-genai`.
- **Human-in-the-Loop Audit Trail:** Final payment approvals, payment blocks, and expedite alerts require explicit reviewer confirmation and are timestamped into `audit_logs` and `expedite_logs`.
- **Cloud-Safe Bootstrapping:** On startup, `app.py` automatically initializes `factory.db` via `setup_db.py` if it does not exist, and resolves `GEMINI_API_KEY` from `.env`/environment variables with fallback to `st.secrets["GEMINI_API_KEY"]`.

---

## Project Structure

| File | Purpose |
| --- | --- |
| `app.py` | Two-tab Streamlit dashboard with Human-in-the-Loop controls |
| `invoice_agent.py` | SAP MM 3-Way Match tool-calling agent (`gemini-3.5-flash-lite`) |
| `inventory_agent.py` | Inventory Shortage & Expedite Email drafting agent (`gemini-3.5-flash-lite`) |
| `setup_db.py` | Idempotent SQLite schema creation and demo data seeding |
| `factory.db` | Pre-seeded SQLite database representing plant ERP tables |
| `requirements.txt` | Python dependencies (`streamlit`, `pandas`, `google-genai`, `python-dotenv`) |
| `.gitignore` | Excludes `.env`, `venv/`, and `__pycache__/` while allowing `factory.db` |

---

## Local Setup & Run Instructions

### 1. Create and activate a virtual environment
```powershell
python -m venv venv
.\venv\Scripts\Activate.ps1
```

### 2. Install dependencies
```powershell
pip install -r requirements.txt
```

### 3. Configure your Gemini API key
Create a `.env` file in the project root (excluded from Git via `.gitignore`):
```text
GEMINI_API_KEY=your_gemini_api_key_here
```

### 4. Initialize the SQLite database
```powershell
python setup_db.py
```

### 5. Launch the Streamlit web app
```powershell
streamlit run app.py
```

### Optional: Run agents directly from the CLI
```powershell
python invoice_agent.py
python inventory_agent.py
```

---

## Streamlit Community Cloud Deployment

1. Push this repository to GitHub (ensure `.env` is **not** committed; `factory.db` may be included or auto-created on first boot).
2. On [Streamlit Community Cloud](https://share.streamlit.io/), deploy the repository with:
   - **Main file path:** `app.py`
3. Open **App Settings → Secrets** and add:
   ```toml
   GEMINI_API_KEY = "your_gemini_api_key_here"
   ```
4. On a fresh container, `app.py` automatically creates and seeds `factory.db` if missing and loads `GEMINI_API_KEY` from `st.secrets`.

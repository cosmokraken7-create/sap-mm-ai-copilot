import os
from pathlib import Path
import sqlite3
import sys

from dotenv import load_dotenv
from google import genai
from google.genai import types

BASE_DIR = Path(__file__).resolve().parent
DB_PATH = BASE_DIR / "factory.db"
ENV_PATH = BASE_DIR / ".env"

SYSTEM_INSTRUCTION = """You are an SAP MM 3-Way Match Auditor.
For every incoming vendor invoice you audit:
1. Always call both `get_purchase_order` and `get_goods_receipt` for the referenced PO number before deciding.
2. Perform a strict 3-way match comparing:
   - Purchase Order (PO): ordered quantity, unit price, vendor, material, PO total
   - Goods Receipt (GR): received quantity, delivery/inspection status, total received quantity
   - Incoming Invoice (IR): billed quantity, unit price, invoice total
3. Explicitly calculate any quantity variance (billed qty vs. PO qty vs. GR qty), unit price variance, and monetary variance in INR.
4. Issue a clear audit decision:
   - **Approve for Payment** only when PO, GR, and Invoice match on quantity, price, and acceptable receipt status.
   - **Payment Block** if there is any shortage, damaged/rejected goods, quantity mismatch, or price variance. State the exact reason, financial exposure in INR, and recommended next steps (e.g., request credit memo or replacement delivery, adjust invoice to GR quantity)."""


def get_purchase_order(po_number: str) -> dict:
    """Retrieve purchase order details from factory.db by PO number.

    Args:
        po_number: The purchase order number (e.g., 'PO_1001').

    Returns:
        A dictionary containing vendor, material, po_qty, and unit_price,
        or an error message if the PO is not found.
    """
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    try:
        row = conn.execute(
            """
            SELECT po_number, vendor, material, po_qty, unit_price
            FROM purchase_orders
            WHERE po_number = ?
            """,
            (po_number,),
        ).fetchone()
        if row is None:
            return {"error": f"Purchase order '{po_number}' not found."}
        return dict(row)
    finally:
        conn.close()


def get_goods_receipt(po_number: str) -> dict:
    """Retrieve goods receipt records from factory.db for a given PO number.

    Args:
        po_number: The purchase order number (e.g., 'PO_1001').

    Returns:
        A dictionary containing matching goods receipt records and total_gr_qty,
        or an error message if no receipts are found.
    """
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    try:
        rows = conn.execute(
            """
            SELECT gr_number, po_number, gr_qty, status
            FROM goods_receipts
            WHERE po_number = ?
            """,
            (po_number,),
        ).fetchall()
        if not rows:
            return {"error": f"No goods receipt found for PO '{po_number}'."}
        receipts = [dict(row) for row in rows]
        total_gr_qty = sum(item["gr_qty"] for item in receipts)
        return {
            "po_number": po_number,
            "goods_receipts": receipts,
            "total_gr_qty": total_gr_qty,
        }
    finally:
        conn.close()


DEFAULT_INVOICE_TEXT = (
    "Reference PO Number: PO_1001\n"
    "Vendor: SKF Bearings India\n"
    "Material: Bearing_6205\n"
    "Billed Quantity: 50 units\n"
    "Billed Unit Price: INR 420.00\n"
    "Total Invoice Amount: INR 21,000.00"
)


def _resolve_api_key() -> str:
    """Resolve GEMINI_API_KEY from environment/.env, falling back to Streamlit secrets."""
    load_dotenv(ENV_PATH)
    api_key = os.getenv("GEMINI_API_KEY")
    if not api_key:
        try:
            import streamlit as st

            api_key = st.secrets.get("GEMINI_API_KEY")
        except Exception:
            api_key = None
    if not api_key:
        raise RuntimeError(
            f"GEMINI_API_KEY is not set. Add it to {ENV_PATH} or Streamlit secrets."
        )
    return str(api_key)


def run_audit(invoice_text: str) -> str:
    """Run an SAP MM 3-way match audit on the provided invoice text."""
    api_key = _resolve_api_key()
    client = genai.Client(api_key=api_key)

    prompt = (
        "Audit the following incoming vendor invoice using a 3-way match:\n\n"
        f"{invoice_text.strip()}\n\n"
        "Verify against the Purchase Order and Goods Receipt records, explain any "
        "discrepancies, and state your audit decision."
    )

    chat = client.chats.create(
        model="gemini-3.5-flash-lite",
        config=types.GenerateContentConfig(
            system_instruction=SYSTEM_INSTRUCTION,
            tools=[get_purchase_order, get_goods_receipt],
            temperature=0.0,
        ),
    )
    response = chat.send_message(prompt)
    return response.text or ""


def main() -> None:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")

    print(run_audit(DEFAULT_INVOICE_TEXT))


if __name__ == "__main__":
    main()

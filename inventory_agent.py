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

SYSTEM_INSTRUCTION = """You are an SAP MM Inventory Shortage & MRP Co-Pilot.
For every inventory audit request:
1. Always call both `get_inventory_status` and `get_open_purchase_orders` before making recommendations.
2. For each evaluated material:
   - Show current stock, reorder point, daily consumption, lead time (days), and exact Days of Stock Remaining (`current_stock / daily_consumption`).
   - Compare Days of Stock Remaining against `lead_time_days` and compare `current_stock` against `reorder_point`.
   - Cross-check open Purchase Orders (PO number, vendor, open quantity, goods receipt status). Explicitly flag when NO open PO exists.
   - Classify the material:
     - **Critical (Stockout Risk)** when `current_stock <= reorder_point` and `days_of_stock_remaining < lead_time_days`.
     - **Watch** when `current_stock <= reorder_point` but stock still covers lead time.
     - **Healthy** when `current_stock > reorder_point`.
3. For every material with a stockout risk, draft a **formal supplier expedite email** containing:
   - **To:** Supplier name (or Internal Purchasing Escalation if no open PO exists)
   - **Subject:** Clear urgent expedite subject referencing the material and PO (if any)
   - **Body:** Current stock level, days of cover remaining vs. supplier lead time, open PO / shortage details, urgent requested delivery or emergency PO action, and a polite professional closing."""


def get_inventory_status(material: str = "") -> dict:
    """Retrieve inventory records from factory.db and calculate days of stock remaining.

    Args:
        material: Optional material code (e.g., 'Bearing_6205'). Leave empty to return all materials.

    Returns:
        A dictionary containing a list of inventory items with calculated
        days_of_stock_remaining, below_reorder_point, and stockout_risk flags,
        or an error message if a requested material is not found.
    """
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    try:
        if material.strip():
            rows = conn.execute(
                """
                SELECT material, description, current_stock, reorder_point,
                       daily_consumption, lead_time_days
                FROM inventory
                WHERE material = ?
                ORDER BY material
                """,
                (material.strip(),),
            ).fetchall()
            if not rows:
                return {"error": f"Material '{material}' not found in inventory."}
        else:
            rows = conn.execute(
                """
                SELECT material, description, current_stock, reorder_point,
                       daily_consumption, lead_time_days
                FROM inventory
                ORDER BY material
                """
            ).fetchall()

        items = []
        for row in rows:
            item = dict(row)
            daily = item["daily_consumption"]
            days_remaining = round(item["current_stock"] / daily, 2) if daily and daily > 0 else None
            below_rop = item["current_stock"] <= item["reorder_point"]
            stockout_risk = bool(
                below_rop and days_remaining is not None and days_remaining < item["lead_time_days"]
            )
            item["days_of_stock_remaining"] = days_remaining
            item["below_reorder_point"] = below_rop
            item["stockout_risk"] = stockout_risk
            items.append(item)

        return {"items": items}
    finally:
        conn.close()


def get_open_purchase_orders(material: str = "") -> dict:
    """Retrieve purchase orders and aggregated goods receipt status from factory.db.

    Args:
        material: Optional material code (e.g., 'Bearing_6205'). Leave empty to return all POs.

    Returns:
        A dictionary containing matching purchase order records with gr_qty,
        open_qty, and gr_status.
    """
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    try:
        base_query = """
            SELECT
                po.po_number,
                po.vendor,
                po.material,
                po.po_qty,
                po.unit_price,
                COALESCE(SUM(gr.gr_qty), 0) AS gr_qty,
                (po.po_qty - COALESCE(SUM(gr.gr_qty), 0)) AS open_qty,
                COALESCE(GROUP_CONCAT(gr.status, '; '), 'No Goods Receipt') AS gr_status
            FROM purchase_orders po
            LEFT JOIN goods_receipts gr ON po.po_number = gr.po_number
        """
        if material.strip():
            rows = conn.execute(
                base_query
                + """
                WHERE po.material = ?
                GROUP BY po.po_number, po.vendor, po.material, po.po_qty, po.unit_price
                ORDER BY po.po_number
                """,
                (material.strip(),),
            ).fetchall()
        else:
            rows = conn.execute(
                base_query
                + """
                GROUP BY po.po_number, po.vendor, po.material, po.po_qty, po.unit_price
                ORDER BY po.po_number
                """
            ).fetchall()

        if not rows:
            return {
                "purchase_orders": [],
                "note": (
                    f"No open purchase orders found for material '{material}'."
                    if material.strip()
                    else "No open purchase orders found."
                ),
            }

        return {"purchase_orders": [dict(row) for row in rows]}
    finally:
        conn.close()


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


def run_shortage_audit(material: str | None = None) -> str:
    """Run an SAP MM Inventory Shortage & MRP audit using gemini-3.5-flash-lite."""
    api_key = _resolve_api_key()
    client = genai.Client(api_key=api_key)

    target = material.strip() if material else ""
    if not target or target.lower() == "all materials":
        prompt = (
            "Run a complete inventory shortage audit across all materials in the plant. "
            "Calculate days of stock remaining, compare against reorder points, lead times, "
            "and open purchase orders, classify each material's risk status, and draft formal "
            "supplier expedite emails (or internal purchasing escalation emails if no open PO exists) "
            "for every material with a stockout risk."
        )
    else:
        prompt = (
            f"Run an inventory shortage audit for material '{target}'. "
            "Calculate days of stock remaining, compare against its reorder point, lead time, "
            "and open purchase orders, classify its risk status, and draft a formal supplier "
            "expedite email (or internal purchasing escalation email if no open PO exists) "
            "if a stockout risk exists."
        )

    chat = client.chats.create(
        model="gemini-3.5-flash-lite",
        config=types.GenerateContentConfig(
            system_instruction=SYSTEM_INSTRUCTION,
            tools=[get_inventory_status, get_open_purchase_orders],
            temperature=0.0,
        ),
    )
    response = chat.send_message(prompt)
    return response.text or ""


def main() -> None:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")

    print(run_shortage_audit())


if __name__ == "__main__":
    main()

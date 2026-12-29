from datetime import datetime
import os
import re
import sqlite3

from dotenv import load_dotenv
import pandas as pd
import streamlit as st

from inventory_agent import run_shortage_audit
from invoice_agent import DB_PATH, DEFAULT_INVOICE_TEXT, ENV_PATH, run_audit
from setup_db import setup_database


def configure_api_key() -> str | None:
    """Load GEMINI_API_KEY from .env/env vars with Streamlit Cloud secrets fallback."""
    load_dotenv(ENV_PATH)
    api_key = os.getenv("GEMINI_API_KEY")
    if not api_key:
        try:
            secret_key = st.secrets.get("GEMINI_API_KEY")
            if secret_key:
                api_key = str(secret_key)
                os.environ["GEMINI_API_KEY"] = api_key
        except Exception:
            api_key = None
    return api_key


def ensure_db_ready() -> None:
    if not DB_PATH.exists():
        setup_database()
        return

    conn = sqlite3.connect(DB_PATH)
    try:
        tables = {
            row[0]
            for row in conn.execute(
                "SELECT name FROM sqlite_master WHERE type = 'table'"
            ).fetchall()
        }
        if not {"purchase_orders", "goods_receipts", "inventory"}.issubset(tables):
            conn.close()
            setup_database()
            return

        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS audit_logs (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                po_number TEXT,
                billed_qty INTEGER,
                agent_recommendation TEXT,
                human_decision TEXT,
                timestamp TEXT
            )
            """
        )
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS expedite_logs (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                material TEXT,
                days_cover REAL,
                human_decision TEXT,
                timestamp TEXT
            )
            """
        )
        conn.commit()
    finally:
        try:
            conn.close()
        except sqlite3.Error:
            pass


def load_table(query: str) -> pd.DataFrame:
    conn = sqlite3.connect(DB_PATH)
    try:
        return pd.read_sql_query(query, conn)
    finally:
        conn.close()


def extract_po_number(invoice_text: str) -> str:
    match = re.search(r"\b(PO[_-]?\d+)\b", invoice_text, flags=re.IGNORECASE)
    return match.group(1).upper() if match else "UNKNOWN"


def extract_billed_qty(invoice_text: str) -> int:
    match = re.search(
        r"(?:billed\s+)?(?:quantity|qty)\s*[:=-]\s*(\d+)",
        invoice_text,
        flags=re.IGNORECASE,
    )
    if match:
        return int(match.group(1))
    fallback = re.search(r"\b(\d+)\s*units?\b", invoice_text, flags=re.IGNORECASE)
    return int(fallback.group(1)) if fallback else 0


def extract_recommendation(report_text: str) -> str:
    match = re.search(
        r"(?:audit\s+(?:status|decision)|recommendation)\s*[:*-]*\s*(?:\*\*)?\s*"
        r"(payment\s+block|approve(?:\s+for)?\s+payment)",
        report_text,
        flags=re.IGNORECASE,
    )
    if match:
        value = match.group(1).lower()
        return "Payment Block" if "block" in value else "Approve for Payment"

    lowered = report_text.lower()
    if "payment block" in lowered:
        return "Payment Block"
    if "approve for payment" in lowered or "approved for payment" in lowered:
        return "Approve for Payment"
    return "Review Required"


def log_audit_decision(
    po_number: str,
    billed_qty: int,
    agent_recommendation: str,
    human_decision: str,
) -> None:
    timestamp = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    conn = sqlite3.connect(DB_PATH)
    try:
        conn.execute(
            """
            INSERT INTO audit_logs (
                po_number,
                billed_qty,
                agent_recommendation,
                human_decision,
                timestamp
            )
            VALUES (?, ?, ?, ?, ?)
            """,
            (po_number, billed_qty, agent_recommendation, human_decision, timestamp),
        )
        conn.commit()
    finally:
        conn.close()


def log_expedite_decision(
    material: str,
    days_cover: float,
    human_decision: str,
) -> None:
    timestamp = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    conn = sqlite3.connect(DB_PATH)
    try:
        conn.execute(
            """
            INSERT INTO expedite_logs (
                material,
                days_cover,
                human_decision,
                timestamp
            )
            VALUES (?, ?, ?, ?)
            """,
            (material, days_cover, human_decision, timestamp),
        )
        conn.commit()
    finally:
        conn.close()


def enrich_inventory_df(inv_df: pd.DataFrame) -> pd.DataFrame:
    df = inv_df.copy()
    df["days_cover"] = df.apply(
        lambda row: round(row["current_stock"] / row["daily_consumption"], 1)
        if row["daily_consumption"] > 0
        else 0.0,
        axis=1,
    )

    def classify(row: pd.Series) -> str:
        if row["current_stock"] <= row["reorder_point"] and row["days_cover"] < row["lead_time_days"]:
            return "Critical"
        if row["current_stock"] <= row["reorder_point"]:
            return "Watch"
        return "Healthy"

    df["risk_status"] = df.apply(classify, axis=1)
    return df


def render_invoice_tab() -> None:
    st.subheader("SAP ERP Records")
    po_col, gr_col = st.columns(2)
    with po_col:
        st.markdown("**Purchase Orders (`purchase_orders`)**")
        po_df = load_table("SELECT * FROM purchase_orders ORDER BY po_number")
        st.dataframe(po_df, width="stretch", hide_index=True)

    with gr_col:
        st.markdown("**Goods Receipts (`goods_receipts`)**")
        gr_df = load_table("SELECT * FROM goods_receipts ORDER BY gr_number")
        st.dataframe(gr_df, width="stretch", hide_index=True)

    st.divider()

    st.subheader("Incoming Invoice Audit")
    invoice_text = st.text_area(
        "Incoming Vendor Invoice Details",
        value=DEFAULT_INVOICE_TEXT,
        height=180,
        key="invoice_text_area",
        help="Edit quantities, unit prices, or switch PO_1001 to PO_1002 to test another invoice.",
    )

    if st.button("Run 3-Way Match Audit", type="primary", key="run_invoice_audit"):
        if not invoice_text.strip():
            st.warning("Please enter incoming invoice details before running the audit.")
        else:
            try:
                with st.spinner("Running 3-Way Match Audit with gemini-3.5-flash-lite..."):
                    report = run_audit(invoice_text)
                st.session_state["last_audit"] = {
                    "po_number": extract_po_number(invoice_text),
                    "billed_qty": extract_billed_qty(invoice_text),
                    "agent_recommendation": extract_recommendation(report),
                    "report": report,
                }
                st.session_state.pop("last_saved_notice", None)
            except Exception as exc:
                st.error(f"Audit failed: {exc}")

    audit = st.session_state.get("last_audit")
    if audit:
        st.divider()
        report_col, hitl_col = st.columns([2, 1])

        with report_col:
            st.subheader("Agent Audit Decision")
            rec = audit["agent_recommendation"]
            if rec == "Payment Block":
                st.error(f"Agent Recommendation: **{rec}**")
            elif rec == "Approve for Payment":
                st.success(f"Agent Recommendation: **{rec}**")
            else:
                st.info(f"Agent Recommendation: **{rec}**")
            st.markdown(audit["report"])

        with hitl_col:
            st.subheader("Human-in-the-Loop Decision")
            st.metric("PO Number", audit["po_number"])
            st.metric("Billed Quantity", audit["billed_qty"])
            st.markdown(f"**Agent Recommendation:** {audit['agent_recommendation']}")

            if st.button("Approve Payment", width="stretch", key="approve_payment_btn"):
                log_audit_decision(
                    audit["po_number"],
                    audit["billed_qty"],
                    audit["agent_recommendation"],
                    "Approve Payment",
                )
                st.session_state["last_saved_notice"] = (
                    f"Saved decision **Approve Payment** for {audit['po_number']}."
                )

            if st.button(
                "Confirm Payment Block",
                type="primary",
                width="stretch",
                key="confirm_block_btn",
            ):
                log_audit_decision(
                    audit["po_number"],
                    audit["billed_qty"],
                    audit["agent_recommendation"],
                    "Confirm Payment Block",
                )
                st.session_state["last_saved_notice"] = (
                    f"Saved decision **Confirm Payment Block** for {audit['po_number']}."
                )

            saved_notice = st.session_state.get("last_saved_notice")
            if saved_notice:
                st.success(saved_notice)

    st.divider()

    st.subheader("Audit Logs")
    logs_df = load_table(
        """
        SELECT id, po_number, billed_qty, agent_recommendation, human_decision, timestamp
        FROM audit_logs
        ORDER BY id DESC
        """
    )
    st.caption(f"{len(logs_df)} recorded decision(s)")
    st.dataframe(logs_df, width="stretch", hide_index=True)


def render_inventory_tab() -> None:
    st.subheader("Live Plant Inventory (`inventory`)")
    raw_inv_df = load_table("SELECT * FROM inventory ORDER BY material")
    inv_df = enrich_inventory_df(raw_inv_df)
    st.dataframe(inv_df, width="stretch", hide_index=True)

    st.divider()

    st.subheader("Shortage Risk Audit & Expedite Drafting")
    material_options = ["All Materials"] + inv_df["material"].tolist()
    selected_scope = st.selectbox(
        "Audit Scope",
        options=material_options,
        key="shortage_scope_select",
        help="Audit all plant materials or focus on a specific material.",
    )

    if st.button("Run Shortage Co-Pilot Audit", type="primary", key="run_shortage_audit"):
        try:
            with st.spinner("Running Inventory Shortage Audit with gemini-3.5-flash-lite..."):
                scope_arg = None if selected_scope == "All Materials" else selected_scope
                report = run_shortage_audit(scope_arg)
            st.session_state["last_shortage_audit"] = {
                "scope": selected_scope,
                "report": report,
            }
            st.session_state.pop("last_expedite_notice", None)
        except Exception as exc:
            st.error(f"Shortage audit failed: {exc}")

    shortage_audit = st.session_state.get("last_shortage_audit")
    if shortage_audit:
        st.divider()
        report_col, hitl_col = st.columns([2, 1])

        with report_col:
            st.subheader("Agent Shortage Audit & Draft Expedite Email")
            st.markdown(shortage_audit["report"])

        with hitl_col:
            st.subheader("Human-in-the-Loop Expedite Action")
            scope = shortage_audit["scope"]
            if scope == "All Materials":
                sorted_mats = inv_df.sort_values("days_cover")["material"].tolist()
                selected_mat = st.selectbox(
                    "Material to Log",
                    options=sorted_mats,
                    index=0,
                    key="expedite_material_select",
                )
            else:
                selected_mat = scope

            row = inv_df.loc[inv_df["material"] == selected_mat].iloc[0]
            days_cover = float(row["days_cover"])
            st.metric("Material", selected_mat)
            st.metric("Days of Cover", f"{days_cover:.1f} days")
            st.markdown(f"**Risk Status:** {row['risk_status']}")

            if st.button(
                "Approve & Log Expedite Alert",
                type="primary",
                width="stretch",
                key="approve_expedite_btn",
            ):
                log_expedite_decision(
                    selected_mat,
                    days_cover,
                    "Approve & Log Expedite Alert",
                )
                st.session_state["last_expedite_notice"] = (
                    f"Logged expedite alert for **{selected_mat}** ({days_cover:.1f} days cover)."
                )

            expedite_notice = st.session_state.get("last_expedite_notice")
            if expedite_notice:
                st.success(expedite_notice)

    st.divider()

    st.subheader("Expedite Logs")
    exp_df = load_table(
        """
        SELECT id, material, days_cover, human_decision, timestamp
        FROM expedite_logs
        ORDER BY id DESC
        """
    )
    st.caption(f"{len(exp_df)} recorded expedite alert(s)")
    st.dataframe(exp_df, width="stretch", hide_index=True)


def main() -> None:
    st.set_page_config(
        page_title="SAP MM Co-Pilot",
        layout="wide",
    )
    configure_api_key()
    ensure_db_ready()

    st.title("SAP MM Procurement & Inventory Co-Pilot")
    st.caption(
        "AI-assisted SAP MM 3-Way Invoice Match & Inventory Shortage Co-Pilot "
        "with Human-in-the-Loop controls backed by SQLite."
    )

    tab1, tab2 = st.tabs(["1. Invoice 3-Way Match", "2. Inventory Shortage Co-Pilot"])
    with tab1:
        render_invoice_tab()
    with tab2:
        render_inventory_tab()


if __name__ == "__main__":
    main()

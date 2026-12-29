from pathlib import Path
import sqlite3

DB_PATH = Path(__file__).resolve().parent / "factory.db"


def setup_database() -> None:
    conn = sqlite3.connect(DB_PATH)
    try:
        cursor = conn.cursor()

        cursor.execute(
            """
            CREATE TABLE IF NOT EXISTS purchase_orders (
                po_number TEXT PRIMARY KEY,
                vendor TEXT,
                material TEXT,
                po_qty INTEGER,
                unit_price REAL
            )
            """
        )

        cursor.execute(
            """
            CREATE TABLE IF NOT EXISTS goods_receipts (
                gr_number TEXT PRIMARY KEY,
                po_number TEXT,
                gr_qty INTEGER,
                status TEXT,
                FOREIGN KEY (po_number) REFERENCES purchase_orders(po_number)
            )
            """
        )

        cursor.execute(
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

        cursor.execute(
            """
            CREATE TABLE IF NOT EXISTS inventory (
                material TEXT PRIMARY KEY,
                description TEXT,
                current_stock INTEGER,
                reorder_point INTEGER,
                daily_consumption INTEGER,
                lead_time_days INTEGER
            )
            """
        )

        cursor.execute(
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

        purchase_orders = [
            ("PO_1001", "SKF Bearings India", "Bearing_6205", 50, 420.00),
            ("PO_1002", "Bosch Rexroth", "Hydraulic_Valve_4WE", 10, 8500.00),
        ]
        cursor.executemany(
            """
            INSERT OR REPLACE INTO purchase_orders (po_number, vendor, material, po_qty, unit_price)
            VALUES (?, ?, ?, ?, ?)
            """,
            purchase_orders,
        )

        goods_receipts = [
            ("GR_5001", "PO_1001", 45, "Partial Delivery - 5 damaged"),
            ("GR_5002", "PO_1002", 10, "Accepted"),
        ]
        cursor.executemany(
            """
            INSERT OR REPLACE INTO goods_receipts (gr_number, po_number, gr_qty, status)
            VALUES (?, ?, ?, ?)
            """,
            goods_receipts,
        )

        inventory_items = [
            ("Bearing_6205", "Deep Groove Ball Bearing", 18, 40, 4, 7),
            ("Hydraulic_Valve_4WE", "Directional Control Valve", 12, 8, 1, 14),
            ("CNC_Spindle_Shaft", "Hardened Alloy Spindle", 4, 10, 1, 21),
        ]
        cursor.executemany(
            """
            INSERT OR REPLACE INTO inventory (
                material, description, current_stock, reorder_point, daily_consumption, lead_time_days
            )
            VALUES (?, ?, ?, ?, ?, ?)
            """,
            inventory_items,
        )

        conn.commit()
        po_count = cursor.execute("SELECT COUNT(*) FROM purchase_orders").fetchone()[0]
        gr_count = cursor.execute("SELECT COUNT(*) FROM goods_receipts").fetchone()[0]
        log_count = cursor.execute("SELECT COUNT(*) FROM audit_logs").fetchone()[0]
        inv_count = cursor.execute("SELECT COUNT(*) FROM inventory").fetchone()[0]
        exp_count = cursor.execute("SELECT COUNT(*) FROM expedite_logs").fetchone()[0]
        print(f"Database initialized at: {DB_PATH}")
        print(f"Seeded purchase_orders: {po_count} rows")
        print(f"Seeded goods_receipts: {gr_count} rows")
        print(f"Audit logs table ready: {log_count} rows")
        print(f"Seeded inventory: {inv_count} rows")
        print(f"Expedite logs table ready: {exp_count} rows")
    finally:
        conn.close()


if __name__ == "__main__":
    setup_database()

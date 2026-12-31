"""Seed realistic demo records for IntelliVendor BCA presentation.

Safe to run multiple times: checks whether sample records already exist and
safely ensures the demo vendor portal user and sample admin notification exist.

Demo accounts:
  - Admin:  admin@intellivendor.local / Admin@123
  - Staff:  staff@intellivendor.local / Staff@123
  - Vendor: vendor@asteroffice.in     / Vendor@123
"""

from __future__ import annotations

from datetime import date, timedelta
from werkzeug.security import generate_password_hash

from db import execute, init_db, notify_admins, query_one


def ensure_vendor_demo_user() -> None:
    """Attach a demo Vendor Portal account to Aster Office Solutions (idempotent)."""
    aster = query_one("SELECT vendor_id, upi_id FROM vendors WHERE vendor_name = ?", ("Aster Office Solutions",))
    if aster:
        if not aster.get("upi_id"):
            execute("UPDATE vendors SET upi_id = ? WHERE vendor_id = ?", ("asteroffice@okicici", aster["vendor_id"]))
        if not query_one("SELECT user_id FROM users WHERE email = ?", ("vendor@asteroffice.in",)):
            execute(
                """INSERT INTO users (name, email, password_hash, role, vendor_id, is_active)
                   VALUES (?, ?, ?, 'vendor', ?, 1)""",
                ("Meera Nair (Aster)", "vendor@asteroffice.in", generate_password_hash("Vendor@123"), aster["vendor_id"]),
            )
            print("Added demo Vendor Portal login: vendor@asteroffice.in / Vendor@123")

    # Add realistic sample UPI IDs to existing vendors if blank
    upi_samples = {
        "BluePeak Electronics": "bluepeakelec@okaxis",
        "GreenRoute Logistics": "greenroute.ops@ybl",
        "Metro Packaging Co.": "metropack@okhdfcbank",
        "Vertex IT Hardware": "vertexit.pay@icici",
        "Sahyadri Raw Materials": "sahyadrirm@sbi",
        "Malabar Print & Paper": "malabarprint@okaxis",
        "Coastal Freight Express": "coastalfreight@ybl",
    }
    for vname, upi in upi_samples.items():
        execute("UPDATE vendors SET upi_id = ? WHERE vendor_name = ? AND (upi_id IS NULL OR upi_id = '')", (upi, vname))


def seed() -> None:
    init_db()

    # Demo Users (hashed passwords only)
    if not query_one("SELECT user_id FROM users WHERE email = ?", ("admin@intellivendor.local",)):
        execute(
            "INSERT INTO users (name, email, password_hash, role, is_active) VALUES (?, ?, ?, ?, 1)",
            ("Robin Roy (Admin)", "admin@intellivendor.local", generate_password_hash("Admin@123"), "admin"),
        )
    if not query_one("SELECT user_id FROM users WHERE email = ?", ("staff@intellivendor.local",)):
        execute(
            "INSERT INTO users (name, email, password_hash, role, is_active) VALUES (?, ?, ?, ?, 1)",
            ("Procurement Staff", "staff@intellivendor.local", generate_password_hash("Staff@123"), "staff"),
        )

    admin_user = query_one("SELECT user_id FROM users WHERE email = ?", ("admin@intellivendor.local",))
    admin_id = admin_user["user_id"] if admin_user else None

    if query_one("SELECT COUNT(*) AS cnt FROM vendors")["cnt"] > 0:
        ensure_vendor_demo_user()
        print("Database already seeded. Upgraded demo vendor login & UPI IDs.")
        return

    vendors_data = [
        ("Aster Office Solutions", "Meera Nair", "sales@asteroffice.in", "+91 98470 11204", "MG Road, Kochi, Kerala", "asteroffice@okicici", "Office Supplies", "Active"),
        ("BluePeak Electronics", "Arjun Menon", "orders@bluepeakelec.in", "+91 94460 22819", "Infopark Rd, Kakkanad", "bluepeakelec@okaxis", "Electronics", "Active"),
        ("GreenRoute Logistics", "Thomas George", "dispatch@greenroute.in", "+91 98950 33410", "NH Bye-Pass, Ernakulam", "greenroute.ops@ybl", "Logistics", "Under Review"),
        ("Metro Packaging Co.", "Anjali Krishnan", "billing@metropack.in", "+91 97450 44102", "Kalamassery Industrial Estate", "metropack@okhdfcbank", "Packaging", "Active"),
        ("Vertex IT Hardware", "Rahul Varma", "support@vertexit.in", "+91 94470 55983", "Technopark Phase 1, TVM", "vertexit.pay@icici", "IT Equipment", "Active"),
        ("Sahyadri Raw Materials", "Jose Mathew", "supply@sahyadrirm.in", "+91 98460 66211", "Kottayam Market Rd", "sahyadrirm@sbi", "Raw Materials", "Under Review"),
        ("Malabar Print & Paper", "Divya Suresh", "desk@malabarprint.in", "+91 99610 77345", "Thrissur Round South", "malabarprint@okaxis", "Office Supplies", "Active"),
        ("Coastal Freight Express", "Faisal Rahman", "ops@coastalfreight.in", "+91 97440 88512", "Willingdon Island, Kochi", "coastalfreight@ybl", "Logistics", "Active"),
    ]

    vendor_ids = {}
    for row in vendors_data:
        vid = execute(
            """INSERT INTO vendors (vendor_name, contact_person, email, phone, address, upi_id, category, status)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
            row,
        )
        vendor_ids[row[0]] = vid

    today = date.today()
    orders_plan = [
        ("Aster Office Solutions", 92, 10, "A4 Copier Paper Cartons", 80, 225, "Completed", 0, 0.99, "paid"),
        ("Aster Office Solutions", 54, 8, "Laser Toner Cartridges", 24, 1450, "Completed", 0, 0.98, "paid"),
        ("Aster Office Solutions", 18, 12, "Archival Filing Cabinets", 12, 2400, "Approved", None, None, "unpaid"),
        ("BluePeak Electronics", 86, 14, "Power Supply Units 500W", 45, 1850, "Completed", 0, 0.97, "paid"),
        ("BluePeak Electronics", 48, 12, "Industrial LED Panels", 60, 890, "Completed", 1, 0.95, "paid"),
        ("BluePeak Electronics", 21, 10, "Smart Sensor Modules", 30, 1320, "Completed", 0, 0.98, "partial"),
        ("GreenRoute Logistics", 95, 7, "Cold-Chain Freight Batch A", 40, 1400, "Completed", 6, 0.85, "paid"),
        ("GreenRoute Logistics", 60, 6, "Express Pallet Transport", 50, 1250, "Completed", 8, 0.82, "partial"),
        ("GreenRoute Logistics", 28, 7, "Regional Hub Distribution", 35, 1600, "Completed", 5, 0.86, "unpaid"),
        ("Metro Packaging Co.", 82, 10, "Corrugated Shipping Boxes", 300, 95, "Completed", 0, 0.98, "paid"),
        ("Metro Packaging Co.", 45, 9, "Protective Foam Inserts", 200, 110, "Completed", 0, 0.96, "paid"),
        ("Metro Packaging Co.", 16, 10, "Tamper-Proof Mailer Rolls", 150, 140, "Approved", None, None, "partial"),
        ("Vertex IT Hardware", 88, 15, "24-inch IPS Monitors", 16, 8600, "Completed", 0, 1.00, "paid"),
        ("Vertex IT Hardware", 50, 14, "Managed Gigabit Switches", 8, 9400, "Completed", 2, 0.96, "paid"),
        ("Vertex IT Hardware", 20, 12, "NVMe SSD Enterprise Drives", 20, 4200, "Completed", 0, 0.98, "partial"),
        ("Sahyadri Raw Materials", 90, 9, "Grade-B Polymer Granules", 180, 480, "Completed", 5, 0.84, "paid"),
        ("Sahyadri Raw Materials", 56, 8, "Aluminium Sheet Coils", 100, 920, "Completed", 7, 0.81, "unpaid"),
        ("Sahyadri Raw Materials", 25, 6, "Coated Steel Rods", 120, 650, "Completed", 4, 0.87, "unpaid"),
        ("Malabar Print & Paper", 74, 11, "Branded Invoice Books", 100, 260, "Completed", 0, 0.97, "paid"),
        ("Malabar Print & Paper", 39, 10, "Product Catalog Brochures", 500, 58, "Completed", 1, 0.95, "paid"),
        ("Malabar Print & Paper", 12, 9, "Packaging Sticker Sheets", 250, 74, "Pending", None, None, "unpaid"),
        ("Coastal Freight Express", 79, 10, "Container Drayage Lot 12", 25, 2900, "Completed", 2, 0.93, "paid"),
        ("Coastal Freight Express", 42, 8, "Port Clearance & Delivery", 20, 3400, "Completed", 0, 0.95, "partial"),
        ("Coastal Freight Express", 14, 7, "Coastal Parcel Dispatch", 30, 1800, "Approved", None, None, "unpaid"),
    ]

    methods = ["Bank Transfer (NEFT/RTGS)", "UPI", "Cheque", "Bank Transfer (NEFT/RTGS)"]
    pay_counter = 1

    for idx, (vname, ago, lead, item_name, qty, unit_price, po_status, delay, accept_ratio, pay_mode) in enumerate(orders_plan, start=1):
        order_dt = today - timedelta(days=ago)
        expected_dt = order_dt + timedelta(days=lead)
        total = round(qty * unit_price, 2)
        po_number = f"PO-{order_dt.year}-{idx:04d}"

        oid = execute(
            """INSERT INTO purchase_orders (po_number, vendor_id, created_by, order_date, expected_date, total_amount, status, notes)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
            (po_number, vendor_ids[vname], admin_id, order_dt.isoformat(), expected_dt.isoformat(), total, po_status, item_name),
        )
        execute(
            "INSERT INTO order_items (order_id, item_name, ordered_qty, unit_price) VALUES (?, ?, ?, ?)",
            (oid, item_name, qty, unit_price),
        )

        if delay is not None and accept_ratio is not None:
            actual_dt = expected_dt + timedelta(days=delay)
            received = qty if delay <= 4 else max(int(qty * 0.94), 1)
            accepted = max(int(round(received * accept_ratio)), 1)
            d_status = "On Time" if delay == 0 else "Delayed"
            remarks = "Delivered on schedule" if delay == 0 else f"Delayed by {delay} day(s); QA checked"
            execute(
                """INSERT INTO deliveries (order_id, delivery_date, ordered_qty, received_qty, accepted_qty, delay_days, delivery_status, remarks)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
                (oid, actual_dt.isoformat(), qty, received, accepted, delay, d_status, remarks),
            )

        voucher = f"PAY-{order_dt.year}-{pay_counter:04d}"
        pay_counter += 1
        method = methods[idx % len(methods)]
        if pay_mode == "paid":
            pay_dt = (expected_dt + timedelta(days=3)).isoformat()
            ref = f"UTR{order_dt.strftime('%Y%m')}{1000 + idx * 17}"
            execute(
                """INSERT INTO payments (voucher_no, order_id, amount, payment_date, payment_method, reference_no, status, notes)
                   VALUES (?, ?, ?, ?, ?, ?, 'Paid', ?)""",
                (voucher, oid, total, pay_dt, method, ref, "Full invoice settled"),
            )
        elif pay_mode == "partial":
            part_amt = round(total * 0.50, 2)
            pay_dt = (expected_dt + timedelta(days=2)).isoformat()
            ref = f"UTR{order_dt.strftime('%Y%m')}{2000 + idx * 13}"
            execute(
                """INSERT INTO payments (voucher_no, order_id, amount, payment_date, payment_method, reference_no, status, notes)
                   VALUES (?, ?, ?, ?, ?, ?, 'Partially Paid', ?)""",
                (voucher, oid, part_amt, pay_dt, method, ref, "50% advance / milestone payment"),
            )
        else:
            execute(
                """INSERT INTO payments (voucher_no, order_id, amount, payment_date, payment_method, reference_no, status, notes)
                   VALUES (?, ?, ?, NULL, 'Not Recorded', '', 'Unpaid', ?)""",
                (voucher, oid, total, "Awaiting settlement approval"),
            )

    execute(
        """INSERT INTO risk_reviews
           (vendor_id, order_id, input_late_rate, input_avg_delay, input_accept_rate,
            input_lead_days, input_order_value, input_category, risk_level, probability,
            model_version, review_status, reviewer_note, reviewed_by)
           VALUES (?, NULL, 1.0, 6.33, 0.843, 7, 56000, 'Logistics', 'High', 86.4,
                   'RF-v1.0', 'Escalated', 'Flagged for delivery SLA review with supplier operations.', ?)""",
        (vendor_ids["GreenRoute Logistics"], admin_id),
    )
    execute(
        """INSERT INTO risk_reviews
           (vendor_id, order_id, input_late_rate, input_avg_delay, input_accept_rate,
            input_lead_days, input_order_value, input_category, risk_level, probability,
            model_version, review_status, reviewer_note, reviewed_by)
           VALUES (?, NULL, 0.0, 0.0, 0.985, 10, 28800, 'Office Supplies', 'Low', 11.2,
                   'RF-v1.0', 'Acknowledged', 'Consistent on-time deliveries; no action needed.', ?)""",
        (vendor_ids["Aster Office Solutions"], admin_id),
    )

    ensure_vendor_demo_user()
    notify_admins(
        "Welcome to IntelliVendor",
        "Admin notifications are active. New vendor/user registrations and UPI payment submissions will appear here.",
        alert_type="info",
        link_url="/notifications",
    )
    print("Seeded 8 vendors, 24 POs, 20 deliveries, 24 payment vouchers, and 3 demo users.")


if __name__ == "__main__":
    seed()

"""IntelliVendor — AI-Powered Vendor Intelligence, Performance Analytics
& Risk Prediction Management System.
"""

from __future__ import annotations

import json
import os
from datetime import date
from functools import wraps
from typing import Any
from urllib.parse import urlencode

import joblib
import numpy as np
import pandas as pd
from flask import (
    Flask,
    Response,
    flash,
    jsonify,
    redirect,
    render_template,
    request,
    session,
    url_for,
)
from sklearn.cluster import KMeans
from sklearn.metrics import silhouette_score
from sklearn.preprocessing import StandardScaler
from werkzeug.security import check_password_hash, generate_password_hash

from db import (
    backend_label,
    execute,
    get_setting,
    init_db,
    load_env_file,
    notify_admins,
    query_all,
    query_one,
    set_setting,
)
from qr_util import qr_svg
from train_models import CATEGORIES, METRICS_PATH, MODEL_PATH, MODEL_VERSION, train_and_evaluate

load_env_file()

app = Flask(__name__)
app.config["SECRET_KEY"] = os.getenv("SECRET_KEY", "intellivendor-secret-key-change-me")

COMPANY_UPI_ID = os.getenv("COMPANY_UPI_ID", "intellivendor.pay@okaxis").strip()
COMPANY_UPI_NAME = os.getenv("COMPANY_UPI_NAME", "IntelliVendor Procurement").strip()

_rf_pipeline = None
_rf_metrics: dict[str, Any] | None = None


def format_inr(value: Any) -> str:
    """Format a number in Indian numbering style with Rupee symbol."""
    try:
        num = float(value or 0)
    except (TypeError, ValueError):
        return "₹0.00"
    neg = num < 0
    num = abs(num)
    whole, frac = f"{num:.2f}".split(".")
    if len(whole) > 3:
        last3 = whole[-3:]
        rest = whole[:-3]
        groups = []
        while len(rest) > 2:
            groups.insert(0, rest[-2:])
            rest = rest[:-2]
        if rest:
            groups.insert(0, rest)
        whole_fmt = ",".join(groups) + "," + last3
    else:
        whole_fmt = whole
    return f"{'-' if neg else ''}₹{whole_fmt}.{frac}"


def format_inr_short(value: Any) -> str:
    try:
        num = float(value or 0)
    except (TypeError, ValueError):
        return "₹0"
    if num >= 100000:
        return f"₹{num/100000:.2f}L"
    if num >= 1000:
        return f"₹{num/1000:.1f}k"
    return f"₹{num:.0f}"


app.jinja_env.filters["inr"] = format_inr
app.jinja_env.filters["inr_short"] = format_inr_short


@app.context_processor
def inject_globals():
    unread_count = 0
    recent_notifs: list[dict[str, Any]] = []
    pending_vendor_count = 0
    if session.get("uid") and session.get("role") == "admin":
        try:
            row = query_one(
                "SELECT COUNT(*) AS c FROM notifications WHERE user_id = ? AND is_read = 0",
                (session["uid"],),
            )
            unread_count = int(row["c"]) if row else 0
            recent_notifs = query_all(
                """
                SELECT * FROM notifications
                WHERE user_id = ?
                ORDER BY is_read ASC, notification_id DESC
                LIMIT 6
                """,
                (session["uid"],),
            )
            pv = query_one("SELECT COUNT(*) AS c FROM vendors WHERE status = 'Pending Approval'")
            pending_vendor_count = int(pv["c"]) if pv else 0
        except Exception:
            pass
    return {
        "db_backend": backend_label(),
        "categories": CATEGORIES,
        "current_year": date.today().year,
        "company_upi_id": COMPANY_UPI_ID,
        "company_upi_name": COMPANY_UPI_NAME,
        "unread_notifications": unread_count,
        "recent_notifications": recent_notifs,
        "pending_vendor_count": pending_vendor_count,
        "admin_setup_done": get_setting("admin_setup_completed", "0") == "1",
    }


def get_ml_assets():
    """Load Random Forest pipeline and evaluation metrics (auto-trains if missing)."""
    global _rf_pipeline, _rf_metrics
    if not MODEL_PATH.exists() or not METRICS_PATH.exists():
        _rf_metrics = train_and_evaluate(force_regen=True)
        _rf_pipeline = joblib.load(MODEL_PATH)
    elif _rf_pipeline is None or _rf_metrics is None:
        _rf_pipeline = joblib.load(MODEL_PATH)
        _rf_metrics = json.loads(METRICS_PATH.read_text(encoding="utf-8"))
    return _rf_pipeline, _rf_metrics


# ---------------------------------------------------------------------------
# Role-Based Access Control Decorators
# ---------------------------------------------------------------------------
def staff_or_admin_required(fn):
    @wraps(fn)
    def wrapper(*args, **kwargs):
        if not session.get("uid"):
            return redirect(url_for("login"))
        if session.get("role") == "vendor":
            flash("Vendor accounts are scoped to the Vendor Portal.", "info")
            return redirect(url_for("vendor_portal"))
        return fn(*args, **kwargs)

    return wrapper


def admin_required(fn):
    @wraps(fn)
    def wrapper(*args, **kwargs):
        if not session.get("uid"):
            return redirect(url_for("login"))
        if session.get("role") == "vendor":
            return redirect(url_for("vendor_portal"))
        if session.get("role") != "admin":
            flash("Administrator access is required for that action.", "warning")
            return redirect(url_for("dashboard"))
        return fn(*args, **kwargs)

    return wrapper


def vendor_required(fn):
    @wraps(fn)
    def wrapper(*args, **kwargs):
        if not session.get("uid"):
            return redirect(url_for("login"))
        if session.get("role") != "vendor":
            return redirect(url_for("dashboard"))
        return fn(*args, **kwargs)

    return wrapper


def compute_vendor_analytics() -> tuple[list[dict[str, Any]], float | None]:
    """Calculate live KPIs per vendor and apply K-Means clustering."""
    vendors = query_all(
        """
        SELECT v.*,
               COUNT(DISTINCT o.order_id) AS order_count
        FROM vendors v
        LEFT JOIN purchase_orders o ON o.vendor_id = v.vendor_id
        GROUP BY v.vendor_id
        ORDER BY v.vendor_name
        """
    )
    spend_rows = query_all(
        """
        SELECT vendor_id, COALESCE(SUM(total_amount), 0) AS total_spend
        FROM purchase_orders
        WHERE status != 'Cancelled'
        GROUP BY vendor_id
        """
    )
    spend_map = {r["vendor_id"]: float(r["total_spend"]) for r in spend_rows}

    del_rows = query_all(
        """
        SELECT o.vendor_id, d.delivery_date, d.ordered_qty, d.received_qty, d.accepted_qty, d.delay_days
        FROM deliveries d
        JOIN purchase_orders o ON o.order_id = d.order_id
        WHERE d.delivery_date IS NOT NULL
        """
    )
    by_vendor: dict[int, list[dict[str, Any]]] = {}
    for dr in del_rows:
        by_vendor.setdefault(dr["vendor_id"], []).append(dr)

    po_dates = query_all("SELECT vendor_id, order_date, expected_date FROM purchase_orders")
    lead_map: dict[int, list[int]] = {}
    for po in po_dates:
        try:
            od = date.fromisoformat(str(po["order_date"])[:10])
            ed = date.fromisoformat(str(po["expected_date"])[:10])
            lead_map.setdefault(po["vendor_id"], []).append(max(1, (ed - od).days))
        except Exception:
            continue

    rows: list[dict[str, Any]] = []
    clusterable_indices: list[int] = []
    feature_matrix: list[list[float]] = []

    for v in vendors:
        vid = v["vendor_id"]
        ds = by_vendor.get(vid, [])
        n_del = len(ds)
        total_ordered = sum(int(x["ordered_qty"] or 0) for x in ds)
        total_received = sum(int(x["received_qty"] or 0) for x in ds)
        total_accepted = sum(int(x["accepted_qty"] or 0) for x in ds)
        leads = lead_map.get(vid, [10])
        avg_lead = round(sum(leads) / len(leads), 1)

        if n_del > 0:
            on_time = sum(1 for x in ds if int(x["delay_days"] or 0) == 0)
            on_time_rate = round(100.0 * on_time / n_del, 1)
            late_rate = round(1.0 - (on_time / n_del), 3)
            avg_delay = round(sum(int(x["delay_days"] or 0) for x in ds) / n_del, 2)
            accept_rate = round(100.0 * total_accepted / max(total_received, 1), 1)
            delay_penalty = min(avg_delay * 5.5, 40.0)
            score = round(
                max(0.0, min(100.0, 0.55 * on_time_rate + 0.35 * accept_rate + 0.10 * max(0.0, 100.0 - delay_penalty))),
                1,
            )
            clusterable_indices.append(len(rows))
            feature_matrix.append([on_time_rate, accept_rate, avg_delay])
        else:
            on_time_rate = None
            late_rate = 0.25
            avg_delay = None
            accept_rate = None
            score = None

        rows.append(
            {
                "vendor_id": vid,
                "vendor_name": v["vendor_name"],
                "category": v["category"],
                "status": v["status"],
                "order_count": int(v["order_count"] or 0),
                "total_spend": spend_map.get(vid, 0.0),
                "deliveries": n_del,
                "total_ordered": total_ordered,
                "total_accepted": total_accepted,
                "on_time_rate": on_time_rate,
                "late_rate": late_rate,
                "avg_delay": avg_delay,
                "accept_rate": accept_rate,
                "avg_lead_days": avg_lead,
                "composite_score": score,
                "cluster": "Insufficient Data",
                "cluster_badge": "neutral",
            }
        )

    silhouette: float | None = None
    if len(feature_matrix) >= 3:
        k = 3 if len(feature_matrix) >= 5 else 2
        X = np.array(feature_matrix, dtype=float)
        scaler = StandardScaler()
        X_scaled = scaler.fit_transform(X)
        km = KMeans(n_clusters=k, n_init=15, random_state=42)
        labels = km.fit_predict(X_scaled)
        if len(set(labels)) > 1 and len(feature_matrix) > len(set(labels)):
            silhouette = round(float(silhouette_score(X_scaled, labels)), 3)

        cluster_means: dict[int, float] = {}
        for c_id in set(labels):
            vals = [rows[clusterable_indices[i]]["composite_score"] or 0.0 for i, lbl in enumerate(labels) if lbl == c_id]
            cluster_means[int(c_id)] = sum(vals) / max(len(vals), 1)
        ordered_c = [cid for cid, _ in sorted(cluster_means.items(), key=lambda kv: kv[1], reverse=True)]
        if k == 3:
            names = [("Reliable Partner", "success"), ("Standard / Monitor", "warning"), ("Needs Attention", "danger")]
        else:
            names = [("Reliable Partner", "success"), ("Needs Attention", "danger")]
        label_map = {cid: names[pos] for pos, cid in enumerate(ordered_c)}
        for i, lbl in enumerate(labels):
            cname, cbadge = label_map[int(lbl)]
            rows[clusterable_indices[i]]["cluster"] = cname
            rows[clusterable_indices[i]]["cluster_badge"] = cbadge

    return rows, silhouette


def generate_next_code(table: str, col: str, prefix: str) -> str:
    yr = date.today().year
    row = query_one(f"SELECT COUNT(*) AS cnt FROM {table}")
    seq = int(row["cnt"] if row else 0) + 1
    while True:
        code = f"{prefix}-{yr}-{seq:04d}"
        if not query_one(f"SELECT 1 FROM {table} WHERE {col} = ?", (code,)):
            return code
        seq += 1


# ---------------------------------------------------------------------------
# UPI QR Code SVG Endpoint (100% offline, ISO/IEC 18004)
# ---------------------------------------------------------------------------
@app.route("/api/upi-qr")
def api_upi_qr():
    if not session.get("uid"):
        return Response("Unauthorized", status=401)
    pa = (request.args.get("pa") or COMPANY_UPI_ID).strip()
    pn = (request.args.get("pn") or COMPANY_UPI_NAME).strip()[:40]
    am_raw = (request.args.get("am") or "").strip()
    tn = (request.args.get("tn") or "IntelliVendor Payment").strip()[:45]

    params = {"pa": pa, "pn": pn, "cu": "INR", "tn": tn}
    try:
        if am_raw and float(am_raw) > 0:
            params["am"] = f"{float(am_raw):.2f}"
    except ValueError:
        pass
    upi_uri = "upi://pay?" + urlencode(params)
    svg = qr_svg(upi_uri, scale=5, border=3)
    return Response(svg, mimetype="image/svg+xml", headers={"Cache-Control": "no-store"})


# ---------------------------------------------------------------------------
# Authentication & Public Vendor Registration
# ---------------------------------------------------------------------------
@app.route("/", methods=["GET", "POST"])
def login():
    if session.get("uid"):
        return redirect(url_for("vendor_portal" if session.get("role") == "vendor" else "dashboard"))
    if request.method == "POST":
        email = request.form.get("email", "").strip().lower()
        password = request.form.get("password", "")
        user = query_one("SELECT * FROM users WHERE LOWER(email) = ?", (email,))
        if user and check_password_hash(user["password_hash"], password):
            if not user.get("is_active", 1):
                flash("This account is currently deactivated. Contact an administrator.", "danger")
                return render_template("login.html")
            session.clear()
            session["uid"] = user["user_id"]
            session["name"] = user["name"]
            session["email"] = user["email"]
            session["role"] = user["role"]
            session["vendor_id"] = user.get("vendor_id")
            if user["role"] == "vendor":
                return redirect(url_for("vendor_portal"))
            return redirect(url_for("dashboard"))
        flash("Invalid email or password. Please try again.", "danger")
    return render_template("login.html")


@app.route("/admin/login", methods=["GET", "POST"])
def admin_login():
    if session.get("uid"):
        return redirect(url_for("dashboard" if session.get("role") in ("admin", "staff") else "vendor_portal"))
    if request.method == "POST":
        email = request.form.get("email", "").strip().lower()
        password = request.form.get("password", "")
        user = query_one("SELECT * FROM users WHERE LOWER(email) = ?", (email,))
        if user and check_password_hash(user["password_hash"], password):
            if not user.get("is_active", 1):
                flash("This account is currently deactivated.", "danger")
                return render_template("admin_login.html")
            if user["role"] not in ("admin", "staff"):
                flash("This console is for administrators and staff. Please use the Vendor / User Sign In page.", "warning")
                return redirect(url_for("login"))
            session.clear()
            session["uid"] = user["user_id"]
            session["name"] = user["name"]
            session["email"] = user["email"]
            session["role"] = user["role"]
            session["vendor_id"] = None
            return redirect(url_for("dashboard"))
        flash("Invalid administrator email or password.", "danger")
    return render_template("admin_login.html")


@app.route("/admin/register", methods=["GET", "POST"])
def admin_register():
    """One-time authorised administrator setup. Locks permanently once completed."""
    if get_setting("admin_setup_completed", "0") == "1":
        flash(
            "One-time administrator registration is already completed and locked. Sign in with your authorised admin account, or ask an existing administrator to add users under Users & Roles.",
            "info",
        )
        return redirect(url_for("admin_login"))

    if session.get("uid"):
        # Clear any existing session cleanly so the owner can complete first-time admin setup without getting bounced
        session.clear()

    if request.method == "POST":
        name = request.form.get("name", "").strip()
        email = request.form.get("email", "").strip().lower()
        password = request.form.get("password", "")
        confirm = request.form.get("confirm_password", "")

        if not name or not email:
            flash("Full name and email address are required.", "danger")
            return render_template("admin_register.html")
        if len(password) < 8:
            flash("Password must be at least 8 characters long.", "danger")
            return render_template("admin_register.html")
        if password != confirm:
            flash("Passwords do not match.", "danger")
            return render_template("admin_register.html")

        try:
            existing = query_one("SELECT user_id, role FROM users WHERE LOWER(email) = ?", (email,))
            if existing and existing["role"] != "admin":
                flash("This email is already registered under another account type.", "warning")
                return render_template("admin_register.html")

            if existing:
                # Reuse the email by updating credentials cleanly
                execute(
                    "UPDATE users SET name = ?, password_hash = ?, role = 'admin', vendor_id = NULL, is_active = 1 WHERE user_id = ?",
                    (name, generate_password_hash(password), existing["user_id"]),
                )
                user_id = int(existing["user_id"])
            else:
                user_id = execute(
                    """
                    INSERT INTO users (name, email, password_hash, role, vendor_id, is_active)
                    VALUES (?, ?, ?, 'admin', NULL, 1)
                    """,
                    (name, email, generate_password_hash(password)),
                )

            # Remove default placeholder admin so no default password stays active
            if email != "admin@intellivendor.local":
                execute("DELETE FROM users WHERE LOWER(email) = 'admin@intellivendor.local' AND user_id != ?", (user_id,))

            # Permanently lock one-time admin registration
            set_setting("admin_setup_completed", "1")
            set_setting("primary_admin_email", email)

            notify_admins(
                title="Primary Administrator Setup Completed",
                message=f"{name} ({email}) completed the one-time authorised administrator setup. Public admin registration is now permanently locked.",
                alert_type="info",
                link_url="/users",
            )
            session.clear()
            session["uid"] = user_id
            session["name"] = name
            session["email"] = email
            session["role"] = "admin"
            session["vendor_id"] = None
            flash(f"One-time setup complete! Welcome, {name}. Admin registration is now permanently locked for security.", "success")
            return redirect(url_for("dashboard"))
        except Exception:
            flash("Could not complete administrator setup. Please try again.", "danger")
    return render_template("admin_register.html")


@app.route("/register", methods=["GET", "POST"])
def register():
    if session.get("uid"):
        return redirect(url_for("vendor_portal" if session.get("role") == "vendor" else "dashboard"))
    if request.method == "POST":
        full_name = request.form.get("name", "").strip()
        email = request.form.get("email", "").strip().lower()
        password = request.form.get("password", "")
        confirm = request.form.get("confirm_password", "")
        company_name = request.form.get("company_name", "").strip()
        category = request.form.get("category", "General").strip() or "General"
        phone = request.form.get("phone", "").strip()
        address = request.form.get("address", "").strip()
        upi_id = request.form.get("upi_id", "").strip()

        if not full_name or not email or not company_name:
            flash("Full name, email, and company name are required.", "danger")
            return render_template("register.html")
        if len(password) < 8:
            flash("Password must be at least 8 characters long.", "danger")
            return render_template("register.html")
        if password != confirm:
            flash("Passwords do not match.", "danger")
            return render_template("register.html")
        if query_one("SELECT user_id FROM users WHERE LOWER(email) = ?", (email,)):
            flash("An account with this email is already registered.", "warning")
            return render_template("register.html")

        try:
            vendor_id = execute(
                """
                INSERT INTO vendors (vendor_name, contact_person, email, phone, address, upi_id, category, status)
                VALUES (?, ?, ?, ?, ?, ?, ?, 'Pending Approval')
                """,
                (company_name, full_name, email, phone, address, upi_id, category),
            )
            user_id = execute(
                """
                INSERT INTO users (name, email, password_hash, role, vendor_id, is_active)
                VALUES (?, ?, ?, 'vendor', ?, 1)
                """,
                (full_name, email, generate_password_hash(password), vendor_id),
            )
            notify_admins(
                title=f"New Vendor Registered: {company_name}",
                message=f"{full_name} ({email}) registered a new company '{company_name}' under {category}. Review and approve in Notifications or Vendors.",
                alert_type="registration",
                link_url="/notifications",
                related_vendor_id=vendor_id,
            )
            # Sign the newly registered vendor straight into their scoped Vendor Portal
            session.clear()
            session["uid"] = user_id
            session["name"] = full_name
            session["email"] = email
            session["role"] = "vendor"
            session["vendor_id"] = vendor_id
            flash(
                f"Welcome! Your company '{company_name}' has been registered and is pending admin approval. The administrator has been notified.",
                "success",
            )
            return redirect(url_for("vendor_portal"))
        except Exception:
            flash("Could not complete registration. Please check your details and try again.", "danger")
    return render_template("register.html")


@app.route("/logout")
def logout():
    session.clear()
    flash("You have been signed out safely.", "info")
    return redirect(url_for("login"))


# ---------------------------------------------------------------------------
# Dedicated User / Vendor Portal (Strictly Scoped to Own Company)
# ---------------------------------------------------------------------------
def _load_vendor_portal_data(vendor_id: int | None):
    """Fetch scoped vendor profile, orders, deliveries, payments, and KPIs."""
    if not vendor_id:
        return None, [], [], [], {
            "orders": 0, "open_orders": 0, "completed_orders": 0,
            "deliveries": 0, "billed": 0.0, "paid": 0.0, "pending": 0.0,
        }
    vendor = query_one("SELECT * FROM vendors WHERE vendor_id = ?", (vendor_id,))
    orders = query_all(
        """
        SELECT o.*,
               COALESCE((SELECT item_name FROM order_items i WHERE i.order_id = o.order_id LIMIT 1), o.notes, '—') AS item_summary,
               COALESCE((SELECT SUM(ordered_qty) FROM order_items i WHERE i.order_id = o.order_id), 0) AS total_qty,
               COALESCE((
                   SELECT SUM(p.amount) FROM payments p
                   WHERE p.order_id = o.order_id AND p.status IN ('Paid', 'Partially Paid')
               ), 0) AS paid_amount
        FROM purchase_orders o
        WHERE o.vendor_id = ?
        ORDER BY o.order_id DESC
        """,
        (vendor_id,),
    )
    today_dt = date.today()
    for o in orders:
        o["balance_due"] = round(max(0.0, float(o["total_amount"]) - float(o["paid_amount"])), 2)
        try:
            o["days_left"] = (date.fromisoformat(str(o["expected_date"])[:10]) - today_dt).days
        except Exception:
            o["days_left"] = None

    deliveries = query_all(
        """
        SELECT d.*, o.po_number, o.expected_date
        FROM deliveries d
        JOIN purchase_orders o ON o.order_id = d.order_id
        WHERE o.vendor_id = ?
        ORDER BY d.delivery_id DESC
        """,
        (vendor_id,),
    )
    payments = query_all(
        """
        SELECT p.*, o.po_number, o.total_amount AS order_total, v.vendor_name
        FROM payments p
        JOIN purchase_orders o ON o.order_id = p.order_id
        JOIN vendors v ON v.vendor_id = o.vendor_id
        WHERE o.vendor_id = ?
        ORDER BY p.payment_id DESC
        """,
        (vendor_id,),
    )
    billed = sum(float(o["total_amount"]) for o in orders if o["status"] != "Cancelled")
    paid = sum(float(p["amount"]) for p in payments if p["status"] in ("Paid", "Partially Paid"))
    pending = max(0.0, billed - paid)
    open_orders = sum(1 for o in orders if o["status"] in ("Pending", "Approved"))
    completed_orders = sum(1 for o in orders if o["status"] == "Completed")
    stats = {
        "orders": len(orders),
        "open_orders": open_orders,
        "completed_orders": completed_orders,
        "deliveries": len(deliveries),
        "billed": billed,
        "paid": paid,
        "pending": pending,
    }
    return vendor, orders, deliveries, payments, stats


@app.route("/vendor-portal", methods=["GET", "POST"])
@vendor_required
def vendor_portal():
    vendor_id = session.get("vendor_id")
    if request.method == "POST" and vendor_id:
        execute(
            """
            UPDATE vendors
            SET contact_person = ?, phone = ?, address = ?, upi_id = ?, category = ?
            WHERE vendor_id = ?
            """,
            (
                request.form.get("contact_person", "").strip(),
                request.form.get("phone", "").strip(),
                request.form.get("address", "").strip(),
                request.form.get("upi_id", "").strip(),
                request.form.get("category", "General").strip() or "General",
                vendor_id,
            ),
        )
        flash("Your company profile and UPI ID have been updated.", "success")
        return redirect(url_for("vendor_portal"))

    vendor, orders, deliveries, payments, stats = _load_vendor_portal_data(vendor_id)
    return render_template(
        "vendor_portal.html",
        active_page="portal",
        vendor=vendor,
        orders=orders,
        deliveries=deliveries,
        payments=payments,
        stats=stats,
        today=date.today().isoformat(),
    )


@app.route("/vendor-portal/orders", methods=["GET", "POST"])
@vendor_required
def vendor_orders_page():
    vendor_id = session.get("vendor_id")
    if request.method == "POST":
        return vendor_portal_create_order()
    vendor, orders, deliveries, payments, stats = _load_vendor_portal_data(vendor_id)
    return render_template(
        "vendor_orders.html",
        active_page="v_orders",
        vendor=vendor,
        orders=orders,
        stats=stats,
        today=date.today().isoformat(),
    )


def vendor_portal_create_order():
    vendor_id = session.get("vendor_id")
    vendor = query_one("SELECT * FROM vendors WHERE vendor_id = ?", (vendor_id,)) if vendor_id else None
    if not vendor:
        flash("No linked company profile found.", "danger")
        return redirect(url_for("vendor_orders_page"))
    if vendor["status"] != "Active":
        flash("Purchase submissions are unlocked once an administrator approves your company account.", "warning")
        return redirect(url_for("vendor_orders_page"))

    try:
        item_name = request.form.get("item_name", "").strip()
        qty = int(request.form.get("ordered_qty") or 1)
        unit_price = float(request.form.get("unit_price") or 0)
        raw_total = request.form.get("total_amount", "").strip()
        total_amount = float(raw_total) if raw_total else round(qty * unit_price, 2)
        order_date = date.today().isoformat()
        expected_date = request.form.get("expected_date", "").strip() or order_date
        notes = request.form.get("notes", "").strip() or item_name

        if not item_name or qty <= 0 or total_amount <= 0:
            flash("Please provide item name, positive quantity, and valid amount.", "danger")
            return redirect(url_for("vendor_orders_page"))
        if expected_date < order_date:
            flash("Expected delivery date cannot be in the past.", "danger")
            return redirect(url_for("vendor_orders_page"))

        po_number = generate_next_code("purchase_orders", "po_number", "PO")
        oid = execute(
            """
            INSERT INTO purchase_orders (po_number, vendor_id, created_by, order_date, expected_date, total_amount, status, notes)
            VALUES (?, ?, ?, ?, ?, ?, 'Pending', ?)
            """,
            (po_number, vendor_id, session.get("uid"), order_date, expected_date, total_amount, notes),
        )
        execute(
            "INSERT INTO order_items (order_id, item_name, ordered_qty, unit_price) VALUES (?, ?, ?, ?)",
            (oid, item_name, qty, unit_price if unit_price > 0 else round(total_amount / qty, 2)),
        )
        notify_admins(
            title=f"New Purchase Order: {po_number}",
            message=f"{vendor['vendor_name']} submitted purchase order {po_number} for '{item_name}' ({format_inr(total_amount)}).",
            alert_type="info",
            link_url="/orders",
            related_vendor_id=vendor_id,
        )
        flash(f"Purchase order {po_number} submitted successfully and sent for admin review.", "success")
    except Exception:
        flash("Please check your purchase order details and try again.", "danger")
    return redirect(url_for("vendor_orders_page"))


@app.route("/vendor-portal/deliveries", methods=["GET", "POST"])
@vendor_required
def vendor_deliveries_page():
    vendor_id = session.get("vendor_id")
    if request.method == "POST":
        return vendor_portal_post_delivery()
    vendor, orders, deliveries, payments, stats = _load_vendor_portal_data(vendor_id)
    upcoming_orders = [o for o in orders if o["status"] in ("Pending", "Approved")]
    n_del = len(deliveries)
    on_time = sum(1 for d in deliveries if d["delivery_status"] == "On Time")
    delayed = sum(1 for d in deliveries if d["delivery_status"] == "Delayed")
    avg_delay = round(sum(int(d["delay_days"] or 0) for d in deliveries) / n_del, 1) if n_del else 0.0
    tot_rec = sum(int(d["received_qty"] or 0) for d in deliveries)
    tot_acc = sum(int(d["accepted_qty"] or 0) for d in deliveries)
    accept_rate = round(100.0 * tot_acc / max(tot_rec, 1), 1) if tot_rec else 0.0
    on_time_rate = round(100.0 * on_time / n_del, 1) if n_del else 0.0
    return render_template(
        "vendor_deliveries.html",
        active_page="v_deliveries",
        vendor=vendor,
        orders=orders,
        upcoming_orders=upcoming_orders,
        deliveries=deliveries,
        d_stats={
            "on_time": on_time,
            "delayed": delayed,
            "on_time_rate": on_time_rate,
            "avg_delay": avg_delay,
            "accept_rate": accept_rate,
        },
        today=date.today().isoformat(),
    )


def vendor_portal_post_delivery():
    vendor_id = session.get("vendor_id")
    vendor = query_one("SELECT * FROM vendors WHERE vendor_id = ?", (vendor_id,)) if vendor_id else None
    if not vendor or vendor["status"] != "Active":
        flash("Delivery updates are unlocked once an administrator approves your company account.", "warning")
        return redirect(url_for("vendor_deliveries_page"))

    try:
        order_id = int(request.form["order_id"])
        order = query_one(
            "SELECT order_id, po_number, expected_date FROM purchase_orders WHERE order_id = ? AND vendor_id = ?",
            (order_id, vendor_id),
        )
        if not order:
            flash("Invalid purchase order selected.", "danger")
            return redirect(url_for("vendor_deliveries_page"))

        del_date_str = request.form.get("delivery_date", "").strip() or None
        ordered_qty = int(request.form["ordered_qty"])
        received_qty = int(request.form["received_qty"])
        accepted_qty = int(request.form["accepted_qty"])
        remarks = request.form.get("remarks", "").strip()

        if accepted_qty > received_qty:
            flash("Accepted quantity cannot exceed received/dispatched quantity.", "danger")
            return redirect(url_for("vendor_deliveries_page"))

        delay_days = 0
        d_status = "Pending"
        if del_date_str:
            actual_dt = date.fromisoformat(del_date_str)
            expected_dt = date.fromisoformat(str(order["expected_date"])[:10])
            delay_days = max(0, (actual_dt - expected_dt).days)
            d_status = "On Time" if delay_days == 0 else "Delayed"

        execute(
            """
            INSERT INTO deliveries (order_id, delivery_date, ordered_qty, received_qty, accepted_qty, delay_days, delivery_status, remarks)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (order_id, del_date_str, ordered_qty, received_qty, accepted_qty, delay_days, d_status, remarks),
        )
        notify_admins(
            title=f"Delivery Update: {order['po_number']}",
            message=f"{vendor['vendor_name']} posted a delivery update ({d_status}) for {order['po_number']}: {remarks}",
            alert_type="info",
            link_url="/deliveries",
            related_vendor_id=vendor_id,
        )
        flash(f"Delivery update posted for {order['po_number']} ({d_status}).", "success")
    except Exception:
        flash("Please verify the delivery update fields and try again.", "danger")
    return redirect(url_for("vendor_deliveries_page"))


@app.route("/vendor-portal/payments", methods=["GET", "POST"])
@vendor_required
def vendor_payments_page():
    vendor_id = session.get("vendor_id")
    if request.method == "POST":
        return vendor_portal_submit_payment()
    vendor, orders, deliveries, payments, stats = _load_vendor_portal_data(vendor_id)
    pending_verify_cnt = sum(1 for p in payments if p["status"] == "Pending Verification")
    return render_template(
        "vendor_payments.html",
        active_page="v_payments",
        vendor=vendor,
        orders=orders,
        payments=payments,
        stats=stats,
        pending_verify_cnt=pending_verify_cnt,
        today=date.today().isoformat(),
    )


def vendor_portal_submit_payment():
    vendor_id = session.get("vendor_id")
    vendor = query_one("SELECT * FROM vendors WHERE vendor_id = ?", (vendor_id,)) if vendor_id else None
    if not vendor:
        flash("No linked company profile found.", "danger")
        return redirect(url_for("vendor_payments_page"))
    if vendor["status"] != "Active":
        flash("Payment submissions are unlocked once an administrator approves your company account.", "warning")
        return redirect(url_for("vendor_payments_page"))

    try:
        order_id = int(request.form["order_id"])
        order = query_one(
            "SELECT order_id, po_number, total_amount FROM purchase_orders WHERE order_id = ? AND vendor_id = ?",
            (order_id, vendor_id),
        )
        if not order:
            flash("Invalid purchase order selected.", "danger")
            return redirect(url_for("vendor_payments_page"))

        amount = float(request.form["amount"])
        method = request.form.get("payment_method", "UPI")
        ref = request.form.get("reference_no", "").strip()
        notes = request.form.get("notes", "").strip()
        pay_date = request.form.get("payment_date", "").strip() or date.today().isoformat()

        if amount <= 0:
            flash("Payment amount must be greater than zero.", "danger")
            return redirect(url_for("vendor_payments_page"))
        if not ref:
            flash("Please enter your UPI UTR / Transaction Reference number.", "danger")
            return redirect(url_for("vendor_payments_page"))

        voucher_no = generate_next_code("payments", "voucher_no", "PAY")
        execute(
            """
            INSERT INTO payments (voucher_no, order_id, amount, payment_date, payment_method, reference_no, status, notes)
            VALUES (?, ?, ?, ?, ?, ?, 'Pending Verification', ?)
            """,
            (voucher_no, order_id, amount, pay_date, method, ref, notes or "Submitted by vendor via portal"),
        )
        notify_admins(
            title=f"Payment Verification Needed: {voucher_no}",
            message=f"{vendor['vendor_name']} submitted {method} payment {voucher_no} ({format_inr(amount)}) for {order['po_number']}. Ref/UTR: {ref}.",
            alert_type="payment",
            link_url="/payments",
            related_vendor_id=vendor_id,
        )
        flash(f"Payment voucher {voucher_no} submitted for admin verification (Ref: {ref}).", "success")
    except Exception:
        flash("Please verify the payment fields and try again.", "danger")
    return redirect(url_for("vendor_payments_page"))


# ---------------------------------------------------------------------------
# Admin Notifications & Approvals
# ---------------------------------------------------------------------------
@app.route("/notifications")
@admin_required
def notifications():
    notifs = query_all(
        """
        SELECT n.*, v.vendor_name, v.status AS vendor_status, v.category AS vendor_category,
               v.contact_person, v.email AS vendor_email, v.phone AS vendor_phone
        FROM notifications n
        LEFT JOIN vendors v ON v.vendor_id = n.related_vendor_id
        WHERE n.user_id = ?
        ORDER BY n.is_read ASC, n.notification_id DESC
        """,
        (session["uid"],),
    )
    pending_vendors = query_all(
        """
        SELECT v.*, u.user_id, u.email AS account_email, u.created_at AS registered_at
        FROM vendors v
        LEFT JOIN users u ON u.vendor_id = v.vendor_id AND u.role = 'vendor'
        WHERE v.status = 'Pending Approval'
        ORDER BY v.vendor_id DESC
        """
    )
    return render_template(
        "notifications.html",
        active_page="notifications",
        notifs=notifs,
        pending_vendors=pending_vendors,
    )


@app.route("/notifications/<int:nid>/read", methods=["POST"])
@admin_required
def notification_read(nid: int):
    execute(
        "UPDATE notifications SET is_read = 1 WHERE notification_id = ? AND user_id = ?",
        (nid, session["uid"]),
    )
    return redirect(request.referrer or url_for("notifications"))


@app.route("/notifications/read-all", methods=["POST"])
@admin_required
def notifications_read_all():
    execute("UPDATE notifications SET is_read = 1 WHERE user_id = ?", (session["uid"],))
    flash("All notifications marked as read.", "success")
    return redirect(request.referrer or url_for("notifications"))


@app.route("/vendors/<int:vendor_id>/approve", methods=["POST"])
@admin_required
def vendor_approve(vendor_id: int):
    v = query_one("SELECT vendor_id, vendor_name FROM vendors WHERE vendor_id = ?", (vendor_id,))
    if not v:
        flash("Vendor not found.", "danger")
        return redirect(url_for("notifications"))
    execute("UPDATE vendors SET status = 'Active' WHERE vendor_id = ?", (vendor_id,))
    execute("UPDATE users SET is_active = 1 WHERE vendor_id = ? AND role = 'vendor'", (vendor_id,))
    execute(
        "UPDATE notifications SET is_read = 1 WHERE related_vendor_id = ? AND alert_type = 'registration'",
        (vendor_id,),
    )
    flash(f"Vendor '{v['vendor_name']}' approved and set to Active.", "success")
    return redirect(request.referrer or url_for("notifications"))


@app.route("/vendors/<int:vendor_id>/mark-review", methods=["POST"])
@admin_required
def vendor_mark_review(vendor_id: int):
    v = query_one("SELECT vendor_id, vendor_name FROM vendors WHERE vendor_id = ?", (vendor_id,))
    if v:
        execute("UPDATE vendors SET status = 'Under Review' WHERE vendor_id = ?", (vendor_id,))
        execute(
            "UPDATE notifications SET is_read = 1 WHERE related_vendor_id = ? AND alert_type = 'registration'",
            (vendor_id,),
        )
        flash(f"Vendor '{v['vendor_name']}' moved to Under Review.", "warning")
    return redirect(request.referrer or url_for("notifications"))


# ---------------------------------------------------------------------------
# Dashboard (Admin & Staff)
# ---------------------------------------------------------------------------
@app.route("/home")
@app.route("/dashboard")
@staff_or_admin_required
def dashboard():
    vendor_count = query_one("SELECT COUNT(*) AS c FROM vendors")["c"]
    order_count = query_one("SELECT COUNT(*) AS c FROM purchase_orders")["c"]
    delivery_count = query_one("SELECT COUNT(*) AS c FROM deliveries")["c"]
    total_po_value = float(
        query_one("SELECT COALESCE(SUM(total_amount), 0) AS s FROM purchase_orders WHERE status != 'Cancelled'")["s"]
    )
    total_paid = float(
        query_one("SELECT COALESCE(SUM(amount), 0) AS s FROM payments WHERE status IN ('Paid', 'Partially Paid')")["s"]
    )
    outstanding = max(0.0, total_po_value - total_paid)

    recent_orders = query_all(
        """
        SELECT o.order_id, o.po_number, v.vendor_name, o.order_date, o.expected_date, o.total_amount, o.status
        FROM purchase_orders o
        JOIN vendors v ON v.vendor_id = o.vendor_id
        ORDER BY o.order_id DESC
        LIMIT 7
        """
    )

    analytics_rows, silhouette = compute_vendor_analytics()
    scored = [r for r in analytics_rows if r["on_time_rate"] is not None]
    avg_on_time = round(sum(r["on_time_rate"] for r in scored) / len(scored), 1) if scored else 0.0
    attention_vendors = [r for r in scored if r["cluster"] == "Needs Attention"]
    top_vendors = sorted(scored, key=lambda r: r["composite_score"] or 0, reverse=True)[:5]

    on_time_count = query_one("SELECT COUNT(*) AS c FROM deliveries WHERE delivery_status = 'On Time'")["c"]
    delayed_count = query_one("SELECT COUNT(*) AS c FROM deliveries WHERE delivery_status = 'Delayed'")["c"]

    pay_paid = query_one("SELECT COUNT(*) AS c FROM payments WHERE status = 'Paid'")["c"]
    pay_partial = query_one("SELECT COUNT(*) AS c FROM payments WHERE status = 'Partially Paid'")["c"]
    pay_unpaid = query_one("SELECT COUNT(*) AS c FROM payments WHERE status IN ('Unpaid', 'Pending Verification')")["c"]

    pending_registrations = query_all(
        "SELECT vendor_id, vendor_name, category, contact_person, email, created_at FROM vendors WHERE status = 'Pending Approval' ORDER BY vendor_id DESC LIMIT 5"
    )

    return render_template(
        "dashboard.html",
        active_page="dashboard",
        vendor_count=vendor_count,
        order_count=order_count,
        delivery_count=delivery_count,
        total_po_value=total_po_value,
        total_paid=total_paid,
        outstanding=outstanding,
        avg_on_time=avg_on_time,
        recent_orders=recent_orders,
        attention_vendors=attention_vendors,
        top_vendors=top_vendors,
        on_time_count=on_time_count,
        delayed_count=delayed_count,
        pay_counts={"paid": pay_paid, "partial": pay_partial, "unpaid": pay_unpaid},
        silhouette=silhouette,
        pending_registrations=pending_registrations,
    )


# ---------------------------------------------------------------------------
# Vendor Management
# ---------------------------------------------------------------------------
@app.route("/vendors", methods=["GET", "POST"])
@staff_or_admin_required
def vendors():
    if request.method == "POST":
        name = request.form.get("vendor_name", "").strip()
        if not name:
            flash("Vendor name is required.", "danger")
            return redirect(url_for("vendors"))
        execute(
            """
            INSERT INTO vendors (vendor_name, contact_person, email, phone, address, upi_id, category, status)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                name,
                request.form.get("contact_person", "").strip(),
                request.form.get("email", "").strip(),
                request.form.get("phone", "").strip(),
                request.form.get("address", "").strip(),
                request.form.get("upi_id", "").strip(),
                request.form.get("category", "Office Supplies").strip() or "General",
                request.form.get("status", "Active"),
            ),
        )
        flash(f"Vendor '{name}' registered successfully.", "success")
        return redirect(url_for("vendors"))

    rows = query_all(
        """
        SELECT v.*,
               COUNT(o.order_id) AS order_count,
               COALESCE(SUM(CASE WHEN o.status != 'Cancelled' THEN o.total_amount ELSE 0 END), 0) AS total_spend
        FROM vendors v
        LEFT JOIN purchase_orders o ON o.vendor_id = v.vendor_id
        GROUP BY v.vendor_id
        ORDER BY
          CASE WHEN v.status = 'Pending Approval' THEN 0 ELSE 1 END,
          v.vendor_name ASC
        """
    )
    active_cnt = sum(1 for r in rows if r["status"] == "Active")
    review_cnt = sum(1 for r in rows if r["status"] in ("Under Review", "Pending Approval"))
    return render_template(
        "vendors.html",
        active_page="vendors",
        vendors=rows,
        active_cnt=active_cnt,
        review_cnt=review_cnt,
    )


@app.route("/vendors/<int:vendor_id>/edit", methods=["POST"])
@staff_or_admin_required
def vendor_edit(vendor_id: int):
    existing = query_one("SELECT vendor_id FROM vendors WHERE vendor_id = ?", (vendor_id,))
    if not existing:
        flash("Vendor not found.", "danger")
        return redirect(url_for("vendors"))
    name = request.form.get("vendor_name", "").strip()
    if not name:
        flash("Vendor name cannot be empty.", "danger")
        return redirect(url_for("vendors"))
    execute(
        """
        UPDATE vendors
        SET vendor_name = ?, contact_person = ?, email = ?, phone = ?, address = ?, upi_id = ?, category = ?, status = ?
        WHERE vendor_id = ?
        """,
        (
            name,
            request.form.get("contact_person", "").strip(),
            request.form.get("email", "").strip(),
            request.form.get("phone", "").strip(),
            request.form.get("address", "").strip(),
            request.form.get("upi_id", "").strip(),
            request.form.get("category", "General").strip() or "General",
            request.form.get("status", "Active"),
            vendor_id,
        ),
    )
    flash(f"Vendor '{name}' updated.", "success")
    return redirect(url_for("vendors"))


@app.route("/vendors/<int:vendor_id>/delete", methods=["POST"])
@admin_required
def vendor_delete(vendor_id: int):
    cnt = query_one("SELECT COUNT(*) AS c FROM purchase_orders WHERE vendor_id = ?", (vendor_id,))["c"]
    if cnt > 0:
        flash("Cannot delete this vendor because purchase orders are linked to it.", "warning")
    else:
        execute("DELETE FROM vendors WHERE vendor_id = ?", (vendor_id,))
        flash("Vendor deleted successfully.", "success")
    return redirect(url_for("vendors"))


# ---------------------------------------------------------------------------
# Purchase Order Management
# ---------------------------------------------------------------------------
@app.route("/orders", methods=["GET", "POST"])
@staff_or_admin_required
def orders():
    if request.method == "POST":
        try:
            vendor_id = int(request.form["vendor_id"])
            order_date = request.form["order_date"]
            expected_date = request.form["expected_date"]
            item_name = request.form.get("item_name", "").strip()
            ordered_qty = int(request.form.get("ordered_qty") or 0)
            unit_price = float(request.form.get("unit_price") or 0)
            raw_amount = request.form.get("total_amount", "").strip()
            total_amount = float(raw_amount) if raw_amount else round(ordered_qty * unit_price, 2)
            status = request.form.get("status", "Pending")
            notes = request.form.get("notes", "").strip() or item_name

            if expected_date < order_date:
                flash("Expected delivery date cannot be earlier than order date.", "danger")
                return redirect(url_for("orders"))
            if total_amount < 0:
                flash("Order amount must be zero or positive.", "danger")
                return redirect(url_for("orders"))

            po_number = generate_next_code("purchase_orders", "po_number", "PO")
            oid = execute(
                """
                INSERT INTO purchase_orders (po_number, vendor_id, created_by, order_date, expected_date, total_amount, status, notes)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (po_number, vendor_id, session.get("uid"), order_date, expected_date, total_amount, status, notes),
            )
            if item_name:
                qty_val = ordered_qty if ordered_qty > 0 else 1
                price_val = unit_price if unit_price > 0 else round(total_amount / qty_val, 2)
                execute(
                    "INSERT INTO order_items (order_id, item_name, ordered_qty, unit_price) VALUES (?, ?, ?, ?)",
                    (oid, item_name, qty_val, price_val),
                )
            flash(f"Purchase order {po_number} created.", "success")
        except Exception:
            flash("Please check the purchase order fields and try again.", "danger")
        return redirect(url_for("orders"))

    order_rows = query_all(
        """
        SELECT o.*, v.vendor_name, v.category,
               COALESCE((SELECT item_name FROM order_items i WHERE i.order_id = o.order_id LIMIT 1), o.notes, '—') AS item_summary,
               COALESCE((SELECT SUM(ordered_qty) FROM order_items i WHERE i.order_id = o.order_id), 0) AS total_qty
        FROM purchase_orders o
        JOIN vendors v ON v.vendor_id = o.vendor_id
        ORDER BY o.order_id DESC
        """
    )
    vendor_list = query_all("SELECT vendor_id, vendor_name, category FROM vendors ORDER BY vendor_name")
    total_value = sum(float(o["total_amount"]) for o in order_rows if o["status"] != "Cancelled")
    open_cnt = sum(1 for o in order_rows if o["status"] in ("Pending", "Approved"))
    completed_cnt = sum(1 for o in order_rows if o["status"] == "Completed")
    return render_template(
        "orders.html",
        active_page="orders",
        orders=order_rows,
        vendors=vendor_list,
        today=date.today().isoformat(),
        total_value=total_value,
        open_cnt=open_cnt,
        completed_cnt=completed_cnt,
    )


@app.route("/orders/<int:order_id>/status", methods=["POST"])
@staff_or_admin_required
def order_status(order_id: int):
    new_status = request.form.get("status", "Pending")
    if new_status not in ("Pending", "Approved", "Completed", "Cancelled"):
        flash("Invalid order status.", "danger")
        return redirect(url_for("orders"))
    execute("UPDATE purchase_orders SET status = ? WHERE order_id = ?", (new_status, order_id))
    flash("Order status updated.", "success")
    return redirect(url_for("orders"))


# ---------------------------------------------------------------------------
# Delivery Tracking
# ---------------------------------------------------------------------------
@app.route("/deliveries", methods=["GET", "POST"])
@staff_or_admin_required
def deliveries():
    if request.method == "POST":
        try:
            order_id = int(request.form["order_id"])
            order = query_one("SELECT order_id, expected_date FROM purchase_orders WHERE order_id = ?", (order_id,))
            if not order:
                flash("Selected purchase order not found.", "danger")
                return redirect(url_for("deliveries"))

            del_date_str = request.form.get("delivery_date", "").strip() or None
            ordered_qty = int(request.form["ordered_qty"])
            received_qty = int(request.form["received_qty"])
            accepted_qty = int(request.form["accepted_qty"])
            remarks = request.form.get("remarks", "").strip()

            if accepted_qty > received_qty:
                flash("Accepted quantity cannot exceed received quantity.", "danger")
                return redirect(url_for("deliveries"))

            delay_days = 0
            d_status = "Pending"
            if del_date_str:
                actual_dt = date.fromisoformat(del_date_str)
                expected_dt = date.fromisoformat(str(order["expected_date"])[:10])
                delay_days = max(0, (actual_dt - expected_dt).days)
                d_status = "On Time" if delay_days == 0 else "Delayed"

            execute(
                """
                INSERT INTO deliveries (order_id, delivery_date, ordered_qty, received_qty, accepted_qty, delay_days, delivery_status, remarks)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (order_id, del_date_str, ordered_qty, received_qty, accepted_qty, delay_days, d_status, remarks),
            )
            flash(f"Delivery recorded ({d_status}{f', {delay_days} day delay' if delay_days else ''}).", "success")
        except Exception:
            flash("Please verify delivery details and try again.", "danger")
        return redirect(url_for("deliveries"))

    del_rows = query_all(
        """
        SELECT d.*, o.po_number, o.expected_date, v.vendor_name
        FROM deliveries d
        JOIN purchase_orders o ON o.order_id = d.order_id
        JOIN vendors v ON v.vendor_id = o.vendor_id
        ORDER BY d.delivery_id DESC
        """
    )
    order_list = query_all(
        """
        SELECT o.order_id, o.po_number, o.expected_date, v.vendor_name,
               COALESCE((SELECT SUM(ordered_qty) FROM order_items i WHERE i.order_id = o.order_id), 100) AS default_qty
        FROM purchase_orders o
        JOIN vendors v ON v.vendor_id = o.vendor_id
        ORDER BY o.order_id DESC
        """
    )
    on_time_cnt = sum(1 for d in del_rows if d["delivery_status"] == "On Time")
    delayed_cnt = sum(1 for d in del_rows if d["delivery_status"] == "Delayed")
    avg_delay = round(sum(int(d["delay_days"] or 0) for d in del_rows) / len(del_rows), 1) if del_rows else 0.0
    total_rec = sum(int(d["received_qty"] or 0) for d in del_rows)
    total_acc = sum(int(d["accepted_qty"] or 0) for d in del_rows)
    avg_accept = round(100.0 * total_acc / max(total_rec, 1), 1) if total_rec else 0.0

    return render_template(
        "deliveries.html",
        active_page="deliveries",
        deliveries=del_rows,
        orders=order_list,
        today=date.today().isoformat(),
        on_time_cnt=on_time_cnt,
        delayed_cnt=delayed_cnt,
        avg_delay=avg_delay,
        avg_accept=avg_accept,
    )


# ---------------------------------------------------------------------------
# Payment Records, Ledger & UPI QR Scanner
# ---------------------------------------------------------------------------
@app.route("/payments", methods=["GET", "POST"])
@staff_or_admin_required
def payments():
    if request.method == "POST":
        try:
            order_id = int(request.form["order_id"])
            amount = float(request.form["amount"])
            payment_date = request.form.get("payment_date", "").strip() or None
            method = request.form.get("payment_method", "Bank Transfer (NEFT/RTGS)")
            reference_no = request.form.get("reference_no", "").strip()
            status = request.form.get("status", "Unpaid")
            notes = request.form.get("notes", "").strip()

            if amount <= 0:
                flash("Payment amount must be greater than zero.", "danger")
                return redirect(url_for("payments"))
            if status not in ("Unpaid", "Partially Paid", "Paid", "Pending Verification"):
                flash("Invalid payment status.", "danger")
                return redirect(url_for("payments"))

            voucher_no = generate_next_code("payments", "voucher_no", "PAY")
            execute(
                """
                INSERT INTO payments (voucher_no, order_id, amount, payment_date, payment_method, reference_no, status, notes)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (voucher_no, order_id, amount, payment_date, method, reference_no, status, notes),
            )
            flash(f"Payment record {voucher_no} saved successfully.", "success")
        except Exception:
            flash("Please check the payment record details.", "danger")
        return redirect(url_for("payments"))

    pay_rows = query_all(
        """
        SELECT p.*, o.po_number, o.total_amount AS order_total, o.order_date, o.expected_date,
               v.vendor_name, v.email AS vendor_email, v.category, v.upi_id AS vendor_upi_id,
               COALESCE((
                   SELECT SUM(p2.amount) FROM payments p2
                   WHERE p2.order_id = p.order_id AND p2.status IN ('Paid', 'Partially Paid')
               ), 0) AS order_paid_total
        FROM payments p
        JOIN purchase_orders o ON o.order_id = p.order_id
        JOIN vendors v ON v.vendor_id = o.vendor_id
        ORDER BY p.payment_id DESC
        """
    )

    order_rows = query_all(
        """
        SELECT o.order_id, o.po_number, o.total_amount, v.vendor_name, v.upi_id AS vendor_upi_id,
               COALESCE((
                   SELECT SUM(p.amount) FROM payments p
                   WHERE p.order_id = o.order_id AND p.status IN ('Paid', 'Partially Paid')
               ), 0) AS paid_amount
        FROM purchase_orders o
        JOIN vendors v ON v.vendor_id = o.vendor_id
        WHERE o.status != 'Cancelled'
        ORDER BY o.order_id DESC
        """
    )
    for o in order_rows:
        o["balance_due"] = round(max(0.0, float(o["total_amount"]) - float(o["paid_amount"])), 2)

    total_billed = sum(float(o["total_amount"]) for o in order_rows)
    total_paid = sum(float(o["paid_amount"]) for o in order_rows)
    total_outstanding = max(0.0, total_billed - total_paid)
    paid_records = sum(1 for p in pay_rows if p["status"] == "Paid")
    partial_records = sum(1 for p in pay_rows if p["status"] == "Partially Paid")
    unpaid_records = sum(1 for p in pay_rows if p["status"] in ("Unpaid", "Pending Verification"))
    collection_pct = round(100.0 * total_paid / total_billed, 1) if total_billed > 0 else 0.0

    return render_template(
        "payments.html",
        active_page="payments",
        payments=pay_rows,
        orders=order_rows,
        today=date.today().isoformat(),
        total_billed=total_billed,
        total_paid=total_paid,
        total_outstanding=total_outstanding,
        collection_pct=collection_pct,
        paid_records=paid_records,
        partial_records=partial_records,
        unpaid_records=unpaid_records,
    )


@app.route("/payments/<int:payment_id>/update", methods=["POST"])
@staff_or_admin_required
def payment_update(payment_id: int):
    existing = query_one("SELECT * FROM payments WHERE payment_id = ?", (payment_id,))
    if not existing:
        flash("Payment record not found.", "danger")
        return redirect(url_for("payments"))
    new_status = request.form.get("status", existing["status"])
    pay_date = request.form.get("payment_date", "").strip() or existing["payment_date"]
    method = request.form.get("payment_method", existing["payment_method"])
    ref = request.form.get("reference_no", existing["reference_no"] or "").strip()
    if new_status in ("Paid", "Pending Verification") and not pay_date:
        pay_date = date.today().isoformat()
    if new_status == "Paid" and method == "Not Recorded":
        method = "UPI" if ref else "Bank Transfer (NEFT/RTGS)"
    execute(
        """
        UPDATE payments
        SET status = ?, payment_date = ?, payment_method = ?, reference_no = ?
        WHERE payment_id = ?
        """,
        (new_status, pay_date, method, ref, payment_id),
    )
    if new_status == "Pending Verification":
        notify_admins(
            title=f"UPI Payment Submitted: {existing['voucher_no']}",
            message=f"UTR/Ref '{ref or 'N/A'}' recorded for voucher {existing['voucher_no']} ({format_inr(existing['amount'])}). Please verify and mark Paid.",
            alert_type="payment",
            link_url="/payments",
        )
    flash(f"Voucher {existing['voucher_no']} updated to {new_status}.", "success")
    return redirect(url_for("payments"))


# ---------------------------------------------------------------------------
# Vendor Performance Analytics
# ---------------------------------------------------------------------------
@app.route("/analytics")
@staff_or_admin_required
def analytics():
    rows, silhouette = compute_vendor_analytics()
    scored = [r for r in rows if r["on_time_rate"] is not None]
    avg_on_time = round(sum(r["on_time_rate"] for r in scored) / len(scored), 1) if scored else 0.0
    avg_accept = round(sum(r["accept_rate"] for r in scored) / len(scored), 1) if scored else 0.0
    avg_delay = round(sum(r["avg_delay"] for r in scored) / len(scored), 1) if scored else 0.0
    cluster_counts = {
        "Reliable Partner": sum(1 for r in rows if r["cluster"] == "Reliable Partner"),
        "Standard / Monitor": sum(1 for r in rows if r["cluster"] == "Standard / Monitor"),
        "Needs Attention": sum(1 for r in rows if r["cluster"] == "Needs Attention"),
    }
    return render_template(
        "analytics.html",
        active_page="analytics",
        rows=rows,
        scored_rows=scored,
        avg_on_time=avg_on_time,
        avg_accept=avg_accept,
        avg_delay=avg_delay,
        silhouette=silhouette,
        cluster_counts=cluster_counts,
    )


# ---------------------------------------------------------------------------
# Risk Prediction & Vendor Clustering (Decision Support)
# ---------------------------------------------------------------------------
@app.route("/ai")
@app.route("/risk-prediction")
@staff_or_admin_required
def risk_prediction():
    _, metrics = get_ml_assets()
    analytics_rows, silhouette = compute_vendor_analytics()
    scored = [r for r in analytics_rows if r["on_time_rate"] is not None]
    reviews = query_all(
        """
        SELECT r.*, v.vendor_name, u.name AS reviewer_name
        FROM risk_reviews r
        LEFT JOIN vendors v ON v.vendor_id = r.vendor_id
        LEFT JOIN users u ON u.user_id = r.reviewed_by
        ORDER BY r.review_id DESC
        LIMIT 20
        """
    )
    high_risk_clusters = sum(1 for r in scored if r["cluster"] == "Needs Attention")
    return render_template(
        "risk_prediction.html",
        active_page="risk",
        metrics=metrics,
        vendors=analytics_rows,
        scored_vendors=scored,
        silhouette=silhouette,
        reviews=reviews,
        high_risk_clusters=high_risk_clusters,
    )


@app.route("/api/risk", methods=["POST"])
@staff_or_admin_required
def api_risk():
    pipeline, metrics = get_ml_assets()
    payload = request.get_json(silent=True) or {}

    try:
        late_rate = float(payload.get("late_rate", 0.25))
        avg_delay = float(payload.get("avg_delay_days", 2.0))
        accept_rate = float(payload.get("acceptance_rate", 0.94))
        lead_days = int(float(payload.get("lead_days", 10)))
        order_value = float(payload.get("order_value", 35000))
        category = str(payload.get("category", "Office Supplies")).strip() or "Office Supplies"
    except (TypeError, ValueError):
        return jsonify({"error": "Invalid numeric input values."}), 400

    late_rate = max(0.0, min(1.0, late_rate))
    avg_delay = max(0.0, min(30.0, avg_delay))
    accept_rate = max(0.5, min(1.0, accept_rate))
    lead_days = max(1, min(90, lead_days))
    order_value = max(0.0, order_value)

    sample = pd.DataFrame(
        [
            {
                "hist_late_rate": late_rate,
                "hist_avg_delay_days": avg_delay,
                "hist_acceptance_rate": accept_rate,
                "lead_days": lead_days,
                "order_value": order_value,
                "category": category,
            }
        ]
    )

    prob = float(pipeline.predict_proba(sample)[0][1])
    pct = round(prob * 100, 1)
    if pct >= 60.0:
        level = "High"
        recommendation = "Schedule pre-dispatch follow-up, confirm buffer stock, and review supplier SLA before approving urgent orders."
    elif pct >= 30.0:
        level = "Medium"
        recommendation = "Monitor delivery milestones closely and request a dispatch confirmation 48 hours before the due date."
    else:
        level = "Low"
        recommendation = "Indicator profile appears within normal range. Continue standard order monitoring."

    signals = [
        {
            "label": "Historical Late Rate",
            "value": f"{round(late_rate * 100, 1)}%",
            "status": "High" if late_rate >= 0.45 else ("Moderate" if late_rate >= 0.2 else "Healthy"),
            "score": round(late_rate * 100, 1),
        },
        {
            "label": "Average Delay Days",
            "value": f"{avg_delay:.1f} days",
            "status": "High" if avg_delay >= 4 else ("Moderate" if avg_delay >= 1.5 else "Healthy"),
            "score": round(min(100.0, avg_delay * 10), 1),
        },
        {
            "label": "Quality Acceptance Rate",
            "value": f"{round(accept_rate * 100, 1)}%",
            "status": "High" if accept_rate < 0.88 else ("Moderate" if accept_rate < 0.94 else "Healthy"),
            "score": round(max(0.0, (1.0 - accept_rate) * 280), 1),
        },
        {
            "label": "Lead Time Pressure",
            "value": f"{lead_days} days",
            "status": "High" if lead_days <= 6 else ("Moderate" if lead_days <= 10 else "Healthy"),
            "score": round(max(8.0, min(100.0, (1.0 - (lead_days / 35.0)) * 100)), 1),
        },
    ]

    return jsonify(
        risk=level,
        probability=pct,
        recommendation=recommendation,
        model_version=metrics.get("model_version", MODEL_VERSION),
        signals=signals,
        inputs={
            "late_rate": late_rate,
            "avg_delay_days": avg_delay,
            "acceptance_rate": accept_rate,
            "lead_days": lead_days,
            "order_value": order_value,
            "category": category,
        },
        disclaimer="Decision-support estimate generated by Random Forest from historical procurement records. Final supplier decisions remain with authorised managers.",
    )


@app.route("/risk-prediction/save-review", methods=["POST"])
@staff_or_admin_required
def save_risk_review():
    try:
        vendor_id_raw = request.form.get("vendor_id", "").strip()
        vendor_id = int(vendor_id_raw) if vendor_id_raw else None
        late_rate = float(request.form.get("input_late_rate", 0.25))
        avg_delay = float(request.form.get("input_avg_delay", 2.0))
        accept_rate = float(request.form.get("input_accept_rate", 0.94))
        lead_days = int(float(request.form.get("input_lead_days", 10)))
        order_value = float(request.form.get("input_order_value", 35000))
        category = request.form.get("input_category", "Office Supplies").strip() or "Office Supplies"
        risk_level = request.form.get("risk_level", "Medium")
        probability = float(request.form.get("probability", 50.0))
        review_status = request.form.get("review_status", "Pending Review")
        reviewer_note = request.form.get("reviewer_note", "").strip()

        if risk_level not in ("Low", "Medium", "High"):
            risk_level = "Medium"
        if review_status not in ("Pending Review", "Acknowledged", "Escalated", "Dismissed"):
            review_status = "Pending Review"

        execute(
            """
            INSERT INTO risk_reviews
            (vendor_id, order_id, input_late_rate, input_avg_delay, input_accept_rate,
             input_lead_days, input_order_value, input_category, risk_level, probability,
             model_version, review_status, reviewer_note, reviewed_by)
            VALUES (?, NULL, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                vendor_id,
                late_rate,
                avg_delay,
                accept_rate,
                lead_days,
                order_value,
                category,
                risk_level,
                probability,
                MODEL_VERSION,
                review_status,
                reviewer_note,
                session.get("uid"),
            ),
        )
        flash("Risk assessment saved to the human review log.", "success")
    except Exception:
        flash("Could not save the risk review. Run a prediction first.", "danger")
    return redirect(url_for("risk_prediction"))


@app.route("/risk-prediction/reviews/<int:review_id>/update", methods=["POST"])
@staff_or_admin_required
def update_risk_review(review_id: int):
    status = request.form.get("review_status", "Pending Review")
    note = request.form.get("reviewer_note", "").strip()
    if status not in ("Pending Review", "Acknowledged", "Escalated", "Dismissed"):
        flash("Invalid review status.", "danger")
        return redirect(url_for("risk_prediction"))
    execute(
        "UPDATE risk_reviews SET review_status = ?, reviewer_note = ?, reviewed_by = ? WHERE review_id = ?",
        (status, note, session.get("uid"), review_id),
    )
    flash("Review decision updated.", "success")
    return redirect(url_for("risk_prediction"))


# ---------------------------------------------------------------------------
# User & Role Management (Admin Only)
# ---------------------------------------------------------------------------
@app.route("/users", methods=["GET", "POST"])
@admin_required
def users():
    if request.method == "POST":
        name = request.form.get("name", "").strip()
        email = request.form.get("email", "").strip().lower()
        password = request.form.get("password", "")
        role = request.form.get("role", "staff")
        vid_raw = request.form.get("vendor_id", "").strip()
        vendor_id = int(vid_raw) if (role == "vendor" and vid_raw) else None

        if not name or not email or len(password) < 8:
            flash("Provide a valid name, email, and password (minimum 8 characters).", "danger")
            return redirect(url_for("users"))
        if role not in ("admin", "staff", "vendor"):
            role = "staff"
        if query_one("SELECT user_id FROM users WHERE LOWER(email) = ?", (email,)):
            flash("An account with this email already exists.", "warning")
            return redirect(url_for("users"))
        execute(
            "INSERT INTO users (name, email, password_hash, role, vendor_id, is_active) VALUES (?, ?, ?, ?, ?, 1)",
            (name, email, generate_password_hash(password), role, vendor_id),
        )
        flash(f"Account created for {name} ({role}).", "success")
        return redirect(url_for("users"))

    user_list = query_all(
        """
        SELECT u.user_id, u.name, u.email, u.role, u.vendor_id, u.is_active, u.created_at,
               v.vendor_name
        FROM users u
        LEFT JOIN vendors v ON v.vendor_id = u.vendor_id
        ORDER BY u.user_id ASC
        """
    )
    vendor_list = query_all("SELECT vendor_id, vendor_name FROM vendors ORDER BY vendor_name")
    return render_template("users.html", active_page="users", users=user_list, vendors=vendor_list)


@app.route("/users/<int:user_id>/toggle", methods=["POST"])
@admin_required
def user_toggle(user_id: int):
    if user_id == session.get("uid"):
        flash("You cannot deactivate your own active admin account.", "warning")
        return redirect(url_for("users"))
    u = query_one("SELECT user_id, is_active, name FROM users WHERE user_id = ?", (user_id,))
    if u:
        new_state = 0 if u["is_active"] else 1
        execute("UPDATE users SET is_active = ? WHERE user_id = ?", (new_state, user_id))
        flash(f"Account '{u['name']}' {'activated' if new_state else 'deactivated'}.", "success")
    return redirect(url_for("users"))


@app.route("/health")
def health():
    return jsonify(status="ok", app="IntelliVendor", database=backend_label())


# Ensure schema exists when loaded via WSGI (e.g. Gunicorn / PythonAnywhere)
if os.getenv("AUTO_INIT_DB", "1") == "1":
    try:
        init_db()
    except Exception:
        pass


if __name__ == "__main__":
    init_db()
    get_ml_assets()
    host = os.getenv("HOST", "127.0.0.1")
    port = int(os.getenv("PORT", "5000"))
    debug = os.getenv("FLASK_DEBUG", "0") == "1"
    print(f"IntelliVendor running at http://{host}:{port} ({backend_label()})")
    app.run(host=host, port=port, debug=debug)

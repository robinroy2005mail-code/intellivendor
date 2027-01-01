# IntelliVendor — Vendor Intelligence, Performance Analytics & Risk Prediction Platform

**Live Website:** [https://intellivendor-dn2c.onrender.com](https://intellivendor-dn2c.onrender.com)  
- **User / Vendor Portal Sign In:** https://intellivendor-dn2c.onrender.com/
- **Vendor Registration:** https://intellivendor-dn2c.onrender.com/register
- **Admin Sign In:** https://intellivendor-dn2c.onrender.com/admin/login
- **One-Time Admin Setup:** https://intellivendor-dn2c.onrender.com/admin/register *(self-locking after first admin setup)*

A centralised enterprise procurement web application for managing vendor onboarding, purchase orders, delivery performance, UPI payment vouchers, and machine-learning delivery-delay risk prediction.

## Key Capabilities
1. **Role-Based Authentication & Security** — Secure hashed passwords (`Werkzeug`), separate **Admin**, **Staff**, and **Vendor Portal** workspaces.
2. **Self-Service Vendor Onboarding & Portal** — New companies register at `/register` with instant admin notifications. Once approved (`Active`), vendors can submit purchase orders, scan dynamic UPI QR codes, enter UTR references for verification, and print vouchers from `/vendor-portal`.
3. **Executive Dashboard** — Live KPI cards, on-time delivery analytics, payment ledger distribution, recent orders, and pending vendor approval alerts.
4. **Vendor & Purchase Order Management** — Register, search, edit, approve, and manage suppliers and auto-numbered POs (`PO-YYYY-XXXX`).
5. **Delivery Tracking** — Track ordered, received, and accepted quantities with automatic delay-day calculations.
6. **Payments & Offline UPI QR Scanner** — Full accounts ledger with dynamic ISO/IEC 18004 SVG QR codes (GPay, PhonePe, Paytm, BHIM), UTR verification workflow, and printable payment vouchers.
7. **Performance Analytics & K-Means Clustering** — Live supplier KPI scoring and `StandardScaler` + `KMeans` vendor grouping.
8. **Random Forest Risk Prediction** — Real Scikit-learn `RF-v1.0` delay-risk estimation with confusion matrix, feature importances, gauge output, and human decision-support review trail.
9. **Admin Notifications & Approvals** — Top-bar alert bell + `/notifications` inbox for new vendor registrations, submitted POs, and UPI payments awaiting verification.

## Quick Start (Windows)
Double-click **`START_INTELLIVENDOR.bat`** — OR run in terminal:
```bat
python train_models.py
python seed_demo.py
python app.py
```
Open: **http://127.0.0.1:5000**

## Cloud Deployment (Render)
See [DEPLOY_LIVE.md](DEPLOY_LIVE.md) for one-click deployment using `render.yaml`, `Procfile`, and `wsgi.py`.
Configure your business UPI ID in environment variables:
```env
COMPANY_UPI_ID=yourbusiness@okaxis
COMPANY_UPI_NAME=IntelliVendor Procurement
```

## Optional MySQL Setup
SQLite (`data/intellivendor.db`) works out of the box. To switch to MySQL 8+:
1. `pip install PyMySQL python-dotenv`
2. Import `schema_mysql.sql`.
3. Set `DATABASE_URL=mysql+pymysql://root:PASSWORD@localhost:3306/intellivendor` in `.env`.

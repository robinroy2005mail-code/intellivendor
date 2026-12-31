# IntelliVendor — AI-Powered Vendor Intelligence, Performance Analytics & Risk Prediction Management System

**BCA Final-Year Project (`SBU24CS6DSC300` — Software Development Lab)**  
**St. Berchmans College (Autonomous), Department of Computer Science**  
Student: Robin Roy (`12412807`) · BCA Batch B · Project Guide: Snehamol Selvaraj

## Modules Included (Strictly Matched to Project Synopsis & Plan)
1. **Authentication & Role-Based Access** — Secure password hashing (`Werkzeug`), Admin & Staff roles.
2. **Executive Dashboard** — Live KPI summary cards, On-Time Delivery chart, Payment Status chart, Recent POs, Flagged Vendors.
3. **Vendor Management** — Register, search, edit/update profiles & status, admin delete protection.
4. **Purchase Orders** — Auto PO numbering (`PO-YYYY-XXXX`), item line, auto-calculated total, status updates & filters.
5. **Delivery Tracking** — Record deliveries, received/accepted quantities, automatic delay calculation.
6. **Payment Records & Accounts Ledger** — Internal record-keeping ledger (non-gateway per Synopsis §7), balance preview, settlement progress, status updates, and printable Payment Vouchers.
7. **Vendor Performance Analytics** — On-time delivery rate, average delay, acceptance rate, composite score, and K-Means clustering visualisation.
8. **Vendor Risk Prediction & Clustering** — Scikit-learn Random Forest classifier (`RF-v1.0`) trained on a documented synthetic dataset (`data/vendor_history.csv`) with chronological 80/20 split, live gauge, evaluation metrics (Accuracy, Precision, Recall, F1, ROC-AUC, Confusion Matrix), feature importances, K-Means scatter plot, and human decision-support review workflow.
9. **User & Role Management** — Admin-only account creation and activation/deactivation.

## Quick Start (Windows)
Double-click **`START_INTELLIVENDOR.bat`** — OR run in terminal:
```bat
python train_models.py
python seed_demo.py
python app.py
```
Open: **http://127.0.0.1:5000**

## Demo Credentials
| Role | Email | Password | Access |
|------|-------|----------|--------|
| Admin | `admin@intellivendor.local` | `Admin@123` | Full access + Notifications & Approvals + Users |
| Staff | `staff@intellivendor.local` | `Staff@123` | Operations, Payments & Analytics |
| Vendor Portal | `vendor@asteroffice.in` | `Vendor@123` | Scoped self-service portal (`Aster Office Solutions`) |

New supplier companies can self-register via **`/register`**, which immediately notifies the admin via the top-bar bell icon and `/notifications`.

## UPI QR Scanner Configuration
Payments includes a live, **100% offline ISO/IEC 18004 SVG QR generator** (`qr_util.py`) supporting GPay, PhonePe, Paytm, and BHIM. Set your presentation UPI ID in `.env`:
```env
COMPANY_UPI_ID=yourname@okaxis
COMPANY_UPI_NAME=IntelliVendor Procurement
```

## Switching from SQLite to MySQL (Optional)
SQLite (`data/intellivendor.db`) runs out of the box with zero setup. To use MySQL 8+:
1. Install optional packages: `pip install PyMySQL python-dotenv`
2. Run `schema_mysql.sql` in MySQL Workbench / phpMyAdmin.
3. Set in `.env`:
   ```env
   DATABASE_URL=mysql+pymysql://root:YOUR_PASSWORD@localhost:3306/intellivendor
   ```
4. Run `python seed_demo.py` and `python app.py`.

## Academic Honesty Note
Demo vendor/order/delivery/payment entries are sample presentation records. The Random Forest model trains on a reproducible synthetic historical dataset (`data/vendor_history.csv`, 600 records) using a chronological 80/20 split so metrics are genuine and verifiable, and predictions remain **decision-support outputs** reviewed by authorised users.

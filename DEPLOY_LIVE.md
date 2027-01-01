# Publishing IntelliVendor Live Online (Free `https://` URL)

**Current Live Website:** https://intellivendor-dn2c.onrender.com  
**GitHub Repository:** https://github.com/robinroy2005mail-code/intellivendor

Every push to the `main` branch on GitHub automatically redeploys on Render.

Your project is already prepared for one-click cloud hosting with **Render** (free tier) or **PythonAnywhere**.

## Option 1: Free Public URL on Render (Recommended — ~3 Minutes)
1. Create a free repository on **https://github.com/new** named `intellivendor`.
2. Push this folder (already Git-initialized and committed) from PowerShell inside `c:\Users\hp\Desktop\project`:
   ```powershell
   git remote add origin https://github.com/YOUR_USERNAME/intellivendor.git
   git branch -M main
   git push -u origin main
   ```
3. Sign in to **https://render.com** (free, sign in with GitHub).
4. Click **New + → Blueprint**, select your `intellivendor` repository — Render automatically detects **`render.yaml`**, installs dependencies, trains `RF-v1.0`, seeds the database, and launches your live site at:
   ```
   https://intellivendor.onrender.com
   ```
   *(Optionally edit `COMPANY_UPI_ID` in Render → Environment to your real UPI ID.)*

> **Free-tier note:** Render free SQLite storage resets whenever the service restarts or redeploys (demo accounts and records auto-reseed cleanly). For permanent cloud records across redeploys, connect a free external MySQL database (e.g., Aiven / Railway MySQL) via `DATABASE_URL=mysql+pymysql://...` in Render's Environment tab.

## Option 2: Instant Local Presentation (No Internet Required)
Double-click **`START_INTELLIVENDOR.bat`** and open:
- **http://127.0.0.1:5000**

## Demo Accounts
| Role | Email | Password |
|------|-------|----------|
| Admin | `admin@intellivendor.local` | `Admin@123` |
| Staff | `staff@intellivendor.local` | `Staff@123` |
| Vendor Portal | `vendor@asteroffice.in` | `Vendor@123` |

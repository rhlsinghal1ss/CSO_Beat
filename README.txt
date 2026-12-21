G.R. TRADERS - CAMPA BEAT MANAGEMENT SYSTEM
=============================================

SETUP
1. Install Python 3.10 or newer.
2. Extract this ZIP into a permanent folder.
3. Open Command Prompt in that folder.
4. Run:  install.bat
5. Run:  start.bat
6. Open the URL shown by Streamlit (normally http://localhost:8501).

INITIAL ADMIN LOGIN
Username: admin
Password: ChangeMe@123

IMPORTANT: Immediately sign in and change the default admin password.
Use Admin > Account Management to create CSO and ASE/ASM accounts.
Admin > Product Management is used to maintain the active Campa product list.

DATA STORAGE
- MasterData.xlsx: users, beats, outlets, products and audit log.
- Sales_YYYYMM.xlsx: separate sales workbook for each month.
- All files are created in the "data" folder by default.
- To store data elsewhere, set environment variable GR_BEAT_DATA_DIR to the desired folder before starting the app.
  Example (Windows CMD):
  set GR_BEAT_DATA_DIR=D:\GR_Campa_Data
  streamlit run app.py

NETWORK ACCESS
For use on a trusted local network, run:
  streamlit run app.py --server.address 0.0.0.0
Then other devices on the same network can open http://MAIN-PC-IP:8501.
Do not expose this basic deployment directly to the public internet. Use a secure VPN or managed hosting with HTTPS and proper access controls.

ROLE ACCESS
CSO: Daily Sale, Beat Plan, Sale History, My Reports, My Profile.
ASE/ASM: Reports across CSOs.
Admin: Reports, Account Management, Product Management.

IMPORTANT IMPLEMENTATION NOTES
- Beat plan and outlet records are owned by the CSO account that creates them.
- A CSO can assign one beat to multiple weekdays and can maintain multiple outlets in a beat.
- Daily Sale defaults to a beat containing today's weekday. If multiple beats match, the first active beat is selected; the CSO can change it.
- Sale quantities are recorded as units of the product's configured unit (e.g. cases).
- Sale corrections create a new sale record and log the correction action. The initial implementation logs the reason and action in AuditLog; it is not a full immutable before/after revision ledger.
- Deactivating a beat also deactivates its outlets. Deactivating products/accounts preserves historical data.
- Excel is suitable for a small team on a shared, reliable file system. It is not a transactional multi-user database. Avoid simultaneous writes from multiple PCs over unreliable network shares. For heavier concurrent use, migrate the storage layer to SQLite/PostgreSQL while retaining Excel exports.
- Back up the complete data folder regularly.

MONTH-END
Sales are written to Sales_YYYYMM.xlsx based on the sale date. A new month automatically creates a new workbook on the first saved sale for that month. MasterData.xlsx remains the central master workbook.

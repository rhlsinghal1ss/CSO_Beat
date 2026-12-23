import hashlib
import hmac
import secrets
from datetime import date, datetime
from io import BytesIO

import gspread
import pandas as pd
import streamlit as st
from google.oauth2.credentials import Credentials
from google.auth.transport.requests import Request
from googleapiclient.discovery import build
from openpyxl.utils import get_column_letter

APP_TITLE = "G.R. Traders | Campa Beat Management"
MASTER_SPREADSHEET_NAME = "G.R. Traders MasterData"

MASTER_TABS = {
    "Users": [
        "username", "password_hash", "role", "name",
        "mobile", "address", "active", "created_at"
    ],
    "Products": [
        "product_id", "product_name", "sku", "unit",
        "active", "created_at"
    ],
    "AuditLog": [
        "timestamp", "username", "action", "entity",
        "record_id", "details"
    ],
}

BEAT_TABS = {
    "Beats": [
        "beat_id", "username", "beat_name", "beat_days",
        "active", "created_at"
    ],
    "Outlets": [
        "outlet_id", "username", "beat_id", "outlet_name",
        "owner_name", "mobile", "address", "active",
        "created_at"
    ],
}

SALES_COLS = [
    "sale_id", "sale_date", "username", "cso_name",
    "beat_id", "beat_name", "outlet_id", "outlet_name",
    "product_id", "product_name", "quantity",
    "created_at", "updated_at", "updated_by", "status",
    "sale_type", "nil_reason",
]

NIL_REASONS = [
    "Stock not available",
    "Outlet closed",
    "Owner not available",
    "Credit issue",
    "Wholesale supply",
    "Any dispute",
    "Other",
]

DISPLAY_NAMES = {
    "sale_id": "Sale ID",
    "sale_date": "Sale Date",
    "username": "Username",
    "cso_name": "CSO Name",
    "beat_id": "Beat ID",
    "beat_name": "Beat Name",
    "outlet_id": "Outlet ID",
    "outlet_name": "Outlet Name",
    "product_id": "Product ID",
    "product_name": "Product Name",
    "quantity": "Quantity (Cases)",
    "created_at": "Created At",
    "updated_at": "Updated At",
    "updated_by": "Updated By",
    "status": "Status",
    "sale_type": "Call Type",
    "nil_reason": "NIL Reason",
}

st.set_page_config(
    page_title=APP_TITLE,
    page_icon="🥤",
    layout="wide",
)


# ---------------------------------------------------------------------
# Password helpers
# ---------------------------------------------------------------------

def pw_hash(password, salt=None):
    salt = salt or secrets.token_hex(16)
    digest = hashlib.pbkdf2_hmac(
        "sha256", password.encode(),
        salt.encode(), 180000
    ).hex()
    return f"{salt}${digest}"


def pw_check(password, stored):
    try:
        salt, digest = stored.split("$", 1)
        return hmac.compare_digest(
            pw_hash(password, salt).split("$", 1)[1],
            digest,
        )
    except Exception:
        return False


# ---------------------------------------------------------------------
# Google auth and folder helpers
# ---------------------------------------------------------------------

def _google_secret(name, required=False):
    try:
        return st.secrets["google"][name]
    except Exception:
        if required:
            st.error(
                "Missing [google] drive_folder_id "
                "in Streamlit secrets."
            )
            st.stop()
        return ""


def drive_folder_id():
    value = _google_secret(
        "drive_folder_id", required=True
    )
    value = str(value).strip()
    if not value:
        st.error(
            "Missing drive_folder_id in [google] secrets."
        )
        st.stop()
    return value


def master_spreadsheet_id_optional():
    value = _google_secret(
        "master_spreadsheet_id",
        required=False,
    )
    return str(value).strip() if value else ""


GOOGLE_SCOPES = [
    "https://www.googleapis.com/auth/spreadsheets",
    "https://www.googleapis.com/auth/drive",
]


@st.cache_resource(show_spinner="Connecting to Google...")
def google_credentials():
    """Build refreshable OAuth credentials for the owner's Gmail account.

    Required Streamlit secrets:
      [google_oauth]
      client_id = "..."
      client_secret = "..."
      refresh_token = "..."
    """
    try:
        oauth = st.secrets["google_oauth"]
        client_id = str(oauth["client_id"]).strip()
        client_secret = str(oauth["client_secret"]).strip()
        refresh_token = str(oauth["refresh_token"]).strip()
    except Exception:
        st.error(
            "Google OAuth is not configured. Add [google_oauth] with "
            "client_id, client_secret and refresh_token to Streamlit secrets."
        )
        st.stop()

    if not all((client_id, client_secret, refresh_token)):
        st.error(
            "Google OAuth secrets are incomplete. Check client_id, "
            "client_secret and refresh_token in [google_oauth]."
        )
        st.stop()

    info = {
        "client_id": client_id,
        "client_secret": client_secret,
        "refresh_token": refresh_token,
        "token_uri": "https://oauth2.googleapis.com/token",
        "type": "authorized_user",
    }
    creds = Credentials.from_authorized_user_info(
        info,
        scopes=GOOGLE_SCOPES,
    )
    # Refresh now so configuration/consent problems are reported clearly.
    if not creds.valid:
        creds.refresh(Request())
    return creds


@st.cache_resource(show_spinner=False)
def google_client():
    return gspread.authorize(google_credentials())


@st.cache_resource(show_spinner=False)
def drive_service():
    return build(
        "drive", "v3",
        credentials=google_credentials(),
        cache_discovery=False,
    )


def safe_key(value):
    text = "".join(
        ch if ch.isalnum() else "_"
        for ch in str(value)
    )
    return text[:60] or "x"


def ensure_folder(name, parent_id):
    svc = drive_service()
    try:
        result = svc.files().list(
            q=(
                "mimeType="
                "'application/vnd.google-apps.folder' "
                f"and '{parent_id}' in parents "
                "and trashed=false"
            ),
            fields="files(id, name)",
            pageSize=100,
        ).execute()
        for f in result.get("files", []):
            if f.get("name") == name:
                return f["id"]
    except Exception:
        pass
    metadata = {
        "name": name,
        "mimeType":
            "application/vnd.google-apps.folder",
        "parents": [parent_id],
    }
    folder = svc.files().create(
        body=metadata, fields="id"
    ).execute()
    return folder["id"]


def cso_folder(username):
    key = f"_cso_folder_{safe_key(username)}"
    if key in st.session_state:
        return st.session_state[key]
    fid = ensure_folder(
        safe_key(username),
        drive_folder_id(),
    )
    st.session_state[key] = fid
    return fid


def list_cso_folder_ids():
    root = drive_folder_id()
    ids = [root]
    try:
        svc = drive_service()
        result = svc.files().list(
            q=(
                "mimeType="
                "'application/vnd.google-apps.folder' "
                f"and '{root}' in parents "
                "and trashed=false"
            ),
            fields="files(id, name)",
            pageSize=100,
        ).execute()
        for f in result.get("files", []):
            ids.append(f["id"])
    except Exception:
        pass
    return ids


# ---------------------------------------------------------------------
# Master spreadsheet
# ---------------------------------------------------------------------

def _ensure_header(ws, headers):
    values = ws.get_all_values()
    if values and values[0] == headers:
        return
    if not values or all(
        not str(v).strip() for v in values[0]
    ):
        ws.update([headers])
        return
    records = ws.get_all_records(default_blank="")
    df = pd.DataFrame(records)
    for c in headers:
        if c not in df.columns:
            df[c] = ""
    clean_rows = (
        df[headers].fillna("")
        .astype(str).values.tolist()
    )
    ws.clear()
    ws.resize(
        rows=max(len(clean_rows) + 1, 1000),
        cols=max(len(headers), 1),
    )
    ws.update([headers] + clean_rows)


@st.cache_resource(
    show_spinner="Opening master workbook..."
)
def master_spreadsheet():
    gc = google_client()
    folder_id = drive_folder_id()
    configured_id = (
        master_spreadsheet_id_optional()
    )
    if configured_id:
        ss = gc.open_by_key(configured_id)
    else:
        files = gc.list_spreadsheet_files(
            title=MASTER_SPREADSHEET_NAME,
            folder_id=folder_id,
        )
        if files:
            ss = gc.open_by_key(files[0]["id"])
        else:
            ss = gc.create(
                MASTER_SPREADSHEET_NAME,
                folder_id=folder_id,
            )
    for tab, headers in MASTER_TABS.items():
        try:
            ws = ss.worksheet(tab)
        except gspread.WorksheetNotFound:
            ws = ss.add_worksheet(
                title=tab,
                rows=1000,
                cols=len(headers),
            )
        _ensure_header(ws, headers)
    return ss


def read_master(tab):
    ss = master_spreadsheet()
    ws = ss.worksheet(tab)
    records = ws.get_all_records(default_blank="")
    df = pd.DataFrame(records)
    headers = MASTER_TABS[tab]
    for c in headers:
        if c not in df.columns:
            df[c] = ""
    return df[headers]


def write_master(tab, df):
    ss = master_spreadsheet()
    ws = ss.worksheet(tab)
    headers = MASTER_TABS[tab]
    work = df.copy()
    for c in headers:
        if c not in work.columns:
            work[c] = ""
    values = (
        [headers]
        + work[headers]
        .fillna("")
        .astype(str)
        .values.tolist()
    )
    ws.clear()
    ws.resize(
        rows=max(len(values), 1000),
        cols=max(len(headers), 1),
    )
    ws.update(values)


def log_action(
    username, action, entity,
    record_id="", details=""
):
    ss = master_spreadsheet()
    ws = ss.worksheet("AuditLog")
    ws.append_row(
        [
            datetime.now().isoformat(
                timespec="seconds"
            ),
            str(username),
            str(action),
            str(entity),
            str(record_id),
            str(details),
        ],
        value_input_option="RAW",
    )


# ---------------------------------------------------------------------
# Per-CSO BeatData spreadsheet
# ---------------------------------------------------------------------

@st.cache_resource(show_spinner=False)
def _beat_ss_cached(username):
    folder_id = cso_folder(username)
    title = f"BeatData_{safe_key(username)}"
    gc = google_client()
    files = gc.list_spreadsheet_files(
        title=title,
        folder_id=folder_id,
    )
    if files:
        ss = gc.open_by_key(files[0]["id"])
    else:
        ss = gc.create(title, folder_id=folder_id)
    for tab, headers in BEAT_TABS.items():
        try:
            ws = ss.worksheet(tab)
        except gspread.WorksheetNotFound:
            ws = ss.add_worksheet(
                title=tab,
                rows=1000,
                cols=len(headers),
            )
        _ensure_header(ws, headers)
    return ss


def beat_spreadsheet(username):
    return _beat_ss_cached(username)


def _find_beat_ss(username):
    folder_id = cso_folder(username)
    title = f"BeatData_{safe_key(username)}"
    gc = google_client()
    files = gc.list_spreadsheet_files(
        title=title,
        folder_id=folder_id,
    )
    if files:
        return gc.open_by_key(files[0]["id"])
    return None


def read_beat_tab(username, tab):
    ss = _find_beat_ss(username)
    if ss is None:
        return pd.DataFrame(
            columns=BEAT_TABS[tab]
        )
    try:
        ws = ss.worksheet(tab)
    except gspread.WorksheetNotFound:
        return pd.DataFrame(
            columns=BEAT_TABS[tab]
        )
    records = ws.get_all_records(
        default_blank=""
    )
    df = pd.DataFrame(records)
    for c in BEAT_TABS[tab]:
        if c not in df.columns:
            df[c] = ""
    return df[BEAT_TABS[tab]]


def write_beat_tab(username, tab, df):
    ss = beat_spreadsheet(username)
    ws = ss.worksheet(tab)
    headers = BEAT_TABS[tab]
    work = df.copy()
    for c in headers:
        if c not in work.columns:
            work[c] = ""
    values = (
        [headers]
        + work[headers]
        .fillna("")
        .astype(str)
        .values.tolist()
    )
    ws.clear()
    ws.resize(
        rows=max(len(values), 1000),
        cols=max(len(headers), 1),
    )
    ws.update(values)


# ---------------------------------------------------------------------
# Per-CSO, per-month Sales spreadsheets
# ---------------------------------------------------------------------

def empty_sales():
    return pd.DataFrame(columns=SALES_COLS)


def _sales_ws(ss):
    try:
        ws = ss.worksheet("Sales")
    except gspread.WorksheetNotFound:
        ws = ss.sheet1
    values = ws.get_all_values()
    if values and values[0] == SALES_COLS:
        return ws
    records = ws.get_all_records(default_blank="")
    df = pd.DataFrame(records)
    for c in SALES_COLS:
        if c not in df.columns:
            df[c] = ""
    df["sale_type"] = (
        df["sale_type"].replace("", "Sale")
    )
    clean_rows = (
        df[SALES_COLS]
        .fillna("")
        .astype(str)
        .values.tolist()
    )
    ws.clear()
    ws.resize(
        rows=max(len(clean_rows) + 1, 1000),
        cols=max(len(SALES_COLS), 1),
    )
    ws.update([SALES_COLS] + clean_rows)
    return ws


def sales_spreadsheet(
    username, month, create=True
):
    folder_id = cso_folder(username)
    title = (
        f"Sales_{safe_key(username)}_{month}"
    )
    gc = google_client()
    files = gc.list_spreadsheet_files(
        title=title,
        folder_id=folder_id,
    )
    if files:
        return gc.open_by_key(files[0]["id"])
    if not create:
        return None
    ss = gc.create(title, folder_id=folder_id)
    ws = ss.sheet1
    ws.update_title("Sales")
    ws.update([SALES_COLS])
    return ss


def read_sales(username, month):
    ss = sales_spreadsheet(
        username, month, create=False
    )
    if ss is None:
        return empty_sales()
    ws = _sales_ws(ss)
    records = ws.get_all_records(
        default_blank=""
    )
    df = pd.DataFrame(records)
    for c in SALES_COLS:
        if c not in df.columns:
            df[c] = ""
    return df[SALES_COLS]


def append_sale_rows(username, month, rows):
    if not rows:
        return
    ss = sales_spreadsheet(
        username, month, create=True
    )
    ws = _sales_ws(ss)
    values = [
        [str(r.get(c, "")) for c in SALES_COLS]
        for r in rows
    ]
    ws.append_rows(
        values, value_input_option="RAW"
    )


def write_sales(username, month, df):
    ss = sales_spreadsheet(
        username, month, create=True
    )
    ws = _sales_ws(ss)
    work = df.copy()
    for c in SALES_COLS:
        if c not in work.columns:
            work[c] = ""
    values = (
        [SALES_COLS]
        + work[SALES_COLS]
        .fillna("")
        .astype(str)
        .values.tolist()
    )
    ws.clear()
    ws.resize(
        rows=max(len(values), 1000),
        cols=max(len(SALES_COLS), 1),
    )
    ws.update(values)


def month_keys(start, end):
    if not start or not end:
        return None
    if start > end:
        start, end = end, start
    keys = set()
    y, m = start.year, start.month
    while (y, m) <= (end.year, end.month):
        keys.add(f"{y}{m:02d}")
        m += 1
        if m == 13:
            m = 1
            y += 1
    return keys


def _sales_files(username=None, months=None):
    gc = google_client()
    if username:
        folder_ids = [cso_folder(username)]
    else:
        folder_ids = list_cso_folder_ids()
    out = []
    for fid in folder_ids:
        try:
            files = gc.list_spreadsheet_files(
                folder_id=fid
            )
        except Exception:
            continue
        for f in files:
            name = str(f.get("name", ""))
            if not name.startswith("Sales_"):
                continue
            month = name.split("_")[-1]
            if (
                len(month) != 6
                or not month.isdigit()
            ):
                continue
            if months and month not in months:
                continue
            out.append((month, f["id"]))
    return out


def all_sales(
    start=None, end=None, username=None
):
    months = (
        month_keys(start, end)
        if start and end else None
    )
    files = _sales_files(
        username=username, months=months
    )
    frames = []
    for month, file_id in files:
        ss = google_client().open_by_key(
            file_id
        )
        ws = _sales_ws(ss)
        records = ws.get_all_records(
            default_blank=""
        )
        if not records:
            continue
        df = pd.DataFrame(records)
        for c in SALES_COLS:
            if c not in df.columns:
                df[c] = ""
        frames.append(df[SALES_COLS])
    if not frames:
        return empty_sales()
    df = pd.concat(frames, ignore_index=True)
    df = df[
        df["status"].astype(str).str.lower()
        != "deleted"
    ]
    df["sale_date_dt"] = pd.to_datetime(
        df["sale_date"], errors="coerce"
    )
    if start:
        df = df[
            df["sale_date_dt"].dt.date >= start
        ]
    if end:
        df = df[
            df["sale_date_dt"].dt.date <= end
        ]
    df["sale_type"] = (
        df["sale_type"]
        .astype(str).str.strip()
        .replace("", "Sale")
    )
    return df.drop(
        columns=["sale_date_dt"],
        errors="ignore",
    )


# ---------------------------------------------------------------------
# Migration from old structure
# ---------------------------------------------------------------------

def _migrate_legacy_data():
    try:
        # 1) Migrate beats/outlets from master
        ss = master_spreadsheet()
        legacy_beats = []
        legacy_outlets = []
        try:
            ws = ss.worksheet("Beats")
            if len(ws.get_all_values()) > 1:
                legacy_beats = ws.get_all_records(
                    default_blank=""
                )
        except gspread.WorksheetNotFound:
            pass
        try:
            ws = ss.worksheet("Outlets")
            if len(ws.get_all_values()) > 1:
                legacy_outlets = (
                    ws.get_all_records(
                        default_blank=""
                    )
                )
        except gspread.WorksheetNotFound:
            pass

        if legacy_beats or legacy_outlets:
            usernames = set()
            for r in legacy_beats:
                if r.get("username"):
                    usernames.add(r["username"])
            for r in legacy_outlets:
                if r.get("username"):
                    usernames.add(r["username"])
            for uname in usernames:
                ub = [
                    r for r in legacy_beats
                    if r.get("username") == uname
                ]
                uo = [
                    r for r in legacy_outlets
                    if r.get("username") == uname
                ]
                if ub:
                    existing = read_beat_tab(
                        uname, "Beats"
                    )
                    if existing.empty:
                        df = pd.DataFrame(ub)
                        for c in BEAT_TABS["Beats"]:
                            if c not in df.columns:
                                df[c] = ""
                        write_beat_tab(
                            uname, "Beats",
                            df[BEAT_TABS["Beats"]],
                        )
                if uo:
                    existing = read_beat_tab(
                        uname, "Outlets"
                    )
                    if existing.empty:
                        df = pd.DataFrame(uo)
                        for c in BEAT_TABS["Outlets"]:
                            if c not in df.columns:
                                df[c] = ""
                        write_beat_tab(
                            uname, "Outlets",
                            df[BEAT_TABS["Outlets"]],
                        )
            if legacy_beats:
                ws = ss.worksheet("Beats")
                ws.clear()
                ws.update([BEAT_TABS["Beats"]])
            if legacy_outlets:
                ws = ss.worksheet("Outlets")
                ws.clear()
                ws.update([BEAT_TABS["Outlets"]])

        # 2) Move / merge legacy sales files from root
        root = drive_folder_id()
        gc = google_client()
        svc = drive_service()
        try:
            files = gc.list_spreadsheet_files(
                folder_id=root
            )
        except Exception:
            files = []
        for f in files:
            name = str(f.get("name", ""))
            if not name.startswith("Sales_"):
                continue
            parts = name.split("_")
            file_id = f["id"]

            # Pattern: Sales_<user>_<YYYYMM>
            if (
                len(parts) == 3
                and len(parts[2]) == 6
                and parts[2].isdigit()
            ):
                uname = parts[1]
                try:
                    target = cso_folder(uname)
                    meta = svc.files().get(
                        fileId=file_id,
                        fields="parents",
                    ).execute()
                    parents = meta.get("parents", [])
                    if (
                        target not in parents
                        and parents
                    ):
                        svc.files().update(
                            fileId=file_id,
                            addParents=target,
                            removeParents=",".join(
                                parents
                            ),
                            fields="id",
                        ).execute()
                except Exception:
                    pass

            # Pattern: Sales_<user>_<beat>_<YYYYMM>
            elif (
                len(parts) == 4
                and len(parts[3]) == 6
                and parts[3].isdigit()
            ):
                uname = parts[1]
                month = parts[3]
                try:
                    src = gc.open_by_key(file_id)
                    ws = _sales_ws(src)
                    records = ws.get_all_records(
                        default_blank=""
                    )
                    if records:
                        df_src = pd.DataFrame(
                            records
                        )
                        for c in SALES_COLS:
                            if c not in df_src.columns:
                                df_src[c] = ""
                        df_src = df_src[SALES_COLS]
                        existing = read_sales(
                            uname, month
                        )
                        if existing.empty:
                            write_sales(
                                uname, month,
                                df_src,
                            )
                        else:
                            combined = pd.concat(
                                [existing, df_src],
                                ignore_index=True,
                            )
                            combined = (
                                combined.drop_duplicates(
                                    subset=["sale_id"],
                                    keep="last",
                                )
                            )
                            write_sales(
                                uname, month,
                                combined,
                            )
                    svc.files().delete(
                        fileId=file_id
                    ).execute()
                except Exception:
                    pass
    except Exception:
        pass


# ---------------------------------------------------------------------
# Setup and seed
# ---------------------------------------------------------------------

def ensure_setup():
    users = read_master("Users")
    if users.empty:
        users = pd.DataFrame(
            [[
                "admin",
                pw_hash("ChangeMe@123"),
                "Admin",
                "Administrator",
                "",
                "",
                "Yes",
                datetime.now().isoformat(
                    timespec="seconds"
                ),
            ]],
            columns=MASTER_TABS["Users"],
        )
        write_master("Users", users)
    products = read_master("Products")
    if products.empty:
        now = datetime.now().isoformat(
            timespec="seconds"
        )
        products = pd.DataFrame(
            [
                [
                    "P001", "Campa Cola 200ml",
                    "", "Bottle", "Yes", now,
                ],
                [
                    "P002", "Campa Orange 200ml",
                    "", "Bottle", "Yes", now,
                ],
            ],
            columns=MASTER_TABS["Products"],
        )
        write_master("Products", products)
    _migrate_legacy_data()


# ---------------------------------------------------------------------
# General helpers
# ---------------------------------------------------------------------

def active(df):
    if df.empty:
        return df
    return df[
        df["active"]
        .astype(str).str.lower()
        .isin(["yes", "true", "1"])
    ]


def sidebar_user(user):
    st.sidebar.markdown("### G.R. Traders")
    st.sidebar.caption(
        "Campa Beat Management"
    )
    st.sidebar.write(f"**{user['name']}**")
    st.sidebar.caption(
        f"{user['role']} · @{user['username']}"
    )
    st.sidebar.divider()
    if st.sidebar.button(
        "Log out", use_container_width=True
    ):
        st.session_state.clear()
        st.rerun()


def metrics_tuple(df):
    if df.empty:
        return 0.0, 0, 0
    qty = pd.to_numeric(
        df["quantity"], errors="coerce"
    ).fillna(0)
    sale_type = (
        df["sale_type"]
        .astype(str).str.upper()
        .replace("", "SALE")
    )
    is_sale = sale_type.eq("SALE")
    total_cases = float(qty[is_sale].sum())
    total_calls = int(
        df["sale_id"].nunique()
    )
    productive_calls = int(
        df.loc[
            is_sale & (qty > 0), "sale_id"
        ].nunique()
    )
    return (
        total_cases,
        total_calls,
        productive_calls,
    )


def metric_row(df):
    (
        total_cases, total_calls,
        productive_calls,
    ) = metrics_tuple(df)
    a, b, c = st.columns(3)
    a.metric(
        "Total Cases Sold",
        f"{total_cases:,.0f}",
    )
    b.metric(
        "Total Calls (Outlets Visited)",
        f"{total_calls:,}",
    )
    c.metric(
        "Total Productive Calls "
        "(Outlets with Sale)",
        f"{productive_calls:,}",
    )


def _existing_entry_for_day(
    username, outlet_id, day
):
    df = read_sales(
        username, day.strftime("%Y%m")
    )
    if df.empty:
        return df
    return df[
        (df["outlet_id"] == outlet_id)
        & (df["sale_date"] == day.isoformat())
        & (
            df["status"].astype(str).str.lower()
            != "deleted"
        )
    ]


# ---------------------------------------------------------------------
# Login
# ---------------------------------------------------------------------

def login():
    st.title("🥤 G.R. Traders")
    st.subheader(
        "Campa Beat Management System"
    )
    with st.form("login_form"):
        username = st.text_input("Username")
        password = st.text_input(
            "Password", type="password"
        )
        submit = st.form_submit_button(
            "Sign in",
            use_container_width=True,
        )
    if submit:
        users = active(read_master("Users"))
        match = users[
            users["username"].str.lower()
            == username.strip().lower()
        ]
        if not match.empty and pw_check(
            password,
            match.iloc[0]["password_hash"],
        ):
            row = match.iloc[0].to_dict()
            st.session_state.user = {
                k: row[k]
                for k in [
                    "username", "role",
                    "name", "mobile",
                    "address",
                ]
            }
            st.rerun()
        else:
            st.error(
                "Invalid username or password, "
                "or account is inactive."
            )
    st.caption(
        "Default first-time login: "
        "admin / ChangeMe@123. "
        "Change the password immediately."
    )


# ---------------------------------------------------------------------
# CSO profile
# ---------------------------------------------------------------------

def cso_profile(user):
    st.subheader("My Profile")
    users = read_master("Users")
    idx = users.index[
        users["username"] == user["username"]
    ]
    if len(idx) == 0:
        st.error("Profile not found.")
        return
    r = users.loc[idx[0]]
    with st.form("profile"):
        name = st.text_input(
            "CSO Name", r["name"]
        )
        mobile = st.text_input(
            "Mobile Number", r["mobile"]
        )
        address = st.text_area(
            "Address", r["address"]
        )
        password = st.text_input(
            "Change password "
            "(leave blank to keep current)",
            type="password",
        )
        ok = st.form_submit_button(
            "Save profile"
        )
    if ok:
        users.loc[
            idx[0],
            ["name", "mobile", "address"],
        ] = [name, mobile, address]
        if password:
            users.loc[
                idx[0], "password_hash"
            ] = pw_hash(password)
        write_master("Users", users)
        st.session_state.user.update(
            name=name,
            mobile=mobile,
            address=address,
        )
        log_action(
            user["username"],
            "UPDATE", "User",
            user["username"],
            "Profile updated",
        )
        st.success("Profile updated.")


# ---------------------------------------------------------------------
# Beat plan (per-CSO beat data, with outlet status)
# ---------------------------------------------------------------------

def beat_plan(user):
    st.subheader("Beat Plan Management")
    beats = read_beat_tab(
        user["username"], "Beats"
    )
    outlets = read_beat_tab(
        user["username"], "Outlets"
    )
    mine = beats[
        beats["username"] == user["username"]
    ]
    days = [
        "Monday", "Tuesday", "Wednesday",
        "Thursday", "Friday",
        "Saturday", "Sunday",
    ]

    with st.expander(
        "➕ Add a new beat",
        expanded=mine.empty,
    ):
        with st.form("add_beat"):
            bname = st.text_input("Beat name")
            bdays = st.multiselect(
                "Beat days", days
            )
            add = st.form_submit_button(
                "Add beat"
            )
        if add:
            if not bname.strip() or not bdays:
                st.error(
                    "Enter a beat name and select "
                    "at least one day."
                )
            elif (
                (
                    mine["beat_name"].str.lower()
                    == bname.strip().lower()
                )
                & (mine["active"] == "Yes")
            ).any():
                st.error(
                    "This beat already exists."
                )
            else:
                bid = (
                    "B" + secrets.token_hex(4)
                    .upper()
                )
                beats.loc[len(beats)] = [
                    bid,
                    user["username"],
                    bname.strip(),
                    ", ".join(bdays),
                    "Yes",
                    datetime.now().isoformat(
                        timespec="seconds"
                    ),
                ]
                write_beat_tab(
                    user["username"],
                    "Beats", beats,
                )
                log_action(
                    user["username"],
                    "CREATE", "Beat",
                    bid, bname,
                )
                st.success("Beat created.")
                st.rerun()

    if not mine.empty:
        for _, beat in mine.iterrows():
            with st.expander(
                f"{beat['beat_name']} · "
                f"{beat['beat_days']}"
            ):
                with st.form(
                    f"edit_{beat['beat_id']}"
                ):
                    name = st.text_input(
                        "Beat name",
                        beat["beat_name"],
                    )
                    selected = [
                        d for d in days
                        if d in beat["beat_days"]
                    ]
                    newdays = st.multiselect(
                        "Beat days", days,
                        default=selected,
                    )
                    c1, c2 = st.columns(2)
                    update = c1.form_submit_button(
                        "Update beat"
                    )
                    delete = c2.form_submit_button(
                        "Delete beat"
                    )
                if update:
                    if (
                        not name.strip()
                        or not newdays
                    ):
                        st.error(
                            "Beat name and days "
                            "are required."
                        )
                    else:
                        beats.loc[
                            beats["beat_id"]
                            == beat["beat_id"],
                            [
                                "beat_name",
                                "beat_days",
                            ],
                        ] = [
                            name.strip(),
                            ", ".join(newdays),
                        ]
                        write_beat_tab(
                            user["username"],
                            "Beats", beats,
                        )
                        log_action(
                            user["username"],
                            "UPDATE", "Beat",
                            beat["beat_id"],
                            name,
                        )
                        st.rerun()
                if delete:
                    beats.loc[
                        beats["beat_id"]
                        == beat["beat_id"],
                        "active",
                    ] = "No"
                    outlets.loc[
                        outlets["beat_id"]
                        == beat["beat_id"],
                        "active",
                    ] = "No"
                    write_beat_tab(
                        user["username"],
                        "Beats", beats,
                    )
                    write_beat_tab(
                        user["username"],
                        "Outlets", outlets,
                    )
                    log_action(
                        user["username"],
                        "DELETE", "Beat",
                        beat["beat_id"],
                        "Beat and its outlets "
                        "deactivated",
                    )
                    st.rerun()

    st.divider()
    st.markdown("#### Outlet management")
    active_beats = active(mine)
    if active_beats.empty:
        st.info(
            "Create a beat before adding outlets."
        )
        return

    with st.expander("➕ Add outlet"):
        with st.form("add_outlet"):
            beatid = st.selectbox(
                "Beat",
                active_beats["beat_id"],
                format_func=lambda x: (
                    active_beats.loc[
                        active_beats["beat_id"]
                        == x, "beat_name"
                    ].iloc[0]
                ),
            )
            oname = st.text_input("Outlet name")
            owner = st.text_input(
                "Owner's name"
            )
            mobile = st.text_input(
                "Mobile number"
            )
            address = st.text_input(
                "Address (optional)"
            )
            add = st.form_submit_button(
                "Add outlet"
            )
        if add:
            if not oname.strip():
                st.error(
                    "Outlet name is required."
                )
            else:
                oid = (
                    "O" + secrets.token_hex(4)
                    .upper()
                )
                outlets.loc[len(outlets)] = [
                    oid,
                    user["username"],
                    beatid,
                    oname.strip(),
                    owner,
                    mobile,
                    address,
                    "Yes",
                    datetime.now().isoformat(
                        timespec="seconds"
                    ),
                ]
                write_beat_tab(
                    user["username"],
                    "Outlets", outlets,
                )
                log_action(
                    user["username"],
                    "CREATE", "Outlet",
                    oid, oname,
                )
                st.success("Outlet added.")
                st.rerun()

    mineout = outlets[
        outlets["username"] == user["username"]
    ]
    if not mineout.empty:
        st.markdown(
            "#### Edit or deactivate outlets"
        )
        options = mineout["outlet_id"].tolist()
        oid = st.selectbox(
            "Select outlet",
            options,
            format_func=lambda x: (
                mineout.loc[
                    mineout["outlet_id"] == x,
                    "outlet_name",
                ].iloc[0]
            ),
            key="outlet_edit_select",
        )
        o = mineout[
            mineout["outlet_id"] == oid
        ].iloc[0]
        with st.form("edit_outlet"):
            bchoices = (
                active_beats["beat_id"].tolist()
            )
            bidx = (
                bchoices.index(o["beat_id"])
                if o["beat_id"] in bchoices
                else 0
            )
            newbeat = st.selectbox(
                "Beat",
                bchoices,
                index=bidx,
                format_func=lambda x: (
                    active_beats.loc[
                        active_beats["beat_id"]
                        == x, "beat_name"
                    ].iloc[0]
                ),
            )
            on = st.text_input(
                "Outlet name", o["outlet_name"]
            )
            ow = st.text_input(
                "Owner name", o["owner_name"]
            )
            mo = st.text_input(
                "Mobile", o["mobile"]
            )
            ad = st.text_input(
                "Address", o["address"]
            )
            status = st.selectbox(
                "Status",
                ["Yes", "No"],
                index=(
                    0 if o["active"] == "Yes"
                    else 1
                ),
                help=(
                    "Set to 'No' to mark this outlet "
                    "as inactive. Inactive outlets "
                    "will not appear in Daily Sale."
                ),
            )
            save = st.form_submit_button(
                "Save outlet"
            )
        if save:
            outlets.loc[
                outlets["outlet_id"] == oid,
                [
                    "beat_id",
                    "outlet_name",
                    "owner_name",
                    "mobile",
                    "address",
                    "active",
                ],
            ] = [
                newbeat, on, ow, mo, ad,
                status,
            ]
            write_beat_tab(
                user["username"],
                "Outlets", outlets,
            )
            log_action(
                user["username"],
                "UPDATE", "Outlet",
                oid, on,
            )
            st.success("Outlet saved.")
            st.rerun()


# ---------------------------------------------------------------------
# Daily sale with NIL sale
# ---------------------------------------------------------------------

def daily_sale(user):
    st.subheader("Daily Beat-wise Sale")
    today = date.today()
    weekday = today.strftime("%A")

    beats = active(
        read_beat_tab(
            user["username"], "Beats"
        )
    )
    outlets = active(
        read_beat_tab(
            user["username"], "Outlets"
        )
    )
    products = active(read_master("Products"))

    if beats.empty:
        st.warning(
            "No active beats found. "
            "Add your beat plan first."
        )
        return

    default = beats[
        beats["beat_days"].str.contains(
            weekday, case=False, na=False
        )
    ]
    options = beats["beat_id"].tolist()
    chosen = st.selectbox(
        "Select beat",
        options,
        index=(
            options.index(
                default.iloc[0]["beat_id"]
            )
            if not default.empty else 0
        ),
        format_func=lambda x: (
            beats.loc[
                beats["beat_id"] == x,
                "beat_name",
            ].iloc[0]
        ),
    )
    boutlets = outlets[
        outlets["beat_id"] == chosen
    ]
    if boutlets.empty:
        st.info(
            "No active outlets in this beat."
        )
        return

    oid = st.selectbox(
        "Select outlet",
        boutlets["outlet_id"],
        format_func=lambda x: (
            boutlets.loc[
                boutlets["outlet_id"] == x,
                "outlet_name",
            ].iloc[0]
        ),
    )
    outlet = boutlets[
        boutlets["outlet_id"] == oid
    ].iloc[0]
    beat = beats[
        beats["beat_id"] == chosen
    ].iloc[0]
    st.caption(
        f"Owner: {outlet['owner_name'] or '—'} · "
        f"Mobile: {outlet['mobile'] or '—'}"
    )

    draft = st.session_state.get("sale_draft")
    if draft and (
        draft.get("date") != today.isoformat()
        or draft.get("outlet", {}).get(
            "outlet_id"
        ) != oid
    ):
        st.session_state.pop(
            "sale_draft", None
        )
        draft = None

    mode = st.radio(
        "What happened at this outlet?",
        ["Sale", "No Sale (NIL)"],
        horizontal=True,
        key=f"mode_{oid}_{today.isoformat()}",
    )

    # -------------------------------------------------------------
    # NIL sale path
    # -------------------------------------------------------------
    if mode == "No Sale (NIL)":
        st.markdown("#### NIL sale")
        with st.form(
            f"nil_{oid}_{today.isoformat()}"
        ):
            reason = st.selectbox(
                "Reason for no sale",
                NIL_REASONS,
            )
            other = st.text_input(
                "Details (required if 'Other')"
            )
            submit_nil = st.form_submit_button(
                "Save NIL entry",
                use_container_width=True,
            )
        if submit_nil:
            final_reason = reason
            if reason == "Other":
                if not other.strip():
                    st.error(
                        "Please enter details for "
                        "'Other'."
                    )
                    return
                final_reason = (
                    f"Other - {other.strip()}"
                )
            if not _existing_entry_for_day(
                user["username"], oid, today
            ).empty:
                st.warning(
                    "An entry already exists for "
                    "this outlet today. Use Sale "
                    "History to correct it."
                )
                return
            sid = (
                "S" + secrets.token_hex(6)
                .upper()
            )
            now = datetime.now().isoformat(
                timespec="seconds"
            )
            row = {
                "sale_id": sid,
                "sale_date": today.isoformat(),
                "username": user["username"],
                "cso_name": user["name"],
                "beat_id": beat["beat_id"],
                "beat_name": beat["beat_name"],
                "outlet_id": outlet["outlet_id"],
                "outlet_name":
                    outlet["outlet_name"],
                "product_id": "",
                "product_name": "",
                "quantity": "0",
                "created_at": now,
                "updated_at": now,
                "updated_by": user["username"],
                "status": "Active",
                "sale_type": "NIL",
                "nil_reason": final_reason,
            }
            append_sale_rows(
                user["username"],
                today.strftime("%Y%m"),
                [row],
            )
            log_action(
                user["username"],
                "CREATE_NIL", "Sale", sid,
                f"{outlet['outlet_name']} · "
                f"{final_reason}",
            )
            st.session_state.pop(
                "sale_draft", None
            )
            st.success(
                "NIL sale saved successfully."
            )
            st.rerun()
        return

    # -------------------------------------------------------------
    # Normal sale path
    # -------------------------------------------------------------
    if products.empty:
        st.warning(
            "No active products. "
            "Ask Admin to add products."
        )
        return
    st.markdown("#### Enter quantity sold")
    with st.form(
        f"sale_{oid}_{today.isoformat()}"
    ):
        quantities = {}
        cols = st.columns(2)
        for i, (_, p) in enumerate(
            products.iterrows()
        ):
            with cols[i % 2]:
                quantities[
                    p["product_id"]
                ] = st.number_input(
                    f"{p['product_name']} "
                    f"({p['unit']})",
                    min_value=0,
                    step=1,
                    value=0,
                    key=(
                        f"qty_{oid}_"
                        f"{p['product_id']}_"
                        f"{today.isoformat()}"
                    ),
                )
        submit = st.form_submit_button(
            "Review and save sale",
            use_container_width=True,
        )
    if submit:
        entered = [
            (pid, int(q))
            for pid, q in quantities.items()
            if q > 0
        ]
        if not entered:
            st.warning(
                "Enter a quantity for at least "
                "one product. If nothing was "
                "sold, choose 'No Sale (NIL)'."
            )
        elif not _existing_entry_for_day(
            user["username"], oid, today
        ).empty:
            st.warning(
                "An entry already exists for "
                "this outlet today. Use Sale "
                "History to correct it."
            )
        else:
            st.session_state.sale_draft = {
                "outlet": outlet.to_dict(),
                "beat": beat.to_dict(),
                "date": today.isoformat(),
                "items": entered,
            }
            st.rerun()

    draft = st.session_state.get("sale_draft")
    if (
        draft
        and draft["outlet"]["outlet_id"] == oid
        and draft["date"] == today.isoformat()
    ):
        with st.container(border=True):
            st.warning(
                "Please confirm this sale before "
                "it is saved."
            )
            st.write(
                f"**Outlet:** "
                f"{draft['outlet']['outlet_name']}"
                f" · **Beat:** "
                f"{draft['beat']['beat_name']}"
                f" · **Date:** {draft['date']}"
            )
            pmap = products.set_index(
                "product_id"
            )["product_name"].to_dict()
            preview = pd.DataFrame(
                [
                    {
                        "Product Name": pmap.get(
                            pid, pid
                        ),
                        "Quantity (Cases)": q,
                    }
                    for pid, q in draft["items"]
                ]
            )
            st.dataframe(
                preview,
                hide_index=True,
                use_container_width=True,
            )
            c1, c2 = st.columns(2)
            if c1.button(
                "Confirm and save",
                type="primary",
                use_container_width=True,
            ):
                if not _existing_entry_for_day(
                    user["username"],
                    oid, today,
                ).empty:
                    st.error(
                        "This outlet already has "
                        "an entry for today. The "
                        "sale was not saved."
                    )
                    st.session_state.pop(
                        "sale_draft", None
                    )
                    st.rerun()
                month = (
                    draft["date"][:7]
                    .replace("-", "")
                )
                sid = (
                    "S" + secrets.token_hex(6)
                    .upper()
                )
                now = datetime.now().isoformat(
                    timespec="seconds"
                )
                rows = []
                for pid, q in draft["items"]:
                    prod = products[
                        products["product_id"]
                        == pid
                    ].iloc[0]
                    rows.append(
                        {
                            "sale_id": sid,
                            "sale_date":
                                draft["date"],
                            "username":
                                user["username"],
                            "cso_name": user["name"],
                            "beat_id":
                                draft["beat"][
                                    "beat_id"
                                ],
                            "beat_name":
                                draft["beat"][
                                    "beat_name"
                                ],
                            "outlet_id":
                                draft["outlet"][
                                    "outlet_id"
                                ],
                            "outlet_name":
                                draft["outlet"][
                                    "outlet_name"
                                ],
                            "product_id": pid,
                            "product_name":
                                prod[
                                    "product_name"
                                ],
                            "quantity": str(q),
                            "created_at": now,
                            "updated_at": now,
                            "updated_by":
                                user["username"],
                            "status": "Active",
                            "sale_type": "Sale",
                            "nil_reason": "",
                        }
                    )
                append_sale_rows(
                    user["username"],
                    month, rows,
                )
                log_action(
                    user["username"],
                    "CREATE", "Sale",
                    sid,
                    draft["outlet"][
                        "outlet_name"
                    ],
                )
                st.session_state.pop(
                    "sale_draft", None
                )
                st.success(
                    "Sale saved successfully."
                )
                st.rerun()
            if c2.button(
                "Cancel",
                use_container_width=True,
            ):
                st.session_state.pop(
                    "sale_draft", None
                )
                st.rerun()


# ---------------------------------------------------------------------
# Sale history and corrections
# ---------------------------------------------------------------------

def sale_history(user):
    st.subheader("Sale History & Corrections")
    start = st.date_input(
        "From date",
        value=date.today().replace(day=1),
        key="hist_start",
    )
    end = st.date_input(
        "To date",
        value=date.today(),
        key="hist_end",
    )
    df = all_sales(
        start, end,
        username=user["username"],
    )
    if df.empty:
        st.info(
            "No sales found for this period."
        )
        return
    show_cols = [
        "sale_date", "sale_type",
        "beat_name", "outlet_name",
        "product_name", "quantity",
        "nil_reason", "sale_id",
    ]
    show = df.rename(
        columns=DISPLAY_NAMES
    )[[DISPLAY_NAMES[c] for c in show_cols]]
    st.dataframe(
        show,
        hide_index=True,
        use_container_width=True,
    )
    ids = (
        df["sale_id"].drop_duplicates()
        .tolist()
    )
    sid = st.selectbox(
        "Select sale entry to correct",
        ids,
    )
    group = df[df["sale_id"] == sid]
    row = group.iloc[0]
    st.caption(
        f"{row['outlet_name']} · "
        f"{row['sale_date']} · "
        f"{row['beat_name']} · "
        f"{row['sale_type']}"
    )

    # NIL correction
    if (
        str(row["sale_type"]).upper()
        == "NIL"
    ):
        st.info(
            f"NIL sale · Reason: "
            f"{row['nil_reason'] or '—'}"
        )
        old_reason = (
            ""
            if pd.isna(row["nil_reason"])
            else str(row["nil_reason"]).strip()
        )
        if old_reason in NIL_REASONS:
            default_idx = NIL_REASONS.index(
                old_reason
            )
            default_details = ""
        elif old_reason.startswith(
            "Other - "
        ):
            default_idx = NIL_REASONS.index(
                "Other"
            )
            default_details = old_reason[8:]
        else:
            default_idx = 0
            default_details = old_reason
        with st.form(f"correct_nil_{sid}"):
            newdate = st.date_input(
                "Sale date",
                value=pd.to_datetime(
                    row["sale_date"]
                ).date(),
            )
            reason = st.selectbox(
                "Reason", NIL_REASONS,
                index=default_idx,
            )
            other = st.text_input(
                "Details (required if 'Other')",
                value=default_details,
            )
            save = st.form_submit_button(
                "Save NIL correction"
            )
        if save:
            if (
                reason == "Other"
                and not other.strip()
            ):
                st.error(
                    "Please enter details for "
                    "'Other'."
                )
                return
            final_reason = (
                reason if reason != "Other"
                else f"Other - {other.strip()}"
            )
            original_month = str(
                row["sale_date"]
            )[:7].replace("-", "")
            olddf = read_sales(
                user["username"],
                original_month,
            )
            olddf = olddf[
                olddf["sale_id"] != sid
            ]
            write_sales(
                user["username"],
                original_month, olddf,
            )
            now = datetime.now().isoformat(
                timespec="seconds"
            )
            new_sid = (
                "S" + secrets.token_hex(6)
                .upper()
            )
            new_row = {
                "sale_id": new_sid,
                "sale_date": newdate.isoformat(),
                "username": user["username"],
                "cso_name": user["name"],
                "beat_id": row["beat_id"],
                "beat_name": row["beat_name"],
                "outlet_id": row["outlet_id"],
                "outlet_name":
                    row["outlet_name"],
                "product_id": "",
                "product_name": "",
                "quantity": "0",
                "created_at": row["created_at"],
                "updated_at": now,
                "updated_by": user["username"],
                "status": "Active",
                "sale_type": "NIL",
                "nil_reason": final_reason,
            }
            append_sale_rows(
                user["username"],
                newdate.strftime("%Y%m"),
                [new_row],
            )
            log_action(
                user["username"],
                "CORRECT_NIL", "Sale",
                sid, final_reason,
            )
            st.success(
                "NIL correction saved."
            )
            st.rerun()
        return

    # Normal sale correction
    products = active(read_master("Products"))
    with st.form(f"correct_sale_{sid}"):
        newdate = st.date_input(
            "Sale date",
            value=pd.to_datetime(
                row["sale_date"]
            ).date(),
        )
        vals = {}
        for _, p in products.iterrows():
            old = group[
                group["product_id"]
                == p["product_id"]
            ]
            old_qty = int(
                pd.to_numeric(
                    old["quantity"],
                    errors="coerce",
                )
                .fillna(0).sum()
            )
            vals[p["product_id"]] = (
                st.number_input(
                    p["product_name"],
                    min_value=0,
                    step=1,
                    value=old_qty,
                    key=(
                        f"corr_{sid}_"
                        f"{p['product_id']}"
                    ),
                )
            )
        reason = st.text_input(
            "Reason for correction",
            placeholder="Required",
        )
        save = st.form_submit_button(
            "Save correction"
        )
    if save:
        if not reason.strip():
            st.error(
                "Please enter a correction "
                "reason."
            )
            return
        original_month = str(
            row["sale_date"]
        )[:7].replace("-", "")
        olddf = read_sales(
            user["username"], original_month
        )
        olddf = olddf[olddf["sale_id"] != sid]
        write_sales(
            user["username"],
            original_month, olddf,
        )
        prodmap = products.set_index(
            "product_id"
        )["product_name"].to_dict()
        now = datetime.now().isoformat(
            timespec="seconds"
        )
        new_sid = (
            "S" + secrets.token_hex(6)
            .upper()
        )
        rows = []
        for pid, q in vals.items():
            if q > 0:
                rows.append(
                    {
                        "sale_id": new_sid,
                        "sale_date":
                            newdate.isoformat(),
                        "username": user["username"],
                        "cso_name": user["name"],
                        "beat_id": row["beat_id"],
                        "beat_name":
                            row["beat_name"],
                        "outlet_id":
                            row["outlet_id"],
                        "outlet_name":
                            row["outlet_name"],
                        "product_id": pid,
                        "product_name":
                            prodmap.get(pid, pid),
                        "quantity": str(q),
                        "created_at":
                            row["created_at"],
                        "updated_at": now,
                        "updated_by":
                            user["username"],
                        "status": "Active",
                        "sale_type": "Sale",
                        "nil_reason": "",
                    }
                )
        if rows:
            append_sale_rows(
                user["username"],
                newdate.strftime("%Y%m"),
                rows,
            )
        log_action(
            user["username"],
            "CORRECT", "Sale",
            sid, reason,
        )
        st.success(
            "Correction saved. Previous "
            "values remain in AuditLog."
        )
        st.rerun()


# ---------------------------------------------------------------------
# Reports
# ---------------------------------------------------------------------

def _prepare_report_frames(df):
    d = df.copy()
    d["quantity_num"] = pd.to_numeric(
        d["quantity"], errors="coerce"
    ).fillna(0)
    d["sale_type_upper"] = (
        d["sale_type"].astype(str)
        .str.upper().replace("", "SALE")
    )
    sale = d[d["sale_type_upper"] == "SALE"]

    if sale.empty:
        product_df = pd.DataFrame(
            columns=["Product Name", "Cases Sold"]
        )
    else:
        product_df = (
            sale.groupby(
                "product_name", as_index=False
            )
            .agg(cases=("quantity_num", "sum"))
            .rename(
                columns={
                    "product_name": "Product Name",
                    "cases": "Cases Sold",
                }
            )
            .sort_values(
                "Cases Sold", ascending=False
            )
        )

    beat_all = (
        d.groupby(
            "beat_name", as_index=False
        )["sale_id"].nunique()
        .rename(
            columns={
                "beat_name": "Beat Name",
                "sale_id": "Total Calls",
            }
        )
    )
    if sale.empty:
        beat_prod = pd.DataFrame(
            columns=[
                "Beat Name",
                "Productive Calls",
                "Cases Sold",
            ]
        )
    else:
        beat_prod = (
            sale[sale["quantity_num"] > 0]
            .groupby(
                "beat_name", as_index=False
            )
            .agg(
                productive=(
                    "sale_id", "nunique"
                ),
                cases=("quantity_num", "sum"),
            )
            .rename(
                columns={
                    "beat_name": "Beat Name",
                    "productive":
                        "Productive Calls",
                    "cases": "Cases Sold",
                }
            )
        )
    beat_df = beat_all.merge(
        beat_prod,
        on="Beat Name", how="left",
    )
    for c in ["Productive Calls", "Cases Sold"]:
        if c not in beat_df.columns:
            beat_df[c] = 0
        beat_df[c] = beat_df[c].fillna(0)
    beat_df = beat_df[
        [
            "Beat Name",
            "Total Calls",
            "Productive Calls",
            "Cases Sold",
        ]
    ].sort_values("Cases Sold", ascending=False)

    keys = [
        "cso_name", "beat_name", "outlet_name"
    ]
    out_all = (
        d.groupby(keys, as_index=False)[
            "sale_id"
        ].nunique()
        .rename(columns={"sale_id": "Total Calls"})
    )
    if sale.empty:
        out_prod = pd.DataFrame(
            columns=keys + [
                "Productive Calls",
                "Cases Sold",
            ]
        )
    else:
        out_prod = (
            sale[sale["quantity_num"] > 0]
            .groupby(keys, as_index=False)
            .agg(
                productive=(
                    "sale_id", "nunique"
                ),
                cases=("quantity_num", "sum"),
            )
            .rename(
                columns={
                    "productive":
                        "Productive Calls",
                    "cases": "Cases Sold",
                }
            )
        )
    out_df = out_all.merge(
        out_prod, on=keys, how="left"
    )
    nil = (
        d[d["sale_type_upper"] == "NIL"]
        .groupby(keys, as_index=False)[
            "sale_id"
        ].nunique()
        .rename(columns={"sale_id": "NIL Calls"})
    )
    out_df = out_df.merge(
        nil, on=keys, how="left"
    )
    for c in [
        "Productive Calls",
        "Cases Sold",
        "NIL Calls",
    ]:
        if c not in out_df.columns:
            out_df[c] = 0
        out_df[c] = out_df[c].fillna(0)
    out_df = out_df.rename(
        columns={
            "cso_name": "CSO Name",
            "beat_name": "Beat Name",
            "outlet_name": "Outlet Name",
        }
    )
    out_df = out_df[
        [
            "CSO Name",
            "Beat Name",
            "Outlet Name",
            "Total Calls",
            "Productive Calls",
            "NIL Calls",
            "Cases Sold",
        ]
    ].sort_values("Cases Sold", ascending=False)
    return product_df, beat_df, out_df


def _excel_report_bytes(
    df, product_df, beat_df,
    outlet_df, start, end,
    filters_text,
):
    (
        total_cases, total_calls,
        productive_calls,
    ) = metrics_tuple(df)
    summary = pd.DataFrame(
        {
            "Metric": [
                "Total Cases Sold",
                "Total Calls (Outlets Visited)",
                "Total Productive Calls "
                "(Outlets with Sale)",
                "From Date",
                "To Date",
                "Filters",
                "Generated At",
            ],
            "Value": [
                total_cases,
                total_calls,
                productive_calls,
                start.isoformat(),
                end.isoformat(),
                filters_text,
                datetime.now().isoformat(
                    timespec="seconds"
                ),
            ],
        }
    )
    raw = (
        df.rename(columns=DISPLAY_NAMES)
        .reindex(
            columns=[
                DISPLAY_NAMES[c]
                for c in SALES_COLS
            ]
        )
    )
    buf = BytesIO()
    with pd.ExcelWriter(
        buf, engine="openpyxl"
    ) as writer:
        summary.to_excel(
            writer,
            sheet_name="Summary",
            index=False,
        )
        product_df.to_excel(
            writer,
            sheet_name="Product Wise",
            index=False,
        )
        beat_df.to_excel(
            writer,
            sheet_name="Beat Wise",
            index=False,
        )
        outlet_df.to_excel(
            writer,
            sheet_name="Outlet Wise",
            index=False,
        )
        raw.to_excel(
            writer,
            sheet_name="Raw Filtered Data",
            index=False,
        )
        sheets = {
            "Summary": summary,
            "Product Wise": product_df,
            "Beat Wise": beat_df,
            "Outlet Wise": outlet_df,
            "Raw Filtered Data": raw,
        }
        for sheet_name, frame in sheets.items():
            ws = writer.sheets[sheet_name]
            for idx, col in enumerate(
                frame.columns, 1
            ):
                width = min(
                    max(14, len(str(col)) + 2),
                    40,
                )
                ws.column_dimensions[
                    get_column_letter(idx)
                ].width = width
    return buf.getvalue()


def reports(user, admin=False):
    st.subheader("Sales Reports")
    c1, c2 = st.columns(2)
    start = c1.date_input(
        "From",
        value=date.today().replace(day=1),
        key="rstart",
    )
    end = c2.date_input(
        "To",
        value=date.today(),
        key="rend",
    )
    df = all_sales(
        start, end,
        username=(
            None if admin
            else user["username"]
        ),
    )
    cso = "All"
    if admin:
        cso_opts = ["All"] + sorted(
            df["cso_name"].dropna()
            .astype(str).unique().tolist()
        )
        cso = st.selectbox("CSO", cso_opts)
        if cso != "All":
            df = df[df["cso_name"] == cso]
    beat_opts = ["All"] + sorted(
        df["beat_name"].dropna()
        .astype(str).unique().tolist()
    )
    beat = st.selectbox("Beat", beat_opts)
    if beat != "All":
        df = df[df["beat_name"] == beat]
    product_opts = ["All"] + sorted(
        df["product_name"].dropna()
        .astype(str).unique().tolist()
    )
    product = st.selectbox(
        "Product", product_opts
    )
    if product != "All":
        df = df[
            df["product_name"] == product
        ]
    call_type = st.selectbox(
        "Call Type",
        ["All", "Sale", "NIL"],
    )
    if call_type != "All":
        df = df[
            df["sale_type"].astype(str)
            .str.upper()
            == call_type.upper()
        ]
    if df.empty:
        st.info(
            "No sales match the selected filters."
        )
        return
    df = df.copy()
    metric_row(df)
    product_df, beat_df, outlet_df = (
        _prepare_report_frames(df)
    )
    a, b = st.columns(2)
    with a:
        st.markdown(
            "#### Product-wise Cases Sold"
        )
        st.dataframe(
            product_df,
            hide_index=True,
            use_container_width=True,
        )
    with b:
        st.markdown(
            "#### Beat-wise Calls and Cases"
        )
        st.dataframe(
            beat_df,
            hide_index=True,
            use_container_width=True,
        )
    st.markdown("#### Outlet-wise Sale")
    st.dataframe(
        outlet_df,
        hide_index=True,
        use_container_width=True,
    )
    filters = [
        f"From={start.isoformat()}",
        f"To={end.isoformat()}",
    ]
    if admin and cso != "All":
        filters.append(f"CSO={cso}")
    if beat != "All":
        filters.append(f"Beat={beat}")
    if product != "All":
        filters.append(f"Product={product}")
    if call_type != "All":
        filters.append(
            f"CallType={call_type}"
        )
    filters_text = " | ".join(filters)
    raw = (
        df.rename(columns=DISPLAY_NAMES)
        .reindex(
            columns=[
                DISPLAY_NAMES[c]
                for c in SALES_COLS
            ]
        )
    )
    base_name = (
        f"campa_sales_report_"
        f"{start.strftime('%Y%m%d')}_"
        f"{end.strftime('%Y%m%d')}"
    )
    csv_bytes = raw.to_csv(
        index=False
    ).encode("utf-8-sig")
    if admin:
        excel_bytes = _excel_report_bytes(
            df, product_df, beat_df,
            outlet_df, start, end,
            filters_text,
        )
        d1, d2 = st.columns(2)
        d1.download_button(
            "Download filtered report (Excel)",
            data=excel_bytes,
            file_name=f"{base_name}.xlsx",
            mime=(
                "application/vnd.openxmlformats-"
                "officedocument.spreadsheetml"
                ".sheet"
            ),
            use_container_width=True,
            key="download_excel_report",
        )
        d2.download_button(
            "Download filtered raw data (CSV)",
            data=csv_bytes,
            file_name=f"{base_name}.csv",
            mime="text/csv",
            use_container_width=True,
            key="download_csv_report",
        )
    else:
        st.download_button(
            "Download filtered report (CSV)",
            data=csv_bytes,
            file_name=f"{base_name}.csv",
            mime="text/csv",
            use_container_width=True,
            key="download_cso_csv",
        )


# ---------------------------------------------------------------------
# Admin
# ---------------------------------------------------------------------

def admin_accounts():
    st.subheader("Account Management")
    users = read_master("Users")
    with st.expander(
        "➕ Create account", expanded=False
    ):
        with st.form("create_user"):
            username = st.text_input("Username")
            name = st.text_input("Full name")
            role = st.selectbox(
                "Account type",
                ["CSO", "ASE/ASM", "Admin"],
            )
            mobile = st.text_input(
                "Mobile number"
            )
            address = st.text_area("Address")
            password = st.text_input(
                "Temporary password",
                type="password",
            )
            create = st.form_submit_button(
                "Create account"
            )
        if create:
            if not all([
                username.strip(),
                name.strip(),
                password,
            ]):
                st.error(
                    "Username, name and password "
                    "are required."
                )
            elif (
                users["username"].str.lower()
                == username.strip().lower()
            ).any():
                st.error(
                    "Username already exists."
                )
            else:
                users.loc[len(users)] = [
                    username.strip(),
                    pw_hash(password),
                    role, name.strip(),
                    mobile, address, "Yes",
                    datetime.now().isoformat(
                        timespec="seconds"
                    ),
                ]
                write_master("Users", users)
                log_action(
                    "admin", "CREATE",
                    "User", username, role,
                )
                st.success("Account created.")
                st.rerun()
    st.markdown("#### Existing accounts")
    if users.empty:
        st.info("No accounts.")
        return
    for _, u in users.iterrows():
        with st.expander(
            f"{u['name']} · {u['role']} · "
            f"@{u['username']} · {u['active']}"
        ):
            with st.form(f"user_{u['username']}"):
                nm = st.text_input(
                    "Name", u["name"]
                )
                mob = st.text_input(
                    "Mobile", u["mobile"]
                )
                addr = st.text_area(
                    "Address", u["address"]
                )
                role_opts = [
                    "CSO", "ASE/ASM", "Admin"
                ]
                role_idx = (
                    role_opts.index(u["role"])
                    if u["role"] in role_opts
                    else 0
                )
                rl = st.selectbox(
                    "Role", role_opts,
                    index=role_idx,
                )
                activeval = st.selectbox(
                    "Status", ["Yes", "No"],
                    index=(
                        0 if u["active"] == "Yes"
                        else 1
                    ),
                )
                newpw = st.text_input(
                    "Reset password (optional)",
                    type="password",
                )
                x, y = st.columns(2)
                upd = x.form_submit_button(
                    "Update"
                )
                delete = y.form_submit_button(
                    "Deactivate account"
                )
            if upd:
                users.loc[
                    users["username"]
                    == u["username"],
                    [
                        "name", "mobile",
                        "address", "role",
                        "active",
                    ],
                ] = [
                    nm, mob, addr, rl,
                    activeval,
                ]
                if newpw:
                    users.loc[
                        users["username"]
                        == u["username"],
                        "password_hash",
                    ] = pw_hash(newpw)
                write_master("Users", users)
                log_action(
                    "admin", "UPDATE",
                    "User", u["username"],
                    "Account updated",
                )
                st.rerun()
            if delete:
                if u["username"] == "admin":
                    st.error(
                        "The default admin account "
                        "cannot be deactivated."
                    )
                else:
                    users.loc[
                        users["username"]
                        == u["username"],
                        "active",
                    ] = "No"
                    write_master("Users", users)
                    log_action(
                        "admin", "DEACTIVATE",
                        "User", u["username"],
                        "Account deactivated",
                    )
                    st.rerun()


def admin_products():
    st.subheader("Product Master")
    products = read_master("Products")
    with st.expander("➕ Add product"):
        with st.form("new_product"):
            name = st.text_input("Product name")
            sku = st.text_input("SKU / code")
            unit = st.text_input(
                "Unit", value="Case"
            )
            add = st.form_submit_button(
                "Add product"
            )
        if add:
            if not name.strip():
                st.error(
                    "Product name required."
                )
            elif (
                products["product_name"]
                .str.lower()
                == name.strip().lower()
            ).any():
                st.error(
                    "Product already exists."
                )
            else:
                pid = (
                    "P" + secrets.token_hex(4)
                    .upper()
                )
                products.loc[len(products)] = [
                    pid, name.strip(), sku,
                    unit, "Yes",
                    datetime.now().isoformat(
                        timespec="seconds"
                    ),
                ]
                write_master("Products", products)
                log_action(
                    "admin", "CREATE",
                    "Product", pid, name,
                )
                st.rerun()
    if not products.empty:
        st.dataframe(
            products[
                [
                    "product_id",
                    "product_name",
                    "sku", "unit",
                    "active",
                ]
            ],
            hide_index=True,
            use_container_width=True,
        )
        pid = st.selectbox(
            "Select product to edit",
            products["product_id"],
            format_func=lambda x: (
                products.loc[
                    products["product_id"]
                    == x, "product_name"
                ].iloc[0]
            ),
        )
        p = products[
            products["product_id"] == pid
        ].iloc[0]
        with st.form("edit_product"):
            nm = st.text_input(
                "Product name",
                p["product_name"],
            )
            sku = st.text_input("SKU", p["sku"])
            unit = st.text_input("Unit", p["unit"])
            status = st.selectbox(
                "Status", ["Yes", "No"],
                index=(
                    0 if p["active"] == "Yes"
                    else 1
                ),
            )
            save = st.form_submit_button(
                "Save product"
            )
        if save:
            products.loc[
                products["product_id"] == pid,
                [
                    "product_name",
                    "sku", "unit", "active",
                ],
            ] = [nm, sku, unit, status]
            write_master("Products", products)
            log_action(
                "admin", "UPDATE",
                "Product", pid, nm,
            )
            st.rerun()


# ---------------------------------------------------------------------
# Main
# ---------------------------------------------------------------------

def main():
    if not st.session_state.get("_setup_done"):
        with st.spinner("Setting up..."):
            ensure_setup()
        st.session_state["_setup_done"] = True
    if "user" not in st.session_state:
        login()
        return
    user = st.session_state.user
    sidebar_user(user)
    role = user["role"]
    st.title("🥤 Campa Beat & Sales")
    st.caption(
        "G.R. Traders · Distributor Management"
    )
    if role == "CSO":
        menu = st.sidebar.radio(
            "Navigation",
            [
                "Daily Sale",
                "Beat Plan",
                "Sale History",
                "My Reports",
                "My Profile",
            ],
        )
        if menu == "Daily Sale":
            daily_sale(user)
        elif menu == "Beat Plan":
            beat_plan(user)
        elif menu == "Sale History":
            sale_history(user)
        elif menu == "My Reports":
            reports(user)
        else:
            cso_profile(user)
    elif role == "ASE/ASM":
        st.sidebar.radio(
            "Navigation", ["Reports"]
        )
        reports(user, admin=True)
    elif role == "Admin":
        menu = st.sidebar.radio(
            "Navigation",
            [
                "Reports",
                "Account Management",
                "Product Management",
            ],
        )
        if menu == "Reports":
            reports(user, admin=True)
        elif menu == "Account Management":
            admin_accounts()
        else:
            admin_products()
    else:
        st.error(
            "Your account role is not "
            "recognized. Contact Admin."
        )


if __name__ == "__main__":
    main()


import os
import re
import io
import hmac
import hashlib
import secrets
from pathlib import Path
from datetime import date, datetime
from contextlib import contextmanager

import pandas as pd
import streamlit as st
from filelock import FileLock
from openpyxl import load_workbook
from openpyxl.utils import get_column_letter


# ============================================================
# 1. APPLICATION CONFIGURATION
# ============================================================

APP_TITLE = "G.R. Traders | Campa Beat Management"

DATA_DIR = Path(
    os.environ.get(
        "GR_BEAT_DATA_DIR",
        Path(__file__).parent / "data"
    )
)

CSO_DIR = DATA_DIR / "CSO_Data"
MASTER_FILE = DATA_DIR / "MasterData.xlsx"

DATA_DIR.mkdir(parents=True, exist_ok=True)
CSO_DIR.mkdir(parents=True, exist_ok=True)

st.set_page_config(
    page_title=APP_TITLE,
    page_icon="🥤",
    layout="wide"
)

WEEKDAYS = [
    "Monday", "Tuesday", "Wednesday",
    "Thursday", "Friday", "Saturday", "Sunday"
]

NIL_REASONS = [
    "Stock not available",
    "Outlet closed",
    "Owner not available",
    "Credit issue",
    "Wholesale supply",
    "Any dispute",
    "Other"
]

MASTER_SHEETS = {
    "Users": [
        "username", "password_hash", "role",
        "name", "mobile", "address",
        "active", "created_at"
    ],
    "Products": [
        "product_id", "product_name",
        "sku", "unit", "active", "created_at"
    ],
    "AuditLog": [
        "timestamp", "username", "action",
        "entity", "record_id", "details"
    ]
}

BEAT_COLUMNS = [
    "beat_id", "username", "beat_name",
    "beat_days", "active", "created_at"
]

OUTLET_COLUMNS = [
    "outlet_id", "username", "beat_id",
    "outlet_name", "owner_name", "mobile",
    "address", "active", "created_at"
]

SALES_COLUMNS = [
    "sale_id", "sale_date", "username", "cso_name",
    "beat_id", "beat_name", "outlet_id", "outlet_name",
    "product_id", "product_name", "quantity",
    "sale_type", "nil_reason", "created_at",
    "updated_at", "updated_by", "status"
]


# ============================================================
# 2. COMMON HELPERS
# ============================================================

def now_text():
    return datetime.now().isoformat(timespec="seconds")


def new_id(prefix):
    return prefix + secrets.token_hex(5).upper()


def safe_folder_name(username):
    return re.sub(
        r"[^A-Za-z0-9_-]+",
        "_",
        str(username)
    ).strip("_")


def active(df):
    if df.empty:
        return df.copy()

    return df[
        df["active"].astype(str).str.lower().isin(
            ["yes", "true", "1"]
        )
    ].copy()


def password_hash(password, salt=None):
    salt = salt or secrets.token_hex(16)

    digest = hashlib.pbkdf2_hmac(
        "sha256",
        password.encode("utf-8"),
        salt.encode("utf-8"),
        180000
    ).hex()

    return f"{salt}${digest}"


def password_check(password, stored):
    try:
        salt, digest = stored.split("$", 1)

        calculated = password_hash(
            password,
            salt
        ).split("$", 1)[1]

        return hmac.compare_digest(
            calculated,
            digest
        )

    except Exception:
        return False


@contextmanager
def file_lock(path):
    lock = FileLock(
        str(path) + ".lock",
        timeout=60
    )

    with lock:
        yield


def write_excel(df, path, columns=None):

    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)

    if columns:
        for col in columns:
            if col not in df.columns:
                df[col] = ""

        df = df[columns]

    temp = path.with_name(
        path.stem + ".tmp.xlsx"
    )

    with file_lock(path):

        df.fillna("").to_excel(
            temp,
            index=False,
            engine="openpyxl"
        )

        wb = load_workbook(temp)

        ws = wb.active
        ws.freeze_panes = "A2"
        ws.auto_filter.ref = ws.dimensions

        for i, col in enumerate(df.columns, 1):

            values = [
                len(str(col))
            ] + [
                len(str(x))
                for x in df[col].head(100)
            ]

            ws.column_dimensions[
                get_column_letter(i)
            ].width = min(
                max(14, max(values) + 2),
                40
            )

        wb.save(temp)
        os.replace(temp, path)


def read_excel(path, columns):

    path = Path(path)

    if not path.exists():
        return pd.DataFrame(columns=columns)

    try:

        df = pd.read_excel(
            path,
            dtype=str
        ).fillna("")

        for col in columns:
            if col not in df.columns:
                df[col] = ""

        return df[columns]

    except Exception as exc:

        st.error(
            f"Unable to read {path.name}: {exc}"
        )

        return pd.DataFrame(columns=columns)


# ============================================================
# 3. MASTER DATA
# ============================================================

def read_master(sheet):

    columns = MASTER_SHEETS[sheet]

    if not MASTER_FILE.exists():
        return pd.DataFrame(columns=columns)

    try:

        df = pd.read_excel(
            MASTER_FILE,
            sheet_name=sheet,
            dtype=str
        ).fillna("")

        for col in columns:
            if col not in df.columns:
                df[col] = ""

        return df[columns]

    except Exception:
        return pd.DataFrame(columns=columns)


def write_master(sheet, df):

    columns = MASTER_SHEETS[sheet]

    with file_lock(MASTER_FILE):

        all_data = {}

        for name, cols in MASTER_SHEETS.items():

            if name == sheet:
                all_data[name] = df[cols].fillna("")
            else:
                all_data[name] = read_master(name)

        temp = MASTER_FILE.with_name(
            "MasterData.tmp.xlsx"
        )

        with pd.ExcelWriter(
            temp,
            engine="openpyxl"
        ) as writer:

            for name, data in all_data.items():

                data.to_excel(
                    writer,
                    sheet_name=name,
                    index=False
                )

                ws = writer.sheets[name]
                ws.freeze_panes = "A2"
                ws.auto_filter.ref = ws.dimensions

                for i, col in enumerate(data.columns, 1):

                    ws.column_dimensions[
                        get_column_letter(i)
                    ].width = min(
                        max(15, len(col) + 3),
                        35
                    )

        os.replace(temp, MASTER_FILE)


def log_action(
    username,
    action,
    entity,
    record_id="",
    details=""
):

    df = read_master("AuditLog")

    row = {
        "timestamp": now_text(),
        "username": username,
        "action": action,
        "entity": entity,
        "record_id": str(record_id),
        "details": str(details)
    }

    df = pd.concat(
        [df, pd.DataFrame([row])],
        ignore_index=True
    )

    write_master("AuditLog", df)


def initialize_application():

    if not MASTER_FILE.exists():

        with file_lock(MASTER_FILE):

            if not MASTER_FILE.exists():

                with pd.ExcelWriter(
                    MASTER_FILE,
                    engine="openpyxl"
                ) as writer:

                    for sheet, columns in MASTER_SHEETS.items():

                        pd.DataFrame(
                            columns=columns
                        ).to_excel(
                            writer,
                            sheet_name=sheet,
                            index=False
                        )

    users = read_master("Users")

    if users.empty:

        users.loc[0] = [
            "admin",
            password_hash("ChangeMe@123"),
            "Admin",
            "Administrator",
            "",
            "",
            "Yes",
            now_text()
        ]

        write_master("Users", users)

    # No sample products are inserted.
    # Admin must create the actual product master.


# ============================================================
# 4. INDIVIDUAL CSO STORAGE
# ============================================================

def cso_folder(username):

    return CSO_DIR / safe_folder_name(username)


def ensure_cso_folder(username):

    folder = cso_folder(username)

    (folder / "Sales").mkdir(
        parents=True,
        exist_ok=True
    )

    return folder


def read_cso_file(username, file_type):

    folder = ensure_cso_folder(username)

    if file_type == "Beats":

        path = folder / "Beat_Plan.xlsx"
        columns = BEAT_COLUMNS

    elif file_type == "Outlets":

        path = folder / "Outlets.xlsx"
        columns = OUTLET_COLUMNS

    else:
        raise ValueError("Invalid CSO file type")

    return read_excel(path, columns)


def write_cso_file(username, file_type, df):

    folder = ensure_cso_folder(username)

    if file_type == "Beats":

        path = folder / "Beat_Plan.xlsx"
        columns = BEAT_COLUMNS

    elif file_type == "Outlets":

        path = folder / "Outlets.xlsx"
        columns = OUTLET_COLUMNS

    else:
        raise ValueError("Invalid CSO file type")

    write_excel(df.copy(), path, columns)


# ============================================================
# 5. INDIVIDUAL CSO MONTHLY SALES
# ============================================================

def sales_file(username, month):

    folder = ensure_cso_folder(username)

    return (
        folder
        / "Sales"
        / f"Sales_{month}.xlsx"
    )


def read_sales(username, month):

    return read_excel(
        sales_file(username, month),
        SALES_COLUMNS
    )


def write_sales(username, month, df):

    write_excel(
        df.copy(),
        sales_file(username, month),
        SALES_COLUMNS
    )


def save_sale_lines(username, month, rows):

    df = read_sales(username, month)

    df = pd.concat(
        [df, pd.DataFrame(rows)],
        ignore_index=True
    )

    write_sales(username, month, df)


def all_sales(start=None, end=None):

    frames = []

    if not CSO_DIR.exists():
        return pd.DataFrame(columns=SALES_COLUMNS)

    for folder in CSO_DIR.iterdir():

        if not folder.is_dir():
            continue

        sales_folder = folder / "Sales"

        if not sales_folder.exists():
            continue

        for path in sorted(
            sales_folder.glob("Sales_*.xlsx")
        ):

            month = path.stem.replace(
                "Sales_", ""
            )

            df = read_sales(
                folder.name,
                month
            )

            if not df.empty:
                frames.append(df)

    if not frames:
        return pd.DataFrame(columns=SALES_COLUMNS)

    df = pd.concat(
        frames,
        ignore_index=True
    )

    df = df[
        df["status"] == "Active"
    ].copy()

    dates = pd.to_datetime(
        df["sale_date"],
        errors="coerce"
    ).dt.date

    if start:
        df = df[dates >= start].copy()

    if end:
        dates = pd.to_datetime(
            df["sale_date"],
            errors="coerce"
        ).dt.date

        df = df[dates <= end].copy()

    return df


# ============================================================
# 6. AUTHENTICATION
# ============================================================

def login():

    st.title("🥤 G.R. Traders")
    st.subheader("Campa Beat Management System")

    with st.form("login_form"):

        username = st.text_input("Username")

        password = st.text_input(
            "Password",
            type="password"
        )

        submit = st.form_submit_button(
            "Sign In",
            use_container_width=True
        )

    if submit:

        users = active(
            read_master("Users")
        )

        match = users[
            users["username"].str.lower()
            == username.strip().lower()
        ]

        if (
            not match.empty
            and password_check(
                password,
                match.iloc[0]["password_hash"]
            )
        ):

            row = match.iloc[0]

            st.session_state.user = {
                "username": row["username"],
                "role": row["role"],
                "name": row["name"],
                "mobile": row["mobile"],
                "address": row["address"]
            }

            st.rerun()

        else:

            st.error(
                "Invalid username or password, "
                "or account is inactive."
            )

    st.caption(
        "Initial login: admin / ChangeMe@123. "
        "Change the password immediately."
    )


def sidebar_user(user):

    st.sidebar.markdown("## G.R. Traders")
    st.sidebar.caption("Campa Beat Management")

    st.sidebar.write(
        f"**{user['name']}**"
    )

    st.sidebar.caption(
        f"{user['role']} | @{user['username']}"
    )

    st.sidebar.divider()

    if st.sidebar.button(
        "Log Out",
        use_container_width=True
    ):

        st.session_state.clear()
        st.rerun()


# ============================================================
# 7. CSO PROFILE
# ============================================================

def cso_profile(user):

    st.subheader("My Profile")

    users = read_master("Users")

    match = users[
        users["username"] == user["username"]
    ]

    if match.empty:
        st.error("Profile not found.")
        return

    idx = match.index[0]
    row = users.loc[idx]

    with st.form("profile_form"):

        name = st.text_input(
            "CSO Name",
            row["name"]
        )

        mobile = st.text_input(
            "Mobile Number",
            row["mobile"]
        )

        address = st.text_area(
            "Address",
            row["address"]
        )

        password = st.text_input(
            "New Password (optional)",
            type="password"
        )

        save = st.form_submit_button(
            "Save Profile"
        )

    if save:

        if not name.strip():
            st.error("Name is required.")
            return

        users.loc[
            idx,
            ["name", "mobile", "address"]
        ] = [
            name.strip(),
            mobile.strip(),
            address.strip()
        ]

        if password:
            users.loc[
                idx, "password_hash"
            ] = password_hash(password)

        write_master("Users", users)

        st.session_state.user.update({
            "name": name.strip(),
            "mobile": mobile.strip(),
            "address": address.strip()
        })

        log_action(
            user["username"],
            "UPDATE",
            "User",
            user["username"],
            "Profile updated"
        )

        st.success("Profile updated.")
        st.rerun()


# ============================================================
# 8. CSO BEAT AND OUTLET MANAGEMENT
# ============================================================

def beat_plan(user):

    st.subheader("Beat Plan Management")

    username = user["username"]

    beats = read_cso_file(username, "Beats")
    outlets = read_cso_file(username, "Outlets")

    my_beats = active(beats)

    # ADD BEAT
    with st.expander(
        "➕ Add New Beat",
        expanded=my_beats.empty
    ):

        with st.form("add_beat_form"):

            beat_name = st.text_input("Beat Name")

            beat_days = st.multiselect(
                "Beat Days",
                WEEKDAYS
            )

            add = st.form_submit_button(
                "Add Beat"
            )

        if add:

            if not beat_name.strip() or not beat_days:

                st.error(
                    "Beat name and beat days are required."
                )

            elif (
                (
                    my_beats["beat_name"].str.lower()
                    == beat_name.strip().lower()
                )
            ).any():

                st.error("Beat already exists.")

            else:

                beats.loc[len(beats)] = [
                    new_id("B"),
                    username,
                    beat_name.strip(),
                    ", ".join(beat_days),
                    "Yes",
                    now_text()
                ]

                write_cso_file(
                    username,
                    "Beats",
                    beats
                )

                log_action(
                    username,
                    "CREATE",
                    "Beat",
                    beat_name
                )

                st.success("Beat added.")
                st.rerun()

    # EDIT / DELETE BEAT
    st.markdown("### Existing Beats")

    my_beats = active(
        read_cso_file(username, "Beats")
    )

    if not my_beats.empty:

        for _, beat in my_beats.iterrows():

            with st.expander(
                f"{beat['beat_name']} | {beat['beat_days']}"
            ):

                with st.form(
                    f"beat_{beat['beat_id']}"
                ):

                    new_name = st.text_input(
                        "Beat Name",
                        beat["beat_name"]
                    )

                    selected_days = [
                        d for d in WEEKDAYS
                        if d in beat["beat_days"]
                    ]

                    new_days = st.multiselect(
                        "Beat Days",
                        WEEKDAYS,
                        default=selected_days
                    )

                    c1, c2 = st.columns(2)

                    update = c1.form_submit_button(
                        "Update Beat"
                    )

                    delete = c2.form_submit_button(
                        "Delete Beat"
                    )

                if update:

                    if not new_name.strip() or not new_days:
                        st.error("Enter beat name and days.")

                    else:

                        beats = read_cso_file(
                            username, "Beats"
                        )

                        mask = (
                            beats["beat_id"]
                            == beat["beat_id"]
                        )

                        beats.loc[
                            mask,
                            ["beat_name", "beat_days"]
                        ] = [
                            new_name.strip(),
                            ", ".join(new_days)
                        ]

                        write_cso_file(
                            username,
                            "Beats",
                            beats
                        )

                        log_action(
                            username,
                            "UPDATE",
                            "Beat",
                            beat["beat_id"],
                            new_name
                        )

                        st.rerun()

                if delete:

                    beats = read_cso_file(
                        username, "Beats"
                    )

                    outlets = read_cso_file(
                        username, "Outlets"
                    )

                    beats.loc[
                        beats["beat_id"] == beat["beat_id"],
                        "active"
                    ] = "No"

                    outlets.loc[
                        outlets["beat_id"] == beat["beat_id"],
                        "active"
                    ] = "No"

                    write_cso_file(
                        username, "Beats", beats
                    )

                    write_cso_file(
                        username, "Outlets", outlets
                    )

                    log_action(
                        username,
                        "DELETE",
                        "Beat",
                        beat["beat_id"]
                    )

                    st.rerun()

    st.divider()

    # OUTLET MANAGEMENT
    st.subheader("Outlet Management")

    beats = active(
        read_cso_file(username, "Beats")
    )

    outlets = read_cso_file(
        username, "Outlets"
    )

    if beats.empty:
        st.info("Create a beat before adding outlets.")
        return

    # ADD OUTLET
    with st.expander("➕ Add Outlet"):

        with st.form("add_outlet_form"):

            beat_id = st.selectbox(
                "Beat",
                beats["beat_id"].tolist(),
                format_func=lambda x: beats.loc[
                    beats["beat_id"] == x,
                    "beat_name"
                ].iloc[0]
            )

            outlet_name = st.text_input("Outlet Name")
            owner_name = st.text_input("Owner's Name")
            mobile = st.text_input("Mobile Number")
            address = st.text_input("Address")

            add = st.form_submit_button(
                "Add Outlet"
            )

        if add:

            if not outlet_name.strip():
                st.error("Outlet name is required.")

            else:

                outlets.loc[len(outlets)] = [
                    new_id("O"),
                    username,
                    beat_id,
                    outlet_name.strip(),
                    owner_name.strip(),
                    mobile.strip(),
                    address.strip(),
                    "Yes",
                    now_text()
                ]

                write_cso_file(
                    username,
                    "Outlets",
                    outlets
                )

                log_action(
                    username,
                    "CREATE",
                    "Outlet",
                    outlet_name
                )

                st.success("Outlet added.")
                st.rerun()

    # EDIT OUTLET
    outlets = active(
        read_cso_file(username, "Outlets")
    )

    if not outlets.empty:

        st.markdown("### Edit Existing Outlet")

        outlet_id = st.selectbox(
            "Select Outlet",
            outlets["outlet_id"].tolist(),
            format_func=lambda x: outlets.loc[
                outlets["outlet_id"] == x,
                "outlet_name"
            ].iloc[0]
        )

        outlet = outlets[
            outlets["outlet_id"] == outlet_id
        ].iloc[0]

        with st.form("edit_outlet_form"):

            beat_id = st.selectbox(
                "Beat",
                beats["beat_id"].tolist(),
                index=(
                    beats["beat_id"].tolist().index(
                        outlet["beat_id"]
                    )
                    if outlet["beat_id"] in beats["beat_id"].tolist()
                    else 0
                ),
                format_func=lambda x: beats.loc[
                    beats["beat_id"] == x,
                    "beat_name"
                ].iloc[0]
            )

            name = st.text_input(
                "Outlet Name",
                outlet["outlet_name"]
            )

            owner = st.text_input(
                "Owner Name",
                outlet["owner_name"]
            )

            mobile = st.text_input(
                "Mobile Number",
                outlet["mobile"]
            )

            address = st.text_input(
                "Address",
                outlet["address"]
            )

            c1, c2 = st.columns(2)

            update = c1.form_submit_button(
                "Update Outlet"
            )

            deactivate = c2.form_submit_button(
                "Deactivate Outlet"
            )

        if update:

            all_outlets = read_cso_file(
                username, "Outlets"
            )

            mask = (
                all_outlets["outlet_id"]
                == outlet_id
            )

            all_outlets.loc[
                mask,
                [
                    "beat_id", "outlet_name",
                    "owner_name", "mobile", "address"
                ]
            ] = [
                beat_id, name, owner, mobile, address
            ]

            write_cso_file(
                username,
                "Outlets",
                all_outlets
            )

            log_action(
                username,
                "UPDATE",
                "Outlet",
                outlet_id,
                name
            )

            st.rerun()

        if deactivate:

            all_outlets = read_cso_file(
                username, "Outlets"
            )

            all_outlets.loc[
                all_outlets["outlet_id"] == outlet_id,
                "active"
            ] = "No"

            write_cso_file(
                username,
                "Outlets",
                all_outlets
            )

            log_action(
                username,
                "DEACTIVATE",
                "Outlet",
                outlet_id
            )

            st.rerun()


# ============================================================
# 9. DAILY SALE AND NIL SALE
# ============================================================

def daily_sale(user):

    st.subheader("Daily Beat-wise Sale")

    username = user["username"]
    today = date.today()
    weekday = today.strftime("%A")

    beats = active(
        read_cso_file(username, "Beats")
    )

    outlets = active(
        read_cso_file(username, "Outlets")
    )

    products = active(
        read_master("Products")
    )

    if beats.empty:
        st.warning("Please create your beat plan first.")
        return

    # Default today's beat, but allow manual beat change.
    today_beats = beats[
        beats["beat_days"].str.contains(
            weekday,
            case=False,
            na=False
        )
    ]

    beat_options = beats["beat_id"].tolist()

    default_index = (
        beat_options.index(today_beats.iloc[0]["beat_id"])
        if not today_beats.empty else 0
    )

    selected_beat = st.selectbox(
        "Select Beat",
        beat_options,
        index=default_index,
        format_func=lambda x: beats.loc[
            beats["beat_id"] == x,
            "beat_name"
        ].iloc[0]
    )

    beat = beats[
        beats["beat_id"] == selected_beat
    ].iloc[0]

    beat_outlets = outlets[
        outlets["beat_id"] == selected_beat
    ]

    if beat_outlets.empty:
        st.info("No active outlets in this beat.")
        return

    selected_outlet = st.selectbox(
        "Select Outlet",
        beat_outlets["outlet_id"].tolist(),
        format_func=lambda x: beat_outlets.loc[
            beat_outlets["outlet_id"] == x,
            "outlet_name"
        ].iloc[0]
    )

    outlet = beat_outlets[
        beat_outlets["outlet_id"] == selected_outlet
    ].iloc[0]

    st.caption(
        f"Owner: {outlet['owner_name'] or '—'} | "
        f"Mobile: {outlet['mobile'] or '—'}"
    )

    st.info(
        f"Today's date: {today.strftime('%d-%m-%Y')} "
        f"| {weekday}"
    )

    # One submission form for both sale types.
    with st.form("daily_sale_form"):

        sale_type = st.radio(
            "Outlet Visit Status",
            ["Sale", "No Sale (NIL)"],
            horizontal=True
        )

        quantities = {}

        if not products.empty:

            st.markdown("#### Product-wise Sale")

            cols = st.columns(2)

            for i, (_, product) in enumerate(
                products.iterrows()
            ):

                with cols[i % 2]:

                    quantities[
                        product["product_id"]
                    ] = st.number_input(
                        f"{product['product_name']} ({product['unit']})",
                        min_value=0,
                        step=1,
                        value=0,
                        key=f"sale_{product['product_id']}"
                    )

        nil_reason = st.selectbox(
            "Reason for No Sale",
            NIL_REASONS
        )

        other_reason = ""

        if nil_reason == "Other":
            other_reason = st.text_input(
                "Specify other reason"
            )

        review = st.form_submit_button(
            "Review Entry",
            use_container_width=True
        )

    if review:

        reason = (
            other_reason.strip()
            if nil_reason == "Other"
            else nil_reason
        )

        items = [
            (pid, int(qty))
            for pid, qty in quantities.items()
            if qty > 0
        ]

        if sale_type == "Sale" and not items:

            st.error(
                "Enter at least one product quantity. "
                "Select No Sale (NIL) if there was no sale."
            )
            return

        if sale_type == "No Sale (NIL)" and not reason:

            st.error("Please specify the NIL reason.")
            return

        st.session_state["sale_draft"] = {
            "date": today.isoformat(),
            "username": username,
            "beat": beat.to_dict(),
            "outlet": outlet.to_dict(),
            "sale_type": "NIL" if sale_type == "No Sale (NIL)" else "Sale",
            "nil_reason": reason if sale_type == "No Sale (NIL)" else "",
            "items": items
        }

    # Confirmation panel
    draft = st.session_state.get("sale_draft")

    if not draft:
        return

    if (
        draft["outlet"]["outlet_id"] != selected_outlet
        or draft["username"] != username
        or draft["date"] != today.isoformat()
    ):
        return

    with st.container(border=True):

        st.warning("Confirm the following entry before saving.")

        st.write(
            f"**Outlet:** {draft['outlet']['outlet_name']}"
        )

        st.write(
            f"**Beat:** {draft['beat']['beat_name']}"
        )

        st.write(
            f"**Date:** {draft['date']}"
        )

        st.write(
            f"**Visit Status:** {draft['sale_type']}"
        )

        if draft["sale_type"] == "NIL":

            st.error(
                f"NIL Reason: {draft['nil_reason']}"
            )

        else:

            product_map = products.set_index(
                "product_id"
            )["product_name"].to_dict()

            preview = pd.DataFrame([
                {
                    "Product Name": product_map.get(pid, pid),
                    "Cases Sold": qty
                }
                for pid, qty in draft["items"]
            ])

            st.dataframe(
                preview,
                hide_index=True,
                use_container_width=True
            )

        c1, c2 = st.columns(2)

        if c1.button(
            "Confirm and Save",
            type="primary",
            use_container_width=True
        ):

            month = today.strftime("%Y%m")
            sale_id = new_id("S")
            now = now_text()

            common = {
                "sale_id": sale_id,
                "sale_date": today.isoformat(),
                "username": username,
                "cso_name": user["name"],
                "beat_id": draft["beat"]["beat_id"],
                "beat_name": draft["beat"]["beat_name"],
                "outlet_id": draft["outlet"]["outlet_id"],
                "outlet_name": draft["outlet"]["outlet_name"],
                "created_at": now,
                "updated_at": now,
                "updated_by": username,
                "status": "Active",
                "sale_type": draft["sale_type"],
                "nil_reason": draft["nil_reason"]
            }

            rows = []

            if draft["sale_type"] == "NIL":

                rows.append({
                    **common,
                    "product_id": "",
                    "product_name": "",
                    "quantity": "0"
                })

            else:

                for pid, qty in draft["items"]:

                    product = products[
                        products["product_id"] == pid
                    ].iloc[0]

                    rows.append({
                        **common,
                        "product_id": pid,
                        "product_name": product["product_name"],
                        "quantity": str(qty),
                        "nil_reason": ""
                    })

            save_sale_lines(
                username,
                month,
                rows
            )

            log_action(
                username,
                "CREATE",
                "Sale",
                sale_id,
                draft["outlet"]["outlet_name"]
            )

            st.session_state.pop(
                "sale_draft",
                None
            )

            st.success("Entry saved successfully.")
            st.rerun()

        if c2.button(
            "Cancel",
            use_container_width=True
        ):

            st.session_state.pop(
                "sale_draft",
                None
            )

            st.rerun()


# ============================================================
# 10. SALE HISTORY AND CORRECTIONS
# ============================================================

def sale_history(user):

    st.subheader("Sale History and Corrections")

    c1, c2 = st.columns(2)

    start = c1.date_input(
        "From Date",
        date.today().replace(day=1),
        key="history_from"
    )

    end = c2.date_input(
        "To Date",
        date.today(),
        key="history_to"
    )

    if start > end:
        st.error("Invalid date range.")
        return

    df = all_sales(start, end)

    df = df[
        df["username"] == user["username"]
    ].copy()

    if df.empty:
        st.info("No records found.")
        return

    display = df.rename(columns={
        "sale_date": "Sale Date",
        "beat_name": "Beat Name",
        "outlet_name": "Outlet Name",
        "product_name": "Product Name",
        "quantity": "Cases Sold",
        "sale_type": "Visit Status",
        "nil_reason": "NIL Reason"
    })

    st.dataframe(
        display[
            [
                "Sale Date",
                "Beat Name",
                "Outlet Name",
                "Visit Status",
                "Product Name",
                "Cases Sold",
                "NIL Reason"
            ]
        ],
        hide_index=True,
        use_container_width=True
    )

    st.divider()
    st.markdown("### Correct Previous Entry")

    sale_ids = df["sale_id"].drop_duplicates().tolist()

    sale_id = st.selectbox(
        "Select transaction",
        sale_ids
    )

    group = df[
        df["sale_id"] == sale_id
    ]

    first = group.iloc[0]

    products = active(
        read_master("Products")
    )

    old_type = first["sale_type"] or "Sale"

    with st.form("correction_form"):

        st.write(
            f"**Outlet:** {first['outlet_name']}"
        )

        st.write(
            f"**Date:** {first['sale_date']}"
        )

        new_type = st.radio(
            "Correct visit status",
            ["Sale", "NIL"],
            index=0 if old_type == "Sale" else 1
        )

        values = {}
        reason = ""

        if new_type == "NIL":

            reason = st.selectbox(
                "NIL Reason",
                NIL_REASONS
            )

            if reason == "Other":
                reason = st.text_input(
                    "Specify other reason"
                )

        else:

            for _, product in products.iterrows():

                old = group[
                    group["product_id"] == product["product_id"]
                ]

                old_qty = 0

                if not old.empty:
                    old_qty = int(
                        pd.to_numeric(
                            old["quantity"],
                            errors="coerce"
                        ).fillna(0).sum()
                    )

                values[product["product_id"]] = st.number_input(
                    product["product_name"],
                    min_value=0,
                    step=1,
                    value=old_qty
                )

        correction_reason = st.text_input(
            "Reason for correction"
        )

        save = st.form_submit_button(
            "Save Correction"
        )

    if save:

        if not correction_reason.strip():

            st.error("Correction reason is required.")
            return

        if new_type == "NIL" and not reason.strip():

            st.error("NIL reason is required.")
            return

        if new_type == "Sale" and not any(values.values()):

            st.error("Enter at least one product quantity.")
            return

        month = str(first["sale_date"])[:7].replace("-", "")

        # Mark old transaction as corrected.
        original = read_sales(
            user["username"],
            month
        )

        original.loc[
            original["sale_id"] == sale_id,
            "status"
        ] = "Corrected"

        original.loc[
            original["sale_id"] == sale_id,
            "updated_at"
        ] = now_text()

        original.loc[
            original["sale_id"] == sale_id,
            "updated_by"
        ] = user["username"]

        write_sales(
            user["username"],
            month,
            original
        )

        new_sale_id = new_id("S")
        now = now_text()

        common = {
            "sale_id": new_sale_id,
            "sale_date": first["sale_date"],
            "username": user["username"],
            "cso_name": user["name"],
            "beat_id": first["beat_id"],
            "beat_name": first["beat_name"],
            "outlet_id": first["outlet_id"],
            "outlet_name": first["outlet_name"],
            "created_at": first["created_at"],
            "updated_at": now,
            "updated_by": user["username"],
            "status": "Active",
            "sale_type": "NIL" if new_type == "NIL" else "Sale",
            "nil_reason": reason if new_type == "NIL" else ""
        }

        rows = []

        if new_type == "NIL":

            rows.append({
                **common,
                "product_id": "",
                "product_name": "",
                "quantity": "0"
            })

        else:

            product_map = products.set_index(
                "product_id"
            )["product_name"].to_dict()

            for pid, qty in values.items():

                if qty <= 0:
                    continue

                rows.append({
                    **common,
                    "product_id": pid,
                    "product_name": product_map.get(pid, pid),
                    "quantity": str(qty),
                    "nil_reason": ""
                })

        save_sale_lines(
            user["username"],
            month,
            rows
        )

        log_action(
            user["username"],
            "CORRECT",
            "Sale",
            sale_id,
            correction_reason
        )

        st.success("Correction saved.")
        st.rerun()


# ============================================================
# 11. REPORT METRICS
# ============================================================

def metric_row(df):

    if df.empty:

        cases = 0
        calls = 0
        productive = 0

    else:

        temp = df.copy()

        temp["quantity"] = pd.to_numeric(
            temp["quantity"],
            errors="coerce"
        ).fillna(0)

        cases = temp["quantity"].sum()

        calls = temp["sale_id"].nunique()

        productive = temp[
            (temp["sale_type"] == "Sale") &
            (temp["quantity"] > 0)
        ]["sale_id"].nunique()

    non_productive = calls - productive

    strike_rate = (
        productive / calls * 100
        if calls else 0
    )

    a, b, c, d, e = st.columns(5)

    a.metric(
        "Total Cases Sold",
        f"{cases:,.0f}"
    )

    b.metric(
        "Total Calls",
        f"{calls:,}"
    )

    c.metric(
        "Productive Calls",
        f"{productive:,}"
    )

    d.metric(
        "Non-Productive Calls",
        f"{non_productive:,}"
    )

    e.metric(
        "Strike Rate",
        f"{strike_rate:.1f}%"
    )


# ============================================================
# 12. REPORT EXCEL GENERATION
# ============================================================

def create_excel_report(df):

    output = io.BytesIO()

    data = df.copy()

    data["quantity"] = pd.to_numeric(
        data["quantity"],
        errors="coerce"
    ).fillna(0)

    # Transaction details
    details = data.rename(columns={
        "sale_id": "Transaction ID",
        "sale_date": "Sale Date",
        "cso_name": "CSO Name",
        "beat_name": "Beat Name",
        "outlet_name": "Outlet Name",
        "product_name": "Product Name",
        "quantity": "Cases Sold",
        "sale_type": "Visit Status",
        "nil_reason": "NIL Sale Reason",
        "created_at": "Created At",
        "updated_at": "Updated At",
        "updated_by": "Last Updated By"
    })

    # CSO summary
    cso_rows = []

    for name, group in data.groupby("cso_name"):

        calls = group["sale_id"].nunique()

        productive = group[
            (group["sale_type"] == "Sale") &
            (group["quantity"] > 0)
        ]["sale_id"].nunique()

        cso_rows.append({
            "CSO Name": name,
            "Total Cases Sold": group["quantity"].sum(),
            "Total Calls": calls,
            "Productive Calls": productive,
            "Non-Productive Calls": calls - productive,
            "Strike Rate (%)": (
                productive / calls * 100 if calls else 0
            )
        })

    cso_summary = pd.DataFrame(cso_rows)

    # Beat summary
    beat_rows = []

    for (cso, beat), group in data.groupby(
        ["cso_name", "beat_name"]
    ):

        calls = group["sale_id"].nunique()

        productive = group[
            (group["sale_type"] == "Sale") &
            (group["quantity"] > 0)
        ]["sale_id"].nunique()

        beat_rows.append({
            "CSO Name": cso,
            "Beat Name": beat,
            "Total Cases Sold": group["quantity"].sum(),
            "Total Calls": calls,
            "Productive Calls": productive,
            "Non-Productive Calls": calls - productive
        })

    beat_summary = pd.DataFrame(beat_rows)

    # Product summary
    product_summary = data[
        data["sale_type"] == "Sale"
    ].groupby(
        ["product_id", "product_name"],
        as_index=False
    )["quantity"].sum()

    product_summary = product_summary.rename(columns={
        "product_id": "Product ID",
        "product_name": "Product Name",
        "quantity": "Total Cases Sold"
    })

    # Outlet summary
    outlet_rows = []

    for (cso, beat, outlet), group in data.groupby(
        ["cso_name", "beat_name", "outlet_name"]
    ):

        calls = group["sale_id"].nunique()

        productive = group[
            (group["sale_type"] == "Sale") &
            (group["quantity"] > 0)
        ]["sale_id"].nunique()

        outlet_rows.append({
            "CSO Name": cso,
            "Beat Name": beat,
            "Outlet Name": outlet,
            "Total Calls": calls,
            "Productive Calls": productive,
            "Non-Productive Calls": calls - productive,
            "Total Cases Sold": group["quantity"].sum()
        })

    outlet_summary = pd.DataFrame(outlet_rows)

    # NIL summary
    nil_summary = data[
        data["sale_type"] == "NIL"
    ].groupby(
        "nil_reason",
        as_index=False
    )["sale_id"].nunique()

    nil_summary = nil_summary.rename(columns={
        "nil_reason": "NIL Sale Reason",
        "sale_id": "Total NIL Visits"
    })

    with pd.ExcelWriter(
        output,
        engine="openpyxl"
    ) as writer:

        details.to_excel(
            writer,
            sheet_name="Transaction Details",
            index=False
        )

        cso_summary.to_excel(
            writer,
            sheet_name="CSO Summary",
            index=False
        )

        beat_summary.to_excel(
            writer,
            sheet_name="Beat Summary",
            index=False
        )

        product_summary.to_excel(
            writer,
            sheet_name="Product Summary",
            index=False
        )

        outlet_summary.to_excel(
            writer,
            sheet_name="Outlet Summary",
            index=False
        )

        nil_summary.to_excel(
            writer,
            sheet_name="NIL Reasons",
            index=False
        )

    output.seek(0)

    return output.getvalue()


# ============================================================
# 13. REPORTS FOR CSO, ASE/ASM AND ADMIN
# ============================================================

def reports(user, admin=False):

    st.subheader("Sales Performance Reports")

    c1, c2 = st.columns(2)

    start = c1.date_input(
        "From Date",
        date.today().replace(day=1),
        key="report_from"
    )

    end = c2.date_input(
        "To Date",
        date.today(),
        key="report_to"
    )

    if start > end:
        st.error("From Date cannot be after To Date.")
        return

    range_df = all_sales(start, end)

    if not admin:

        range_df = range_df[
            range_df["username"] == user["username"]
        ]

    df = range_df.copy()

    # CSO filter for ASE/ASM and Admin
    if admin:

        cso_options = (
            ["All CSOs"] +
            sorted(
                df["cso_name"].dropna().unique().tolist()
            )
        )

        selected_cso = st.selectbox(
            "CSO",
            cso_options
        )

        if selected_cso != "All CSOs":

            df = df[
                df["cso_name"] == selected_cso
            ]

    # Beat filter
    beat_options = (
        ["All Beats"] +
        sorted(
            df["beat_name"].dropna().unique().tolist()
        )
    )

    selected_beat = st.selectbox(
        "Beat",
        beat_options
    )

    if selected_beat != "All Beats":

        df = df[
            df["beat_name"] == selected_beat
        ]

    # Product filter
    product_options = (
        ["All Products"] +
        sorted(
            df.loc[
                df["sale_type"] == "Sale",
                "product_name"
            ].dropna().unique().tolist()
        )
    )

    selected_product = st.selectbox(
        "Product",
        product_options
    )

    if selected_product != "All Products":

        df = df[
            df["product_name"] == selected_product
        ]

    if df.empty:
        st.info("No records found for selected filters.")
        return

    metric_row(df)

    st.divider()

    # Product report
    st.markdown("### Product-wise Sale")

    product_report = df[
        df["sale_type"] == "Sale"
    ].copy()

    product_report["quantity"] = pd.to_numeric(
        product_report["quantity"],
        errors="coerce"
    ).fillna(0)

    product_report = product_report.groupby(
        "product_name",
        as_index=False
    )["quantity"].sum()

    product_report = product_report.rename(columns={
        "product_name": "Product Name",
        "quantity": "Total Cases Sold"
    })

    st.dataframe(
        product_report,
        hide_index=True,
        use_container_width=True
    )

    # Beat report
    st.markdown("### Beat-wise Performance")

    beat_rows = []

    for beat, group in df.groupby("beat_name"):

        calls = group["sale_id"].nunique()

        productive = group[
            (group["sale_type"] == "Sale") &
            (
                pd.to_numeric(
                    group["quantity"],
                    errors="coerce"
                ).fillna(0) > 0
            )
        ]["sale_id"].nunique()

        cases = pd.to_numeric(
            group["quantity"],
            errors="coerce"
        ).fillna(0).sum()

        beat_rows.append({
            "Beat Name": beat,
            "Total Calls": calls,
            "Productive Calls": productive,
            "Non-Productive Calls": calls - productive,
            "Total Cases Sold": cases
        })

    beat_report = pd.DataFrame(beat_rows)

    st.dataframe(
        beat_report,
        hide_index=True,
        use_container_width=True
    )

    # Outlet report
    st.markdown("### Outlet-wise Performance")

    outlet_rows = []

    for (cso, beat, outlet), group in df.groupby(
        ["cso_name", "beat_name", "outlet_name"]
    ):

        calls = group["sale_id"].nunique()

        productive = group[
            (group["sale_type"] == "Sale") &
            (
                pd.to_numeric(
                    group["quantity"],
                    errors="coerce"
                ).fillna(0) > 0
            )
        ]["sale_id"].nunique()

        cases = pd.to_numeric(
            group["quantity"],
            errors="coerce"
        ).fillna(0).sum()

        outlet_rows.append({
            "CSO Name": cso,
            "Beat Name": beat,
            "Outlet Name": outlet,
            "Total Calls": calls,
            "Productive Calls": productive,
            "Non-Productive Calls": calls - productive,
            "Total Cases Sold": cases
        })

    outlet_report = pd.DataFrame(outlet_rows)

    st.dataframe(
        outlet_report,
        hide_index=True,
        use_container_width=True
    )

    # NIL report
    st.markdown("### NIL Sale Analysis")

    nil_report = df[
        df["sale_type"] == "NIL"
    ].groupby(
        "nil_reason",
        as_index=False
    )["sale_id"].nunique()

    nil_report = nil_report.rename(columns={
        "nil_reason": "NIL Sale Reason",
        "sale_id": "Total NIL Visits"
    })

    st.dataframe(
        nil_report,
        hide_index=True,
        use_container_width=True
    )

    # DOWNLOADS
    st.divider()

    st.markdown("### Download Reports")

    st.caption(
        "Filtered downloads follow the selected date, "
        "CSO, beat and product filters."
    )

    filtered_excel = create_excel_report(df)

    filtered_csv = df.rename(columns={
        "sale_id": "Transaction ID",
        "sale_date": "Sale Date",
        "cso_name": "CSO Name",
        "beat_name": "Beat Name",
        "outlet_name": "Outlet Name",
        "product_name": "Product Name",
        "quantity": "Cases Sold",
        "sale_type": "Visit Status",
        "nil_reason": "NIL Sale Reason"
    }).to_csv(index=False).encode("utf-8-sig")

    c1, c2 = st.columns(2)

    with c1:

        st.download_button(
            "Download Filtered CSV",
            filtered_csv,
            "Filtered_Campa_Report.csv",
            "text/csv",
            use_container_width=True
        )

    with c2:

        st.download_button(
            "Download Filtered Excel",
            filtered_excel,
            "Filtered_Campa_Report.xlsx",
            "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            use_container_width=True
        )

    # ASE/ASM and Admin can download all CSOs for date range.
    if admin:

        st.markdown("### Complete CSO Report")

        full_excel = create_excel_report(range_df)

        full_csv = range_df.to_csv(
            index=False
        ).encode("utf-8-sig")

        c1, c2 = st.columns(2)

        with c1:

            st.download_button(
                "Download All CSOs CSV",
                full_csv,
                "All_CSO_Report.csv",
                "text/csv",
                use_container_width=True
            )

        with c2:

            st.download_button(
                "Download All CSOs Excel",
                full_excel,
                "All_CSO_Report.xlsx",
                "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                use_container_width=True
            )


# ============================================================
# 14. ADMIN - ACCOUNT MANAGEMENT
# ============================================================

def admin_accounts():

    st.subheader("Account Management")

    users = read_master("Users")

    with st.expander("➕ Create New Account"):

        with st.form("create_account_form"):

            username = st.text_input("Username")
            name = st.text_input("Full Name")

            role = st.selectbox(
                "Account Type",
                ["CSO", "ASE/ASM", "Admin"]
            )

            mobile = st.text_input("Mobile Number")
            address = st.text_area("Address")

            password = st.text_input(
                "Temporary Password",
                type="password"
            )

            create = st.form_submit_button(
                "Create Account"
            )

        if create:

            if not username.strip() or not name.strip() or not password:

                st.error(
                    "Username, name and password are compulsory."
                )

            elif (
                users["username"].str.lower()
                == username.strip().lower()
            ).any():

                st.error("Username already exists.")

            elif role == "Admin" and username.strip().lower() == "admin":

                st.error("The reserved username admin cannot be reused.")

            else:

                users.loc[len(users)] = [
                    username.strip(),
                    password_hash(password),
                    role,
                    name.strip(),
                    mobile.strip(),
                    address.strip(),
                    "Yes",
                    now_text()
                ]

                write_master("Users", users)

                if role == "CSO":
                    ensure_cso_folder(username.strip())

                log_action(
                    "admin",
                    "CREATE",
                    "User",
                    username,
                    role
                )

                st.success("Account created.")
                st.rerun()

    st.markdown("### Existing Accounts")

    users = read_master("Users")

    for _, account in users.iterrows():

        with st.expander(
            f"{account['name']} | {account['role']} | "
            f"@{account['username']} | {account['active']}"
        ):

            with st.form(
                f"account_{account['username']}"
            ):

                name = st.text_input(
                    "Name",
                    account["name"]
                )

                mobile = st.text_input(
                    "Mobile",
                    account["mobile"]
                )

                address = st.text_area(
                    "Address",
                    account["address"]
                )

                role_options = [
                    "CSO", "ASE/ASM", "Admin"
                ]

                role = st.selectbox(
                    "Role",
                    role_options,
                    index=role_options.index(
                        account["role"]
                    )
                )

                status = st.selectbox(
                    "Account Status",
                    ["Yes", "No"],
                    index=0 if account["active"] == "Yes" else 1
                )

                new_password = st.text_input(
                    "Reset Password (optional)",
                    type="password"
                )

                c1, c2 = st.columns(2)

                update = c1.form_submit_button(
                    "Update Account"
                )

                deactivate = c2.form_submit_button(
                    "Deactivate Account"
                )

            if update:

                users = read_master("Users")

                mask = (
                    users["username"]
                    == account["username"]
                )

                users.loc[
                    mask,
                    [
                        "name", "mobile",
                        "address", "role", "active"
                    ]
                ] = [
                    name, mobile, address, role, status
                ]

                if new_password:
                    users.loc[
                        mask,
                        "password_hash"
                    ] = password_hash(new_password)

                write_master("Users", users)

                if role == "CSO":
                    ensure_cso_folder(
                        account["username"]
                    )

                log_action(
                    "admin",
                    "UPDATE",
                    "User",
                    account["username"],
                    "Account updated"
                )

                st.success("Account updated.")
                st.rerun()

            if deactivate:

                if account["username"] == "admin":

                    st.error(
                        "The default admin account cannot be deactivated."
                    )

                else:

                    users = read_master("Users")

                    users.loc[
                        users["username"] == account["username"],
                        "active"
                    ] = "No"

                    write_master("Users", users)

                    log_action(
                        "admin",
                        "DEACTIVATE",
                        "User",
                        account["username"]
                    )

                    st.rerun()


# ============================================================
# 15. ADMIN - PRODUCT MANAGEMENT
# ============================================================

def admin_products():

    st.subheader("Product Management")

    products = read_master("Products")

    with st.expander("➕ Add Product"):

        with st.form("add_product_form"):

            name = st.text_input("Product Name")
            sku = st.text_input("SKU / Product Code")
            unit = st.text_input(
                "Unit",
                value="Cases"
            )

            add = st.form_submit_button(
                "Add Product"
            )

        if add:

            if not name.strip():

                st.error("Product name is required.")

            elif (
                products["product_name"].str.lower()
                == name.strip().lower()
            ).any():

                st.error("Product already exists.")

            else:

                products.loc[len(products)] = [
                    new_id("P"),
                    name.strip(),
                    sku.strip(),
                    unit.strip(),
                    "Yes",
                    now_text()
                ]

                write_master(
                    "Products",
                    products
                )

                log_action(
                    "admin",
                    "CREATE",
                    "Product",
                    name
                )

                st.success("Product added.")
                st.rerun()

    products = read_master("Products")

    if products.empty:
        st.info("No products have been added.")
        return

    display = products.rename(columns={
        "product_id": "Product ID",
        "product_name": "Product Name",
        "sku": "SKU",
        "unit": "Unit",
        "active": "Active"
    })

    st.dataframe(
        display[
            [
                "Product ID",
                "Product Name",
                "SKU",
                "Unit",
                "Active"
            ]
        ],
        hide_index=True,
        use_container_width=True
    )

    st.markdown("### Edit Product")

    pid = st.selectbox(
        "Select Product",
        products["product_id"].tolist(),
        format_func=lambda x: products.loc[
            products["product_id"] == x,
            "product_name"
        ].iloc[0]
    )

    product = products[
        products["product_id"] == pid
    ].iloc[0]

    with st.form("edit_product_form"):

        name = st.text_input(
            "Product Name",
            product["product_name"]
        )

        sku = st.text_input(
            "SKU",
            product["sku"]
        )

        unit = st.text_input(
            "Unit",
            product["unit"]
        )

        status = st.selectbox(
            "Status",
            ["Yes", "No"],
            index=0 if product["active"] == "Yes" else 1
        )

        save = st.form_submit_button(
            "Save Product"
        )

    if save:

        products.loc[
            products["product_id"] == pid,
            [
                "product_name", "sku",
                "unit", "active"
            ]
        ] = [
            name.strip(),
            sku.strip(),
            unit.strip(),
            status
        ]

        write_master(
            "Products",
            products
        )

        log_action(
            "admin",
            "UPDATE",
            "Product",
            pid,
            name
        )

        st.success("Product updated.")
        st.rerun()


# ============================================================
# 16. MAIN APPLICATION AND ROLE-BASED MENUS
# ============================================================

def main():

    initialize_application()

    if "user" not in st.session_state:

        login()
        return

    user = st.session_state.user

    sidebar_user(user)

    st.title("🥤 Campa Beat & Sales")
    st.caption("G.R. Traders | Distributor Management System")

    role = user["role"]

    # CSO DASHBOARD
    if role == "CSO":

        menu = st.sidebar.radio(
            "Navigation",
            [
                "Daily Sale",
                "Beat Plan",
                "Sale History",
                "My Reports",
                "My Profile"
            ]
        )

        if menu == "Daily Sale":
            daily_sale(user)

        elif menu == "Beat Plan":
            beat_plan(user)

        elif menu == "Sale History":
            sale_history(user)

        elif menu == "My Reports":
            reports(user, admin=False)

        elif menu == "My Profile":
            cso_profile(user)

    # ASE / ASM DASHBOARD
    elif role == "ASE/ASM":

        st.sidebar.radio(
            "Navigation",
            ["Reports"]
        )

        reports(
            user,
            admin=True
        )

    # ADMIN DASHBOARD
    elif role == "Admin":

        menu = st.sidebar.radio(
            "Navigation",
            [
                "Reports",
                "Account Management",
                "Product Management"
            ]
        )

        if menu == "Reports":
            reports(user, admin=True)

        elif menu == "Account Management":
            admin_accounts()

        elif menu == "Product Management":
            admin_products()

    else:

        st.error(
            "Unrecognized account role. "
            "Please contact Admin."
        )


if __name__ == "__main__":
    main()

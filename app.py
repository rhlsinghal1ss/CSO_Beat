import os, json, hashlib, hmac, secrets, calendar
from datetime import date, datetime
from pathlib import Path
from contextlib import contextmanager

import pandas as pd
import streamlit as st
from openpyxl import load_workbook
from openpyxl.utils import get_column_letter
from filelock import FileLock

APP_TITLE = "G.R. Traders | Campa Beat Management"
DATA_DIR = Path(os.environ.get("GR_BEAT_DATA_DIR", Path(__file__).parent / "data"))
MASTER_FILE = DATA_DIR / "MasterData.xlsx"
LOCK_FILE = DATA_DIR / ".data.lock"
DATA_DIR.mkdir(parents=True, exist_ok=True)

st.set_page_config(page_title=APP_TITLE, page_icon="🥤", layout="wide")

SHEETS = {
    "Users": ["username","password_hash","role","name","mobile","address","active","created_at"],
    "Beats": ["beat_id","username","beat_name","beat_days","active","created_at"],
    "Outlets": ["outlet_id","username","beat_id","outlet_name","owner_name","mobile","address","active","created_at"],
    "Products": ["product_id","product_name","sku","unit","active","created_at"],
    "AuditLog": ["timestamp","username","action","entity","record_id","details"]
}
SALES_COLS = ["sale_id","sale_date","username","cso_name","beat_id","beat_name","outlet_id","outlet_name","product_id","product_name","quantity","created_at","updated_at","updated_by","status"]

def pw_hash(password, salt=None):
    salt = salt or secrets.token_hex(16)
    digest = hashlib.pbkdf2_hmac("sha256", password.encode(), salt.encode(), 180000).hex()
    return f"{salt}${digest}"

def pw_check(password, stored):
    try:
        salt, digest = stored.split("$", 1)
        return hmac.compare_digest(pw_hash(password, salt).split("$",1)[1], digest)
    except Exception:
        return False

@contextmanager
def data_lock():
    with FileLock(str(LOCK_FILE), timeout=20):
        yield

def empty_df(sheet):
    return pd.DataFrame(columns=SHEETS[sheet])

def read_master(sheet):
    if not MASTER_FILE.exists():
        return empty_df(sheet)
    try:
        df = pd.read_excel(MASTER_FILE, sheet_name=sheet, dtype=str).fillna("")
        for c in SHEETS[sheet]:
            if c not in df.columns: df[c] = ""
        return df[SHEETS[sheet]]
    except Exception:
        return empty_df(sheet)

def write_master(sheet, df):
    with data_lock():
        all_data = {s: read_master(s) for s in SHEETS}
        all_data[sheet] = df[SHEETS[sheet]].fillna("")
        tmp = MASTER_FILE.with_suffix(".tmp.xlsx")
        with pd.ExcelWriter(tmp, engine="openpyxl") as writer:
            for s, data in all_data.items():
                data.to_excel(writer, sheet_name=s, index=False)
                ws = writer.sheets[s]
                ws.freeze_panes = "A2"
                ws.auto_filter.ref = ws.dimensions
                for col_idx, col in enumerate(data.columns, 1):
                    width = min(max(14, max([len(str(col))] + [len(str(x)) for x in data[col].head(100)]) + 2), 36)
                    ws.column_dimensions[get_column_letter(col_idx)].width = width
        os.replace(tmp, MASTER_FILE)

def log_action(username, action, entity, record_id="", details=""):
    df = read_master("AuditLog")
    row = {"timestamp":datetime.now().isoformat(timespec="seconds"),"username":username,
           "action":action,"entity":entity,"record_id":str(record_id),"details":str(details)}
    write_master("AuditLog", pd.concat([df, pd.DataFrame([row])], ignore_index=True))

def ensure_setup():
    if not MASTER_FILE.exists():
        with data_lock():
            with pd.ExcelWriter(MASTER_FILE, engine="openpyxl") as writer:
                for s, cols in SHEETS.items():
                    pd.DataFrame(columns=cols).to_excel(writer, sheet_name=s, index=False)
    users = read_master("Users")
    if users.empty:
        users.loc[0] = ["admin", pw_hash("ChangeMe@123"), "Admin", "Administrator", "", "", "Yes", datetime.now().isoformat(timespec="seconds")]
        write_master("Users", users)
    # Seed starter product rows only if product master is empty.
    if read_master("Products").empty:
        p = pd.DataFrame([["P001","Campa Cola 200ml","","Bottle","Yes",datetime.now().isoformat(timespec="seconds")],
                          ["P002","Campa Orange 200ml","","Bottle","Yes",datetime.now().isoformat(timespec="seconds")]], columns=SHEETS["Products"])
        write_master("Products", p)

def sales_file(month):
    return DATA_DIR / f"Sales_{month}.xlsx"

def read_sales(month):
    path = sales_file(month)
    if not path.exists(): return pd.DataFrame(columns=SALES_COLS)
    try:
        df = pd.read_excel(path, dtype=str).fillna("")
        for c in SALES_COLS:
            if c not in df.columns: df[c] = ""
        return df[SALES_COLS]
    except Exception:
        return pd.DataFrame(columns=SALES_COLS)

def write_sales(month, df):
    with data_lock():
        tmp = sales_file(month).with_suffix(".tmp.xlsx")
        df[SALES_COLS].fillna("").to_excel(tmp, index=False, engine="openpyxl")
        wb = load_workbook(tmp)
        ws = wb.active
        ws.freeze_panes = "A2"; ws.auto_filter.ref = ws.dimensions
        for i, col in enumerate(SALES_COLS, 1):
            ws.column_dimensions[get_column_letter(i)].width = min(max(14, len(col)+3), 28)
        wb.save(tmp)
        os.replace(tmp, sales_file(month))

def all_sales(start=None, end=None):
    frames=[]
    for p in sorted(DATA_DIR.glob("Sales_*.xlsx")):
        df=read_sales(p.stem.replace("Sales_",""))
        if not df.empty: frames.append(df)
    if not frames: return pd.DataFrame(columns=SALES_COLS)
    df=pd.concat(frames, ignore_index=True)
    df=df[df.status != "Deleted"]
    if start:
        df=df[pd.to_datetime(df.sale_date, errors="coerce").dt.date >= start]
    if end:
        df=df[pd.to_datetime(df.sale_date, errors="coerce").dt.date <= end]
    return df

def save_sale_lines(month, rows, sale_id=None):
    df=read_sales(month)
    if sale_id:
        df=df[df.sale_id != sale_id]
    df=pd.concat([df, pd.DataFrame(rows)], ignore_index=True)
    write_sales(month, df)

def active(df):
    if df.empty: return df
    return df[df.active.astype(str).str.lower().isin(["yes","true","1"])]

def weekdays_label(days):
    return ", ".join(days)

def sidebar_user(user):
    st.sidebar.markdown("### G.R. Traders")
    st.sidebar.caption("Campa Beat Management")
    st.sidebar.write(f"**{user['name']}**")
    st.sidebar.caption(f"{user['role']} · @{user['username']}")
    st.sidebar.divider()
    if st.sidebar.button("Log out", use_container_width=True):
        st.session_state.clear(); st.rerun()

def metric_row(df):
    total = pd.to_numeric(df.quantity, errors="coerce").fillna(0).sum() if not df.empty else 0
    outlets = df.outlet_id.nunique() if not df.empty else 0
    orders = df.sale_id.nunique() if not df.empty else 0
    a,b,c=st.columns(3)
    a.metric("Total quantity", f"{total:,.0f}")
    b.metric("Outlets billed", f"{outlets:,}")
    c.metric("Sale entries", f"{orders:,}")

def login():
    st.title("🥤 G.R. Traders")
    st.subheader("Campa Beat Management System")
    with st.form("login_form"):
        username=st.text_input("Username")
        password=st.text_input("Password", type="password")
        submit=st.form_submit_button("Sign in", use_container_width=True)
    if submit:
        users=active(read_master("Users"))
        match=users[users.username.str.lower()==username.strip().lower()]
        if not match.empty and pw_check(password, match.iloc[0].password_hash):
            row=match.iloc[0].to_dict()
            st.session_state.user={k:row[k] for k in ["username","role","name","mobile","address"]}
            st.rerun()
        else: st.error("Invalid username or password, or account is inactive.")
    st.caption("For initial access, see the setup instructions in README.txt.")

def cso_profile(user):
    st.subheader("My Profile")
    users=read_master("Users"); idx=users.index[users.username==user["username"]]
    if len(idx)==0: st.error("Profile not found."); return
    r=users.loc[idx[0]]
    with st.form("profile"):
        name=st.text_input("CSO Name",r["name"])
        mobile=st.text_input("Mobile Number",r["mobile"])
        address=st.text_area("Address",r["address"])
        password=st.text_input("Change password (leave blank to keep current)",type="password")
        ok=st.form_submit_button("Save profile")
    if ok:
        users.loc[idx[0],["name","mobile","address"]]=[name,mobile,address]
        if password: users.loc[idx[0],"password_hash"]=pw_hash(password)
        write_master("Users",users); st.session_state.user.update(name=name,mobile=mobile,address=address)
        log_action(user["username"],"UPDATE","User",user["username"],"Profile updated")
        st.success("Profile updated.")

def beat_plan(user):
    st.subheader("Beat Plan Management")
    beats=read_master("Beats"); outlets=read_master("Outlets")
    mine=beats[beats.username==user["username"]]
    days=["Monday","Tuesday","Wednesday","Thursday","Friday","Saturday","Sunday"]
    with st.expander("➕ Add a new beat", expanded=mine.empty):
        with st.form("add_beat"):
            bname=st.text_input("Beat name")
            bdays=st.multiselect("Beat days",days)
            add=st.form_submit_button("Add beat")
        if add:
            if not bname.strip() or not bdays: st.error("Enter a beat name and select at least one day.")
            elif ((mine.beat_name.str.lower()==bname.strip().lower()) & (mine.active=="Yes")).any(): st.error("This beat already exists.")
            else:
                bid="B"+secrets.token_hex(4).upper()
                beats.loc[len(beats)] = [bid,user["username"],bname.strip(),", ".join(bdays),"Yes",datetime.now().isoformat(timespec="seconds")]
                write_master("Beats",beats); log_action(user["username"],"CREATE","Beat",bid,bname); st.success("Beat created."); st.rerun()
    if not mine.empty:
        for _, beat in mine.iterrows():
            with st.expander(f"{beat.beat_name} · {beat.beat_days}"):
                with st.form(f"edit_{beat.beat_id}"):
                    name=st.text_input("Beat name",beat.beat_name)
                    selected=[d for d in days if d in beat.beat_days]
                    newdays=st.multiselect("Beat days",days,default=selected)
                    c1,c2=st.columns(2)
                    update=c1.form_submit_button("Update beat")
                    delete=c2.form_submit_button("Delete beat")
                if update:
                    if not name.strip() or not newdays: st.error("Beat name and days are required.")
                    else:
                        beats.loc[beats.beat_id==beat.beat_id,["beat_name","beat_days"]]=[name.strip(),", ".join(newdays)]
                        write_master("Beats",beats); log_action(user["username"],"UPDATE","Beat",beat.beat_id,name); st.rerun()
                if delete:
                    beats.loc[beats.beat_id==beat.beat_id,"active"]="No"
                    outlets.loc[outlets.beat_id==beat.beat_id,"active"]="No"
                    write_master("Beats",beats); write_master("Outlets",outlets)
                    log_action(user["username"],"DELETE","Beat",beat.beat_id,"Beat and its outlets deactivated"); st.rerun()
    st.divider()
    st.markdown("#### Outlet management")
    active_beats=active(mine)
    if active_beats.empty: st.info("Create a beat before adding outlets."); return
    with st.expander("➕ Add outlet"):
        with st.form("add_outlet"):
            beatid=st.selectbox("Beat",active_beats.beat_id,format_func=lambda x: active_beats.loc[active_beats.beat_id==x,"beat_name"].iloc[0])
            oname=st.text_input("Outlet name"); owner=st.text_input("Owner's name")
            mobile=st.text_input("Mobile number"); address=st.text_input("Address (optional)")
            add=st.form_submit_button("Add outlet")
        if add:
            if not oname.strip(): st.error("Outlet name is required.")
            else:
                oid="O"+secrets.token_hex(4).upper()
                outlets.loc[len(outlets)]=[oid,user["username"],beatid,oname.strip(),owner,mobile,address,"Yes",datetime.now().isoformat(timespec="seconds")]
                write_master("Outlets",outlets); log_action(user["username"],"CREATE","Outlet",oid,oname); st.success("Outlet added."); st.rerun()
    mineout=active(outlets[outlets.username==user["username"]])
    if not mineout.empty:
        st.markdown("#### Edit or deactivate outlets")
        options=mineout.outlet_id.tolist()
        oid=st.selectbox("Select outlet",options,format_func=lambda x: mineout.loc[mineout.outlet_id==x,"outlet_name"].iloc[0],key="outlet_edit_select")
        o=mineout[mineout.outlet_id==oid].iloc[0]
        with st.form("edit_outlet"):
            bchoices=active_beats.beat_id.tolist()
            bidx=bchoices.index(o.beat_id) if o.beat_id in bchoices else 0
            newbeat=st.selectbox("Beat",bchoices,index=bidx,format_func=lambda x: active_beats.loc[active_beats.beat_id==x,"beat_name"].iloc[0])
            on=st.text_input("Outlet name",o.outlet_name); ow=st.text_input("Owner name",o.owner_name)
            mo=st.text_input("Mobile",o.mobile); ad=st.text_input("Address",o.address)
            x,y=st.columns(2); upd=x.form_submit_button("Update outlet"); deact=y.form_submit_button("Deactivate outlet")
        if upd:
            outlets.loc[outlets.outlet_id==oid,["beat_id","outlet_name","owner_name","mobile","address"]]=[newbeat,on,ow,mo,ad]
            write_master("Outlets",outlets); log_action(user["username"],"UPDATE","Outlet",oid,on); st.rerun()
        if deact:
            outlets.loc[outlets.outlet_id==oid,"active"]="No"; write_master("Outlets",outlets)
            log_action(user["username"],"DEACTIVATE","Outlet",oid,on); st.rerun()

def daily_sale(user):
    st.subheader("Daily Beat-wise Sale")
    today=date.today(); weekday=today.strftime("%A")
    beats=active(read_master("Beats")); beats=beats[beats.username==user["username"]]
    outlets=active(read_master("Outlets")); outlets=outlets[outlets.username==user["username"]]
    products=active(read_master("Products"))
    if beats.empty: st.warning("No active beats found. Add your beat plan first."); return
    default=beats[beats.beat_days.str.contains(weekday,case=False,na=False)]
    options=beats.beat_id.tolist()
    chosen=st.selectbox("Select beat",options,index=options.index(default.iloc[0].beat_id) if not default.empty else 0,
                        format_func=lambda x: beats.loc[beats.beat_id==x,"beat_name"].iloc[0])
    boutlets=outlets[outlets.beat_id==chosen]
    if boutlets.empty: st.info("No active outlets in this beat."); return
    oid=st.selectbox("Select outlet",boutlets.outlet_id,format_func=lambda x: boutlets.loc[boutlets.outlet_id==x,"outlet_name"].iloc[0])
    outlet=boutlets[boutlets.outlet_id==oid].iloc[0]
    beat=beats[beats.beat_id==chosen].iloc[0]
    st.caption(f"Owner: {outlet.owner_name or '—'} · Mobile: {outlet.mobile or '—'}")
    if products.empty: st.warning("No active products. Ask Admin to add products."); return
    st.markdown("#### Enter quantity sold")
    if "sale_draft" not in st.session_state: st.session_state.sale_draft={}
    with st.form("sale_entry"):
        quantities={}
        cols=st.columns(2)
        for i,(_,p) in enumerate(products.iterrows()):
            with cols[i%2]:
                quantities[p.product_id]=st.number_input(f"{p.product_name} ({p.unit})",min_value=0,step=1,value=0,key=f"qty_{p.product_id}")
        sale_date=st.date_input("Sale date",value=today)
        submit=st.form_submit_button("Review and save sale",use_container_width=True)
    if submit:
        entered=[(pid,int(q)) for pid,q in quantities.items() if q>0]
        if not entered: st.warning("Enter a quantity for at least one product.")
        else:
            st.session_state.sale_draft={"outlet":outlet.to_dict(),"beat":beat.to_dict(),"date":sale_date.isoformat(),"items":entered}
            st.rerun()
    draft=st.session_state.get("sale_draft")
    if draft and draft["outlet"]["outlet_id"]==oid:
        with st.container(border=True):
            st.warning("Please confirm this sale before it is saved.")
            st.write(f"**Outlet:** {draft['outlet']['outlet_name']}  ·  **Beat:** {draft['beat']['beat_name']}  ·  **Date:** {draft['date']}")
            pmap=products.set_index("product_id").product_name.to_dict()
            st.dataframe(pd.DataFrame([{"Product":pmap.get(pid,pid),"Quantity":q} for pid,q in draft["items"]]),hide_index=True,use_container_width=True)
            c1,c2=st.columns(2)
            if c1.button("Confirm and save",type="primary",use_container_width=True):
                month=draft["date"][:7].replace("-","")
                sid="S"+secrets.token_hex(6).upper()
                now=datetime.now().isoformat(timespec="seconds")
                rows=[]
                for pid,q in draft["items"]:
                    prod=products[products.product_id==pid].iloc[0]
                    rows.append(dict(sale_id=sid,sale_date=draft["date"],username=user["username"],cso_name=user["name"],
                        beat_id=draft["beat"]["beat_id"],beat_name=draft["beat"]["beat_name"],outlet_id=draft["outlet"]["outlet_id"],
                        outlet_name=draft["outlet"]["outlet_name"],product_id=pid,product_name=prod.product_name,quantity=str(q),
                        created_at=now,updated_at=now,updated_by=user["username"],status="Active"))
                save_sale_lines(month,rows); log_action(user["username"],"CREATE","Sale",sid,draft["outlet"]["outlet_name"])
                st.session_state.pop("sale_draft",None); st.success("Sale saved successfully."); st.rerun()
            if c2.button("Cancel",use_container_width=True):
                st.session_state.pop("sale_draft",None); st.rerun()

def sale_history(user):
    st.subheader("Sale History & Corrections")
    start=st.date_input("From date",value=date.today().replace(day=1),key="hist_start")
    end=st.date_input("To date",value=date.today(),key="hist_end")
    df=all_sales(start,end); df=df[df.username==user["username"]]
    if df.empty: st.info("No sales found for this period."); return
    st.dataframe(df[["sale_date","beat_name","outlet_name","product_name","quantity","sale_id"]],hide_index=True,use_container_width=True)
    ids=df.sale_id.drop_duplicates().tolist()
    sid=st.selectbox("Select sale entry to correct",ids)
    group=df[df.sale_id==sid]
    st.caption(f"{group.iloc[0].outlet_name} · {group.iloc[0].sale_date} · {group.iloc[0].beat_name}")
    products=active(read_master("Products"))
    with st.form("correct_sale"):
        newdate=st.date_input("Sale date",value=pd.to_datetime(group.iloc[0].sale_date).date())
        vals={}
        for _,p in products.iterrows():
            old=group[group.product_id==p.product_id]
            vals[p.product_id]=st.number_input(p.product_name,min_value=0,step=1,value=int(pd.to_numeric(old.quantity,errors="coerce").fillna(0).sum()),key=f"corr_{sid}_{p.product_id}")
        reason=st.text_input("Reason for correction",placeholder="Required")
        save=st.form_submit_button("Save correction")
    if save:
        if not reason.strip(): st.error("Please enter a correction reason.")
        else:
            # Replace the selected sale ID in its original month file; move to new month if needed.
            original_month=str(group.iloc[0].sale_date)[:7].replace("-","")
            olddf=read_sales(original_month)
            olddf=olddf[olddf.sale_id!=sid]
            write_sales(original_month,olddf)
            prodmap=products.set_index("product_id").product_name.to_dict()
            now=datetime.now().isoformat(timespec="seconds")
            new_sid="S"+secrets.token_hex(6).upper()
            rows=[]
            for pid,q in vals.items():
                if q>0:
                    old=group[group.product_id==pid]
                    rows.append(dict(sale_id=new_sid,sale_date=newdate.isoformat(),username=user["username"],cso_name=user["name"],
                        beat_id=group.iloc[0].beat_id,beat_name=group.iloc[0].beat_name,outlet_id=group.iloc[0].outlet_id,
                        outlet_name=group.iloc[0].outlet_name,product_id=pid,product_name=prodmap.get(pid,pid),quantity=str(q),
                        created_at=group.iloc[0].created_at,updated_at=now,updated_by=user["username"],status="Active"))
            if rows: save_sale_lines(newdate.strftime("%Y%m"),rows)
            log_action(user["username"],"CORRECT","Sale",sid,reason)
            st.success("Correction saved. The previous values are retained in the audit log only."); st.rerun()

def reports(user, admin=False):
    st.subheader("Sales Reports")
    c1,c2=st.columns(2)
    start=c1.date_input("From",value=date.today().replace(day=1),key="rstart")
    end=c2.date_input("To",value=date.today(),key="rend")
    df=all_sales(start,end)
    if not admin: df=df[df.username==user["username"]]
    users=read_master("Users")
    if admin:
        cso_opts=["All"]+sorted(df.cso_name.dropna().unique().tolist())
        cso=st.selectbox("CSO",cso_opts)
        if cso!="All": df=df[df.cso_name==cso]
    beat_opts=["All"]+sorted(df.beat_name.dropna().unique().tolist())
    beat=st.selectbox("Beat",beat_opts)
    if beat!="All": df=df[df.beat_name==beat]
    product_opts=["All"]+sorted(df.product_name.dropna().unique().tolist())
    product=st.selectbox("Product",product_opts)
    if product!="All": df=df[df.product_name==product]
    if df.empty: st.info("No sales match the selected filters."); return
    metric_row(df)
    a,b=st.columns(2)
    with a:
        st.markdown("#### Product-wise quantity")
        prod=df.groupby("product_name",as_index=False).quantity.apply(lambda x: pd.to_numeric(x,errors="coerce").fillna(0).sum()).rename(columns={"quantity":"Quantity"})
        st.dataframe(prod,hide_index=True,use_container_width=True)
    with b:
        st.markdown("#### Beat-wise quantity")
        beatdf=df.assign(quantity=pd.to_numeric(df.quantity,errors="coerce").fillna(0)).groupby("beat_name",as_index=False).quantity.sum()
        st.dataframe(beatdf,hide_index=True,use_container_width=True)
    st.markdown("#### Outlet-wise sale")
    outletdf=df.assign(quantity=pd.to_numeric(df.quantity,errors="coerce").fillna(0)).groupby(["cso_name","beat_name","outlet_name"],as_index=False).quantity.sum()
    st.dataframe(outletdf,hide_index=True,use_container_width=True)
    st.download_button("Download filtered report (CSV)",df.to_csv(index=False).encode("utf-8-sig"),"campa_sales_report.csv","text/csv")

def admin_accounts():
    st.subheader("Account Management")
    users=read_master("Users")
    with st.expander("➕ Create account",expanded=False):
        with st.form("create_user"):
            username=st.text_input("Username")
            name=st.text_input("Full name")
            role=st.selectbox("Account type",["CSO","ASE/ASM","Admin"])
            mobile=st.text_input("Mobile number")
            address=st.text_area("Address")
            password=st.text_input("Temporary password",type="password")
            create=st.form_submit_button("Create account")
        if create:
            if not all([username.strip(),name.strip(),password]): st.error("Username, name and password are required.")
            elif (users.username.str.lower()==username.strip().lower()).any(): st.error("Username already exists.")
            else:
                users.loc[len(users)]=[username.strip(),pw_hash(password),role,name.strip(),mobile,address,"Yes",datetime.now().isoformat(timespec="seconds")]
                write_master("Users",users); log_action("admin","CREATE","User",username,role); st.success("Account created."); st.rerun()
    st.markdown("#### Existing accounts")
    if users.empty: st.info("No accounts."); return
    for _,u in users.iterrows():
        with st.expander(f"{u['name']} · {u['role']} · @{u['username']} · {u['active']}"):
            with st.form(f"user_{u['username']}"):
                nm=st.text_input("Name",u["name"]); mob=st.text_input("Mobile",u["mobile"])
                addr=st.text_area("Address",u["address"])
                rl=st.selectbox("Role",["CSO","ASE/ASM","Admin"],index=["CSO","ASE/ASM","Admin"].index(u["role"]))
                activeval=st.selectbox("Status",["Yes","No"],index=0 if u["active"]=="Yes" else 1)
                newpw=st.text_input("Reset password (optional)",type="password")
                x,y=st.columns(2); upd=x.form_submit_button("Update"); delete=y.form_submit_button("Deactivate account")
            if upd:
                users.loc[users.username==u["username"],["name","mobile","address","role","active"]]=[nm,mob,addr,rl,activeval]
                if newpw: users.loc[users.username==u["username"],"password_hash"]=pw_hash(newpw)
                write_master("Users",users); log_action("admin","UPDATE","User",u["username"],"Account updated"); st.rerun()
            if delete:
                if u["username"]=="admin": st.error("The default admin account cannot be deactivated.")
                else:
                    users.loc[users.username==u["username"],"active"]="No"
                    write_master("Users",users); log_action("admin","DEACTIVATE","User",u["username"],"Account deactivated"); st.rerun()

def admin_products():
    st.subheader("Product Master")
    products=read_master("Products")
    with st.expander("➕ Add product"):
        with st.form("new_product"):
            name=st.text_input("Product name"); sku=st.text_input("SKU / code"); unit=st.text_input("Unit",value="Case")
            add=st.form_submit_button("Add product")
        if add:
            if not name.strip(): st.error("Product name required.")
            elif (products.product_name.str.lower()==name.strip().lower()).any(): st.error("Product already exists.")
            else:
                pid="P"+secrets.token_hex(4).upper()
                products.loc[len(products)]=[pid,name.strip(),sku,unit,"Yes",datetime.now().isoformat(timespec="seconds")]
                write_master("Products",products); log_action("admin","CREATE","Product",pid,name); st.rerun()
    if not products.empty:
        st.dataframe(products[["product_id","product_name","sku","unit","active"]],hide_index=True,use_container_width=True)
        pid=st.selectbox("Select product to edit",products.product_id,format_func=lambda x: products.loc[products.product_id==x,"product_name"].iloc[0])
        p=products[products.product_id==pid].iloc[0]
        with st.form("edit_product"):
            nm=st.text_input("Product name",p.product_name); sku=st.text_input("SKU",p.sku); unit=st.text_input("Unit",p.unit)
            status=st.selectbox("Status",["Yes","No"],index=0 if p.active=="Yes" else 1)
            save=st.form_submit_button("Save product")
        if save:
            products.loc[products.product_id==pid,["product_name","sku","unit","active"]]=[nm,sku,unit,status]
            write_master("Products",products); log_action("admin","UPDATE","Product",pid,nm); st.rerun()

def main():
    ensure_setup()
    if "user" not in st.session_state:
        login(); return
    user=st.session_state.user
    sidebar_user(user)
    role=user["role"]
    st.title("🥤 Campa Beat & Sales")
    st.caption("G.R. Traders · Distributor Management")
    if role=="CSO":
        menu=st.sidebar.radio("Navigation",["Daily Sale","Beat Plan","Sale History","My Reports","My Profile"])
        if menu=="Daily Sale": daily_sale(user)
        elif menu=="Beat Plan": beat_plan(user)
        elif menu=="Sale History": sale_history(user)
        elif menu=="My Reports": reports(user)
        else: cso_profile(user)
    elif role=="ASE/ASM":
        st.sidebar.radio("Navigation",["Reports"])
        reports(user,admin=True)
    elif role=="Admin":
        menu=st.sidebar.radio("Navigation",["Reports","Account Management","Product Management"])
        if menu=="Reports": reports(user,admin=True)
        elif menu=="Account Management": admin_accounts()
        else: admin_products()
    else:
        st.error("Your account role is not recognized. Contact Admin.")

if __name__=="__main__":
    main()

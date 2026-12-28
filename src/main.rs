mod auth;
mod db;
mod models;
mod views;

use std::collections::HashMap;
use std::env;

use askama::Template;
use axum::extract::{Form, Path, Query, State};
use axum::http::{header, StatusCode};
use axum::response::{Html, IntoResponse, Redirect, Response};
use axum::routing::{get, post};
use axum::{Router, Form as AxumForm};
use chrono::{Datelike, NaiveDate};
use serde::Deserialize;
use sqlx::postgres::PgPoolOptions;
use sqlx::PgPool;
use tower_http::trace::TraceLayer;
use tower_sessions::{MemoryStore, Session, SessionManagerLayer};

use crate::models::*;
use crate::views::*;

#[derive(Clone)]
struct AppState {
    pool: PgPool,
}

#[derive(Deserialize, Default)]
struct NoticeQuery {
    msg: Option<String>,
}

fn notice(q: &NoticeQuery) -> Option<String> {
    q.msg.clone()
}

fn html<T: Template>(t: T) -> Response {
    match t.render() {
        Ok(s) => Html(s).into_response(),
        Err(e) => (
            StatusCode::INTERNAL_SERVER_ERROR,
            format!("Template error: {e}"),
        )
            .into_response(),
    }
}

fn redirect_msg(path: &str, msg: &str) -> Response {
    Redirect::to(&format!("{}?msg={}", path, urlencoding::encode(msg))).into_response()
}

async fn current_user(session: &Session) -> Option<SessionUser> {
    session
        .get::<SessionUser>("user")
        .await
        .ok()
        .flatten()
}

fn admin_guard(user: &SessionUser) -> Option<Response> {
    if user.role.eq_ignore_ascii_case("admin") {
        None
    } else {
        Some((StatusCode::FORBIDDEN, "Admin only").into_response())
    }
}

fn weekday_name(d: NaiveDate) -> String {
    d.format("%A").to_string()
}

fn month_key(d: NaiveDate) -> String {
    d.format("%Y%m").to_string()
}

fn compute_is_jump(sale_date: &str, beat_days: &str) -> bool {
    let Ok(d) = NaiveDate::parse_from_str(sale_date, "%Y-%m-%d") else {
        return false;
    };

    let wd = d.format("%A").to_string().to_lowercase();

    !beat_days
        .to_lowercase()
        .split(',')
        .any(|x| x.trim() == wd)
}

fn metrics(sales: &[SaleView]) -> Metrics {
    let mut m = Metrics::default();
    let mut all_calls = std::collections::HashSet::new();
    let mut productive = std::collections::HashSet::new();
    let mut jump = std::collections::HashSet::new();
    let mut productive_jump = std::collections::HashSet::new();

    for s in sales {
        all_calls.insert(s.sale_id.clone());

        let qty: f64 = s.quantity.parse().unwrap_or(0.0);
        let is_sale = s.sale_type.eq_ignore_ascii_case("sale");

        if is_sale {
            m.total_cases += qty;
        }

        if is_sale && qty > 0.0 {
            productive.insert(s.sale_id.clone());
        }

        if s.is_jump {
            jump.insert(s.sale_id.clone());
            if is_sale {
                m.jump_cases += qty;
            }
            if is_sale && qty > 0.0 {
                productive_jump.insert(s.sale_id.clone());
            }
        }
    }

    m.total_calls = all_calls.len();
    m.productive_calls = productive.len();
    m.jump_calls = jump.len();
    m.productive_jump_calls = productive_jump.len();
    m
}

#[derive(Deserialize)]
struct LoginForm {
    username: String,
    password: String,
}

#[derive(Deserialize)]
struct ProfileForm {
    name: String,
    mobile: String,
    address: String,
    password: Option<String>,
}

#[derive(Deserialize)]
struct BeatForm {
    beat_name: String,
    mon: Option<String>,
    tue: Option<String>,
    wed: Option<String>,
    thu: Option<String>,
    fri: Option<String>,
    sat: Option<String>,
    sun: Option<String>,
}

fn beat_form_days(f: &BeatForm) -> Vec<String> {
    let mut out = Vec::new();
    for (day, value) in [
        ("Monday", &f.mon),
        ("Tuesday", &f.tue),
        ("Wednesday", &f.wed),
        ("Thursday", &f.thu),
        ("Friday", &f.fri),
        ("Saturday", &f.sat),
        ("Sunday", &f.sun),
    ] {
        if value.is_some() {
            out.push(day.to_string());
        }
    }
    out
}

#[derive(Deserialize)]
struct OutletForm {
    beat_id: String,
    outlet_name: String,
    owner_name: Option<String>,
    mobile: Option<String>,
    address: Option<String>,
    active: Option<String>,
}

#[derive(Deserialize)]
struct NilForm {
    beat_id: String,
    outlet_id: String,
    reason: String,
    other: Option<String>,
}

#[derive(Deserialize)]
struct CancelForm {
    beat_id: String,
    outlet_id: String,
}

#[derive(Deserialize)]
struct DailyQuery {
    beat_id: Option<String>,
    outlet_id: Option<String>,
    msg: Option<String>,
    review: Option<String>,
}

#[derive(Deserialize)]
struct HistoryQuery {
    start: Option<String>,
    end: Option<String>,
    sid: Option<String>,
    msg: Option<String>,
}

#[derive(Deserialize)]
struct CorrectNilForm {
    sid: String,
    original_date: String,
    newdate: String,
    reason: String,
    other: Option<String>,
}

#[derive(Deserialize)]
struct UserForm {
    original_username: Option<String>,
    username: String,
    role: String,
    name: String,
    mobile: Option<String>,
    address: Option<String>,
    active: Option<String>,
    password: Option<String>,
}

#[derive(Deserialize)]
struct ProductForm {
    original_product_id: Option<String>,
    product_id: String,
    product_name: String,
    sku: Option<String>,
    unit: Option<String>,
    active: Option<String>,
}

async fn root(session: Session) -> Response {
    if current_user(&session).await.is_some() {
        Redirect::to("/daily").into_response()
    } else {
        Redirect::to("/login").into_response()
    }
}

async fn login_get(session: Session, Query(q): Query<NoticeQuery>) -> Response {
    if current_user(&session).await.is_some() {
        return Redirect::to("/daily").into_response();
    }

    html(LoginT {
        title: "Login",
        user: None,
        notice: notice(&q),
        error: None,
    })
}

async fn login_post(
    State(st): State<AppState>,
    session: Session,
    Form(f): Form<LoginForm>,
) -> Response {
    let users = db::read_users(&st.pool).await.unwrap_or_default();

    let target = f.username.trim().to_lowercase();

    let matched = users
        .into_iter()
        .filter(|u| u.is_active())
        .find(|u| u.username.trim().to_lowercase() == target);

    if let Some(u) = matched {
        if auth::pw_check(&f.password, &u.password_hash) {
            let su = SessionUser::from(&u);
            let _ = session.insert("user", &su).await;
            return Redirect::to("/daily").into_response();
        }
    }

    html(LoginT {
        title: "Login",
        user: None,
        notice: None,
        error: Some("Invalid username or password, or account is inactive.".into()),
    })
}

async fn logout(session: Session) -> Response {
    let _ = session.clear().await;
    Redirect::to("/login").into_response()
}

async fn profile_get(session: Session, Query(q): Query<NoticeQuery>) -> Response {
    let Some(user) = current_user(&session).await else {
        return Redirect::to("/login").into_response();
    };

    let users = db::read_users(&st_pool(&session).await).await.unwrap_or_default();

    let Some(u) = users.into_iter().find(|u| u.username == user.username) else {
        return html(ProfileT {
            title: "My Profile",
            user: Some(user),
            notice: notice(&q),
            error: Some("Profile not found.".into()),
            name: String::new(),
            mobile: String::new(),
            address: String::new(),
        });
    };

    html(ProfileT {
        title: "My Profile",
        user: Some(user),
        notice: notice(&q),
        error: None,
        name: u.name,
        mobile: u.mobile,
        address: u.address,
    })
}

async fn st_pool(_session: &Session) -> PgPool {
    // This helper is intentionally replaced by State in handlers.
    // Kept only to avoid accidental use; see profile_post for real pool access.
    panic!("use State<AppState>");
}

async fn profile_post(
    State(st): State<AppState>,
    session: Session,
    Form(f): Form<ProfileForm>,
) -> Response {
    let Some(user) = current_user(&session).await else {
        return Redirect::to("/login").into_response();
    };

    let mut users = db::read_users(&st.pool).await.unwrap_or_default();

    let Some(idx) = users.iter().position(|u| u.username == user.username) else {
        return html(ProfileT {
            title: "My Profile",
            user: Some(user),
            notice: None,
            error: Some("Profile not found.".into()),
            name: String::new(),
            mobile: String::new(),
            address: String::new(),
        });
    };

    users[idx].name = f.name.clone();
    users[idx].mobile = f.mobile.clone();
    users[idx].address = f.address.clone();

    if let Some(pw) = &f.password {
        if !pw.is_empty() {
            users[idx].password_hash = auth::pw_hash(pw, None);
        }
    }

    let _ = db::write_users(&st.pool, &users).await;

    let su = SessionUser {
        username: user.username.clone(),
        role: user.role.clone(),
        name: f.name.clone(),
        mobile: f.mobile.clone(),
        address: f.address.clone(),
    };
    let _ = session.insert("user", &su).await;

    let _ = db::log_action(
        &st.pool,
        &user.username,
        "UPDATE",
        "User",
        &user.username,
        "Profile updated",
    )
    .await;

    redirect_msg("/profile", "Profile updated.")
}

async fn render_beats(
    st: &AppState,
    user: &SessionUser,
    notice: Option<String>,
    error: Option<String>,
) -> Response {
    let beats = db::read_beats(&st.pool, &user.username)
        .await
        .unwrap_or_default();
    let outlets = db::read_outlets(&st.pool, &user.username)
        .await
        .unwrap_or_default();

    let outlet_beats = beats
        .iter()
        .filter(|b| b.is_active())
        .cloned()
        .collect::<Vec<_>>();

    html(BeatsT {
        title: "Beat Plan",
        user: Some(user.clone()),
        notice,
        error,
        beats: beats.into_iter().map(BeatRow::from).collect(),
        outlets,
        outlet_beats,
    })
}

async fn beats_get(
    State(st): State<AppState>,
    session: Session,
    Query(q): Query<NoticeQuery>,
) -> Response {
    let Some(user) = current_user(&session).await else {
        return Redirect::to("/login").into_response();
    };

    render_beats(&st, &user, notice(&q), None).await
}

async fn beats_add(
    State(st): State<AppState>,
    session: Session,
    Form(f): Form<BeatForm>,
) -> Response {
    let Some(user) = current_user(&session).await else {
        return Redirect::to("/login").into_response();
    };

    let name = f.beat_name.trim().to_string();
    let days = beat_form_days(&f);

    if name.is_empty() || days.is_empty() {
        return render_beats(
            &st,
            &user,
            None,
            Some("Enter a beat name and select at least one day.".into()),
        )
        .await;
    }

    let mut beats = db::read_beats(&st.pool, &user.username)
        .await
        .unwrap_or_default();

    if beats
        .iter()
        .any(|b| b.is_active() && b.beat_name.eq_ignore_ascii_case(&name))
    {
        return render_beats(
            &st,
            &user,
            None,
            Some("This beat already exists.".into()),
        )
        .await;
    }

    let all = db::read_all_beats(&st.pool).await.unwrap_or_default();
    let id = auth::next_id(
        &all.iter().map(|b| b.beat_id.clone()).collect::<Vec<_>>(),
        "B",
    );

    beats.push(Beat {
        beat_id: id.clone(),
        username: user.username.clone(),
        beat_name: name.clone(),
        beat_days: days.join(", "),
        active: "Yes".into(),
        created_at: auth::now_iso(),
    });

    let _ = db::write_beats(&st.pool, &user.username, &beats).await;
    let _ = db::log_action(&st.pool, &user.username, "CREATE", "Beat", &id, &name).await;

    redirect_msg("/beats", &format!("Beat created with ID {id}."))
}

async fn beats_update(
    State(st): State<AppState>,
    session: Session,
    Path(id): Path<String>,
    Form(f): Form<BeatForm>,
) -> Response {
    let Some(user) = current_user(&session).await else {
        return Redirect::to("/login").into_response();
    };

    let name = f.beat_name.trim().to_string();
    let days = beat_form_days(&f);

    if name.is_empty() || days.is_empty() {
        return render_beats(
            &st,
            &user,
            None,
            Some("Beat name and days are required.".into()),
        )
        .await;
    }

    let mut beats = db::read_beats(&st.pool, &user.username)
        .await
        .unwrap_or_default();

    let Some(b) = beats.iter_mut().find(|b| b.beat_id == id) else {
        return render_beats(&st, &user, None, Some("Beat not found.".into())).await;
    };

    b.beat_name = name.clone();
    b.beat_days = days.join(", ");

    let _ = db::write_beats(&st.pool, &user.username, &beats).await;
    let _ = db::log_action(&st.pool, &user.username, "UPDATE", "Beat", &id, &name).await;

    redirect_msg("/beats", "Beat updated.")
}

async fn beats_delete(
    State(st): State<AppState>,
    session: Session,
    Path(id): Path<String>,
) -> Response {
    let Some(user) = current_user(&session).await else {
        return Redirect::to("/login").into_response();
    };

    let mut beats = db::read_beats(&st.pool, &user.username)
        .await
        .unwrap_or_default();
    let mut outlets = db::read_outlets(&st.pool, &user.username)
        .await
        .unwrap_or_default();

    if let Some(b) = beats.iter_mut().find(|b| b.beat_id == id) {
        b.active = "No".into();
    }

    for o in outlets.iter_mut().filter(|o| o.beat_id == id) {
        o.active = "No".into();
    }

    let _ = db::write_beats(&st.pool, &user.username, &beats).await;
    let _ = db::write_outlets(&st.pool, &user.username, &outlets).await;
    let _ = db::log_action(
        &st.pool,
        &user.username,
        "DELETE",
        "Beat",
        &id,
        "Beat and its outlets deactivated",
    )
    .await;

    redirect_msg("/beats", "Beat deactivated.")
}

async fn outlets_add(
    State(st): State<AppState>,
    session: Session,
    Form(f): Form<OutletForm>,
) -> Response {
    let Some(user) = current_user(&session).await else {
        return Redirect::to("/login").into_response();
    };

    let name = f.outlet_name.trim().to_string();
    if name.is_empty() {
        return render_beats(
            &st,
            &user,
            None,
            Some("Outlet name is required.".into()),
        )
        .await;
    }

    let mut outlets = db::read_outlets(&st.pool, &user.username)
        .await
        .unwrap_or_default();

    let all = db::read_all_outlets(&st.pool).await.unwrap_or_default();
    let id = auth::next_id(
        &all.iter().map(|o| o.outlet_id.clone()).collect::<Vec<_>>(),
        "O",
    );

    outlets.push(Outlet {
        outlet_id: id.clone(),
        username: user.username.clone(),
        beat_id: f.beat_id,
        outlet_name: name.clone(),
        owner_name: f.owner_name.unwrap_or_default(),
        mobile: f.mobile.unwrap_or_default(),
        address: f.address.unwrap_or_default(),
        active: f.active.unwrap_or_else(|| "Yes".into()),
        created_at: auth::now_iso(),
    });

    let _ = db::write_outlets(&st.pool, &user.username, &outlets).await;
    let _ = db::log_action(&st.pool, &user.username, "CREATE", "Outlet", &id, &name).await;

    redirect_msg("/beats", &format!("Outlet added with ID {id}."))
}

async fn outlets_update(
    State(st): State<AppState>,
    session: Session,
    Path(id): Path<String>,
    Form(f): Form<OutletForm>,
) -> Response {
    let Some(user) = current_user(&session).await else {
        return Redirect::to("/login").into_response();
    };

    let mut outlets = db::read_outlets(&st.pool, &user.username)
        .await
        .unwrap_or_default();

    let Some(o) = outlets.iter_mut().find(|o| o.outlet_id == id) else {
        return render_beats(&st, &user, None, Some("Outlet not found.".into())).await;
    };

    o.beat_id = f.beat_id;
    o.outlet_name = f.outlet_name.trim().to_string();
    o.owner_name = f.owner_name.unwrap_or_default();
    o.mobile = f.mobile.unwrap_or_default();
    o.address = f.address.unwrap_or_default();
    o.active = f.active.unwrap_or_else(|| "Yes".into());

    let name = o.outlet_name.clone();
    let _ = db::write_outlets(&st.pool, &user.username, &outlets).await;
    let _ = db::log_action(&st.pool, &user.username, "UPDATE", "Outlet", &id, &name).await;

    redirect_msg("/beats", "Outlet saved.")
}

async fn daily_get(
    State(st): State<AppState>,
    session: Session,
    Query(q): Query<DailyQuery>,
) -> Response {
    let Some(user) = current_user(&session).await else {
        return Redirect::to("/login").into_response();
    };

    let beats = db::read_beats(&st.pool, &user.username)
        .await
        .unwrap_or_default()
        .into_iter()
        .filter(|b| b.is_active())
        .collect::<Vec<_>>();

    let all_outlets = db::read_outlets(&st.pool, &user.username)
        .await
        .unwrap_or_default()
        .into_iter()
        .filter(|o| o.is_active())
        .collect::<Vec<_>>();

    let products = db::read_products(&st.pool)
        .await
        .unwrap_or_default()
        .into_iter()
        .filter(|p| p.is_active())
        .collect::<Vec<_>>();

    let today = auth::today();
    let weekday = weekday_name(today);

    if beats.is_empty() {
        return html(DailyT {
            title: "Daily Sale",
            user: Some(user),
            notice: notice(&NoticeQuery { msg: q.msg.clone() }),
            error: None,
            beats,
            outlets: all_outlets,
            products,
            beat_id: None,
            outlet_id: None,
            beat_name: String::new(),
            outlet_name: String::new(),
            owner_name: String::new(),
            mobile: String::new(),
            scheduled_days: String::new(),
            is_jump: false,
            weekday,
            today: today.to_string(),
            draft: None,
            draft_items: Vec::new(),
        });
    }

    let selected_beat = q
        .beat_id
        .as_ref()
        .and_then(|id| beats.iter().find(|b| &b.beat_id == id))
        .cloned()
        .or_else(|| {
            beats
                .iter()
                .find(|b| b.beat_days.to_lowercase().contains(&weekday.to_lowercase()))
                .cloned()
        })
        .or_else(|| beats.first().cloned())
        .unwrap();

    let boutlets = all_outlets
        .iter()
        .filter(|o| o.beat_id == selected_beat.beat_id)
        .cloned()
        .collect::<Vec<_>>();

    let selected_outlet = q
        .outlet_id
        .as_ref()
        .and_then(|id| boutlets.iter().find(|o| &o.outlet_id == id))
        .cloned()
        .or_else(|| boutlets.first().cloned());

    let scheduled_days = selected_beat.beat_days.clone();
    let is_jump = !scheduled_days
        .to_lowercase()
        .split(',')
        .any(|d| d.trim() == weekday.to_lowercase());

    let mut draft: Option<SaleDraft> = session
        .get("sale_draft")
        .await
        .ok()
        .flatten();

    if let Some(d) = &draft {
        if d.date != today.to_string()
            || Some(d.outlet_id.as_str())
                != selected_outlet.as_ref().map(|o| o.outlet_id.as_str())
        {
            let _ = session.remove::<SaleDraft>("sale_draft").await;
            draft = None;
        }
    }

    let draft_items = draft
        .as_ref()
        .map(|d| {
            d.items
                .iter()
                .map(|it| DraftItem {
                    product_id: it.product_id.clone(),
                    product_name: products
                        .iter()
                        .find(|p| p.product_id == it.product_id)
                        .map(|p| p.product_name.clone())
                        .unwrap_or_else(|| it.product_id.clone()),
                    quantity: it.quantity,
                })
                .collect()
        })
        .unwrap_or_default();

    let beat_id = Some(selected_beat.beat_id.clone());
    let outlet_id = selected_outlet.as_ref().map(|o| o.outlet_id.clone());

    html(DailyT {
        title: "Daily Sale",
        user: Some(user),
        notice: notice(&NoticeQuery { msg: q.msg.clone() }),
        error: None,
        beats,
        outlets: boutlets,
        products,
        beat_id,
        outlet_id,
        beat_name: selected_beat.beat_name,
        outlet_name: selected_outlet
            .as_ref()
            .map(|o| o.outlet_name.clone())
            .unwrap_or_default(),
        owner_name: selected_outlet
            .as_ref()
            .map(|o| o.owner_name.clone())
            .unwrap_or_default(),
        mobile: selected_outlet
            .as_ref()
            .map(|o| o.mobile.clone())
            .unwrap_or_default(),
        scheduled_days,
        is_jump,
        weekday,
        today: today.to_string(),
        draft,
        draft_items,
    })
}

async fn daily_nil(
    State(st): State<AppState>,
    session: Session,
    Form(f): Form<NilForm>,
) -> Response {
    let Some(user) = current_user(&session).await else {
        return Redirect::to("/login").into_response();
    };

    let today = auth::today();
    let today_s = today.to_string();

    if db::existing_entry_for_day(&st.pool, &user.username, &f.outlet_id, &today_s)
        .await
        .unwrap_or(false)
    {
        return redirect_msg(
            &format!("/daily?beat_id={}&outlet_id={}", f.beat_id, f.outlet_id),
            "An entry already exists for this outlet today. Use Sale History to correct it.",
        );
    }

    let final_reason = if f.reason == "Other" {
        let other = f.other.unwrap_or_default();
        if other.trim().is_empty() {
            return redirect_msg(
                &format!("/daily?beat_id={}&outlet_id={}", f.beat_id, f.outlet_id),
                "Please enter details for 'Other'.",
            );
        }
        format!("Other - {}", other.trim())
    } else {
        f.reason.clone()
    };

    let beats = db::read_beats(&st.pool, &user.username)
        .await
        .unwrap_or_default();
    let outlets = db::read_outlets(&st.pool, &user.username)
        .await
        .unwrap_or_default();

    let Some(beat) = beats.into_iter().find(|b| b.beat_id == f.beat_id) else {
        return redirect_msg("/daily", "Beat not found.");
    };
    let Some(outlet) = outlets.into_iter().find(|o| o.outlet_id == f.outlet_id) else {
        return redirect_msg("/daily", "Outlet not found.");
    };

    let sid = auth::random_sid();
    let now = auth::now_iso();

    let row = SaleRow {
        sale_id: sid.clone(),
        sale_date: today_s.clone(),
        username: user.username.clone(),
        cso_name: user.name.clone(),
        beat_id: beat.beat_id.clone(),
        beat_name: beat.beat_name.clone(),
        outlet_id: outlet.outlet_id.clone(),
        outlet_name: outlet.outlet_name.clone(),
        product_id: String::new(),
        product_name: String::new(),
        quantity: "0".into(),
        created_at: now.clone(),
        updated_at: now,
        updated_by: user.username.clone(),
        status: "Active".into(),
        sale_type: "NIL".into(),
        nil_reason: final_reason.clone(),
        beat_days: beat.beat_days.clone(),
    };

    let _ = db::append_sale_rows(
        &st.pool,
        &user.username,
        &month_key(today),
        &[row],
    )
    .await;

    let _ = db::log_action(
        &st.pool,
        &user.username,
        "CREATE_NIL",
        "Sale",
        &sid,
        &format!("{} · {}", outlet.outlet_name, final_reason),
    )
    .await;

    let _ = session.remove::<SaleDraft>("sale_draft").await;

    redirect_msg(
        &format!("/daily?beat_id={}&outlet_id={}", f.beat_id, f.outlet_id),
        "NIL sale saved successfully.",
    )
}

async fn daily_review(
    State(st): State<AppState>,
    session: Session,
    Form(f): Form<HashMap<String, String>>,
) -> Response {
    let Some(user) = current_user(&session).await else {
        return Redirect::to("/login").into_response();
    };

    let beat_id = f.get("beat_id").cloned().unwrap_or_default();
    let outlet_id = f.get("outlet_id").cloned().unwrap_or_default();

    let products = db::read_products(&st.pool)
        .await
        .unwrap_or_default()
        .into_iter()
        .filter(|p| p.is_active())
        .collect::<Vec<_>>();

    let mut items = Vec::new();

    for p in &products {
        let key = format!("qty_{}", p.product_id);
        let q = f
            .get(&key)
            .and_then(|v| v.parse::<u32>().ok())
            .unwrap_or(0);

        if q > 0 {
            items.push(DraftItem {
                product_id: p.product_id.clone(),
                product_name: p.product_name.clone(),
                quantity: q,
            });
        }
    }

    if items.is_empty() {
        return redirect_msg(
            &format!("/daily?beat_id={beat_id}&outlet_id={outlet_id}"),
            "Enter a quantity for at least one product. If nothing was sold, choose 'No Sale (NIL)'.",
        );
    }

    let today = auth::today();
    let today_s = today.to_string();

    if db::existing_entry_for_day(&st.pool, &user.username, &outlet_id, &today_s)
        .await
        .unwrap_or(false)
    {
        return redirect_msg(
            &format!("/daily?beat_id={beat_id}&outlet_id={outlet_id}"),
            "An entry already exists for this outlet today. Use Sale History to correct it.",
        );
    }

    let beats = db::read_beats(&st.pool, &user.username)
        .await
        .unwrap_or_default();
    let outlets = db::read_outlets(&st.pool, &user.username)
        .await
        .unwrap_or_default();

    let Some(beat) = beats.into_iter().find(|b| b.beat_id == beat_id) else {
        return redirect_msg("/daily", "Beat not found.");
    };
    let Some(outlet) = outlets.into_iter().find(|o| o.outlet_id == outlet_id) else {
        return redirect_msg("/daily", "Outlet not found.");
    };

    let draft = SaleDraft {
        beat_id: beat.beat_id,
        beat_name: beat.beat_name,
        outlet_id: outlet.outlet_id,
        outlet_name: outlet.outlet_name,
        beat_days: beat.beat_days,
        date: today_s,
        items,
    };

    let _ = session.insert("sale_draft", &draft).await;

    Redirect::to(&format!(
        "/daily?beat_id={}&outlet_id={}&review=1",
        draft.beat_id, draft.outlet_id
    ))
    .into_response()
}

async fn daily_confirm(
    State(st): State<AppState>,
    session: Session,
) -> Response {
    let Some(user) = current_user(&session).await else {
        return Redirect::to("/login").into_response();
    };

    let Some(draft) = session.get::<SaleDraft>("sale_draft").await.ok().flatten() else {
        return redirect_msg("/daily", "No sale draft to confirm.");
    };

    if db::existing_entry_for_day(&st.pool, &user.username, &draft.outlet_id, &draft.date)
        .await
        .unwrap_or(false)
    {
        let _ = session.remove::<SaleDraft>("sale_draft").await;
        return redirect_msg(
            &format!("/daily?beat_id={}&outlet_id={}", draft.beat_id, draft.outlet_id),
            "This outlet already has an entry for today. The sale was not saved.",
        );
    }

    let now = auth::now_iso();
    let sid = auth::random_sid();
    let month = draft.date[..7].replace('-', "");

    let rows: Vec<SaleRow> = draft
        .items
        .iter()
        .map(|it| SaleRow {
            sale_id: sid.clone(),
            sale_date: draft.date.clone(),
            username: user.username.clone(),
            cso_name: user.name.clone(),
            beat_id: draft.beat_id.clone(),
            beat_name: draft.beat_name.clone(),
            outlet_id: draft.outlet_id.clone(),
            outlet_name: draft.outlet_name.clone(),
            product_id: it.product_id.clone(),
            product_name: it.product_name.clone(),
            quantity: it.quantity.to_string(),
            created_at: now.clone(),
            updated_at: now.clone(),
            updated_by: user.username.clone(),
            status: "Active".into(),
            sale_type: "Sale".into(),
            nil_reason: String::new(),
            beat_days: draft.beat_days.clone(),
        })
        .collect();

    let _ = db::append_sale_rows(&st.pool, &user.username, &month, &rows).await;
    let _ = db::log_action(
        &st.pool,
        &user.username,
        "CREATE",
        "Sale",
        &sid,
        &draft.outlet_name,
    )
    .await;

    let _ = session.remove::<SaleDraft>("sale_draft").await;

    redirect_msg(
        &format!("/daily?beat_id={}&outlet_id={}", draft.beat_id, draft.outlet_id),
        "Sale saved successfully.",
    )
}

async fn daily_cancel(
    session: Session,
    Form(f): Form<CancelForm>,
) -> Response {
    let _ = session.remove::<SaleDraft>("sale_draft").await;
    Redirect::to(&format!(
        "/daily?beat_id={}&outlet_id={}",
        f.beat_id, f.outlet_id
    ))
    .into_response()
}

async fn history_get(
    State(st): State<AppState>,
    session: Session,
    Query(q): Query<HistoryQuery>,
) -> Response {
    let Some(user) = current_user(&session).await else {
        return Redirect::to("/login").into_response();
    };

    let today = auth::today();

    let start = q
        .start
        .as_deref()
        .and_then(|s| NaiveDate::parse_from_str(s, "%Y-%m-%d").ok())
        .unwrap_or_else(|| NaiveDate::from_ymd_opt(today.year(), today.month(), 1).unwrap());

    let end = q
        .end
        .as_deref()
        .and_then(|s| NaiveDate::parse_from_str(s, "%Y-%m-%d").ok())
        .unwrap_or(today);

    let rows = db::all_sales(
        &st.pool,
        Some(&start.to_string()),
        Some(&end.to_string()),
        Some(&user.username),
    )
    .await
    .unwrap_or_default();

    let mut sales: Vec<SaleView> = rows
        .into_iter()
        .map(|r| {
            let is_jump = compute_is_jump(&r.sale_date, &r.beat_days);
            let mut v = SaleView::from(r);
            v.is_jump = is_jump;
            v
        })
        .collect();

    let selected_sid = q
        .sid
        .clone()
        .or_else(|| sales.first().map(|s| s.sale_id.clone()));

    let selected = selected_sid
        .as_ref()
        .and_then(|sid| sales.iter().find(|s| &s.sale_id == sid).cloned());

    let selected_is_nil = selected
        .as_ref()
        .map(|s| s.sale_type.eq_ignore_ascii_case("nil"))
        .unwrap_or(false);

    let products = db::read_products(&st.pool)
        .await
        .unwrap_or_default()
        .into_iter()
        .filter(|p| p.is_active())
        .collect::<Vec<_>>();

    let mut old_quantities = Vec::new();
    if let (Some(sel), false) = (&selected, selected_is_nil) {
        for p in &products {
            let q: u32 = sales
                .iter()
                .filter(|s| s.sale_id == sel.sale_id && s.product_id == p.product_id)
                .filter_map(|s| s.quantity.parse::<u32>().ok())
                .sum();

            old_quantities.push(ProductQty {
                product_id: p.product_id.clone(),
                product_name: p.product_name.clone(),
                quantity: q,
            });
        }
    }

    html(HistoryT {
        title: "Sale History",
        user: Some(user),
        notice: notice(&NoticeQuery { msg: q.msg.clone() }),
        error: None,
        start: start.to_string(),
        end: end.to_string(),
        sales,
        selected_sid,
        selected,
        selected_is_nil,
        products,
        old_quantities,
        nil_reasons: vec![
            "Stock not available".into(),
            "Outlet closed".into(),
            "Owner not available".into(),
            "Credit issue".into(),
            "Wholesale supply".into(),
            "Any dispute".into(),
            "Other".into(),
        ],
    })
}

async fn find_sale_row(
    st: &AppState,
    username: &str,
    sid: &str,
) -> Option<SaleRow> {
    db::all_sales(&st.pool, None, None, Some(username))
        .await
        .ok()?
        .into_iter()
        .find(|r| r.sale_id == sid)
}

async fn history_correct_nil(
    State(st): State<AppState>,
    session: Session,
    Form(f): Form<CorrectNilForm>,
) -> Response {
    let Some(user) = current_user(&session).await else {
        return Redirect::to("/login").into_response();
    };

    let Some(original) = find_sale_row(&st, &user.username, &f.sid).await else {
        return redirect_msg("/history", "Original sale not found.");
    };

    let final_reason = if f.reason == "Other" {
        let other = f.other.unwrap_or_default();
        if other.trim().is_empty() {
            return redirect_msg("/history", "Please enter details for 'Other'.");
        }
        format!("Other - {}", other.trim())
    } else {
        f.reason.clone()
    };

    let original_month = f.original_date[..7].replace('-', "");
    let old_rows = db::read_sales(&st.pool, &user.username, &original_month)
        .await
        .unwrap_or_default()
        .into_iter()
        .filter(|r| r.sale_id != f.sid)
        .collect::<Vec<_>>();

    let _ = db::write_sales(&st.pool, &user.username, &original_month, &old_rows).await;

    let new_date = NaiveDate::parse_from_str(&f.newdate, "%Y-%m-%d")
        .unwrap_or_else(|_| auth::today());
    let now = auth::now_iso();

    let new_row = SaleRow {
        sale_id: auth::random_sid(),
        sale_date: new_date.to_string(),
        username: user.username.clone(),
        cso_name: user.name.clone(),
        beat_id: original.beat_id,
        beat_name: original.beat_name,
        outlet_id: original.outlet_id,
        outlet_name: original.outlet_name,
        product_id: String::new(),
        product_name: String::new(),
        quantity: "0".into(),
        created_at: original.created_at,
        updated_at: now,
        updated_by: user.username.clone(),
        status: "Active".into(),
        sale_type: "NIL".into(),
        nil_reason: final_reason.clone(),
        beat_days: original.beat_days,
    };

    let _ = db::append_sale_rows(
        &st.pool,
        &user.username,
        &month_key(new_date),
        &[new_row],
    )
    .await;

    let _ = db::log_action(
        &st.pool,
        &user.username,
        "CORRECT_NIL",
        "Sale",
        &f.sid,
        &final_reason,
    )
    .await;

    redirect_msg("/history", "NIL correction saved.")
}

async fn history_correct_sale(
    State(st): State<AppState>,
    session: Session,
    Form(f): Form<HashMap<String, String>>,
) -> Response {
    let Some(user) = current_user(&session).await else {
        return Redirect::to("/login").into_response();
    };

    let sid = f.get("sid").cloned().unwrap_or_default();
    let newdate = f.get("newdate").cloned().unwrap_or_default();
    let reason = f.get("reason").cloned().unwrap_or_default();

    if reason.trim().is_empty() {
        return redirect_msg("/history", "Please enter a correction reason.");
    }

    let Some(original) = find_sale_row(&st, &user.username, &sid).await else {
        return redirect_msg("/history", "Original sale not found.");
    };

    let original_month = original.sale_date[..7].replace('-', "");
    let old_rows = db::read_sales(&st.pool, &user.username, &original_month)
        .await
        .unwrap_or_default()
        .into_iter()
        .filter(|r| r.sale_id != sid)
        .collect::<Vec<_>>();

    let _ = db::write_sales(&st.pool, &user.username, &original_month, &old_rows).await;

    let products = db::read_products(&st.pool)
        .await
        .unwrap_or_default();

    let new_date = NaiveDate::parse_from_str(&newdate, "%Y-%m-%d")
        .unwrap_or_else(|_| auth::today());
    let now = auth::now_iso();
    let new_sid = auth::random_sid();

    let mut rows = Vec::new();

    for p in &products {
        let key = format!("qty_{}", p.product_id);
        let q = f
            .get(&key)
            .and_then(|v| v.parse::<u32>().ok())
            .unwrap_or(0);

        if q > 0 {
            rows.push(SaleRow {
                sale_id: new_sid.clone(),
                sale_date: new_date.to_string(),
                username: user.username.clone(),
                cso_name: user.name.clone(),
                beat_id: original.beat_id.clone(),
                beat_name: original.beat_name.clone(),
                outlet_id: original.outlet_id.clone(),
                outlet_name: original.outlet_name.clone(),
                product_id: p.product_id.clone(),
                product_name: p.product_name.clone(),
                quantity: q.to_string(),
                created_at: original.created_at.clone(),
                updated_at: now.clone(),
                updated_by: user.username.clone(),
                status: "Active".into(),
                sale_type: "Sale".into(),
                nil_reason: String::new(),
                beat_days: original.beat_days.clone(),
            });
        }
    }

    let _ = db::append_sale_rows(
        &st.pool,
        &user.username,
        &month_key(new_date),
        &rows,
    )
    .await;

    let _ = db::log_action(
        &st.pool,
        &user.username,
        "CORRECT_SALE",
        "Sale",
        &sid,
        &reason,
    )
    .await;

    redirect_msg("/history", "Sale correction saved.")
}

async fn admin_users_get(
    State(st): State<AppState>,
    session: Session,
    Query(q): Query<NoticeQuery>,
) -> Response {
    let Some(user) = current_user(&session).await else {
        return Redirect::to("/login").into_response();
    };
    if let Some(resp) = admin_guard(&user) {
        return resp;
    }

    let users = db::read_users(&st.pool).await.unwrap_or_default();

    html(AdminUsersT {
        title: "Admin · Users",
        user: Some(user),
        notice: notice(&q),
        error: None,
        users,
    })
}

async fn admin_users_post(
    State(st): State<AppState>,
    session: Session,
    Form(f): Form<UserForm>,
) -> Response {
    let Some(user) = current_user(&session).await else {
        return Redirect::to("/login").into_response();
    };
    if let Some(resp) = admin_guard(&user) {
        return resp;
    }

    let mut users = db::read_users(&st.pool).await.unwrap_or_default();

    if let Some(original) = f.original_username.as_deref() {
        if let Some(u) = users.iter_mut().find(|u| u.username == original) {
            u.role = f.role;
            u.name = f.name;
            u.mobile = f.mobile.unwrap_or_default();
            u.address = f.address.unwrap_or_default();
            u.active = f.active.unwrap_or_else(|| "Yes".into());

            if let Some(pw) = &f.password {
                if !pw.is_empty() {
                    u.password_hash = auth::pw_hash(pw, None);
                }
            }

            let _ = db::write_users(&st.pool, &users).await;
            let _ = db::log_action(
                &st.pool,
                &user.username,
                "UPDATE",
                "User",
                original,
                "User updated",
            )
            .await;

            return redirect_msg("/admin/users", "User updated.");
        }
    }

    if users.iter().any(|u| u.username == f.username) {
        return redirect_msg("/admin/users", "Username already exists.");
    }

    let pw = f.password.unwrap_or_default();
    if pw.is_empty() {
        return redirect_msg("/admin/users", "Password is required for a new user.");
    }

    users.push(User {
        username: f.username,
        password_hash: auth::pw_hash(&pw, None),
        role: f.role,
        name: f.name,
        mobile: f.mobile.unwrap_or_default(),
        address: f.address.unwrap_or_default(),
        active: f.active.unwrap_or_else(|| "Yes".into()),
        created_at: auth::now_iso(),
    });

    let _ = db::write_users(&st.pool, &users).await;
    let _ = db::log_action(
        &st.pool,
        &user.username,
        "CREATE",
        "User",
        &users.last().unwrap().username,
        "User created",
    )
    .await;

    redirect_msg("/admin/users", "User created.")
}

async fn admin_products_get(
    State(st): State<AppState>,
    session: Session,
    Query(q): Query<NoticeQuery>,
) -> Response {
    let Some(user) = current_user(&session).await else {
        return Redirect::to("/login").into_response();
    };
    if let Some(resp) = admin_guard(&user) {
        return resp;
    }

    let products = db::read_products(&st.pool).await.unwrap_or_default();

    html(AdminProductsT {
        title: "Admin · Products",
        user: Some(user),
        notice: notice(&q),
        error: None,
        products,
    })
}

async fn admin_products_post(
    State(st): State<AppState>,
    session: Session,
    Form(f): Form<ProductForm>,
) -> Response {
    let Some(user) = current_user(&session).await else {
        return Redirect::to("/login").into_response();
    };
    if let Some(resp) = admin_guard(&user) {
        return resp;
    }

    let mut products = db::read_products(&st.pool).await.unwrap_or_default();

    if let Some(original) = f.original_product_id.as_deref() {
        if let Some(p) = products
            .iter_mut()
            .find(|p| p.product_id == original)
        {
            p.product_id = f.product_id;
            p.product_name = f.product_name;
            p.sku = f.sku.unwrap_or_default();
            p.unit = f.unit.unwrap_or_default();
            p.active = f.active.unwrap_or_else(|| "Yes".into());

            let _ = db::write_products(&st.pool, &products).await;
            let _ = db::log_action(
                &st.pool,
                &user.username,
                "UPDATE",
                "Product",
                original,
                "Product updated",
            )
            .await;

            return redirect_msg("/admin/products", "Product updated.");
        }
    }

    if products.iter().any(|p| p.product_id == f.product_id) {
        return redirect_msg("/admin/products", "Product ID already exists.");
    }

    products.push(Product {
        product_id: f.product_id,
        product_name: f.product_name,
        sku: f.sku.unwrap_or_default(),
        unit: f.unit.unwrap_or_else(|| "Bottle".into()),
        active: f.active.unwrap_or_else(|| "Yes".into()),
        created_at: auth::now_iso(),
    });

    let _ = db::write_products(&st.pool, &products).await;
    let _ = db::log_action(
        &st.pool,
        &user.username,
        "CREATE",
        "Product",
        &products.last().unwrap().product_id,
        "Product created",
    )
    .await;

    redirect_msg("/admin/products", "Product created.")
}

async fn admin_audit_get(
    State(st): State<AppState>,
    session: Session,
    Query(q): Query<NoticeQuery>,
) -> Response {
    let Some(user) = current_user(&session).await else {
        return Redirect::to("/login").into_response();
    };
    if let Some(resp) = admin_guard(&user) {
        return resp;
    }

    let logs = db::read_audit_log(&st.pool).await.unwrap_or_default();

    html(AdminAuditT {
        title: "Admin · Audit Log",
        user: Some(user),
        notice: notice(&q),
        error: None,
        logs,
    })
}

async fn admin_cleanup(
    State(st): State<AppState>,
    session: Session,
) -> Response {
    let Some(user) = current_user(&session).await else {
        return Redirect::to("/login").into_response();
    };
    if let Some(resp) = admin_guard(&user) {
        return resp;
    }

    let (beats, outlets) = db::dedupe_beat_data(&st.pool).await.unwrap_or((0, 0));

    let _ = db::log_action(
        &st.pool,
        &user.username,
        "CLEANUP",
        "Data",
        "",
        &format!("Removed {beats} duplicate beat rows and {outlets} duplicate outlet rows"),
    )
    .await;

    redirect_msg(
        "/admin/users",
        &format!("Cleanup complete: {beats} beats, {outlets} outlets removed."),
    )
}

async fn export_csv(
    State(st): State<AppState>,
    session: Session,
) -> Response {
    let Some(user) = current_user(&session).await else {
        return Redirect::to("/login").into_response();
    };

    let rows = db::all_sales(&st.pool, None, None, Some(&user.username))
        .await
        .unwrap_or_default();

    let mut wtr = csv::Writer::from_writer(vec![]);

    wtr.write_record([
        "sale_id",
        "sale_date",
        "username",
        "cso_name",
        "beat_id",
        "beat_name",
        "outlet_id",
        "outlet_name",
        "product_id",
        "product_name",
        "quantity",
        "created_at",
        "updated_at",
        "updated_by",
        "status",
        "sale_type",
        "nil_reason",
        "beat_days",
        "jump_call",
    ])
    .ok();

    for r in rows {
        let is_jump = compute_is_jump(&r.sale_date, &r.beat_days);
        wtr.write_record([
            r.sale_id,
            r.sale_date,
            r.username,
            r.cso_name,
            r.beat_id,
            r.beat_name,
            r.outlet_id,
            r.outlet_name,
            r.product_id,
            r.product_name,
            r.quantity,
            r.created_at,
            r.updated_at,
            r.updated_by,
            r.status,
            r.sale_type,
            r.nil_reason,
            r.beat_days,
            if is_jump { "Yes".to_string() } else { "No".to_string() },
        ])
        .ok();
    }

    let data = wtr
        .into_inner()
        .ok()
        .and_then(|b| String::from_utf8(b).ok())
        .unwrap_or_default();

    (
        [
            (header::CONTENT_TYPE, "text/csv; charset=utf-8"),
            (
                header::CONTENT_DISPOSITION,
                "attachment; filename=\"grtraders-sales.csv\"",
            ),
        ],
        data,
    )
        .into_response()
}

#[tokio::main]
async fn main() {
    dotenvy::dotenv().ok();

    let db_url = env::var("DATABASE_URL")
        .expect("DATABASE_URL must be set, e.g. postgres://postgres:postgres@localhost:5432/grtraders");

    let pool = PgPoolOptions::new()
        .max_connections(5)
        .connect(&db_url)
        .await
        .expect("failed to connect to PostgreSQL");

    db::ensure_tables(&pool)
        .await
        .expect("failed to create tables");
    db::seed(&pool)
        .await
        .expect("failed to seed data");

    let session_layer = SessionManagerLayer::new(MemoryStore::default())
        .with_secure(false);

    let app = Router::new()
        .route("/", get(root))
        .route("/login", get(login_get).post(login_post))
        .route("/logout", post(logout))
        .route("/profile", get(profile_get).post(profile_post))
        .route("/beats", get(beats_get))
        .route("/beats/add", post(beats_add))
        .route("/beats/:id/update", post(beats_update))
        .route("/beats/:id/delete", post(beats_delete))
        .route("/outlets/add", post(outlets_add))
        .route("/outlets/:id/update", post(outlets_update))
        .route("/daily", get(daily_get))
        .route("/daily/nil", post(daily_nil))
        .route("/daily/review", post(daily_review))
        .route("/daily/confirm", post(daily_confirm))
        .route("/daily/cancel", post(daily_cancel))
        .route("/history", get(history_get))
        .route("/history/correct/nil", post(history_correct_nil))
        .route("/history/correct/sale", post(history_correct_sale))
        .route("/admin", get(admin_users_get))
        .route("/admin/users", get(admin_users_get).post(admin_users_post))
        .route(
            "/admin/products",
            get(admin_products_get).post(admin_products_post),
        )
        .route("/admin/audit", get(admin_audit_get))
        .route("/admin/cleanup", post(admin_cleanup))
        .route("/export.csv", get(export_csv))
        .layer(session_layer)
        .layer(TraceLayer::new_for_http())
        .with_state(AppState { pool });

    let port = env::var("PORT").unwrap_or_else(|_| "8501".into());
    let listener = tokio::net::TcpListener::bind(format!("0.0.0.0:{port}"))
        .await
        .expect("failed to bind");

    println!("G.R. Traders listening on http://localhost:{port}");

    axum::serve(listener, app)
        .await
        .expect("server error");
}
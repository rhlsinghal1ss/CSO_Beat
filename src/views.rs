use askama::Template;

use crate::models::*;

#[derive(Clone)]
pub struct BeatRow {
    pub beat: Beat,
    pub mon: bool,
    pub tue: bool,
    pub wed: bool,
    pub thu: bool,
    pub fri: bool,
    pub sat: bool,
    pub sun: bool,
}

impl From<Beat> for BeatRow {
    fn from(beat: Beat) -> Self {
        Self {
            mon: beat.has_day("Monday"),
            tue: beat.has_day("Tuesday"),
            wed: beat.has_day("Wednesday"),
            thu: beat.has_day("Thursday"),
            fri: beat.has_day("Friday"),
            sat: beat.has_day("Saturday"),
            sun: beat.has_day("Sunday"),
            beat,
        }
    }
}

#[derive(Template)]
#[template(path = "login.html")]
pub struct LoginT {
    pub title: &'static str,
    pub user: Option<SessionUser>,
    pub notice: Option<String>,
    pub error: Option<String>,
}

#[derive(Template)]
#[template(path = "profile.html")]
pub struct ProfileT {
    pub title: &'static str,
    pub user: Option<SessionUser>,
    pub notice: Option<String>,
    pub error: Option<String>,
    pub name: String,
    pub mobile: String,
    pub address: String,
}

#[derive(Template)]
#[template(path = "beats.html")]
pub struct BeatsT {
    pub title: &'static str,
    pub user: Option<SessionUser>,
    pub notice: Option<String>,
    pub error: Option<String>,
    pub beats: Vec<BeatRow>,
    pub outlets: Vec<Outlet>,
    pub outlet_beats: Vec<Beat>,
}

#[derive(Template)]
#[template(path = "daily.html")]
pub struct DailyT {
    pub title: &'static str,
    pub user: Option<SessionUser>,
    pub notice: Option<String>,
    pub error: Option<String>,
    pub beats: Vec<Beat>,
    pub outlets: Vec<Outlet>,
    pub products: Vec<Product>,
    pub beat_id: Option<String>,
    pub outlet_id: Option<String>,
    pub beat_name: String,
    pub outlet_name: String,
    pub owner_name: String,
    pub mobile: String,
    pub scheduled_days: String,
    pub is_jump: bool,
    pub weekday: String,
    pub today: String,
    pub draft: Option<SaleDraft>,
    pub draft_items: Vec<DraftItem>,
}

#[derive(Template)]
#[template(path = "history.html")]
pub struct HistoryT {
    pub title: &'static str,
    pub user: Option<SessionUser>,
    pub notice: Option<String>,
    pub error: Option<String>,
    pub start: String,
    pub end: String,
    pub sales: Vec<SaleView>,
    pub selected_sid: Option<String>,
    pub selected: Option<SaleView>,
    pub selected_is_nil: bool,
    pub products: Vec<Product>,
    pub old_quantities: Vec<ProductQty>,
    pub nil_reasons: Vec<String>,
}

#[derive(Template)]
#[template(path = "admin_users.html")]
pub struct AdminUsersT {
    pub title: &'static str,
    pub user: Option<SessionUser>,
    pub notice: Option<String>,
    pub error: Option<String>,
    pub users: Vec<User>,
}

#[derive(Template)]
#[template(path = "admin_products.html")]
pub struct AdminProductsT {
    pub title: &'static str,
    pub user: Option<SessionUser>,
    pub notice: Option<String>,
    pub error: Option<String>,
    pub products: Vec<Product>,
}

#[derive(Template)]
#[template(path = "admin_audit.html")]
pub struct AdminAuditT {
    pub title: &'static str,
    pub user: Option<SessionUser>,
    pub notice: Option<String>,
    pub error: Option<String>,
    pub logs: Vec<AuditLog>,
}
use serde::{Deserialize, Serialize};

#[derive(Clone, Debug, Serialize, Deserialize, sqlx::FromRow, Default)]
pub struct User {
    pub username: String,
    pub password_hash: String,
    pub role: String,
    pub name: String,
    pub mobile: String,
    pub address: String,
    pub active: String,
    pub created_at: String,
}

impl User {
    pub fn is_active(&self) -> bool {
        matches!(
            self.active.trim().to_lowercase().as_str(),
            "yes" | "true" | "1"
        )
    }

    pub fn is_admin(&self) -> bool {
        self.role.eq_ignore_ascii_case("admin")
    }
}

#[derive(Clone, Debug, Serialize, Deserialize, sqlx::FromRow, Default)]
pub struct Product {
    pub product_id: String,
    pub product_name: String,
    pub sku: String,
    pub unit: String,
    pub active: String,
    pub created_at: String,
}

impl Product {
    pub fn is_active(&self) -> bool {
        matches!(
            self.active.trim().to_lowercase().as_str(),
            "yes" | "true" | "1"
        )
    }
}

#[derive(Clone, Debug, Serialize, Deserialize, sqlx::FromRow, Default)]
pub struct AuditLog {
    pub timestamp: String,
    pub username: String,
    pub action: String,
    pub entity: String,
    pub record_id: String,
    pub details: String,
}

#[derive(Clone, Debug, Serialize, Deserialize, sqlx::FromRow, Default)]
pub struct Beat {
    pub beat_id: String,
    pub username: String,
    pub beat_name: String,
    pub beat_days: String,
    pub active: String,
    pub created_at: String,
}

impl Beat {
    pub fn is_active(&self) -> bool {
        matches!(
            self.active.trim().to_lowercase().as_str(),
            "yes" | "true" | "1"
        )
    }

    pub fn has_day(&self, day: &str) -> bool {
        self.beat_days
            .split(',')
            .any(|d| d.trim().eq_ignore_ascii_case(day))
    }
}

#[derive(Clone, Debug, Serialize, Deserialize, sqlx::FromRow, Default)]
pub struct Outlet {
    pub outlet_id: String,
    pub username: String,
    pub beat_id: String,
    pub outlet_name: String,
    pub owner_name: String,
    pub mobile: String,
    pub address: String,
    pub active: String,
    pub created_at: String,
}

impl Outlet {
    pub fn is_active(&self) -> bool {
        matches!(
            self.active.trim().to_lowercase().as_str(),
            "yes" | "true" | "1"
        )
    }
}

#[derive(Clone, Debug, Serialize, Deserialize, sqlx::FromRow, Default)]
pub struct SaleRow {
    pub sale_id: String,
    pub sale_date: String,
    pub username: String,
    pub cso_name: String,
    pub beat_id: String,
    pub beat_name: String,
    pub outlet_id: String,
    pub outlet_name: String,
    pub product_id: String,
    pub product_name: String,
    pub quantity: String,
    pub created_at: String,
    pub updated_at: String,
    pub updated_by: String,
    pub status: String,
    pub sale_type: String,
    pub nil_reason: String,
    pub beat_days: String,
}

#[derive(Clone, Debug)]
pub struct SaleView {
    pub sale_id: String,
    pub sale_date: String,
    pub username: String,
    pub cso_name: String,
    pub beat_id: String,
    pub beat_name: String,
    pub outlet_id: String,
    pub outlet_name: String,
    pub product_id: String,
    pub product_name: String,
    pub quantity: String,
    pub created_at: String,
    pub updated_at: String,
    pub updated_by: String,
    pub status: String,
    pub sale_type: String,
    pub nil_reason: String,
    pub beat_days: String,
    pub is_jump: bool,
}

impl From<SaleRow> for SaleView {
    fn from(r: SaleRow) -> Self {
        Self {
            sale_id: r.sale_id,
            sale_date: r.sale_date,
            username: r.username,
            cso_name: r.cso_name,
            beat_id: r.beat_id,
            beat_name: r.beat_name,
            outlet_id: r.outlet_id,
            outlet_name: r.outlet_name,
            product_id: r.product_id,
            product_name: r.product_name,
            quantity: r.quantity,
            created_at: r.created_at,
            updated_at: r.updated_at,
            updated_by: r.updated_by,
            status: r.status,
            sale_type: r.sale_type,
            nil_reason: r.nil_reason,
            beat_days: r.beat_days,
            is_jump: false,
        }
    }
}

#[derive(Clone, Debug, Serialize, Deserialize, Default)]
pub struct SessionUser {
    pub username: String,
    pub role: String,
    pub name: String,
    pub mobile: String,
    pub address: String,
}

impl From<&User> for SessionUser {
    fn from(u: &User) -> Self {
        Self {
            username: u.username.clone(),
            role: u.role.clone(),
            name: u.name.clone(),
            mobile: u.mobile.clone(),
            address: u.address.clone(),
        }
    }
}

#[derive(Clone, Debug, Serialize, Deserialize, Default)]
pub struct DraftItem {
    pub product_id: String,
    pub product_name: String,
    pub quantity: u32,
}

#[derive(Clone, Debug, Serialize, Deserialize, Default)]
pub struct SaleDraft {
    pub beat_id: String,
    pub beat_name: String,
    pub outlet_id: String,
    pub outlet_name: String,
    pub beat_days: String,
    pub date: String,
    pub items: Vec<DraftItem>,
}

#[derive(Clone, Debug, Default)]
pub struct ProductQty {
    pub product_id: String,
    pub product_name: String,
    pub quantity: u32,
}

#[derive(Clone, Debug, Default)]
pub struct Metrics {
    pub total_cases: f64,
    pub total_calls: usize,
    pub productive_calls: usize,
    pub jump_calls: usize,
    pub productive_jump_calls: usize,
    pub jump_cases: f64,
}
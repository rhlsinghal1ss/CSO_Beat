use sqlx::PgPool;

use crate::auth;
use crate::models::*;

pub async fn ensure_tables(pool: &PgPool) -> Result<(), sqlx::Error> {
    sqlx::raw_sql(include_str!("../schema.sql"))
        .execute(pool)
        .await?;
    Ok(())
}

pub async fn seed(pool: &PgPool) -> Result<(), sqlx::Error> {
    if read_users(pool).await?.is_empty() {
        let admin = User {
            username: "admin".into(),
            password_hash: auth::pw_hash("ChangeMe@123", None),
            role: "Admin".into(),
            name: "Administrator".into(),
            mobile: String::new(),
            address: String::new(),
            active: "Yes".into(),
            created_at: auth::now_iso(),
        };
        write_users(pool, &[admin]).await?;
    }

    if read_products(pool).await?.is_empty() {
        let now = auth::now_iso();
        let products = vec![
            Product {
                product_id: "P001".into(),
                product_name: "Campa Cola 200ml".into(),
                sku: String::new(),
                unit: "Bottle".into(),
                active: "Yes".into(),
                created_at: now.clone(),
            },
            Product {
                product_id: "P002".into(),
                product_name: "Campa Orange 200ml".into(),
                sku: String::new(),
                unit: "Bottle".into(),
                active: "Yes".into(),
                created_at: now,
            },
        ];
        write_products(pool, &products).await?;
    }

    Ok(())
}

pub async fn read_users(pool: &PgPool) -> Result<Vec<User>, sqlx::Error> {
    sqlx::query_as::<_, User>(
        "SELECT username, password_hash, role, name, mobile, address, active, created_at
         FROM users ORDER BY username",
    )
    .fetch_all(pool)
    .await
}

pub async fn write_users(pool: &PgPool, users: &[User]) -> Result<(), sqlx::Error> {
    let mut tx = pool.begin().await?;
    sqlx::query("DELETE FROM users")
        .execute(&mut *tx)
        .await?;

    for u in users {
        sqlx::query(
            "INSERT INTO users
             (username, password_hash, role, name, mobile, address, active, created_at)
             VALUES ($1,$2,$3,$4,$5,$6,$7,$8)",
        )
        .bind(&u.username)
        .bind(&u.password_hash)
        .bind(&u.role)
        .bind(&u.name)
        .bind(&u.mobile)
        .bind(&u.address)
        .bind(&u.active)
        .bind(&u.created_at)
        .execute(&mut *tx)
        .await?;
    }

    tx.commit().await?;
    Ok(())
}

pub async fn read_products(pool: &PgPool) -> Result<Vec<Product>, sqlx::Error> {
    sqlx::query_as::<_, Product>(
        "SELECT product_id, product_name, sku, unit, active, created_at
         FROM products ORDER BY product_id",
    )
    .fetch_all(pool)
    .await
}

pub async fn write_products(pool: &PgPool, products: &[Product]) -> Result<(), sqlx::Error> {
    let mut tx = pool.begin().await?;
    sqlx::query("DELETE FROM products")
        .execute(&mut *tx)
        .await?;

    for p in products {
        sqlx::query(
            "INSERT INTO products
             (product_id, product_name, sku, unit, active, created_at)
             VALUES ($1,$2,$3,$4,$5,$6)",
        )
        .bind(&p.product_id)
        .bind(&p.product_name)
        .bind(&p.sku)
        .bind(&p.unit)
        .bind(&p.active)
        .bind(&p.created_at)
        .execute(&mut *tx)
        .await?;
    }

    tx.commit().await?;
    Ok(())
}

pub async fn log_action(
    pool: &PgPool,
    username: &str,
    action: &str,
    entity: &str,
    record_id: &str,
    details: &str,
) -> Result<(), sqlx::Error> {
    sqlx::query(
        "INSERT INTO audit_log
         (timestamp, username, action, entity, record_id, details)
         VALUES ($1,$2,$3,$4,$5,$6)",
    )
    .bind(auth::now_iso())
    .bind(username)
    .bind(action)
    .bind(entity)
    .bind(record_id)
    .bind(details)
    .execute(pool)
    .await?;
    Ok(())
}

pub async fn read_beats(pool: &PgPool, username: &str) -> Result<Vec<Beat>, sqlx::Error> {
    sqlx::query_as::<_, Beat>(
        "SELECT beat_id, username, beat_name, beat_days, active, created_at
         FROM beats WHERE username = $1 ORDER BY beat_id",
    )
    .bind(username)
    .fetch_all(pool)
    .await
}

pub async fn read_all_beats(pool: &PgPool) -> Result<Vec<Beat>, sqlx::Error> {
    sqlx::query_as::<_, Beat>(
        "SELECT beat_id, username, beat_name, beat_days, active, created_at
         FROM beats ORDER BY username, beat_id",
    )
    .fetch_all(pool)
    .await
}

pub async fn write_beats(
    pool: &PgPool,
    username: &str,
    beats: &[Beat],
) -> Result<(), sqlx::Error> {
    let mut tx = pool.begin().await?;
    sqlx::query("DELETE FROM beats WHERE username = $1")
        .bind(username)
        .execute(&mut *tx)
        .await?;

    for b in beats {
        sqlx::query(
            "INSERT INTO beats
             (beat_id, username, beat_name, beat_days, active, created_at)
             VALUES ($1,$2,$3,$4,$5,$6)",
        )
        .bind(&b.beat_id)
        .bind(username)
        .bind(&b.beat_name)
        .bind(&b.beat_days)
        .bind(&b.active)
        .bind(&b.created_at)
        .execute(&mut *tx)
        .await?;
    }

    tx.commit().await?;
    Ok(())
}

pub async fn read_outlets(pool: &PgPool, username: &str) -> Result<Vec<Outlet>, sqlx::Error> {
    sqlx::query_as::<_, Outlet>(
        "SELECT outlet_id, username, beat_id, outlet_name, owner_name,
                mobile, address, active, created_at
         FROM outlets WHERE username = $1 ORDER BY outlet_id",
    )
    .bind(username)
    .fetch_all(pool)
    .await
}

pub async fn read_all_outlets(pool: &PgPool) -> Result<Vec<Outlet>, sqlx::Error> {
    sqlx::query_as::<_, Outlet>(
        "SELECT outlet_id, username, beat_id, outlet_name, owner_name,
                mobile, address, active, created_at
         FROM outlets ORDER BY username, outlet_id",
    )
    .fetch_all(pool)
    .await
}

pub async fn write_outlets(
    pool: &PgPool,
    username: &str,
    outlets: &[Outlet],
) -> Result<(), sqlx::Error> {
    let mut tx = pool.begin().await?;
    sqlx::query("DELETE FROM outlets WHERE username = $1")
        .bind(username)
        .execute(&mut *tx)
        .await?;

    for o in outlets {
        sqlx::query(
            "INSERT INTO outlets
             (outlet_id, username, beat_id, outlet_name, owner_name,
              mobile, address, active, created_at)
             VALUES ($1,$2,$3,$4,$5,$6,$7,$8,$9)",
        )
        .bind(&o.outlet_id)
        .bind(username)
        .bind(&o.beat_id)
        .bind(&o.outlet_name)
        .bind(&o.owner_name)
        .bind(&o.mobile)
        .bind(&o.address)
        .bind(&o.active)
        .bind(&o.created_at)
        .execute(&mut *tx)
        .await?;
    }

    tx.commit().await?;
    Ok(())
}

pub async fn read_sales(
    pool: &PgPool,
    username: &str,
    month: &str,
) -> Result<Vec<SaleRow>, sqlx::Error> {
    sqlx::query_as::<_, SaleRow>(
        "SELECT sale_id, sale_date, username, cso_name, beat_id, beat_name,
                outlet_id, outlet_name, product_id, product_name, quantity,
                created_at, updated_at, updated_by, status, sale_type,
                nil_reason, beat_days
         FROM sales
         WHERE username = $1 AND month = $2
         ORDER BY sale_date, sale_id",
    )
    .bind(username)
    .bind(month)
    .fetch_all(pool)
    .await
}

async fn insert_sale(
    tx: &mut sqlx::Transaction<'_, sqlx::Postgres>,
    username: &str,
    month: &str,
    r: &SaleRow,
) -> Result<(), sqlx::Error> {
    sqlx::query(
        "INSERT INTO sales
         (sale_id, sale_date, username, cso_name, beat_id, beat_name,
          outlet_id, outlet_name, product_id, product_name, quantity,
          created_at, updated_at, updated_by, status, sale_type,
          nil_reason, beat_days, month)
         VALUES ($1,$2,$3,$4,$5,$6,$7,$8,$9,$10,$11,$12,$13,$14,$15,$16,$17,$18,$19)",
    )
    .bind(&r.sale_id)
    .bind(&r.sale_date)
    .bind(username)
    .bind(&r.cso_name)
    .bind(&r.beat_id)
    .bind(&r.beat_name)
    .bind(&r.outlet_id)
    .bind(&r.outlet_name)
    .bind(&r.product_id)
    .bind(&r.product_name)
    .bind(&r.quantity)
    .bind(&r.created_at)
    .bind(&r.updated_at)
    .bind(&r.updated_by)
    .bind(&r.status)
    .bind(&r.sale_type)
    .bind(&r.nil_reason)
    .bind(&r.beat_days)
    .bind(month)
    .execute(&mut **tx)
    .await?;
    Ok(())
}

pub async fn append_sale_rows(
    pool: &PgPool,
    username: &str,
    month: &str,
    rows: &[SaleRow],
) -> Result<(), sqlx::Error> {
    if rows.is_empty() {
        return Ok(());
    }

    let mut tx = pool.begin().await?;
    for r in rows {
        insert_sale(&mut tx, username, month, r).await?;
    }
    tx.commit().await?;
    Ok(())
}

pub async fn write_sales(
    pool: &PgPool,
    username: &str,
    month: &str,
    rows: &[SaleRow],
) -> Result<(), sqlx::Error> {
    let mut tx = pool.begin().await?;
    sqlx::query("DELETE FROM sales WHERE username = $1 AND month = $2")
        .bind(username)
        .bind(month)
        .execute(&mut *tx)
        .await?;

    for r in rows {
        insert_sale(&mut tx, username, month, r).await?;
    }

    tx.commit().await?;
    Ok(())
}

pub async fn all_sales(
    pool: &PgPool,
    start: Option<&str>,
    end: Option<&str>,
    username: Option<&str>,
) -> Result<Vec<SaleRow>, sqlx::Error> {
    let username = username.map(|s| s.to_string());
    let start = start.map(|s| s.to_string());
    let end = end.map(|s| s.to_string());

    let rows = sqlx::query_as::<_, SaleRow>(
        "SELECT s.sale_id, s.sale_date, s.username, s.cso_name,
                s.beat_id, s.beat_name, s.outlet_id, s.outlet_name,
                s.product_id, s.product_name, s.quantity,
                s.created_at, s.updated_at, s.updated_by, s.status,
                CASE WHEN TRIM(s.sale_type) = '' THEN 'Sale'
                     ELSE s.sale_type END AS sale_type,
                s.nil_reason,
                COALESCE(
                    NULLIF(s.beat_days, ''),
                    (SELECT b.beat_days FROM beats b
                     WHERE b.username = s.username
                       AND b.beat_id = s.beat_id
                     LIMIT 1),
                    ''
                ) AS beat_days
         FROM sales s
         WHERE ($1::text IS NULL OR s.username = $1)
           AND ($2::text IS NULL OR s.sale_date >= $2)
           AND ($3::text IS NULL OR s.sale_date <= $3)
         ORDER BY s.sale_date DESC, s.sale_id DESC",
    )
    .bind(username)
    .bind(start)
    .bind(end)
    .fetch_all(pool)
    .await?;

    Ok(rows
        .into_iter()
        .filter(|r| !r.status.eq_ignore_ascii_case("deleted"))
        .collect())
}

pub async fn existing_entry_for_day(
    pool: &PgPool,
    username: &str,
    outlet_id: &str,
    day: &str,
) -> Result<bool, sqlx::Error> {
    let count: i64 = sqlx::query_scalar(
        "SELECT COUNT(*) FROM sales
         WHERE username = $1
           AND outlet_id = $2
           AND sale_date = $3
           AND LOWER(status) <> 'deleted'",
    )
    .bind(username)
    .bind(outlet_id)
    .bind(day)
    .fetch_one(pool)
    .await?;

    Ok(count > 0)
}

pub async fn read_audit_log(pool: &PgPool) -> Result<Vec<AuditLog>, sqlx::Error> {
    sqlx::query_as::<_, AuditLog>(
        "SELECT timestamp, username, action, entity, record_id, details
         FROM audit_log ORDER BY id DESC LIMIT 500",
    )
    .fetch_all(pool)
    .await
}

pub async fn dedupe_beat_data(pool: &PgPool) -> Result<(i64, i64), sqlx::Error> {
    let mut tx = pool.begin().await?;

    let before_beats: i64 = sqlx::query_scalar("SELECT COUNT(*) FROM beats")
        .fetch_one(&mut *tx)
        .await?;

    sqlx::query(
        "DELETE FROM beats
         WHERE id NOT IN (
             SELECT MIN(id) FROM beats GROUP BY username, beat_id
         )",
    )
    .execute(&mut *tx)
    .await?;

    let after_beats: i64 = sqlx::query_scalar("SELECT COUNT(*) FROM beats")
        .fetch_one(&mut *tx)
        .await?;

    let before_outlets: i64 = sqlx::query_scalar("SELECT COUNT(*) FROM outlets")
        .fetch_one(&mut *tx)
        .await?;

    sqlx::query(
        "DELETE FROM outlets
         WHERE id NOT IN (
             SELECT MIN(id) FROM outlets GROUP BY username, outlet_id
         )",
    )
    .execute(&mut *tx)
    .await?;

    let after_outlets: i64 = sqlx::query_scalar("SELECT COUNT(*) FROM outlets")
        .fetch_one(&mut *tx)
        .await?;

    tx.commit().await?;

    Ok((
        (before_beats - after_beats).max(0),
        (before_outlets - after_outlets).max(0),
    ))
}
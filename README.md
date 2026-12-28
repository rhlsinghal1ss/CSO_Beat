# G.R. Traders — Campa Beat Management (Rust port)

This repository is a Rust port of the Streamlit application `grtradersdelhicsobeat`.
It uses Axum + Askama + SQLx + PostgreSQL.

## Features

- Login/logout with PBKDF2-HMAC-SHA256 password hashing
- Admin / CSO roles
- Beat plan management with weekday schedules
- Outlet management
- Daily beat-wise sale entry
- Jump-call detection
- NIL sale entry with reasons
- Sale review and confirmation
- Sale history and corrections
- Admin users/products/audit log
- Data cleanup for duplicate beats/outlets
- CSV export

## Run

```bash
cp .env.example .env
docker compose up -d
cargo run
use chrono::{Local, NaiveDate};
use pbkdf2::pbkdf2_hmac;
use rand::RngCore;
use regex::Regex;
use sha2::Sha256;
use subtle::ConstantTimeEq;

pub fn now_iso() -> String {
    Local::now().format("%Y-%m-%dT%H:%M:%S").to_string()
}

pub fn today() -> NaiveDate {
    Local::now().date_naive()
}

pub fn random_sid() -> String {
    let mut bytes = [0u8; 6];
    rand::thread_rng().fill_bytes(&mut bytes);
    format!("S{}", hex::encode_upper(bytes))
}

pub fn random_salt() -> String {
    let mut bytes = [0u8; 16];
    rand::thread_rng().fill_bytes(&mut bytes);
    hex::encode(bytes)
}

pub fn pw_hash(password: &str, salt: Option<&str>) -> String {
    let salt = salt
        .map(|s| s.to_string())
        .unwrap_or_else(random_salt);

    let mut out = [0u8; 32];
    pbkdf2_hmac::<Sha256>(
        password.as_bytes(),
        salt.as_bytes(),
        180_000,
        &mut out,
    );

    format!("{}${}", salt, hex::encode(out))
}

pub fn pw_check(password: &str, stored: &str) -> bool {
    let Some((salt, digest)) = stored.split_once('$') else {
        return false;
    };

    let candidate = pw_hash(password, Some(salt));
    let Some((_, candidate_digest)) = candidate.split_once('$') else {
        return false;
    };

    candidate_digest
        .as_bytes()
        .ct_eq(digest.as_bytes())
        .into()
}

pub fn allocate_ids(
    existing_ids: &[String],
    requested_ids: &[String],
    prefix: &str,
    width: usize,
) -> Vec<String> {
    let mut used: std::collections::HashSet<String> = existing_ids
        .iter()
        .map(|x| x.trim().to_uppercase())
        .filter(|x| !x.is_empty())
        .collect();

    let requested: Vec<String> = requested_ids
        .iter()
        .map(|x| x.trim().to_uppercase())
        .collect();

    let mut result = vec![String::new(); requested.len()];
    let mut needs_number = Vec::new();
    let mut seen_batch = std::collections::HashSet::new();

    for (idx, rid) in requested.iter().enumerate() {
        if !rid.is_empty() && !seen_batch.contains(rid) {
            result[idx] = rid.clone();
            seen_batch.insert(rid.clone());
            used.insert(rid.clone());
        } else {
            needs_number.push(idx);
        }
    }

    let re = Regex::new(&format!(r"^{}(\d+)$", regex::escape(prefix))).unwrap();
    let mut nums: Vec<u64> = Vec::new();

    for u in &used {
        if let Some(caps) = re.captures(u) {
            if let Ok(n) = caps[1].parse::<u64>() {
                nums.push(n);
            }
        }
    }

    let mut n = nums.iter().copied().max().map(|x| x + 1).unwrap_or(1);

    for idx in needs_number {
        loop {
            let candidate = format!("{prefix}{n:0width$}");
            n += 1;
            if !used.contains(&candidate) {
                result[idx] = candidate.clone();
                used.insert(candidate);
                break;
            }
        }
    }

    result
}

pub fn next_id(existing_ids: &[String], prefix: &str) -> String {
    allocate_ids(existing_ids, &[String::new()], prefix, 3)
        .into_iter()
        .next()
        .unwrap_or_default()
}

const DAY_ALIASES: &[(&str, &str)] = &[
    ("mon", "Monday"),
    ("monday", "Monday"),
    ("tue", "Tuesday"),
    ("tues", "Tuesday"),
    ("tuesday", "Tuesday"),
    ("wed", "Wednesday"),
    ("weds", "Wednesday"),
    ("wednesday", "Wednesday"),
    ("thu", "Thursday"),
    ("thur", "Thursday"),
    ("thurs", "Thursday"),
    ("thursday", "Thursday"),
    ("fri", "Friday"),
    ("friday", "Friday"),
    ("sat", "Saturday"),
    ("saturday", "Saturday"),
    ("sun", "Sunday"),
    ("sunday", "Sunday"),
];

pub fn normalise_days(text: &str) -> (String, Vec<String>) {
    let mut out: Vec<String> = Vec::new();
    let mut bad: Vec<String> = Vec::new();

    for token in text.split(|c: char| matches!(c, ',' | ';' | '/' | '|') || c.is_whitespace()) {
        if token.trim().is_empty() {
            continue;
        }

        let key = token.trim().to_lowercase().trim_end_matches('.').to_string();

        if let Some((_, day)) = DAY_ALIASES.iter().find(|(k, _)| *k == key) {
            if !out.iter().any(|d| d == day) {
                out.push((*day).to_string());
            }
        } else {
            bad.push(token.trim().to_string());
        }
    }

    (out.join(", "), bad)
}
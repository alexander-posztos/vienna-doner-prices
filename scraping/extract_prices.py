# Extracts single-serving doner/durum prices from scraping/restaurant_reviews.db
# via 5-run OpenAI Batch consensus (gpt-5-mini), parses German relative dates, and flags outliers.
import datetime as dt
import json
import os
import re
import sqlite3
import sys
import time
from collections import Counter, defaultdict
from pathlib import Path
from statistics import median

import pandas as pd

MODEL = "gpt-5-mini"
RUNS = 5

PREFILTER_RE = re.compile(
    r"(?i)(?:(?<!\w)\d{1,3}(?:[.,]\d{1,2})?\s?(?:€|eur\b|euros?\b))"
    r"|(?:(?:€|eur\b|euros?\b)\s?\d{1,3}(?:[.,]\d{1,2})?)"
    r"|(?:€)|(?:\beuros?\b)|(?:\bab\s+\d)"
)

SYSTEM_PROMPT = (
    "You extract a single-serving price and a dish category from short, noisy, "
    "mostly-German restaurant reviews (Vienna döner/kebab shops). Output must "
    "conform to the provided JSON schema.\n\n"
    "PRICE (price_eur):\n"
    "- price_eur = the menu price ONE person pays for ONE portion of the dish, "
    "exactly as written in the text.\n"
    "- German decimal comma is the decimal separator: \"4,90 €\" = 4.90. A dot "
    "is at most a thousands separator (rare here).\n"
    "- Range (\"5-6€\", \"5 bis 6 €\", \"5 bis 6 Euro\"): take the LOWER bound and "
    "set price_confidence = \"low\".\n"
    "- \"ab 6\" / \"ab 4,90\" / \"from 6\" (a starting/floor price) is ONLY a price "
    "when X is attached to a specific dish/portion (e.g. \"Döner ab 6\"): use that "
    "number (6.0 / 4.90) and set price_confidence = \"low\".\n"
    "- \"ab X\" is NOT a serving price (price_eur = null) when it refers to: a "
    "payment minimum (\"Kartenzahlung/Bankomatzahlung/Kreditkarte ... ab X\", "
    "\"erst ab 10 Euro\"), a delivery / minimum-order value (\"Lieferung ab X\", "
    "\"Mindestbestellwert ab X\"), or a time of day (\"ab X Uhr\", "
    "\"Öffnungszeit ab X\", \"ab 9 Uhr früh\").\n"
    "- Return null (and price_confidence = \"none\", price_evidence = null) for: "
    "total or group bills (\"Rechnung\", \"insgesamt\", \"wir zahlten ... zu viert\"), "
    "tips, Google \"Preis pro Person\" bands, menu bands (\"Menü ab X\", set menus), "
    "all-you-can-eat, per-kg / per-100g prices, and the non-price \"ab X\" "
    "contexts listed above (payment/delivery minimums, times).\n"
    "- NEVER guess, estimate, average, or recall a typical price. If the text does "
    "not literally state a single-serving price, price_eur MUST be null.\n"
    "- price_evidence must quote the exact source substring the number came from, "
    "and must be null exactly when price_eur is null.\n"
    "- If several item prices appear, extract the one for the dish that food_type "
    "refers to, not the cheapest or most expensive on the receipt.\n\n"
    "CATEGORY (food_type):\n"
    "- Classify the dish the price refers to using these surface-form rules:\n"
    "  - kebab, Kebap, Kebab, Döner, Doner, Dönerteller, Dönerbox -> doner\n"
    "  - Dürüm, Durum, Yufka, Wrap, Rolle, Dürümteller -> durum\n"
    "- If the review is not clearly about a doner/durum-type dish, or you cannot "
    "tell which dish a price belongs to, set food_type = null.\n"
    "- ALSO set serving_form, the physical form of the SAME priced dish, so "
    "downstream code can keep plates/boxes (a materially different price point) "
    "out of the sandwich distribution:\n"
    "  - 'plate' for a Teller / -teller (Dönerteller, Dürümteller, served on a plate)\n"
    "  - 'box' for a Box / -box (Dönerbox)\n"
    "  - 'sandwich' for a normal handheld Döner/Dürüm/Wrap/Rolle\n"
    "  - null when food_type is null, when price_eur is null, or when the form is "
    "not stated/unclear.\n\n"
    "CONSISTENCY:\n"
    "- price_confidence is \"none\" if and only if price_eur is null.\n"
    "- price_evidence is null if and only if price_eur is null.\n"
    "- Prefer null over a risky guess. A confident null is better than a "
    "hallucinated price."
)

JSON_SCHEMA = {
    "name": "price_extraction",
    "strict": True,
    "schema": {
        "type": "object",
        "additionalProperties": False,
        "required": ["food_type", "price_eur", "price_confidence", "price_evidence", "serving_form"],
        "properties": {
            "food_type": {"anyOf": [{"type": "string", "enum": ["doner", "durum"]}, {"type": "null"}]},
            "price_eur": {"anyOf": [{"type": "number"}, {"type": "null"}]},
            "price_confidence": {"type": "string", "enum": ["high", "medium", "low", "none"]},
            "price_evidence": {"anyOf": [{"type": "string"}, {"type": "null"}]},
            "serving_form": {"anyOf": [{"type": "string", "enum": ["sandwich", "plate", "box"]}, {"type": "null"}]},
        },
    },
}

NUM_WORDS = {
    "ein": 1, "eine": 1, "einem": 1, "einer": 1, "eins": 1,
    "zwei": 2, "drei": 3, "vier": 4, "fünf": 5, "fuenf": 5, "sechs": 6,
    "sieben": 7, "acht": 8, "neun": 9, "zehn": 10, "elf": 11, "zwölf": 12, "zwoelf": 12,
}
UNIT_DAYS = {
    "tag": 1, "tage": 1, "tagen": 1, "woche": 7, "wochen": 7,
    "monat": 30, "monate": 30, "monaten": 30, "jahr": 365, "jahre": 365, "jahren": 365,
    "stunde": 0, "stunden": 0, "minute": 0, "minuten": 0,
}
REL_RE = re.compile(
    r"vor\s+(\d+|" + "|".join(NUM_WORDS) + r")\s+"
    r"(tag(?:e|en)?|woche(?:n)?|monat(?:e|en)?|jahr(?:e|en)?|stunde(?:n)?|minute(?:n)?)", re.I
)


def parse_relative_timestamp(text, anchor):
    """Map German relative timestamps ('vor 2 Jahren') to the bucket midpoint."""
    if not text:
        return None
    t = re.sub(r"^bearbeitet:\s*", "", text.strip().lower())
    if "gestern" in t or "yesterday" in t:
        return (anchor - dt.timedelta(days=1)).isoformat()
    if "heute" in t or "today" in t:
        return anchor.isoformat()
    if "letztes jahr" in t or "last year" in t or "vorigem jahr" in t:
        return dt.date(anchor.year - 1, anchor.month, 1).isoformat()
    if "letzten monat" in t or "letztem monat" in t or "last month" in t:
        return (anchor - dt.timedelta(days=30)).isoformat()
    m = REL_RE.search(t)
    if not m:
        return None
    qty = int(m.group(1)) if m.group(1).isdigit() else NUM_WORDS.get(m.group(1), 1)
    days = UNIT_DAYS.get(m.group(2).lower())
    if days is None:
        return None
    mid = days // 2 if days >= 30 else 0
    return (anchor - dt.timedelta(days=qty * days + mid)).isoformat()


def ensure_schema(conn):
    cols = {r[1] for r in conn.execute("PRAGMA table_info(reviews)")}
    for name, decl in (
        ("llm_extracted_at", "TEXT"), ("llm_model", "TEXT"), ("price_eur", "REAL"),
        ("food_type", "TEXT"), ("price_confidence", "TEXT"), ("price_evidence", "TEXT"),
        ("price_flag", "TEXT"), ("timestamp_parsed", "TEXT"), ("serving_form", "TEXT"),
        ("price_n_runs", "INTEGER"), ("price_n_priced", "INTEGER"), ("price_spread_eur", "REAL"),
    ):
        if name not in cols:
            conn.execute(f"ALTER TABLE reviews ADD COLUMN {name} {decl}")
    conn.execute(
        "CREATE TABLE IF NOT EXISTS price_samples ("
        " review_id INTEGER NOT NULL, run_idx INTEGER NOT NULL, model TEXT,"
        " price_eur REAL, food_type TEXT, serving_form TEXT,"
        " price_confidence TEXT, price_evidence TEXT, sampled_at TEXT,"
        " PRIMARY KEY (review_id, run_idx))"
    )
    conn.commit()


def run_batch(conn, db_path, rows):
    from openai import OpenAI
    client = OpenAI(api_key=os.environ["OPENAI_API_KEY"])

    jsonl = db_path.with_suffix(".batch_input.jsonl")
    with jsonl.open("w", encoding="utf-8") as fh:
        for row in rows:
            for run_idx in range(1, RUNS + 1):
                req = {
                    "custom_id": f"{row['id']}:{run_idx}",
                    "method": "POST",
                    "url": "/v1/chat/completions",
                    "body": {
                        "model": MODEL,
                        "messages": [
                            {"role": "system", "content": SYSTEM_PROMPT},
                            {"role": "user", "content": f"Review:\n{row['review_text'] or ''}"},
                        ],
                        "response_format": {"type": "json_schema", "json_schema": JSON_SCHEMA},
                    },
                }
                fh.write(json.dumps(req, ensure_ascii=False) + "\n")

    with jsonl.open("rb") as fh:
        up = client.files.create(file=fh, purpose="batch")
    batch = client.batches.create(
        input_file_id=up.id, endpoint="/v1/chat/completions", completion_window="24h"
    )
    print(f"Submitted batch {batch.id} ({len(rows)} reviews x {RUNS} runs)")

    while batch.status not in {"completed", "failed", "expired", "cancelled"}:
        time.sleep(30)
        batch = client.batches.retrieve(batch.id)

    now = dt.datetime.now().isoformat(timespec="seconds")
    if batch.output_file_id:
        for raw in client.files.content(batch.output_file_id).text.splitlines():
            obj = json.loads(raw)
            if obj.get("error"):
                continue
            rid, run_idx = (int(x) for x in obj["custom_id"].split(":"))
            msg = obj["response"]["body"]["choices"][0]["message"]
            parsed = None if msg.get("refusal") else json.loads(msg["content"])
            price = parsed.get("price_eur") if parsed else None
            conn.execute(
                "INSERT OR REPLACE INTO price_samples VALUES (?,?,?,?,?,?,?,?,?)",
                (
                    rid, run_idx, MODEL,
                    float(price) if price is not None else None,
                    parsed.get("food_type") if parsed else None,
                    parsed.get("serving_form") if (parsed and price is not None) else None,
                    (parsed.get("price_confidence") or "low") if price is not None else "none",
                    parsed.get("price_evidence") if price is not None else None,
                    now,
                ),
            )
    conn.commit()


def majority(vals):
    vals = [v for v in vals if v is not None]
    if not vals:
        return None
    top = Counter(vals).most_common(2)
    return None if len(top) == 2 and top[0][1] == top[1][1] else top[0][0]


def reconcile(conn):
    """Aggregate the 5 per-review samples into one consensus price, dish, and serving form."""
    by_review = defaultdict(list)
    for r in conn.execute("SELECT * FROM price_samples WHERE model = ? AND run_idx <= ?", (MODEL, RUNS)):
        by_review[r["review_id"]].append(r)

    meta = {r["id"]: r for r in conn.execute("SELECT id, timestamp_text, scraped_at FROM reviews")}
    now = dt.datetime.now().isoformat(timespec="seconds")
    tag = f"{MODEL}@median{RUNS}"

    for rid, samples in by_review.items():
        if len(samples) * 2 <= RUNS:
            continue
        priced = [s for s in samples if s["price_eur"] is not None]
        m = meta.get(rid)
        anchor = dt.datetime.fromisoformat(str(m["scraped_at"]).replace("Z", "")).date() if m and m["scraped_at"] else dt.date.today()
        ts = parse_relative_timestamp(m["timestamp_text"] if m else None, anchor)

        if len(priced) * 2 <= max(len(samples), RUNS):
            vals = (now, tag, None, None, None, "none", None, ts, len(samples), len(priced), None, rid)
        else:
            prices = [s["price_eur"] for s in priced]
            med = float(median(prices))
            spread = round(max(prices) - min(prices), 2)
            rep = min(priced, key=lambda s: abs(s["price_eur"] - med))
            conf = "high" if (len(priced) == RUNS and spread <= 0.5) else ("medium" if spread <= 1.0 else "low")
            vals = (
                now, tag, med, majority([s["food_type"] for s in priced]),
                majority([s["serving_form"] for s in priced]), conf, rep["price_evidence"],
                ts, len(samples), len(priced), spread, rid,
            )
        conn.execute(
            "UPDATE reviews SET llm_extracted_at=?, llm_model=?, price_eur=?, food_type=?, "
            "serving_form=?, price_confidence=?, price_evidence=?, timestamp_parsed=?, "
            "price_n_runs=?, price_n_priced=?, price_spread_eur=? WHERE id=?",
            vals,
        )
    conn.commit()


def flag_outliers(conn):
    """Flag hard bounds (<1 or >25 EUR) and per-(year, food_type, serving_form) 1.5*IQR outliers."""
    rows = conn.execute(
        "SELECT id, price_eur, food_type, serving_form, timestamp_parsed "
        "FROM reviews WHERE price_eur IS NOT NULL"
    ).fetchall()
    df = pd.DataFrame([dict(r) for r in rows])
    df["price_flag"] = "OK"
    hard = (df["price_eur"] < 1.0) | (df["price_eur"] > 25.0)
    df.loc[hard, "price_flag"] = "HARD_OUTLIER"

    df["year"] = df["timestamp_parsed"].str.slice(0, 4)
    eligible = df[~hard & df["year"].notna() & df["food_type"].notna() & df["serving_form"].notna()]
    for _, grp in eligible.groupby(["year", "food_type", "serving_form"]):
        if len(grp) < 4:
            continue
        q1, q3 = grp["price_eur"].quantile(0.25), grp["price_eur"].quantile(0.75)
        iqr = q3 - q1
        out = grp[(grp["price_eur"] < q1 - 1.5 * iqr) | (grp["price_eur"] > q3 + 1.5 * iqr)]
        df.loc[out.index, "price_flag"] = "IQR_OUTLIER"

    conn.executemany(
        "UPDATE reviews SET price_flag=? WHERE id=?",
        list(zip(df["price_flag"], df["id"].astype(int))),
    )
    conn.execute("UPDATE reviews SET price_flag=NULL WHERE price_eur IS NULL")
    conn.commit()


def main():
    db_path = Path(sys.argv[1]) if len(sys.argv) > 1 else Path(__file__).parent / "restaurant_reviews.db"
    conn = sqlite3.connect(db_path)
    conn.row_factory = sqlite3.Row
    ensure_schema(conn)

    rows = [
        r for r in conn.execute(
            "SELECT id, review_text FROM reviews WHERE llm_extracted_at IS NULL "
            "AND review_text IS NOT NULL AND review_text != ''"
        )
        if PREFILTER_RE.search(r["review_text"])
    ]
    if rows:
        run_batch(conn, db_path, rows)
    reconcile(conn)
    flag_outliers(conn)
    conn.close()


if __name__ == "__main__":
    main()

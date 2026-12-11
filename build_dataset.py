# Builds the anonymised tables in data/ (SQLite + CSV/JSON) from scraping/restaurant_reviews.db.
import json
import sqlite3
import sys
from pathlib import Path

import pandas as pd

ZIP_TO_BEZNR = {1000 + 10 * i: i for i in range(1, 24)}
FOOD_TYPES = ("doner", "durum")

root = Path(__file__).parent
source = Path(sys.argv[1]) if len(sys.argv) > 1 else root / "scraping/restaurant_reviews.db"
out_dir = root / "data"
out_dir.mkdir(exist_ok=True)

with sqlite3.connect(source) as con:
    restaurants = pd.read_sql_query("SELECT id, district FROM restaurants", con)
    reviews = pd.read_sql_query(
        "SELECT restaurant_id, rating, price_eur, food_type, serving_form, "
        "price_flag, timestamp_parsed, llm_model FROM reviews", con)

df = reviews.merge(restaurants, left_on="restaurant_id", right_on="id", how="inner")
clean = df[
    df["price_eur"].notna()
    & df["food_type"].isin(FOOD_TYPES)
    & (df["price_flag"] == "OK")
    & (df["serving_form"] == "sandwich")
].copy()
clean["district"] = pd.to_numeric(clean["district"], errors="coerce").map(ZIP_TO_BEZNR)
clean = clean[clean["district"].notna()].copy()

meta = {
    "n_reviews": int(len(reviews)),
    "n_shops": int(reviews["restaurant_id"].nunique()),
    "n_reviews_llm": int(reviews["llm_model"].notna().sum()),
    "n_reviews_priced": int(reviews["price_eur"].notna().sum()),
    "n_points": int(len(clean)),
    "n_points_shops": int(clean["restaurant_id"].nunique()),
    "rating_all": round(float(reviews["rating"].mean()), 1),
    "rating_priced": round(float(reviews.loc[reviews["price_eur"].notna(), "rating"].mean()), 1),
}

review_points = clean[["district", "food_type", "rating", "price_eur"]].copy()
review_points["district"] = review_points["district"].astype(int)
review_points["rating"] = review_points["rating"].astype("Int64")
review_points["price_eur"] = review_points["price_eur"].astype(float)
review_points = review_points.reset_index(drop=True)

# Per-(year, food_type) double median: median per shop first, then median across shops.
dated = clean[clean["timestamp_parsed"].notna()].copy()
dated["year"] = pd.to_numeric(dated["timestamp_parsed"].str.slice(0, 4), errors="coerce")
dated = dated[dated["year"] >= 2019].copy()
dated["year"] = dated["year"].astype(int)
latest = dated["timestamp_parsed"].max()
partial_year = int(latest[:4]) if isinstance(latest, str) and latest[5:] < "12-31" else None

rows = []
for (year, food_type), group in dated.groupby(["year", "food_type"]):
    shop_medians = group.groupby("restaurant_id")["price_eur"].median()
    if len(shop_medians) < 3:
        continue
    rows.append({
        "year": int(year),
        "food_type": str(food_type),
        "n_points": int(len(group)),
        "n_shops": int(len(shop_medians)),
        "robust_median": round(float(shop_medians.median()), 2),
        "p25": round(float(shop_medians.quantile(0.25)), 2),
        "p75": round(float(shop_medians.quantile(0.75)), 2),
        "partial": int(year == partial_year),
    })
price_trend = pd.DataFrame(rows).sort_values(["food_type", "year"]).reset_index(drop=True)

db_out = out_dir / "doner_aggregates.db"
db_out.unlink(missing_ok=True)
with sqlite3.connect(db_out) as con:
    review_points.to_sql("review_points", con, index=False)
    price_trend.to_sql("price_trend", con, index=False)
    pd.DataFrame([(k, float(v)) for k, v in meta.items()],
                 columns=["key", "value"]).to_sql("meta", con, index=False)

price_trend.to_csv(out_dir / "price_trend.csv", index=False)
review_points.to_csv(out_dir / "review_points.csv", index=False)
(out_dir / "meta.json").write_text(json.dumps(meta, indent=2) + "\n", encoding="utf-8")
print(f"Wrote {db_out.name}: {len(review_points)} points, {len(price_trend)} trend rows")

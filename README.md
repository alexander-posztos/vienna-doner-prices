# Vienna Döner Prices vs. Inflation

Döner sandwich prices in Vienna from 2019 to 2026, extracted from 204,337 Google Maps reviews across 921 kebab listings and compared against Austrian CPI (VPI 2020). Companion dataset for [Dönerpreise in Wien versus Inflation](https://posztos.at/writing/doenerpreise-wien/) (German).

![Median Vienna döner sandwich price from 2019 to 2026 compared against Austrian CPI](doner_prices.svg)

The median Vienna döner doubled from €3.00 in 2019 to €6.00 in early 2026 (inflation alone gives €3.96).

## Data

Published outputs live in [`data/`](data/) as SQLite ([`doner_aggregates.db`](data/doner_aggregates.db)) and CSV/JSON:

- [`price_trend.csv`](data/price_trend.csv) yearly per-shop medians, p25/p75 spread, and shop/review counts (2019 to 2026)
- [`review_points.csv`](data/review_points.csv) 1,502 clean Vienna sandwich rows (`district`, `food_type`, `rating`, `price_eur`), no text or shop names
- [`meta.json`](data/meta.json) corpus totals and mean star ratings

Raw Google reviews (`scraping/restaurant_reviews.db`) and business listings (`scraping/restaurants.json`) are excluded for Google ToS and copyright reasons.

## Notes

- Google Maps only exposes relative dates ("vor 3 Jahren", ~280 edited), priced reviews skew negative (2.9 vs. 4.3 stars), and 2019/2020 rest on 25 shops each.
- Inflation baseline from [Statistik Austria VPI 2020](https://www.statistik.at/fileadmin/pages/214/2_Verbraucherpreisindizes_ab_1990.pdf), cross-checked against "Kebab, Imbissstand" ([2025](https://www.statistik.at/fileadmin/pages/214/VPI_2020_Bundesmesszahlen_2025_Jahr.pdf), [2026](https://www.statistik.at/fileadmin/pages/214/VPI_2025_Bundesmesszahlen_aktuell.ods)).

[MIT License](LICENSE).

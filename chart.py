# Renders doner_prices.svg (Vienna doner median vs Austrian VPI 2020) from data/price_trend.csv.
import csv
from pathlib import Path

# Statistik Austria VPI 2020 averaged over the months each year bucket covers (June 2026 scrape).
VPI = {2019: 99.3, 2020: 101.0, 2021: 106.2, 2022: 116.8,
       2023: 122.5, 2024: 125.7, 2025: 129.0, 2026: 131.2}

root = Path(__file__).parent
with (root / "data/price_trend.csv").open(encoding="utf-8", newline="") as fh:
    doner = {int(r["year"]): float(r["robust_median"])
             for r in csv.DictReader(fh) if r["food_type"] == "doner"}

years = sorted(doner)
cpi = {y: doner[2019] * VPI[y] / VPI[2019] for y in years}

W, H, L, R, T, B = 660, 380, 68, 140, 34, 48
x = lambda yr: L + (yr - 2019) / (2026 - 2019) * (W - L - R)
y = lambda v: H - B - (v - 2.0) / (6.5 - 2.0) * (H - T - B)

s = [
    f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {W} {H}" width="{W}" height="{H}" role="img" '
    'aria-label="Vienna median doner price from 2019 to 2026 compared to Austrian CPI">',
    "  <style>",
    "    text { font-family: system-ui, -apple-system, 'Segoe UI', Helvetica, Arial, sans-serif; font-variant-numeric: tabular-nums; }",
    "    .grid { stroke: #e6e7ec; stroke-width: 1; }",
    "    .axis { stroke: #b8bac6; stroke-width: 1.2; }",
    "    .tick { fill: #5c5f70; font-size: 14px; }",
    "    .cpi { fill: none; stroke: #6a6d7e; stroke-width: 2; stroke-dasharray: 2 5; stroke-linecap: round; }",
    "    .main { fill: none; stroke: #bc2d27; stroke-width: 3; stroke-linejoin: round; stroke-linecap: round; }",
    "    .dot { fill: #bc2d27; stroke: #ffffff; stroke-width: 1.8; }",
    "    .dot-cpi { fill: #6a6d7e; }",
    "    .start { fill: #2c2e3e; font-size: 14px; font-weight: 700; }",
    "    .end-main { fill: #bc2d27; font-size: 15px; font-weight: 700; }",
    "    .end-cpi { fill: #5c5f70; font-size: 14px; }",
    "  </style>",
    f'  <rect width="{W}" height="{H}" rx="8" fill="#ffffff"/>',
]

for v in range(2, 7):
    cls = "axis" if v == 2 else "grid"
    s.append(f'  <line class="{cls}" x1="{L}" x2="{W - R}" y1="{y(v):.1f}" y2="{y(v):.1f}"/>')
    s.append(f'  <text class="tick" x="{L - 14}" y="{y(v) + 4.5:.1f}" text-anchor="end">€{v}</text>')

for yr in years:
    s.append(f'  <line class="axis" x1="{x(yr):.1f}" x2="{x(yr):.1f}" y1="{H - B}" y2="{H - B + 5}"/>')
    s.append(f'  <text class="tick" x="{x(yr):.1f}" y="{H - B + 23}" text-anchor="middle">{yr}</text>')

s.append('  <polyline class="cpi" points="' + " ".join(f"{x(k):.1f},{y(cpi[k]):.1f}" for k in years) + '"/>')
s.append(f'  <circle class="dot-cpi" cx="{x(2026):.1f}" cy="{y(cpi[2026]):.1f}" r="3"/>')
s.append('  <polyline class="main" points="' + " ".join(f"{x(k):.1f},{y(doner[k]):.1f}" for k in years) + '"/>')
for yr in years:
    s.append(f'  <circle class="dot" cx="{x(yr):.1f}" cy="{y(doner[yr]):.1f}" r="4.3"/>')

s.append(f'  <text class="start" x="{x(2019) + 6:.1f}" y="{y(doner[2019]) + 24:.1f}">€{doner[2019]:.2f}</text>')
s.append(f'  <text class="end-main" x="{x(2026) + 12:.1f}" y="{y(doner[2026]) + 5:.1f}">Döner €{doner[2026]:.2f}</text>')
s.append(f'  <text class="end-cpi" x="{x(2026) + 12:.1f}" y="{y(cpi[2026]) - 2:.1f}">Inflation only</text>')
s.append(f'  <text class="end-cpi" x="{x(2026) + 12:.1f}" y="{y(cpi[2026]) + 16:.1f}">€{cpi[2026]:.2f}</text>')
s.append("</svg>\n")

(root / "doner_prices.svg").write_text("\n".join(s), encoding="utf-8")

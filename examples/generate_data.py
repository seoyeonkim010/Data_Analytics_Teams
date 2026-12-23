"""Reproducible synthetic example. Hidden truth is documented for app validation."""
import csv
import random
from pathlib import Path

random.seed(41)
rows = []
for day in range(1, 29):
    for lot in range(12):
        chamber = random.choice(["A", "B", "C"])
        product = random.choice(["P1", "P2"])
        program = "v2" if day >= 15 else "v1"
        recipe = "BKM-2" if day >= 18 else "BKM-1"
        humidity = round(random.uniform(35, 65), 1)
        # Confounded program change; real imposed signal: chamber B after day 15.
        rate = .965 - (.12 if chamber == "B" and day >= 15 else 0) - (.025 if product == "P2" else 0)
        rate += random.gauss(0, .008)
        tested = random.choice([500, 750, 1000])
        rows.append({"lot_id": f"L{day:02}-{lot:02}", "date": f"2026-09-{day:02}", "chamber": chamber, "product": product, "test_program": program, "recipe": recipe, "humidity_pct": humidity, "tested": tested, "passed": round(tested * min(.999, rate))})
data_dir = Path(__file__).parent / "data"
data_dir.mkdir(exist_ok=True)
for start_day in range(1, 29, 7):
    end_day = start_day + 6
    path = data_dir / f"yield_2026-09-{start_day:02}_2026-09-{end_day:02}.csv"
    with path.open("w", newline="") as out:
        writer = csv.DictWriter(out, fieldnames=rows[0].keys())
        writer.writeheader()
        writer.writerows(rows[(start_day - 1) * 12:end_day * 12])
# Remove the former combined input so folder-based loading cannot double-count it.
(data_dir / "yield.csv").unlink(missing_ok=True)

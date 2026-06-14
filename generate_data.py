"""
Генератор тестовых данных: data.csv
Предметная область: мониторинг растений в теплице
Поля:
  plant_name    (str)   - Название растения
  humidity      (int)   - Влажность, %
  soil_acidity  (double)- Кислотность почвы, pH
  conductivity  (float) - Электропроводность почвы, mS/cm
  co2_exceeded  (bool)  - Превышение уровня CO2
"""

import csv
import random
import os
import time
import sys

PLANT_NAMES = [
    "Tomato", "Cucumber", "Pepper", "Lettuce", "Basil",
    "Parsley", "Spinach", "Arugula", "Mint", "Rosemary",
    "Thyme", "Oregano", "Dill", "Chives", "Cilantro",
    "Strawberry", "Raspberry", "Blueberry", "Sage", "Lavender",
    "Eggplant", "Zucchini", "Pumpkin", "Watermelon", "Melon",
    "Broccoli", "Cauliflower", "Kale", "Cabbage", "Beetroot",
]

HEADER = ["plant_name", "humidity", "soil_acidity", "conductivity", "co2_exceeded"]


def generate_row():
    return [
        random.choice(PLANT_NAMES),
        random.randint(20, 100),
        round(random.uniform(3.5, 9.0), 6),
        round(random.uniform(0.1, 5.0), 4),
        random.choice([True, False]),
    ]


def generate_file(output_path: str = "data.csv", target_gb: float = 1.0):
    target_bytes = int(target_gb * 1024 ** 3)
    written = 0
    rows_written = 0
    batch = 50_000

    print(f"Generating {target_gb} GB file → {output_path}")
    t0 = time.time()

    with open(output_path, "w", newline="", encoding="utf-8") as f:
        writer = csv.writer(f)
        writer.writerow(HEADER)

        while written < target_bytes:
            rows = [generate_row() for _ in range(batch)]
            writer.writerows(rows)
            rows_written += batch
            written = f.tell()

            elapsed = time.time() - t0
            pct = written / target_bytes * 100
            mb = written / 1024 ** 2
            print(f"\r  {pct:.1f}%  {mb:.0f} MB  {rows_written:,} rows  {elapsed:.0f}s", end="", flush=True)

    elapsed = time.time() - t0
    size_mb = os.path.getsize(output_path) / 1024 ** 2
    print(f"\nDone: {size_mb:.1f} MB, {rows_written:,} rows in {elapsed:.1f}s")
    return output_path


if __name__ == "__main__":
    gb = float(sys.argv[1]) if len(sys.argv) > 1 else 1.0
    out = sys.argv[2] if len(sys.argv) > 2 else "data.csv"
    generate_file(out, gb)

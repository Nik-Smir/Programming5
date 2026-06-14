"""
external_sort.py  — внешняя сортировка CSV (≤10 % RAM от размера файла)

Алгоритм: многопутевое слияние (K-way merge)
  1. Фаза разбиения: читаем блоки ≤ chunk_bytes, сортируем в RAM, пишем во
     временные файлы (runs).
  2. Фаза слияния: открываем все runs и сливаем через heapq.merge по
     выбранному ключу.

Поля CSV:
  0  plant_name   str
  1  humidity     int
  2  soil_acidity float (double)
  3  conductivity float
  4  co2_exceeded bool
"""

import csv
import heapq
import os
import sys
import time
import tempfile
import shutil
from pathlib import Path
from typing import List, Tuple, Iterator, Optional

HEADER = ["plant_name", "humidity", "soil_acidity", "conductivity", "co2_exceeded"]

KEY_FIELDS = {
    "plant_name":   (0, str),
    "humidity":     (1, int),
    "soil_acidity": (2, float),
    "conductivity": (3, float),
    "co2_exceeded": (4, lambda x: x.strip().lower() in ("true", "1")),
}


def parse_row(row: List[str]) -> Tuple:
    """Возвращает типизированный кортеж."""
    return (
        row[0],
        int(row[1]),
        float(row[2]),
        float(row[3]),
        row[4].strip().lower() in ("true", "1"),
    )


def key_func(key_name: str):
    idx, cast = KEY_FIELDS[key_name]
    def _key(row: List[str]):
        return cast(row[idx])
    return _key


# ──────────────────────────────────────────────
# Фаза 1: разбиение на отсортированные куски
# ──────────────────────────────────────────────

def split_phase(input_path: str,
                tmp_dir: str,
                key_name: str,
                chunk_bytes: int,
                reverse: bool = False) -> Tuple[List[str], float]:
    """
    Читает input_path блоками chunk_bytes, сортирует и пишет временные файлы.
    Возвращает (список путей к run-файлам, время фазы в секундах).
    """
    get_key = key_func(key_name)
    run_paths: List[str] = []
    t0 = time.perf_counter()

    with open(input_path, "r", encoding="utf-8", newline="") as f:
        reader = csv.reader(f)
        next(reader)          # skip header

        buf: List[List[str]] = []
        buf_size = 0
        run_idx = 0

        for row in reader:
            line_size = sum(len(c) for c in row) + len(row) + 2
            buf.append(row)
            buf_size += line_size

            if buf_size >= chunk_bytes:
                path = _write_run(buf, tmp_dir, run_idx, get_key, reverse)
                run_paths.append(path)
                run_idx += 1
                buf = []
                buf_size = 0
                print(f"\r  Split: {run_idx} runs written", end="", flush=True)

        if buf:
            path = _write_run(buf, tmp_dir, run_idx, get_key, reverse)
            run_paths.append(path)
            run_idx += 1
            print(f"\r  Split: {run_idx} runs written", end="", flush=True)

    elapsed = time.perf_counter() - t0
    print(f"\n  Split done: {run_idx} runs in {elapsed:.2f}s")
    return run_paths, elapsed


def _write_run(buf: List[List[str]],
               tmp_dir: str,
               idx: int,
               get_key,
               reverse: bool) -> str:
    buf.sort(key=get_key, reverse=reverse)
    path = os.path.join(tmp_dir, f"run_{idx:05d}.tmp")
    with open(path, "w", encoding="utf-8", newline="") as f:
        writer = csv.writer(f)
        writer.writerows(buf)
    return path


# ──────────────────────────────────────────────
# Фаза 2: K-way merge
# ──────────────────────────────────────────────

def merge_phase(run_paths: List[str],
                output_path: str,
                key_name: str,
                reverse: bool = False) -> float:
    """
    Сливает run-файлы в output_path через heapq.merge.
    Возвращает время фазы.
    """
    get_key = key_func(key_name)
    t0 = time.perf_counter()

    handles = [open(p, "r", encoding="utf-8", newline="") for p in run_paths]
    readers = [csv.reader(h) for h in handles]

    # Каждый элемент кучи: (ключ, tiebreak_idx, row, reader_idx)
    heap: List[Tuple] = []
    for i, reader in enumerate(readers):
        try:
            row = next(reader)
            heapq.heappush(heap, (get_key(row), i, row))
        except StopIteration:
            pass

    written = 0
    with open(output_path, "w", encoding="utf-8", newline="") as out:
        writer = csv.writer(out)
        writer.writerow(HEADER)

        while heap:
            key_val, reader_idx, row = heapq.heappop(heap)
            writer.writerow(row)
            written += 1
            if written % 500_000 == 0:
                print(f"\r  Merge: {written:,} rows written", end="", flush=True)

            try:
                next_row = next(readers[reader_idx])
                heapq.heappush(heap, (get_key(next_row), reader_idx, next_row))
            except StopIteration:
                pass

    for h in handles:
        h.close()

    elapsed = time.perf_counter() - t0
    print(f"\n  Merge done: {written:,} rows in {elapsed:.2f}s")
    return elapsed


# ──────────────────────────────────────────────
# Публичный API
# ──────────────────────────────────────────────

def external_sort(input_path: str,
                  output_path: str = "sorted.csv",
                  key_name: str = "plant_name",
                  memory_limit_ratio: float = 0.10,
                  reverse: bool = False) -> dict:
    """
    Полная внешняя сортировка.

    memory_limit_ratio: доля размера входного файла под буфер (≤0.10).
    Возвращает словарь с метриками.
    """
    if key_name not in KEY_FIELDS:
        raise ValueError(f"Unknown key: {key_name}. Available: {list(KEY_FIELDS)}")

    file_size = os.path.getsize(input_path)
    chunk_bytes = max(int(file_size * memory_limit_ratio), 10 * 1024 * 1024)

    print(f"[Python] External sort")
    print(f"  Input  : {input_path} ({file_size/1024**2:.1f} MB)")
    print(f"  Output : {output_path}")
    print(f"  Key    : {key_name}  reverse={reverse}")
    print(f"  Chunk  : {chunk_bytes/1024**2:.1f} MB  (={memory_limit_ratio*100:.0f}% of file)")

    tmp_dir = tempfile.mkdtemp(prefix="ext_sort_")
    t_total = time.perf_counter()

    try:
        run_paths, t_split = split_phase(input_path, tmp_dir, key_name, chunk_bytes, reverse)
        t_merge = merge_phase(run_paths, output_path, key_name, reverse)
    finally:
        shutil.rmtree(tmp_dir, ignore_errors=True)
        print(f"  Temp dir removed: {tmp_dir}")

    t_total = time.perf_counter() - t_total
    result = {
        "input_path":  input_path,
        "output_path": output_path,
        "key":         key_name,
        "file_size_mb": round(file_size / 1024**2, 2),
        "chunk_mb":    round(chunk_bytes / 1024**2, 2),
        "split_time_s": round(t_split, 3),
        "merge_time_s": round(t_merge, 3),
        "total_time_s": round(t_total, 3),
    }
    print(f"\n  Total: {t_total:.2f}s")
    return result


def verify_sort(output_path: str, key_name: str, n_head: int = 5, n_tail: int = 5,
                reverse: bool = False) -> bool:
    """Проверяет, что файл отсортирован, возвращает True/False."""
    get_key = key_func(key_name)
    head_rows, tail_rows = [], []
    prev_key = None
    ok = True
    count = 0

    with open(output_path, "r", encoding="utf-8", newline="") as f:
        reader = csv.reader(f)
        next(reader)  # header
        for row in reader:
            k = get_key(row)
            if prev_key is not None:
                if (not reverse and k < prev_key) or (reverse and k > prev_key):
                    ok = False
            prev_key = k
            count += 1
            if count <= n_head:
                head_rows.append(row)
            tail_rows.append(row)
            if len(tail_rows) > n_tail:
                tail_rows.pop(0)

    return ok, count, head_rows, tail_rows


if __name__ == "__main__":
    import argparse
    parser = argparse.ArgumentParser(description="External sort for plant monitoring CSV")
    parser.add_argument("input",  help="Input CSV file")
    parser.add_argument("output", nargs="?", default="sorted.csv", help="Output CSV file")
    parser.add_argument("--key",  default="plant_name", choices=list(KEY_FIELDS))
    parser.add_argument("--mem",  type=float, default=0.10, help="Memory ratio (0..1)")
    parser.add_argument("--reverse", action="store_true")
    args = parser.parse_args()

    metrics = external_sort(args.input, args.output, args.key, args.mem, args.reverse)
    print("\nMetrics:", metrics)

    ok, total, head, tail = verify_sort(args.output, args.key, reverse=args.reverse)
    print(f"Sort verified: {ok}  ({total:,} rows)")

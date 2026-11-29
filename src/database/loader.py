import csv
from pathlib import Path

from .models import DatabaseEntry
from .normalizer import CATEGORIES, Category, normalize_key


def load_database(database_dir: Path) -> dict[Category, tuple[DatabaseEntry, ...]]:
    directory = Path(database_dir)
    if not directory.is_dir():
        raise FileNotFoundError(f"Database directory not found: {directory}")
    buckets = {}
    for category in CATEGORIES:
        path = directory / f"{category}.csv"
        entries = []
        seen = set()
        with path.open(encoding="utf-8-sig", newline="") as stream:
            reader = csv.DictReader(stream, strict=True)
            if reader.fieldnames != ["canonical"]:
                raise ValueError(f"{path}: expected exactly one column named canonical")
            try:
                for row in reader:
                    context = f"{path}:{reader.line_num}"
                    if None in row or row["canonical"] is None:
                        raise ValueError(f"{context}: row does not match CSV header")
                    canonical = row["canonical"]
                    normalized = normalize_key(canonical)
                    if not normalized:
                        raise ValueError(f"{context}: canonical must not be empty")
                    if canonical not in seen:
                        seen.add(canonical)
                        entries.append(DatabaseEntry(canonical, category, normalized))
            except csv.Error as exc:
                raise ValueError(f"{path}:{reader.line_num}: invalid CSV: {exc}") from exc
        buckets[category] = tuple(entries)
    return buckets

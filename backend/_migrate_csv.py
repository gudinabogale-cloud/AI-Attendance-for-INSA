"""Migrate old per-day attendance CSVs into single attendance.csv"""
import csv, sys
from pathlib import Path

ATT_DIR  = Path(__file__).parent / "attendance"
NEW_FILE = ATT_DIR / "attendance.csv"
old_files = sorted(ATT_DIR.glob("attendance_????-??-??.csv"))

if not old_files:
    print("No old daily CSVs found.")
    sys.exit(0)

print(f"Found {len(old_files)} old CSV files. Merging...")
all_rows = []
for f in old_files:
    with f.open(encoding="utf-8", errors="replace") as fh:
        for row in csv.DictReader(fh):
            all_rows.append({
                "Name"      : row.get("Name",""),
                "Roll"      : row.get("Roll",""),
                "Sector"    : row.get("Sector",""),
                "Department": row.get("Department",""),
                "Date"      : row.get("Date",""),
                "Time"      : row.get("Time",""),
                "Status"    : row.get("Status","Present"),
            })

existing = []
if NEW_FILE.exists():
    with NEW_FILE.open(encoding="utf-8-sig", errors="replace") as fh:
        existing = list(csv.DictReader(fh))

combined = existing + all_rows
# Deduplicate: keep one record per Name+Date
seen = set()
deduped = []
for r in combined:
    key = (r.get("Name",""), r.get("Date",""))
    if key not in seen:
        seen.add(key)
        deduped.append(r)

with NEW_FILE.open("w", newline="", encoding="utf-8-sig") as fh:
    w = csv.DictWriter(fh, fieldnames=["Name","Roll","Sector","Department","Date","Time","Status"])
    w.writeheader()
    w.writerows(deduped)

print(f"Written {len(deduped)} unique records to attendance.csv")
for f in old_files:
    f.rename(f.with_suffix(".bak"))
print("Old daily files renamed to .bak")

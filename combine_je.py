#!/usr/bin/env python3
"""
combine_je.py  -  many QBO journal-entry CSVs in, ONE import file out

    to_combine/   drop the JE CSVs here (any number: 2, 15, 40 ...)
    combined/     the single upload file lands here, e.g.
                  combined/Combined_JJ24624-JJ24638.csv
                  and the CSVs you dropped are moved into
                  combined/Combined_JJ24624-JJ24638_sources/ so to_combine is
                  empty and ready for next time.

Double-click COMBINE JE.bat (Windows) or run:

    python3 combine_je.py                      # everything in to_combine/
    python3 combine_je.py a.csv b.csv folder/  # specific files / folders
    python3 combine_je.py --out my_upload.csv  # choose the output name
    python3 combine_je.py --dry-run            # check only, write nothing

Works with any CSV in the QBO journal import layout
(*JournalNo, *JournalDate, Memo, *AccountName, Debits, Credits, Description,
Name, Location, Class) - Pinewoods / Bears Den / Banquets output, Country Store,
payroll, anything.

Nothing about an entry is changed: same journal numbers, accounts, amounts,
memos and classes. Rows that share a JournalNo stay together, so QuickBooks
still creates one journal per number. The only thing normalised is the date,
which is written as DD-MM-YYYY for every row (the company file is day-first),
so pick dd-mm-yyyy on QuickBooks' mapping screen.

Safety - the whole combine STOPS and writes nothing if:
  * a file isn't in the journal import layout
  * a journal doesn't balance (debits vs credits, to the cent)
  * the same journal number appears in two different files (QuickBooks would
    merge them into one entry)
  * one journal has more than one date
  * a date or amount can't be read
"""
import argparse
import csv
import re
import sys
from datetime import date
from decimal import Decimal, InvalidOperation
from pathlib import Path

ROOT = Path(__file__).resolve().parent
TO_COMBINE = ROOT / "to_combine"
COMBINED = ROOT / "combined"

CSV_FIELDS = ["*JournalNo", "*JournalDate", "Memo", "*AccountName",
              "Debits", "Credits", "Description", "Name", "Location", "Class"]
REQUIRED = ["*JournalNo", "*JournalDate", "*AccountName", "Debits", "Credits"]

CENT = Decimal("0.01")


class CombineError(Exception):
    """Raised for anything that must stop the combine. Nothing is written."""


def _norm_header(h: str) -> str:
    return h.strip().lstrip("\ufeff")


def parse_amount(s: str, where: str) -> Decimal:
    s = (s or "").strip().replace(",", "").replace("$", "")
    if not s:
        return Decimal("0")
    neg = s.startswith("(") and s.endswith(")")
    if neg:
        s = s[1:-1]
    try:
        v = Decimal(s)
    except InvalidOperation:
        raise CombineError(f"{where}: can't read amount '{s}'")
    return -v if neg else v


def parse_date(s: str, where: str) -> date:
    """Day-first dates (company file convention): 01-12-2026, 1/12/2026,
    2026-12-01 (ISO) also accepted."""
    s = (s or "").strip()
    m = re.fullmatch(r"(\d{4})-(\d{1,2})-(\d{1,2})", s)
    if m:
        y, mo, d = map(int, m.groups())
    else:
        m = re.fullmatch(r"(\d{1,2})[-/.](\d{1,2})[-/.](\d{4})", s)
        if not m:
            raise CombineError(f"{where}: can't read date '{s}' (expected DD-MM-YYYY)")
        d, mo, y = map(int, m.groups())
    try:
        return date(y, mo, d)
    except ValueError:
        raise CombineError(f"{where}: '{s}' is not a real date (read as day-month-year)")


def journal_sort_key(jn: str):
    m = re.fullmatch(r"([A-Za-z]*)(\d+)", jn)
    return (m.group(1).upper(), int(m.group(2))) if m else (jn, 0)


def read_je_csv(path: Path) -> list[dict]:
    """Read one JE CSV -> list of row dicts with every CSV_FIELDS key."""
    with open(path, newline="", encoding="utf-8-sig") as f:
        reader = csv.reader(f)
        try:
            header = [_norm_header(h) for h in next(reader)]
        except StopIteration:
            raise CombineError(f"{path.name}: file is empty")
        missing = [c for c in REQUIRED if c not in header]
        if missing:
            raise CombineError(f"{path.name}: not a journal import file "
                               f"(missing column(s): {', '.join(missing)})")
        extra = [c for c in header if c and c not in CSV_FIELDS]
        if extra:
            raise CombineError(f"{path.name}: unexpected column(s) {', '.join(extra)}")
        rows = []
        for n, values in enumerate(reader, start=2):
            if not any(v.strip() for v in values):
                continue  # blank line
            rec = {c: "" for c in CSV_FIELDS}
            for c, v in zip(header, values):
                if c:
                    rec[c] = v.strip()
            rec["_where"] = f"{path.name} line {n}"
            rec["_file"] = path.name
            rows.append(rec)
    if not rows:
        raise CombineError(f"{path.name}: has a header but no lines")
    return rows


def combine(paths: list[Path]) -> tuple[list[dict], list[dict]]:
    """Combine JE CSVs. Returns (rows ready to write, one summary dict per journal).
    Raises CombineError on anything unsafe; nothing is written by this function."""
    if not paths:
        raise CombineError("no CSV files given")

    journals: dict[str, dict] = {}   # JournalNo -> {"file", "rows", "date"}
    for path in paths:
        for rec in read_je_csv(path):
            jn = rec["*JournalNo"].strip()
            if not jn:
                raise CombineError(f"{rec['_where']}: blank journal number")
            if not rec["*AccountName"]:
                raise CombineError(f"{rec['_where']}: blank account name")
            dr = parse_amount(rec["Debits"], rec["_where"])
            cr = parse_amount(rec["Credits"], rec["_where"])
            if dr and cr:
                raise CombineError(f"{rec['_where']}: has both a debit and a credit")
            d = parse_date(rec["*JournalDate"], rec["_where"])

            j = journals.setdefault(jn, {"file": path.name, "rows": [], "date": d})
            if j["file"] != path.name:
                raise CombineError(f"journal {jn} is in both {j['file']} and {path.name} - "
                                   f"QuickBooks would merge them into one entry. "
                                   f"Remove the duplicate file and run again.")
            if j["date"] != d:
                raise CombineError(f"journal {jn} has two dates "
                                   f"({j['date']:%d-%m-%Y} and {d:%d-%m-%Y}) in {path.name}")
            rec["_dr"], rec["_cr"] = dr, cr
            j["rows"].append(rec)

    out_rows, summary = [], []
    for jn in sorted(journals, key=journal_sort_key):
        j = journals[jn]
        dr = sum((r["_dr"] for r in j["rows"]), Decimal("0")).quantize(CENT)
        cr = sum((r["_cr"] for r in j["rows"]), Decimal("0")).quantize(CENT)
        if dr != cr:
            raise CombineError(f"journal {jn} ({j['file']}) doesn't balance: "
                               f"debits {dr:,.2f} vs credits {cr:,.2f}")
        for r in j["rows"]:
            row = {c: r[c] for c in CSV_FIELDS}
            row["*JournalDate"] = j["date"].strftime("%d-%m-%Y")
            row["Debits"] = f"{r['_dr']:.2f}" if r["_dr"] else ""
            row["Credits"] = f"{r['_cr']:.2f}" if r["_cr"] else ""
            out_rows.append(row)
        summary.append({"journal": jn, "date": j["date"], "lines": len(j["rows"]),
                        "total": dr, "file": j["file"]})
    return out_rows, summary


def write_combined(rows: list[dict], path: Path):
    """Same file style as silverware_je.write_csv: UTF-8, no BOM, CRLF."""
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=CSV_FIELDS, lineterminator="\r\n")
        w.writeheader()
        w.writerows(rows)
    raw = path.read_bytes()
    assert raw[:3] != b"\xef\xbb\xbf", "BOM present"
    assert b"\r\n" in raw, "CRLF line endings missing"


def default_name(summary: list[dict]) -> str:
    first, last = summary[0]["journal"], summary[-1]["journal"]
    return f"Combined_{first}.csv" if first == last else f"Combined_{first}-{last}.csv"


def collect(args_paths: list[str]) -> tuple[list[Path], bool]:
    """Returns (csv files, came_from_drop_folder)."""
    if args_paths:
        files = []
        for a in args_paths:
            p = Path(a)
            if p.is_dir():
                files += sorted(p.rglob("*.csv"))
            elif p.is_file():
                files.append(p)
            else:
                raise CombineError(f"'{a}' not found")
        return files, False
    TO_COMBINE.mkdir(exist_ok=True)
    return sorted(TO_COMBINE.glob("*.csv")), True


def print_summary(summary, out_path, dry):
    print()
    print(f"{'Journal':<10} {'Date':<12} {'Lines':>5} {'Total':>13}  From file")
    print("-" * 70)
    grand = Decimal("0")
    for s in summary:
        grand += s["total"]
        print(f"{s['journal']:<10} {s['date']:%d %b %Y}  {s['lines']:>5} {s['total']:>13,.2f}  {s['file']}")
    print("-" * 70)
    print(f"{len(summary)} journal(s), {sum(s['lines'] for s in summary)} lines, "
          f"every one balanced. Total debits {grand:,.2f}")
    if dry:
        print("Dry run - nothing written.")
    else:
        print(f"Upload this one file: {out_path}")
        print("In QuickBooks: gear > Import data > Journal entries, and choose the "
              "dd-mm-yyyy date format on the mapping screen.")


def main(argv=None):
    ap = argparse.ArgumentParser(description="Combine many QBO journal CSVs into one import file.")
    ap.add_argument("paths", nargs="*", help="CSV files or folders (default: to_combine/)")
    ap.add_argument("--out", help="output file (default: combined/Combined_<first>-<last>.csv)")
    ap.add_argument("--dry-run", action="store_true", help="check only, write nothing")
    ap.add_argument("--keep", action="store_true",
                    help="leave the source CSVs where they are (don't move them)")
    a = ap.parse_args(argv)

    try:
        files, from_drop = collect(a.paths)
        if not files:
            print("Nothing to do - drop the journal CSVs into the 'to_combine' folder and run again.")
            return 0
        rows, summary = combine(files)
    except CombineError as e:
        print(f"STOP: {e}")
        print("      Nothing was written and no files were moved.")
        return 1

    out_path = Path(a.out) if a.out else COMBINED / default_name(summary)
    if not a.dry_run:
        if out_path.exists():
            print(f"STOP: {out_path} already exists - not overwritten. "
                  f"Move or rename it first, or use --out.")
            return 1
        write_combined(rows, out_path)
        if from_drop and not a.keep:
            src_dir = out_path.parent / f"{out_path.stem}_sources"
            src_dir.mkdir(parents=True, exist_ok=True)
            for f in files:
                f.rename(src_dir / f.name)
    print_summary(summary, out_path, a.dry_run)
    return 0


if __name__ == "__main__":
    sys.exit(main())

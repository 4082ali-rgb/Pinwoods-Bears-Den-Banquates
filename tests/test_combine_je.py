"""Tests for combine_je.py - many JE CSVs into one QBO import file."""
import csv
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import combine_je as cj  # noqa: E402

HEADER = "*JournalNo,*JournalDate,Memo,*AccountName,Debits,Credits,Description,Name,Location,Class\r\n"


def je(path, jn, d, lines):
    body = "".join(f"{jn},{d},Memo,{acct},{dr},{cr},Desc,,,0030-X\r\n" for acct, dr, cr in lines)
    path.write_text(HEADER + body, encoding="utf-8", newline="")
    return path


def test_combines_sorts_and_keeps_every_line(tmp_path):
    a = je(tmp_path / "b.csv", "JJ101", "02-12-2026", [("1007 Cash", "50.00", ""), ("3003 Rev", "", "50.00")])
    b = je(tmp_path / "a.csv", "JJ100", "01/12/2026", [("1007 Cash", "10.10", ""), ("3003 Rev", "", "4.05"),
                                                       ("3006 Rev", "", "6.05")])
    rows, summary = cj.combine([a, b])
    assert [s["journal"] for s in summary] == ["JJ100", "JJ101"]
    assert len(rows) == 5
    assert {r["*JournalDate"] for r in rows if r["*JournalNo"] == "JJ100"} == {"01-12-2026"}


def test_numeric_sort_not_text_sort(tmp_path):
    a = je(tmp_path / "a.csv", "JJ999", "01-12-2026", [("A", "1", ""), ("B", "", "1")])
    b = je(tmp_path / "b.csv", "JJ1000", "02-12-2026", [("A", "1", ""), ("B", "", "1")])
    _, summary = cj.combine([b, a])
    assert [s["journal"] for s in summary] == ["JJ999", "JJ1000"]


def test_same_journal_in_two_files_stops(tmp_path):
    a = je(tmp_path / "a.csv", "JJ1", "01-12-2026", [("A", "1", ""), ("B", "", "1")])
    b = je(tmp_path / "b.csv", "JJ1", "01-12-2026", [("A", "1", ""), ("B", "", "1")])
    with pytest.raises(cj.CombineError, match="both"):
        cj.combine([a, b])


def test_unbalanced_stops(tmp_path):
    a = je(tmp_path / "a.csv", "JJ1", "01-12-2026", [("A", "1.00", ""), ("B", "", "0.99")])
    with pytest.raises(cj.CombineError, match="doesn't balance"):
        cj.combine([a])


def test_not_a_je_file_stops(tmp_path):
    p = tmp_path / "x.csv"
    p.write_text("Date,Amount\r\n01-12-2026,5\r\n", encoding="utf-8")
    with pytest.raises(cj.CombineError, match="not a journal import file"):
        cj.combine([p])


def test_quoted_commas_survive(tmp_path):
    p = tmp_path / "p.csv"
    p.write_text(HEADER + 'JJ5,12/11/2026,"EI, CPP & Federal Tax",2013 EI Payable,10.00,,x,,,0090\r\n'
                 'JJ5,12/11/2026,"EI, CPP & Federal Tax",1004 Bank,,10.00,x,,,0090\r\n', encoding="utf-8")
    rows, _ = cj.combine([p])
    assert rows[0]["Memo"] == "EI, CPP & Federal Tax"


def test_drop_folder_run(tmp_path):
    repo = tmp_path / "repo"
    repo.mkdir()
    shutil.copy(ROOT / "combine_je.py", repo)
    (repo / "to_combine").mkdir()
    je(repo / "to_combine" / "1.csv", "JJ10", "01-12-2026", [("A", "1", ""), ("B", "", "1")])
    je(repo / "to_combine" / "2.csv", "JJ11", "02-12-2026", [("A", "2", ""), ("B", "", "2")])
    r = subprocess.run([sys.executable, "combine_je.py"], cwd=repo, capture_output=True, text=True)
    assert r.returncode == 0, r.stdout + r.stderr
    out = repo / "combined" / "Combined_JJ10-JJ11.csv"
    raw = out.read_bytes()
    assert raw[:3] != b"\xef\xbb\xbf" and b"\r\n" in raw
    assert len(list(csv.DictReader(open(out, newline="")))) == 4
    assert not list((repo / "to_combine").glob("*.csv"))
    assert (repo / "combined" / "Combined_JJ10-JJ11_sources" / "1.csv").exists()


def test_failed_run_moves_nothing(tmp_path):
    repo = tmp_path / "repo"
    repo.mkdir()
    shutil.copy(ROOT / "combine_je.py", repo)
    (repo / "to_combine").mkdir()
    je(repo / "to_combine" / "1.csv", "JJ10", "01-12-2026", [("A", "1", ""), ("B", "", "2")])
    r = subprocess.run([sys.executable, "combine_je.py"], cwd=repo, capture_output=True, text=True)
    assert r.returncode == 1 and "STOP" in r.stdout
    assert (repo / "to_combine" / "1.csv").exists()
    assert not (repo / "combined").exists()

#!/usr/bin/env python3
"""Large run: the answers of the ten queries on the benchmark tables against their answers on the source.

Stage 1 ran every proposed query against the source table otel.otel_logs, before the base snapshot existed and
therefore before the card data rewrite of decision LD3 (runs/large/sql/00_proposal_checks.sql; results in
raw/proposal_checks/q01.txt to q10.txt). The equivalence check stores what the structured query of each pair
returns on the benchmark table (raw/validation/<label>/qNN_structured.json), and has itself shown that the
unstructured query returns the same. This script compares the two results of every query cell by cell, as text.
Equal results say that the cut, the snapshot, the rewrite and the load changed no answer.

No value of a cell is printed: a difference is reported by its position only.

Usage: python3 runs/large/compare_with_source.py [--label full]
Output: runs/large/raw/validation/<label>_against_source.txt; exit code 1 if any query differs
"""
import argparse
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ESCAPES = {"t": "\t", "n": "\n", "\\": "\\", "'": "'", "0": "\0", "r": "\r", "b": "\b", "f": "\f"}


def unescape(text):
    """A value as the TSV format writes it, back to the value."""
    out, i = [], 0
    while i < len(text):
        if text[i] == "\\" and i + 1 < len(text):
            out.append(ESCAPES.get(text[i + 1], "\\" + text[i + 1]))
            i += 2
        else:
            out.append(text[i])
            i += 1
    return "".join(out)


def cell(value):
    """A value of the JSON result, written the way the TSV format writes it."""
    if isinstance(value, list):
        return "[" + ",".join(cell(x) for x in value) + "]"
    if isinstance(value, float):
        return str(int(value)) if value == int(value) else repr(value)
    return str(value)


def source_result(path):
    """The stored result of run_sql_file.py: a block of comment lines, an empty line, then TSV with names."""
    text = open(path).read()
    body = text.split("\n\n", 1)[1] if text.startswith("--") else text
    lines = [line for line in body.split("\n") if line != ""]
    return lines[0].split("\t"), [[unescape(c) for c in line.split("\t")] for line in lines[1:]]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--label", default="full")
    args = ap.parse_args()
    raw = os.path.join(HERE, "raw")
    out, differ = [f"answers on the benchmark tables (validation label {args.label}) against the answers on the source:"], 0
    for n in range(1, 11):
        qid = f"q{n:02d}"
        names, rows = source_result(os.path.join(raw, "proposal_checks", qid + ".txt"))
        res = json.load(open(os.path.join(raw, "validation", args.label, qid + "_structured.json")))
        got_names, got = [m["name"] for m in res["meta"]], [[cell(c) for c in row] for row in res["data"]]
        cells = sum(len(r) for r in rows)
        bad = [(i, j) for i, (a, b) in enumerate(zip(rows, got)) for j, (x, y) in enumerate(zip(a, b)) if x != y]
        same = names == got_names and len(rows) == len(got) and all(len(a) == len(b) for a, b in zip(rows, got)) and not bad
        differ += not same
        where = f"; first difference in row {bad[0][0] + 1}, column {got_names[bad[0][1]]}" if bad else ""
        out.append(f"{qid}: {'equal' if same else 'DIFFER'}: columns {'equal' if names == got_names else 'differ'}, "
                   f"rows {len(rows)} and {len(got)}, cells compared {cells}, cells that differ {len(bad)}{where}")
    out.append(f"RESULT: {'all ten answers are equal' if not differ else str(differ) + ' answers DIFFER'}")
    path = os.path.join(raw, "validation", args.label + "_against_source.txt")
    with open(path, "w") as fh:
        fh.write("\n".join(out) + "\n")
    print("\n".join(out))
    sys.exit(1 if differ else 0)


if __name__ == "__main__":
    main()

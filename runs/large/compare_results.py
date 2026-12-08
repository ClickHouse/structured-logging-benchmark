#!/usr/bin/env python3
"""Compare two result files written by scripts/run_sql_file.py in the Vertical format.

Every field that both results have must be equal; fields that only one of them has are printed and not judged.
Used for the fingerprints of the large run: a table against the table it was derived from.

Usage: compare_results.py <result a> <result b> [--only field1,field2]
Exit code 1 when a shared field differs or no field is shared.
"""
import re
import sys


def parse(path):
    out = {}
    for line in open(path):
        if line.startswith("--"):
            continue
        m = re.match(r"^(\S[^:]*):\s+(.*?)(\s+-- .*)?$", line.rstrip("\n"))
        if m:
            out[m.group(1)] = m.group(2)
    return out


def main():
    args = [a for a in sys.argv[1:] if not a.startswith("--only")]
    only = None
    for i, a in enumerate(sys.argv):
        if a == "--only":
            only = set(sys.argv[i + 1].split(","))
            args = [x for x in args if x != sys.argv[i + 1]]
    a, b = parse(args[0]), parse(args[1])
    shared = [k for k in a if k in b and (only is None or k in only)]
    bad = 0
    for k in shared:
        same = a[k] == b[k]
        bad += 0 if same else 1
        print(f"{'equal ' if same else 'DIFFER'}  {k}: {a[k]}" + ("" if same else f"  |  {b[k]}"))
    for name, d, other in ((args[0], a, b), (args[1], b, a)):
        rest = [k for k in d if k not in other]
        if rest and only is None:
            print(f"only in {name}:")
            for k in rest:
                print(f"        {k}: {d[k]}")
    if not shared:
        sys.exit("no shared field")
    print(f"{len(shared)} shared fields, {bad} differ")
    sys.exit(1 if bad else 0)


if __name__ == "__main__":
    main()

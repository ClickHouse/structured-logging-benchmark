#!/usr/bin/env python3
"""The findings of one benchmark as Markdown: what runs/<dataset>/README.md is generated from.

The report page (index.html) shows results: tables and charts. What the results mean is written here, as
sentences and small tables computed from the same data block that build_report.py assembles from the raw result
files. build_report.py fills runs/<dataset>/report/findings.md, the text of the README with {{placeholders}}, with the
blocks this module computes, and verify_report.py checks that the README in the repository is what the current
result files give. So no result in the sections of findings is typed by hand. The notes on method and limitations
in the same text are written by hand; they quote figures from the methodology record of the dataset.

A sentence is written only where the numbers of the dataset show what it says. Where a condition is not met the
sentence is left out or says the other thing, so the text follows the data when a measurement is repeated.

Numbers are formatted exactly as the page formats them (same rounding, same units), so a figure in a README and
the same figure in a table of the page read the same.
"""
import math
import os
import re
from decimal import Decimal, ROUND_HALF_UP

WORDS = ["zero", "one", "two", "three", "four", "five", "six", "seven", "eight", "nine", "ten", "eleven", "twelve",
         "thirteen", "fourteen", "fifteen", "sixteen"]


# ---------------------------------------------------------------- formats: the page's, to the digit
def fixed(x, digits):
    """A number with a fixed count of decimals, halves rounded away from zero on the exact value (as the page does)."""
    return format(Decimal(x).quantize(Decimal(1).scaleb(-digits), rounding=ROUND_HALF_UP), "f")


def rnd(x):
    return math.floor(x + 0.5)


def num(x):
    """An integer-valued float without its ".0"."""
    return str(int(x)) if isinstance(x, float) and x.is_integer() else str(x)


def fmt_int(n):
    return "n/a" if n is None else f"{rnd(n):,}"


def fmt_ms(ms):
    if ms is None:
        return "n/a"
    if ms < 1000:
        return f"{rnd(ms)} ms"
    if ms < 10000:
        return fixed(ms / 1000, 2) + " s"
    if ms < 100000:
        return fixed(ms / 1000, 1) + " s"
    return f"{rnd(ms / 1000):,} s"


def fmt_bytes(b):
    if b is None:
        return "n/a"
    units, i, v = ["B", "KiB", "MiB", "GiB", "TiB"], 0, b
    while v >= 1024 and i < len(units) - 1:
        v /= 1024
        i += 1
    return (fixed(v, 0) if i == 0 or v >= 100 else fixed(v, 1) if v >= 10 else fixed(v, 2)) + " " + units[i]


def fmt_x(x):
    if x is None or not math.isfinite(x):
        return "n/a"
    return (fixed(x, 0) if x >= 100 else fixed(x, 1) if x >= 10 else fixed(x, 2)) + "×"


def fmt_ratio(x):
    return "n/a" if x is None or not math.isfinite(x) else fixed(x, 3 if x < 0.1 else 2)


def fmt_pct(x):
    return "n/a" if x is None else fixed(x * 100, 1 if abs(x) < 0.1 else 0) + "%"


def geo(values):
    values = [v for v in values if v is not None and v > 0 and math.isfinite(v)]
    return math.exp(sum(math.log(v) for v in values) / len(values)) if values else None


def qn(qid):
    return "Q" + str(int(qid[1:]))


def word(n):
    return WORDS[n] if 0 <= n < len(WORDS) else str(n)


def and_list(items):
    items = [str(i) for i in items]
    return "".join(items) if len(items) < 2 else ", ".join(items[:-1]) + " and " + items[-1]


def q_list(ids):
    return and_list([qn(i) for i in sorted(set(ids))])


def n_threads(n):
    return "an unrecorded number of threads" if n is None else f"{n} thread" + ("" if n == 1 else "s")


def more(a, b):
    """'12% more' or '12% less': a against b."""
    return fmt_pct(a / b - 1) + " more" if a >= b else fmt_pct(1 - a / b) + " less"


def delta(a, b):
    return ("+" if a >= b else "−") + fmt_pct(abs(a / b - 1))


def unique(items):
    out = []
    for i in items:
        if i not in out:
            out.append(i)
    return out


def md(html):
    """The few tags the sentences of a dataset (report/run.json) use, as Markdown."""
    html = re.sub(r"<code[^>]*>(.*?)</code>", r"`\1`", html or "")
    html = re.sub(r"</?strong>", "**", html)
    html = re.sub(r"<a href=\"([^\"]+)\">(.*?)</a>", r"[\2](\1)", html)
    return html.replace("&amp;", "&").replace("&lt;", "<").replace("&gt;", ">").replace("&quot;", '"')


# ---------------------------------------------------------------- access to the data block
class Block:
    """The data block of one dataset, with the handful of derived facts every section needs."""

    def __init__(self, D):
        self.D = D
        self.B = D["baseline"]
        self.a = self.B["aggregate"]
        self.base = self.B["size_gib"]
        self.queries = D["queries"]
        self.NQ = len(self.queries)
        self.RUN = D.get("run") or {}
        self.T = self.RUN.get("texts") or {}
        self.DIST = self.RUN.get("read_path") == "distributed_cache"
        self.REPRO = D.get("context") == "repro"
        self.TL = D.get("thread_limit")
        self.CTL = D.get("control")
        self.NR = D.get("replicas_per_service")
        self.title = {q["id"]: q["title"] for q in self.queries}
        # sizes of the sweep with a valid result for every query, cold and hot
        self.done = [p for p in D["sweep"]["points"] if p["aggregate"]["cold"]["n"] or p["aggregate"]["hot"]["n"]]
        self.full = sorted((p for p in self.done if p["aggregate"]["cold"]["n"] == self.NQ and p["aggregate"]["hot"]["n"] == self.NQ),
                           key=lambda p: -p["size_gib"])
        self.hot_marked = [x for x in (self.TL or {}).get("hot_marked", []) if x["tag"] == self.B["tag"] and x["size_gib"] == self.base]

    def qt(self, qid):
        return f"{qn(qid)} ({self.title[qid]})"

    def grp(self, tag, size, q, rep):
        return self.D["groups"].get("|".join([tag, str(size), q, rep]))

    def vcpu(self, size):
        p = next((p for p in self.D["sweep"]["points"] if p["size_gib"] == size), None)
        return p["vcpu"] if p else size / 4

    def mult(self, row, mode, key):
        u, s = (row.get("unstructured") or {}).get(mode), (row.get("structured") or {}).get(mode)
        if not u or not s or u.get(key) is None or s.get(key) is None:
            return None
        if key == "ms":
            return u["ms"] / max(s["ms"], 1)
        return u[key] / s[key] if s[key] > 0 and u[key] > 0 else None

    def work(self, key):
        return geo([self.mult(r, "hot", key) for r in self.B["rows"]])

    def smallest_ok(self):
        ok = [p for p in self.full if p["aggregate"]["hot"]["meets"] and p["aggregate"]["cold"]["meets"]]
        return min(ok, key=lambda p: p["size_gib"]) if len(self.full) > 1 and ok else None

    def cold_name(self):
        return ("First run after dropping caches (cold)" if self.REPRO else "First run, read from object storage (cold)" if self.DIST
                else "First run after restart (cold)")


# ---------------------------------------------------------------- summary
def ingest_source_diff(D):
    """Largest relative difference, in elapsed time or CPU of the insert, between the main ingestion cases and the same
    cases with the records taken from another source in the same session. None when there were no such controls."""
    I, phrase = D.get("ingest"), {"parquet": "Parquet files", "tables": "tables inside the service"}
    if not I or not I.get("controls"):
        return None
    by, diffs, mem = {c["case"]: c for c in I["cases"]}, [], {}
    for g in I["controls"]:
        for c in g["cases"]:
            m = by.get(c["case"])
            if not m:
                continue
            diffs += [abs(m["duration_ms"] / c["duration_ms"] - 1), abs(m["cpu_ms"] / c["cpu_ms"] - 1)]
            x, name = c["peak_memory_bytes"] / m["peak_memory_bytes"] - 1, phrase.get(g["input"]) or g["label"]
            if name not in mem or abs(x) > abs(mem[name]):
                mem[name] = x
    return {"max": max(diffs), "names": [phrase.get(g["input"]) or g["label"] for g in I["controls"]], "mem": mem} if diffs else None


def headline(K):
    """The four headline figures, as the tiles at the top of the page give them."""
    a, NQ = K.a, K.NQ
    side = lambda x: "faster" if x >= 1 else "slower"
    big = lambda x: fmt_x(x if x >= 1 else 1 / x)
    rows = [("Repeated queries (hot)", big(a["hot"]["geo_mean"]),
             f"structured {side(a['hot']['geo_mean'])}: geometric mean over {a['hot']['n']} of {NQ} queries, range {fmt_x(a['hot']['min'])} to {fmt_x(a['hot']['max'])}"
             + (f"; {len(K.hot_marked)} hot value{'' if len(K.hot_marked) == 1 else 's'} marked for fewer threads, see the finding on threads" if K.hot_marked else "")),
            (K.cold_name(), big(a["cold"]["geo_mean"]),
             f"structured {side(a['cold']['geo_mean'])}: geometric mean over {a['cold']['n']} of {NQ}, range {fmt_x(a['cold']['min'])} to {fmt_x(a['cold']['max'])}"),
            ("Data read per query (hot)", fmt_x(K.work("cbytes")), "less compressed data read by the structured queries: geometric mean over the queries")]
    small = K.smallest_ok()
    if small and not K.REPRO:
        rows.append(("Smallest structured service that kept up", f"{small['size_gib']} GiB",
                     f"per replica ({num(small['vcpu'])} vCPU), against {K.base} GiB for unstructured: {fmt_pct(1 - small['size_gib'] / K.base)} less memory and CPU. "
                     f"Ratio {fmt_ratio(small['aggregate']['cold']['geo_mean'])} cold, {fmt_ratio(small['aggregate']['hot']['geo_mean'])} hot (limit {fixed(K.D['threshold'], 2)})"))
    return rows


def summary_items(K):
    D, B, a, NQ, base, T = K.D, K.B, K.a, K.NQ, K.base, K.T
    items = []
    all_or = lambda n: "All " + word(NQ) if n == NQ else f"These {n}"
    rows = [r for r in B["rows"] if r["mult"].get("hot") is not None]
    best, worst = max(rows, key=lambda r: r["mult"]["hot"]), min(rows, key=lambda r: r["mult"]["hot"])
    items.append(f"**Hot:** the structured query was faster on {a['hot']['structured_faster']} of {a['hot']['n']} queries. "
                 f"Largest gain {fmt_x(best['mult']['hot'])} on {K.qt(best['id'])}; smallest {fmt_x(worst['mult']['hot'])} on {K.qt(worst['id'])}. "
                 f"{all_or(a['hot']['n'])} together took {fmt_ms(a['hot']['sum_unstructured_ms'])} unstructured and {fmt_ms(a['hot']['sum_structured_ms'])} structured.")
    hm = K.hot_marked
    if hm:
        names = and_list([f"{rep} {q_list(q)}" for rep in ("unstructured", "structured")
                          for q in [[x["query"] for x in hm if x["representation"] == rep]] if q])
        n = [y["threads"] for x in hm for y in x["runs"]]
        lo, hi = min(n), max(n)
        C = K.CTL
        items.append(f"**Threads:** in the groups of {names}, repeated runs got {n_threads(lo) if lo == hi else f'{lo} to {n_threads(hi)}'} "
                     f"on a replica with {and_list(unique(x['vcpu'] for x in hm))} vCPU, fewer than the same queries got in other runs, "
                     f"so {'that hot value is' if len(hm) == 1 else 'those ' + word(len(hm)) + ' hot values are'} marked in the tables."
                     + (" " + md(T["threads_summary"]) if T.get("threads_summary") else "") + " "
                     + (f"Hot geometric mean over {C['hot']['n']} of {NQ} queries as measured: {fmt_x(C['hot']['measured'])}; with the values of the control session "
                        f"in place of the baseline's for {q_list(C['hot']['queries']) or 'no query'}: {fmt_x(C['hot']['substituted'])}." if C
                        else f"Hot geometric mean as measured: {fmt_x(a['hot']['geo_mean'])}. A control session with the thread limit switched off has not been measured yet."))
    crow = [r for r in B["rows"] if r["mult"].get("cold") is not None]
    if crow:
        cb, cw = max(crow, key=lambda r: r["mult"]["cold"]), min(crow, key=lambda r: r["mult"]["cold"])
        slower = [f"{qn(r['id'])} ({fmt_x(r['mult']['cold'])})" for r in crow if r["mult"]["cold"] < 1]
        items.append(f"**Cold:** structured was faster on {a['cold']['structured_faster']} of {a['cold']['n']}. "
                     f"Largest gain {fmt_x(cb['mult']['cold'])} on {K.qt(cb['id'])}; smallest {fmt_x(cw['mult']['cold'])} on {K.qt(cw['id'])}."
                     + (f" Structured was **slower** on {', '.join(slower)}." if slower else "")
                     + f" {all_or(a['cold']['n'])} together: {fmt_ms(a['cold']['sum_unstructured_ms'])} unstructured, {fmt_ms(a['cold']['sum_structured_ms'])} structured.")
    # Distributed read path: run 2 of every group, the first run on the service's own path with an empty page cache.
    ar = a.get("regional")
    if K.DIST and ar and ar["n"]:
        rr = [r for r in B["rows"] if r["mult"].get("regional") is not None]
        total = lambda k: sum((r["structured"]["regional"].get(k) or 0) + (r["unstructured"]["regional"].get(k) or 0) for r in rr)
        got, had, fetched = total("cs"), total("cs_had"), total("cs_s3")
        items.append("**First run through the regional cache:** run 2 of every group is the first on the service's own read path, with nothing of the query "
                     "in the replica's page cache, so its data comes from the cache servers of the region. "
                     f"Structured was faster on {ar['structured_faster']} of {ar['n']} (geometric mean {fmt_x(ar['geo_mean'])}, range {fmt_x(ar['min'])} to {fmt_x(ar['max'])}). "
                     f"{all_or(ar['n'])} together: {fmt_ms(ar['sum_unstructured_ms'])} unstructured, {fmt_ms(ar['sum_structured_ms'])} structured"
                     + (f", against {fmt_ms(a['cold']['sum_unstructured_ms'])} and {fmt_ms(a['cold']['sum_structured_ms'])} for the same queries read from object storage "
                        "by the replica itself (cold)" if a["cold"]["n"] == ar["n"] else "") + ". "
                     f"These runs received {fmt_bytes(got)} from the cache servers. For them the cache servers read {fmt_bytes(had)} out of their own cache and "
                     f"fetched {fmt_bytes(fetched)} from object storage at that moment"
                     + ("; the two add up to more than was received, because the cache servers fetch more than was asked for" if had + fetched > got else "")
                     + ". What they hold is outside the control of the benchmark.")
    FS = D.get("first_session")
    fsm = ((FS or {}).get("geo_mean_multiplier") or {}).get("restart only")
    if fsm and fsm.get("cold") and fsm.get("hot") and a["cold"]["n"] == NQ:
        w = FS.get("work_totals") or {}
        items.append(f"**Measured twice:** an earlier complete session with restarts only, before the caches were also emptied explicitly, gave {fmt_x(fsm['cold']['value'])} cold "
                     f"and {fmt_x(fsm['hot']['value'])} hot (this session: {fmt_x(a['cold']['geo_mean'])} and {fmt_x(a['hot']['geo_mean'])})."
                     + (f" The first runs of both sessions fetched the same files ({fmt_int(w['restart_only']['first_gets'])} and {fmt_int(w['restart_and_clear']['first_gets'])} "
                        "requests to object storage). " if w.get("restart_only") and w.get("restart_and_clear") else " ")
                     + "Hot results are stable; a single cold time can move by tens of percent with object-storage latency.")
    pts = K.full
    ok = [p for p in pts if p["aggregate"]["hot"]["meets"] and p["aggregate"]["cold"]["meets"]]
    above = lambda x: x is not None and x > 1
    if not K.REPRO and len(pts) > 1 and ok:
        small = min(ok, key=lambda p: p["size_gib"])
        slow_at = lambda q, p: above(p["per_query"][q["id"]]["cold"]["ratio"]) or above(p["per_query"][q["id"]]["hot"]["ratio"])
        regs = [q for q in K.queries if any(slow_at(q, p) for p in pts)]
        regq = [qn(q["id"]) for q in regs]
        reg_all = all(slow_at(q, p) for q in regs for p in pts) and any(p["size_gib"] == base for p in pts)
        items.append(f"**Smaller service:** with the unstructured table left on {base} GiB per replica, the structured table on {small['size_gib']} GiB "
                     f"({num(small['vcpu'])} vCPU) per replica took {fmt_ratio(small['aggregate']['cold']['geo_mean'])} times the unstructured time cold and "
                     f"{fmt_ratio(small['aggregate']['hot']['geo_mean'])} times hot (geometric means over the {word(NQ)} queries; the limit for \"equivalent\" is {fixed(D['threshold'], 2)}). "
                     + (("Every size tested met the limit, so the crossover (the size at which the structured service stops keeping up) was not reached"
                         + (f"; {small['size_gib']} GiB is the smallest size the service accepts. " if D.get("min_replica_gib") and small["size_gib"] <= D["min_replica_gib"] else ". "))
                        if len(ok) == len(pts) else "Smaller sizes did not meet the limit. ")
                     + ((f"{', '.join(regq)} {'were' if len(regq) > 1 else 'was'} slower than the unstructured baseline "
                         + (f"at every size, the {base} GiB one included." if reg_all else "at one size or more.")) if regq else ""))
    elif not K.REPRO and len(K.done) > 1:
        items.append("**Smaller service:** " + (f"the resource sweep gives no verdict, because fewer than two sizes have a valid result for all {word(NQ)} queries, cold and hot. "
                                                "The section on resource savings shows what was measured." if len(pts) < 2
                                                else f"no tested size of the structured service met the limit of {fixed(D['threshold'], 2)} for both cold and hot, so no reduction is claimed."))
    I = D.get("ingest")
    if not K.REPRO and I:
        ic = {c["case"]: c for c in I["cases"]}
        u, s, sp, un, sn = (ic.get(k) for k in ("unstructured", "structured", "structured_parse", "unstructured_noindex", "structured_noindex"))
        if u and s:
            text = (f"**Ingestion:** inserting the same records, already parsed, into the structured table used {more(s['cpu_ms'], u['cpu_ms'])} CPU than into the unstructured one "
                    f"({fmt_ms(s['cpu_ms'])} against {fmt_ms(u['cpu_ms'])}) and "
                    f"{'the same' if abs(s['peak_memory_bytes'] / u['peak_memory_bytes'] - 1) < 0.02 else more(s['peak_memory_bytes'], u['peak_memory_bytes'])} peak memory "
                    f"({s['peak_memory_bytes'] / 2**30:.3f} GiB against {u['peak_memory_bytes'] / 2**30:.3f} GiB). "
                    f"The merges that follow cost {'more' if s['merge_cpu_ms'] >= u['merge_cpu_ms'] else 'less'} for the structured table: insert and merges together used "
                    f"{more(s['cpu_ms'] + s['merge_cpu_ms'], u['cpu_ms'] + u['merge_cpu_ms'])} CPU. ")
            # where the structured insert is clearly the cheaper one and the cases without indexes show the opposite order, say why
            if un and sn and s["cpu_ms"] < 0.9 * u["cpu_ms"] and sn["cpu_ms"] > un["cpu_ms"]:
                text += ("The structured insert is the cheaper one because the unstructured table has to build a text index on the whole line: without indexes it needed "
                         f"{fixed(sn['cpu_ms'] / un['cpu_ms'], 1)} times the CPU of the unstructured insert. ")
            if sp:
                text += f"If ClickHouse does the parsing during the insert, the insert needs {fixed(sp['cpu_ms'] / u['cpu_ms'], 1)} times the CPU of storing the line as it arrives."
            if I.get("input") == "native":
                text += " The records were read from Native files compressed with zstd, the format in which a client such as a log collector sends them."
                d = ingest_source_diff(D)
                if d:
                    big = [(n, x) for n, x in d["mem"].items() if abs(x) >= 0.1]
                    text += (f" With the same records read from {' or '.join(d['names'])} instead, elapsed time and CPU of the insert differed by at most {fmt_pct(d['max'])}"
                             + (", but peak memory did not stay the same: up to " + ", ".join(f"{fmt_pct(abs(x))} {'higher' if x > 0 else 'lower'} from {n}" for n, x in big) if big else "") + ".")
            items.append(text)
    hs = [f"{qn(r['id'])} ({fmt_x(r['mult']['hot'])})" for r in rows if r["mult"]["hot"] < 1]
    if hs:
        items.append(f"**Hot regressions:** structured was slower on {', '.join(hs)}.")
    gb, gm, gc = K.work("cbytes"), K.work("mem"), K.work("cpu_ms")
    items.append(f"**Work done per query (hot, geometric means):** the unstructured queries read {fmt_x(gb)} the compressed bytes"
                 + (f", used {fmt_x(gc)} the CPU time" if gc else "") + f" and {fmt_x(gm)} the peak memory of the structured ones."
                 + ("" if gc else " This server does not report CPU time per query."))
    got = lambda g: g.get("result_hash") or g.get("results_differ")
    pairs = [r for r in B["rows"] if r.get("structured") and r.get("unstructured")]
    compared = [r for r in pairs if got(r["structured"]) and got(r["unstructured"])]
    diff, nores = [qn(r["id"]) for r in compared if not r.get("same_result")], [qn(r["id"]) for r in pairs if r not in compared]
    items.append((f"**Results differ** between the two representations for {', '.join(diff)}: see the query details." if diff
                  else f"**Same answers:** for every query{' that returned a result from both representations' if nores else ''}, every run of both representations "
                       "returned the identical result set (compared by hash).")
                 + (f" {', '.join(nores)} returned no result from one representation, so there is nothing to compare." if nores else ""))
    bad, executions = [], 0
    for r in B["rows"]:
        for rep in ("structured", "unstructured"):
            g = r.get(rep)
            if not g:
                bad.append(f"{qn(r['id'])} {rep}: not run")
                continue
            executions += len(g["runs"])
            for x in g["runs"]:
                if x["status"] != "ok":
                    bad.append(f"{qn(r['id'])} {rep} run {x['run']}: {status_text(x['status'])}")
    items.append(f"**Errors, timeouts, invalid runs:** {'; '.join(bad)}. These are excluded from the aggregates above and shown in the tables." if bad
                 else f"**Errors and timeouts:** none. All {executions} baseline executions completed.")
    return items


def status_text(s):
    return {"timeout": "timeout", "error": "error", "invalid": "invalid run", "missing": "not run"}.get(s, s)


# ---------------------------------------------------------------- resource sweep
def crossover(K):
    """Where the limit was met and where not, judged separately for cold and hot."""
    D, NQ, done = K.D, K.NQ, K.done
    out = []
    for m in ("cold", "hot"):
        lab = f"**{'Cold' if m == 'cold' else 'Hot'}:** "
        fm = sorted((p for p in done if p["aggregate"][m]["n"] == NQ), key=lambda p: -p["size_gib"])
        gap = len(done) - len(fm)
        if not fm:
            out.append(lab + f"no size has a valid result for all {word(NQ)} queries, so none is judged.")
            continue
        ok, bad = [p for p in fm if p["aggregate"][m]["meets"]], [p for p in fm if not p["aggregate"][m]["meets"]]
        rest = (f" {gap} of the {len(done)} sizes {'lack' if gap > 1 else 'lacks'} a valid result for at least one query and {'are' if gap > 1 else 'is'} not judged." if gap else "")
        if not bad:
            sm = ok[-1]
            last = sm["size_gib"] == min(p["size_gib"] for p in done)
            out.append(lab + f"every {'size judged' if gap else 'tested size'} met the limit, down to {sm['size_gib']} GiB and {num(sm['vcpu'])} vCPU per replica "
                       f"(ratio {fmt_ratio(sm['aggregate'][m]['geo_mean'])}). "
                       + ((f"The crossover was **not reached**: it lies below {sm['size_gib']} GiB per replica, the smallest size tested"
                           + (" and the smallest this service accepts, so it cannot be located by shrinking the service further."
                              if D.get("min_replica_gib") and sm["size_gib"] <= D["min_replica_gib"] else ".")) if last
                          else "The crossover was **not reached** among the sizes judged.") + rest)
            continue
        first_bad = bad[0]
        above = [p for p in ok if p["size_gib"] > first_bad["size_gib"]]
        last_ok = above[-1] if above else None
        tested = "judged" if gap else "tested"
        if last_ok:
            text = (f"met at {last_ok['size_gib']} GiB (ratio {fmt_ratio(last_ok['aggregate'][m]['geo_mean'])}), not met at {first_bad['size_gib']} GiB "
                    f"(ratio {fmt_ratio(first_bad['aggregate'][m]['geo_mean'])}). The crossover lies between {first_bad['size_gib']} and {last_ok['size_gib']} GiB per replica; "
                    f"sizes in between were not {tested}.")
        elif ok:
            text = (f"not met at {first_bad['size_gib']} GiB (ratio {fmt_ratio(first_bad['aggregate'][m]['geo_mean'])}), although met at "
                    f"{', '.join(str(p['size_gib']) for p in ok)} GiB. The verdicts do not follow the size, so no crossover is stated.")
        else:
            text = f"not met at any {'size judged' if gap else 'tested size'}."
        out.append(lab + text + rest)
    return out


def sweep_items(K):
    """What limits the smaller sizes. The numbers are computed; the sentences that say what they mean for this run come
    from the dataset (texts in report/run.json), or are absent."""
    D, T, base, full = K.D, K.T, K.base, K.full
    b0 = next((p for p in full if p["size_gib"] == base), None)
    sm0 = full[-1] if full else None
    if not b0 or not sm0 or sm0 is b0:
        return []
    notes = []
    slow = [{"id": q["id"], "hot": sm0["per_query"][q["id"]]["hot"]["vs_structured_base"]} for q in K.queries]
    scal, flat = [x for x in slow if x["hot"] >= 1.5], [x for x in slow if x["hot"] < 1.5]
    span = lambda xs: (fmt_x(min(xs)) + (" to " + fmt_x(max(xs)) if len(xs) > 1 else "")) if xs else ""
    notes.append(f"**{T.get('sweep_sizes_title') or 'What the smaller sizes change.'}** At {sm0['size_gib']} GiB a replica has {num(sm0['vcpu'])} vCPU instead of {num(b0['vcpu'])}. "
                 + (f"The repeated runs of {', '.join(qn(x['id']) for x in scal)} took {span([x['hot'] for x in scal])} as long as on the {base} GiB structured service"
                    f"{md(T.get('sweep_scaling_reason')) or '.'} " if scal else "")
                 + (f"{', '.join(qn(x['id']) for x in flat)} {md(T.get('sweep_flat_reason'))}stayed within {fmt_x(max(x['hot'] for x in flat))} of their time at {base} GiB." if flat else ""))
    mems = [p["per_query"][q["id"]][m].get("mem") or 0 for p in full for q in K.queries for m in ("cold", "hot")]
    notes.append(f"**{T.get('sweep_memory_title') or 'Peak memory of the queries.'}** The highest peak memory of any structured query at any size was {fmt_bytes(max(mems))}, "
                 f"against {sm0['size_gib']} GiB on the smallest replica. On ClickHouse Cloud memory and vCPU are sold together ({num(b0['vcpu'] / (base / 4))} vCPU per 4 GiB here)"
                 f"{md(T.get('sweep_memory_conclusion')) or '.'}")
    above = lambda x: x is not None and x > 1
    slow_at = lambda q, p: above(p["per_query"][q["id"]]["cold"]["ratio"]) or above(p["per_query"][q["id"]]["hot"]["ratio"])
    reg = [q for q in K.queries if any(slow_at(q, p) for p in full)]
    every = [q for q in reg if all(slow_at(q, p) for p in full)]
    rr = lambda xs: fmt_ratio(min(xs)) + " to " + fmt_ratio(max(xs))
    if reg:
        always = len(every) == len(reg)
        notes.append(f"**Slower than the unstructured baseline{' at every size' if always else ' at some size'}:** "
                     + "; ".join(f"{K.qt(q['id'])}, cold ratio {rr([p['per_query'][q['id']]['cold']['ratio'] for p in full])} and "
                                 f"hot ratio {rr([p['per_query'][q['id']]['hot']['ratio'] for p in full])} across the sizes" for q in reg)
                     + f". The geometric mean hides this: a workload made mostly of {'these queries' if len(reg) > 1 else 'this query'} would not be served better by the "
                       f"structured table {'at any size' if always else 'at those sizes'}.")
    notes.append(f"**Cold runs have one sample per query and size**{md(T.get('sweep_cold_noise')) or '.'} Read the cold column as a trend across sizes, not query by query.")
    if K.DIST:
        # the page cache is memory of the replica and shrinks with it: what the repeated runs still had to receive from the cache servers
        per = []
        for p in full:
            cs = cb = 0
            for q in K.queries:
                x = (K.grp(p["tag"], p["size_gib"], q["id"], "structured") or {}).get("hot")
                if x:
                    cs, cb = cs + (x.get("cs") or 0), cb + (x.get("cbytes") or 0)
            per.append({"size": p["size_gib"], "cb": fmt_bytes(cb), "cs": cs, "csf": fmt_bytes(cs)})
        if len(per) > 1 and all(x["cb"] == per[0]["cb"] and x["csf"] == per[0]["csf"] for x in per):
            body = (f"At every size ({', '.join(str(x['size']) for x in per)} GiB) the hot structured runs of the {len(K.queries)} queries together read {per[0]['cb']} of compressed data "
                    f"and received {per[0]['csf'] if per[0]['cs'] else 'nothing'} from the cache servers")
        else:
            body = ". ".join(f"At {x['size']} GiB the hot structured runs read {x['cb']} of compressed data and received {x['csf'] if x['cs'] else 'nothing'} from the cache servers" for x in per)
        notes.append("**The page cache at each size.** On this service a repeated query finds its data in the replica's memory only as far as the page cache holds it; "
                     "the rest comes from the cache servers again. " + body + ".")
    return notes


# ---------------------------------------------------------------- ingestion
def ingest_items(K):
    D, T, I, base = K.D, K.T, K.D.get("ingest"), K.base
    if not I:
        return []
    cases = I["cases"]
    by = {c["case"]: c for c in cases}
    from_files = I.get("input") == "native"
    u, s, sp, un, sn = (by.get(k) for k in ("unstructured", "structured", "structured_parse", "unstructured_noindex", "structured_noindex"))
    near = lambda a, b: abs(a / b - 1) < 0.1
    items = []
    if u and s:
        d = max(abs(s["cpu_ms"] / u["cpu_ms"] - 1), abs(s["peak_memory_bytes"] / u["peak_memory_bytes"] - 1), abs(s["duration_ms"] / u["duration_ms"] - 1))
        items.append("**Records that arrive already parsed:** " + ("no appreciable difference at insert. " if d < 0.05 else "a small difference at insert. " if d < 0.1 else "")
                     + f"The structured insert used {more(s['cpu_ms'], u['cpu_ms'])} CPU ({fmt_ms(s['cpu_ms'])} against {fmt_ms(u['cpu_ms'])}), took {more(s['duration_ms'], u['duration_ms'])} time "
                       f"({fmt_ms(s['duration_ms'])} against {fmt_ms(u['duration_ms'])}) and peaked at {fmt_bytes(s['peak_memory_bytes'])} of memory against {fmt_bytes(u['peak_memory_bytes'])}.")
    if u and sp:
        items.append(f"**Parsing done by ClickHouse at insert time:** {fixed(sp['cpu_ms'] / u['cpu_ms'], 1)} times the CPU of inserting the unparsed line "
                     f"({fmt_ms(sp['cpu_ms'])} against {fmt_ms(u['cpu_ms'])}) and {more(sp['duration_ms'], u['duration_ms'])} time. Extracting the fields with one regular expression accounts for it: "
                     f"producing the input costs {fmt_ms(sp['read_only_cpu_ms'])} of CPU instead of {fmt_ms(u['read_only_cpu_ms'])}, "
                     f"{fixed((sp['read_only_cpu_ms'] - u['read_only_cpu_ms']) / 1000 / (sp['rows'] / 1e6), 1)} CPU seconds per million rows. "
                     + (f"Peak memory is not higher ({fmt_bytes(sp['peak_memory_bytes'])}). " if sp["peak_memory_bytes"] <= 1.02 * u["peak_memory_bytes"]
                        else f"Peak memory is higher: {fmt_bytes(sp['peak_memory_bytes'])} against {fmt_bytes(u['peak_memory_bytes'])}. ")
                     + "When a collector parses the records before they reach ClickHouse, this cost is paid there instead; it was not measured.")
    if u and un and s and sn:
        no_index = (f"Without any index (one run each) the structured insert needs {fixed(sn['cpu_ms'] / un['cpu_ms'], 1)} times the CPU of the unstructured one "
                    f"({fmt_ms(sn['cpu_ms'])} against {fmt_ms(un['cpu_ms'])}) and {fixed(sn['duration_ms'] / un['duration_ms'], 1)} times the time")
        share = (f"Indexes account for {fmt_pct(1 - un['cpu_ms'] / u['cpu_ms'])} of the unstructured insert's CPU and {fmt_pct(1 - sn['cpu_ms'] / s['cpu_ms'])} of the structured insert's.")
        # "Two effects cancel" is said only where the numbers show it: the totals are close, the structured insert costs more
        # without indexes, and the text index costs more on the unstructured table. Otherwise the figures stand alone.
        st = (D.get("compression") or {}).get("tables", {}).get("bench.logs_structured")
        nc = len([c for c in st["columns"] if not c.get("system_column")]) if st else 0
        nk = len(st["sorting_key"].split(",")) if st and st.get("sorting_key") else 0
        design = f"{word(nc)} columns, a {word(nk)}-column sort key and stronger codecs" if nc and nk else "typed columns, a sort key and stronger codecs"
        if near(s["cpu_ms"], u["cpu_ms"]) and sn["cpu_ms"] > un["cpu_ms"] and u["index_ms"] > s["index_ms"]:
            items.append(f"**Two opposite effects cancel.** {no_index}: {design} against one string column in arrival order. "
                         f"The text index costs more on the unstructured table ({fmt_ms(u['index_ms'])} of thread time against {fmt_ms(s['index_ms'])}): there it covers the whole line "
                         f"in time order, on the structured table the message only, in rows sorted by service and severity. {share} "
                         "That the two totals end up this close is particular to these two table designs.")
        else:
            turns = s["cpu_ms"] < u["cpu_ms"] and sn["cpu_ms"] > un["cpu_ms"] and u["index_ms"] > s["index_ms"]
            items.append(f"**Without the indexes{' the order is the other way round' if turns else ''}.** {no_index}. Building the indexes took {fmt_ms(u['index_ms'])} of thread time "
                         f"on the unstructured table, whose text index covers the whole line, and {fmt_ms(s['index_ms'])} on the structured one, whose text index covers the message only. {share}"
                         + (" The structured insert is the cheaper one here because the unstructured table has to index the whole line." if turns else ""))
    if u and s:
        sm = [r["merge_cpu_ms"] for r in s["reps"] + (sp["reps"] if sp else [])]
        um = [r["merge_cpu_ms"] for r in u["reps"]]
        peak = max(max(r["merge_peak_memory_bytes"] for r in c["reps"]) for c in cases)
        items.append(f"**{'Merges afterwards cost more for the structured table.' if min(sm) > max(um) else 'Merges afterwards.'}** Merging to one part took "
                     f"{and_list([fmt_ms(x) for x in um])} of CPU for the unstructured table and between {fmt_ms(min(sm))} and {fmt_ms(max(sm))} for the structured table over {len(sm)} runs"
                     + (" (the parsed case builds the same table)" if sp else "")
                     + f". Insert and merges together: {fmt_ms(u['cpu_ms'] + u['merge_cpu_ms'])} unstructured, {fmt_ms(s['cpu_ms'] + s['merge_cpu_ms'])} structured "
                       f"({more(s['cpu_ms'] + s['merge_cpu_ms'], u['cpu_ms'] + u['merge_cpu_ms'])})"
                     + (f", {fmt_ms(sp['cpu_ms'] + sp['merge_cpu_ms'])} with parsing in ClickHouse ({more(sp['cpu_ms'] + sp['merge_cpu_ms'], u['cpu_ms'] + u['merge_cpu_ms'])})" if sp else "")
                     + f". No merge needed more than {fmt_bytes(peak)} of memory.")
    pm = [c["peak_memory_bytes"] for c in cases]
    rm = [c["peak_replica_memory_bytes"] for c in cases if c.get("peak_replica_memory_bytes") is not None]
    pq_mem = any(g["input"] == "parquet" and any(by.get(c["case"]) and c["peak_memory_bytes"] / by[c["case"]]["peak_memory_bytes"] - 1 >= 0.1 for c in g["cases"])
                 for g in I.get("controls") or [])
    items.append(("**" + (f"Memory follows the insert settings{' and the format of the input' if pq_mem else ''}, not the representation." if max(pm) < 1.25 * min(pm)
                          else "Peak memory of the insert.") + "** "
                  + f"Peak memory of the insert was between {fmt_bytes(min(pm))} and {fmt_bytes(max(pm))} in all {len(cases)} cases"
                  + (" with the Native files (it was higher with Parquet files, see below)" if pq_mem else ""))
                 + (f", and the inserting replica's tracked memory peaked between {fmt_bytes(min(rm))} and {fmt_bytes(max(rm))} of its {I['replica_mem_gib']} GiB.{md(T.get('ingest_replica_memory'))}"
                    if rm else "."))
    # Threads, for a measurement that records what each statement got: two inserts are comparable only when they wrote
    # with the same number of threads.
    tr = [r for c in cases for r in c["reps"] if r.get("threads_insert") is not None and r.get("threads_read_only") is not None]
    if tr:
        got = [x for r in tr for x in (r["threads_insert"], r["threads_read_only"])]
        lo, hi = min(got), max(got)
        sinks = sorted(set(r["insert_sinks"] for r in tr))
        items.append("**Threads.** " + (f"Both statements of each of the {len(tr)} runs got {lo} threads" if lo == hi else f"The statements of the {len(tr)} runs got {lo} to {hi} threads")
                     + (f", and every insert wrote its parts with {sinks[0]} insert threads" if len(sinks) == 1 else f"; the inserts wrote their parts with {sinks[0]} to {sinks[-1]} insert threads")
                     + f". {md(T.get('ingest_threads'))}")
    if u and s and near(s["cpu_ms"], u["cpu_ms"]) and any(p["size_gib"] < base and p["aggregate"]["cold"]["meets"] and p["aggregate"]["hot"]["meets"] for p in D["sweep"]["points"]):
        items.append("**Consequence for the resource savings above:** the structured table answers the queries on less compute, but ingestion does not get cheaper with structure. "
                     "Where a service is sized by its ingestion load, structuring the data does not make it smaller.")
    elif T.get("ingest_consequence"):
        items.append(f"**Consequence for the resource savings above:** {md(T['ingest_consequence'])}")
    items.append(f"One replica, one insert stream of large blocks, the whole dataset at once {'from files' if from_files else 'from a table in the same service'}: "
                 "this compares the representations under identical conditions. It is not a sizing of a production ingestion pipeline, where many small inserts arrive "
                 "from collectors while queries run.")
    # without another source to compare with, the note on the network goes into this list, before its last item
    if from_files and not ingest_sources(K):
        n = network_item(K, None)
        if n:
            items.insert(len(items) - 1, n)
    return items


def network_item(K, tables):
    """What the download of the files contributes. tables(case) gives the same case with the records read from tables
    inside the service, where a control measured that; without such a control the item says nothing about tables."""
    I, T = K.D["ingest"], K.T
    by = {c["case"]: c for c in I["cases"]}
    net = [k for k in ("unstructured", "structured") if by.get(k) and by[k].get("downloaded_bytes") and by[k].get("read_only_duration_ms")]
    if not net:
        return None
    with_tables = bool(tables) and any(tables(k) for k in net)
    parts = []
    for k in net:
        c = by[k]
        alone, need = c["downloaded_bytes"] / (c["read_only_duration_ms"] / 1000), c["downloaded_bytes"] / (c["duration_ms"] / 1000)
        parts.append(f"Read alone, the {fmt_bytes(c['downloaded_bytes'])} of the {c['short'].lower()} files were downloaded, decompressed and decoded in "
                     f"{fmt_ms(c['read_only_duration_ms'])} ({fmt_bytes(alone)} per second); the insert takes them in at {fmt_bytes(need)} per second")
    if all(by[k]["read_only_duration_ms"] < 0.2 * by[k]["duration_ms"] for k in net):
        tail = ("The download is therefore not what limits the insert: the elapsed time is set by the work on the replica (indexes, sorting, compression)"
                + (", and it is within 5% of the elapsed time with the tables, which need no download. "
                   if tables and all(tables(k) and abs(by[k]["duration_ms"] / tables(k)["duration_ms"] - 1) < 0.05 for k in net) else ". "))
    else:
        tail = "Producing the input alone takes a visible part of the insert's elapsed time, so the download may limit the insert. "
    return (f"**What the network contributes.** {md(T.get('ingest_network'))}" + ". ".join(parts) + ". " + tail
            + ("In CPU, the transfer and the decoding together are the difference in \"input alone\" between the files and the tables above." if with_tables else ""))


def ingest_sources(K):
    """Per case, the same insert with the records taken from each source that was measured: this measurement, the
    controls of the same session (the file control first), and version 1. Only cases with more than one source."""
    I, V1 = K.D.get("ingest"), K.D.get("ingest_v1")
    if not I or I.get("input") != "native":
        return []
    by = {c["case"]: c for c in I["cases"]}
    ctl = sorted(I.get("controls") or [], key=lambda g: g["input"] == "tables")
    out = []
    for c in I["cases"]:
        k = c["case"]
        rows = [{"input": I["input"], "name": I.get("input_label") or "This measurement", "tag": "this version", "c": by[k]}]
        for g in ctl:
            x = next((x for x in g["cases"] if x["case"] == k), None)
            if x:
                rows.append({"input": g["input"], "name": g["label"], "tag": "control, same session", "c": x})
        c1 = next((x for x in V1["cases"] if x["case"] == k), None) if V1 else None
        if c1:
            rows.append({"input": "v1", "name": "Tables in the service", "tag": "version 1, earlier session", "c": c1})
        if len(rows) > 1:
            out.append({"k": k, "rows": rows})
    return out


def ingest_source_items(K):
    """Does the source of the records change the result? Native against Parquet, files against tables, this version
    against version 1, and what the network contributes."""
    D, I, V1 = K.D, K.D.get("ingest"), K.D.get("ingest_v1")
    cmp = ingest_sources(K)
    if not cmp:
        return []
    cases = I["cases"]
    by = {c["case"]: c for c in cases}
    u, s = by.get("unstructured"), by.get("structured")
    F = (I.get("files") or {}).get("native")

    def get(k, source):
        x = next((y for y in cmp if y["k"] == k), None)
        r = next((z for z in x["rows"] if z["input"] == source), None) if x else None
        return r["c"] if r else None

    main2 = [k for k in ("unstructured", "structured") if by.get(k)]

    def against(source, what=None):
        out = []
        for k in main2:
            b = get(k, source)
            if b:
                a = by[k]
                out.append(f"{a['label']}: {fmt_ms(a['duration_ms'])} and {fmt_ms(a['cpu_ms'])} of CPU from the Native files, {fmt_ms(b['duration_ms'])} and {fmt_ms(b['cpu_ms'])} {what} "
                           f"(Native {delta(a['duration_ms'], b['duration_ms'])} in elapsed time, {delta(a['cpu_ms'], b['cpu_ms'])} in CPU)")
        return out

    def largest(source):
        ks = [c["case"] for c in cases if get(c["case"], source)]
        if not ks:
            return None
        return max(x for k in ks for x in (abs(by[k]["duration_ms"] / get(k, source)["duration_ms"] - 1), abs(by[k]["cpu_ms"] / get(k, source)["cpu_ms"] - 1)))

    def spread(f, ks):
        xs = [max(r[f] for r in c["reps"]) / min(r[f] for r in c["reps"]) - 1 for c in (by.get(k) for k in ks) if c and len(c["reps"]) > 1]
        return max(xs) if xs else None

    def diffs(source, f, ks):
        return [abs(by[k][f] / get(k, source)[f] - 1) for k in ks if get(k, source)]

    def part(source, f, name, ks):
        xs, sp = diffs(source, f, ks), spread(f, ks)
        if not xs:
            return ""
        vals = f"up to {fmt_pct(max(xs))}" if len(xs) > 2 else " and ".join(fmt_pct(x) for x in xs)
        if sp is None:
            return f"The differences in {name}: {vals}. "
        if max(xs) <= sp:
            return f"The differences in {name} ({vals}) are within what the two runs of a case with the Native files differ by ({fmt_pct(sp)}). "
        if min(xs) > sp:
            return f"The differences in {name} ({vals}) are larger than what the two runs of a case with the Native files differ by ({fmt_pct(sp)}). "
        return f"Of the differences in {name} ({vals}), some are within what the two runs of a case with the Native files differ by ({fmt_pct(sp)}) and some are larger. "

    def verdict(source, ks):
        every = diffs(source, "duration_ms", ks) + diffs(source, "cpu_ms", ks)
        if not every:
            return ""
        return part(source, "duration_ms", "elapsed time", ks) + part(source, "cpu_ms", "CPU", ks) + ("All of them are small. " if max(every) < 0.1 else "")

    def mem_line(source, what):
        return ", ".join(f"the {by[k]['short'].lower()} insert peaked at {fmt_bytes(get(k, source)['peak_memory_bytes'])} {what} against {fmt_bytes(by[k]['peak_memory_bytes'])} "
                         f"from the Native files ({delta(get(k, source)['peak_memory_bytes'], by[k]['peak_memory_bytes'])})" for k in main2 if get(k, source))

    def mem_max(source):
        return max([0] + [abs(get(k, source)["peak_memory_bytes"] / by[k]["peak_memory_bytes"] - 1) for k in main2 if get(k, source)])

    LY = D.get("ingest_layout") or {}
    unit_max = lambda layout, f: max(v[f] for v in layout["variants"].values())
    layout_note = ""
    if LY.get("native") and LY.get("parquet"):
        layout_note = (f" The files are divided differently: a Native file holds blocks of at most {fmt_int(unit_max(LY['native'], 'max_rows_per_unit'))} rows "
                       f"({fmt_bytes(unit_max(LY['native'], 'max_unit_uncompressed_bytes'))} uncompressed at most), a Parquet file row groups of up to "
                       f"{fmt_int(unit_max(LY['parquet'], 'max_rows_per_unit'))} rows ({fmt_bytes(unit_max(LY['parquet'], 'max_unit_uncompressed_bytes'))}), and a reader holds whole blocks "
                       "or row groups, several at a time. That is the likely reason; it was not tested with smaller row groups.")
    items = []
    if against("parquet"):
        text = f"**Native against Parquet.** {'. '.join(against('parquet', 'from Parquet'))}. {verdict('parquet', main2)}"
        text += (f"**Memory is where the two differ:** {mem_line('parquet', 'from Parquet')}.{layout_note} " if mem_max("parquet") >= 0.1
                 else f"Memory: {mem_line('parquet', 'from Parquet')}. ")
        text += "Read alone, with the rows discarded, " + "; ".join(
            f"the {by[k]['short'].lower()} rows took {fmt_ms(by[k]['read_only_duration_ms'])} and {fmt_ms(by[k]['read_only_cpu_ms'])} of CPU from Native, "
            f"{fmt_ms(get(k, 'parquet')['read_only_duration_ms'])} and {fmt_ms(get(k, 'parquet')['read_only_cpu_ms'])} of CPU from Parquet" for k in main2 if get(k, "parquet")) + "."
        PQ = (I.get("files") or {}).get("parquet")
        if F and PQ and len(main2) == 2 and all(get(k, "parquet") for k in main2):
            nb, pb = F["structured"]["bytes"] + F["unstructured"]["bytes"], PQ["structured"]["bytes"] + PQ["unstructured"]["bytes"]
            fetched = sum(get(k, "parquet")["downloaded_bytes"] for k in main2)
            text += (f" The Native files are smaller, {fmt_bytes(nb)} against {fmt_bytes(pb)} for the same rows, but the insert fetched only {fmt_bytes(fetched)} of the Parquet files: "
                     "it leaves out what a Parquet file holds besides column data, such as the bloom filters ClickHouse writes by default. "
                     f"In bytes transferred the two differ by {fmt_pct(abs(nb / fetched - 1))}.")
        items.append(text)
    if against("tables"):
        ks = [k for k in main2 if get(k, "tables")]
        cheaper = all(get(k, "tables")["read_only_cpu_ms"] < by[k]["read_only_cpu_ms"] for k in ks)
        items.append(f"**Files against tables in the service.** {'. '.join(against('tables', 'from the tables'))}. {verdict('tables', main2)}"
                     f"Memory: {mem_line('tables', 'from the tables')}. "
                     + ("Reading a table of the service costs less CPU than fetching and decoding the files: read alone, " if cheaper else "Read alone, the CPU was ")
                     + ", ".join(f"{fmt_ms(get(k, 'tables')['read_only_cpu_ms'])} against {fmt_ms(by[k]['read_only_cpu_ms'])} for the {by[k]['short'].lower()} rows" for k in ks)
                     + ". That difference is " + " and ".join(fmt_pct(abs(by[k]["read_only_cpu_ms"] - get(k, "tables")["read_only_cpu_ms"]) / by[k]["cpu_ms"]) for k in ks)
                     + " of the CPU of the whole insert.")
    twice = [c["case"] for c in cases if len(c["reps"]) > 1 and get(c["case"], "v1")]
    once = [c for c in cases if len(c["reps"]) < 2 and get(c["case"], "v1")]
    extra = lambda c, f: c[f] - get(c["case"], "v1")[f]
    dmax = lambda c: max(abs(c["duration_ms"] / get(c["case"], "v1")["duration_ms"] - 1), abs(c["cpu_ms"] / get(c["case"], "v1")["cpu_ms"] - 1))
    once_more = bool(once and twice and min(dmax(c) for c in once) > max(dmax(by[k]) for k in twice)
                     and all(extra(c, "cpu_ms") > 0 and extra(c, "read_only_cpu_ms") > 0.5 * extra(c, "cpu_ms") for c in once))
    if V1 and largest("v1") is not None:
        text = "**Against version 1.** "
        if twice:
            v = verdict("v1", twice)
            text += f"In the {len(twice)} cases with two runs: " + (("the" + v[3:]) if v.startswith("The") else v)
        if once_more:
            text += ("The cases that ran once differ more. The insert does less work there, so reading files instead of a table weighs more: "
                     + "; ".join(f"{c['label']} used {fmt_ms(extra(c, 'cpu_ms'))} more CPU in the insert, and producing its input alone took {fmt_ms(extra(c, 'read_only_cpu_ms'))} more" for c in once)
                     + ". ")
        text += ("This version against version 1, case by case: "
                 + "; ".join(f"{c['label']} {delta(c['duration_ms'], get(c['case'], 'v1')['duration_ms'])} in elapsed time and {delta(c['cpu_ms'], get(c['case'], 'v1')['cpu_ms'])} in CPU"
                             for c in cases if get(c["case"], "v1")) + ".")
        if get("unstructured", "v1") and get("structured", "v1") and u and s:
            u1, s1 = get("unstructured", "v1"), get("structured", "v1")
            text += (f" The comparison this section is about, structured against unstructured: {more(s['cpu_ms'], u['cpu_ms'])} CPU and {more(s['duration_ms'], u['duration_ms'])} time "
                     f"in this version, {more(s1['cpu_ms'], u1['cpu_ms'])} CPU and {more(s1['duration_ms'], u1['duration_ms'])} time in version 1.")
        items.append(text)
    n = network_item(K, lambda k: get(k, "tables"))
    if n:
        items.append(n)
    return items


# ---------------------------------------------------------------- tables
def table(header, rows, right=()):
    """A Markdown table; `right` are the indexes of the columns with numbers."""
    line = lambda cells: "| " + " | ".join(str(c).replace("|", "\\|") for c in cells) + " |"
    rule = "| " + " | ".join("---:" if i in right else "---" for i in range(len(header))) + " |"
    return "\n".join([line(header), rule] + [line(r) for r in rows])


def bullets(items):
    return "\n".join("- " + i for i in items)


def headline_table(K):
    return table(["Measure", "Result", "What it is"], [list(r) for r in headline(K)])


def query_table(K):
    """Server time of the two forms of every query, cold and hot, and the multiplier (unstructured ÷ structured)."""
    B, modes = K.B, [("cold", "Cold")] + ([("regional", "Regional cache")] if K.DIST else []) + [("hot", "Hot")]
    marked = {(x["query"], x["representation"]) for x in K.hot_marked}
    head = ["Query"] + [c for _, name in modes for c in (f"{name}, unstructured", f"{name}, structured", f"{name} ×")]
    rows = []
    for r in B["rows"]:
        cells = [f"{qn(r['id'])} {K.title[r['id']]}"]
        for m, _ in modes:
            for rep in ("unstructured", "structured"):
                x = (r.get(rep) or {}).get(m)
                cells.append((fmt_ms(x["ms"]) if x and x.get("ms") is not None else status_text((r.get(rep) or {}).get(m + "_status") or "missing"))
                             + (" †" if m == "hot" and (r["id"], rep) in marked else ""))
            cells.append(fmt_x(r["mult"].get(m)))
        rows.append(cells)
    total = ["**Geometric mean**"]
    for m, _ in modes:
        total += ["", "", "**" + fmt_x(K.a[m]["geo_mean"]) + "**"]
    rows.append(total)
    out = table(head, rows, right=range(1, len(head)))
    if marked:
        out += ("\n\n† Repeated runs of this group got fewer threads than the query could have used, so its hot value is marked "
                "(see the finding on threads, and the control session in the report).")
    return out


def sweep_table(K):
    D, base, done, NQ = K.D, K.base, K.done, K.NQ
    if len(done) < 2:
        return ""
    C = K.CTL
    limit = fixed(D["sweep"]["threshold"], 2)
    verdict = lambda a: f"{a['n']} of {NQ} queries" if a["n"] < NQ else "meets" if a["meets"] else "above the limit"
    head = ["Structured service, per replica", "Memory and CPU against the baseline", "Cold ratio", f"Cold, limit {limit}", "Hot ratio", f"Hot, limit {limit}"]
    if C:
        head += ["Hot ratio, control as reference"]
    head += ["Queries with a ratio above 1"]
    rows = []
    for p in done:
        c, h = p["aggregate"]["cold"], p["aggregate"]["hot"]
        reg = unique([qn(q) + " cold" for q in c["regressions"]] + [qn(q) + " hot" for q in h["regressions"]])
        cells = [f"{p['size_gib']} GiB, {num(p['vcpu'])} vCPU" + (" (baseline size)" if p["size_gib"] == base else ""),
                 "the same" if p["size_gib"] == base else fmt_pct(1 - p["size_gib"] / base) + " less",
                 fmt_ratio(c["geo_mean"]), verdict(c), fmt_ratio(h["geo_mean"]), verdict(h)]
        if C:
            cp = next((x for x in C["sweep"] if x["tag"] == p["tag"] and x["size_gib"] == p["size_gib"]), None)
            cells.append(fmt_ratio(cp["geo_mean"]) if cp else "n/a")
        cells.append(", ".join(reg) if reg else "none")
        rows.append(cells)
    return table(head, rows, right=(2, 4) + ((6,) if C else ()))


def ingest_table(K):
    I = K.D.get("ingest")
    if not I:
        return ""
    head = ["Case", "Runs", "Insert, elapsed", "Insert, CPU", "of which producing the input", "Peak memory of the insert", "Merges to one part, CPU", "Insert plus merges, CPU"]
    rows = [[c["label"], c["runs"], fmt_ms(c["duration_ms"]), fmt_ms(c["cpu_ms"]), fmt_ms(c["read_only_cpu_ms"]), fmt_bytes(c["peak_memory_bytes"]),
             fmt_ms(c["merge_cpu_ms"]), fmt_ms(c["cpu_ms"] + c["merge_cpu_ms"])] for c in I["cases"]]
    return table(head, rows, right=range(1, len(head)))


def ingest_source_table(K):
    cmp = ingest_sources(K)
    if not cmp:
        return ""
    by = {c["case"]: c for c in K.D["ingest"]["cases"]}
    head = ["Case", "Records read from", "Runs", "Insert, elapsed", "Insert, CPU", "Input alone, CPU", "Downloaded", "Peak memory", "Merges, CPU"]
    rows = []
    for x in cmp:
        for r in x["rows"]:
            c = r["c"]
            rows.append([by[x["k"]]["label"], f"{r['name']} ({r['tag']})", c["runs"], fmt_ms(c["duration_ms"]), fmt_ms(c["cpu_ms"]), fmt_ms(c.get("read_only_cpu_ms")),
                         fmt_bytes(c["downloaded_bytes"]) if c.get("downloaded_bytes") else "none", fmt_bytes(c["peak_memory_bytes"]), fmt_ms(c.get("merge_cpu_ms"))])
    return table(head, rows, right=range(2, len(head)))


def decomposition_table(K):
    X = K.D.get("decomposition")
    if not X:
        return ""
    S = X["steps"]
    change = lambda v: "" if v is None else ("−" if v < 1 else "+") + fmt_pct(abs(v - 1))
    head = ["Table", "What it adds", "Hot: speed-up over unstructured", "Hot: time against the previous step", "Cold: speed-up over unstructured", "Cold: time against the previous step"]
    rows = [[s["label"], s["what"], "" if i == 0 else fmt_x(s["hot_speedup_vs_first"]), "" if i == 0 else change(s["hot_time_vs_previous"]),
             "" if i == 0 else fmt_x(s["cold_speedup_vs_first"]), "" if i == 0 else change(s["cold_time_vs_previous"])] for i, s in enumerate(S)]
    return table(head, rows, right=(2, 3, 4, 5))


def control_table(K):
    """The control session: the queries whose hot value is marked, measured again with the thread limit switched off."""
    C = K.CTL
    if not C:
        return ""
    head = ["Query", "Hot multiplier, baseline as measured", "Hot multiplier, control session", "Cold multiplier, baseline", "Cold multiplier, control session"]
    m = lambda x: fmt_x((x or {}).get("mult"))
    rows = [[K.qt(r["id"]), m(r["hot"].get("baseline")), m(r["hot"].get("control")), m(r["cold"].get("baseline")), m(r["cold"].get("control"))] for r in C["rows"]]
    return table(head, rows, right=(1, 2, 3, 4))


# ---------------------------------------------------------------- the README
def blocks(D):
    """Every block a findings text can ask for, by name."""
    K = Block(D)
    ds, I = D["dataset"], D.get("ingest") or {}
    small = K.smallest_ok()
    out = {
        "rows": fmt_int(ds["rows"]),
        "time_from": ds["time_from"][:19], "time_to": ds["time_to"][:19],
        "region": K.RUN.get("region") or "", "environment": K.RUN.get("environment") or "",
        "generated_at": D.get("generated_at") or "",
        "replicas": word(K.NR) if K.NR else "", "base_gib": str(K.base), "base_vcpu": num(K.vcpu(K.base)),
        "queries": word(K.NQ), "threshold": fixed(D["threshold"], 2),
        "hot": fmt_x(K.a["hot"]["geo_mean"]), "cold": fmt_x(K.a["cold"]["geo_mean"]),
        "smallest_gib": str(small["size_gib"]) if small else "n/a",
        "smallest_vcpu": num(small["vcpu"]) if small else "n/a",
        "smallest_less": fmt_pct(1 - small["size_gib"] / K.base) if small else "n/a",
        "smallest_cold_ratio": fmt_ratio(small["aggregate"]["cold"]["geo_mean"]) if small else "n/a",
        "smallest_hot_ratio": fmt_ratio(small["aggregate"]["hot"]["geo_mean"]) if small else "n/a",
        "data_read": fmt_x(K.work("cbytes")), "cpu_used": fmt_x(K.work("cpu_ms")),
        "hot_range": f"{fmt_x(K.a['hot']['min'])} to {fmt_x(K.a['hot']['max'])}",
        "cold_range": f"{fmt_x(K.a['cold']['min'])} to {fmt_x(K.a['cold']['max'])}",
        "hot_faster": f"{K.a['hot']['structured_faster']} of {K.a['hot']['n']}",
        "cold_faster": f"{K.a['cold']['structured_faster']} of {K.a['cold']['n']}",
        "headline_table": headline_table(K),
        "summary_items": bullets(summary_items(K)),
        "query_table": query_table(K),
        "sweep_table": sweep_table(K),
        "crossover": bullets(crossover(K)) if len(K.done) > 1 else "",
        "sweep_items": bullets(sweep_items(K)),
        "ingest_table": ingest_table(K),
        "ingest_items": bullets(ingest_items(K)),
        "ingest_source_table": ingest_source_table(K),
        "ingest_source_items": bullets(ingest_source_items(K)),
        "ingest_rows": fmt_int(I.get("rows")) if I else "",
        "decomposition_table": decomposition_table(K),
        "control_table": control_table(K),
    }
    if K.CTL:
        out.update({"hot_control": fmt_x(K.CTL["hot"]["substituted"]), "control_queries": q_list(K.CTL["hot"]["queries"])})
    ic = {c["case"]: c for c in I.get("cases") or []}
    u, st, sp = ic.get("unstructured"), ic.get("structured"), ic.get("structured_parse")
    if u and st:
        out.update({"ingest_cpu": more(st["cpu_ms"], u["cpu_ms"]),
                    "ingest_total_cpu": more(st["cpu_ms"] + st["merge_cpu_ms"], u["cpu_ms"] + u["merge_cpu_ms"])})
        if sp:
            out["ingest_parse_cpu"] = fixed(sp["cpu_ms"] / u["cpu_ms"], 1)
    V = D.get("version")
    if V:
        folder = f"runs/{K.RUN.get('name')}"
        out.update({"version": str(V["version"]), "version_date": V["date"], "previous_version": str(V["previous"]["version"]),
                    "version_changes": bullets(V["changes"] + [V["unchanged"]]),
                    "previous_version_path": V["previous"]["path"],
                    "previous_version_link": os.path.relpath(V["previous"]["path"], folder).replace(os.sep, "/") + "/"})
    return out


PLACEHOLDER = re.compile(r"\{\{\s*([a-z0-9_]+)\s*\}\}")
PLACEHOLDER_OF = re.compile(r"\{\{\s*([a-z0-9_]+)\.([a-z0-9_]+)\s*\}\}")
COMMENT = re.compile(r"<!--.*?-->[ \t]*\n?", re.S)


def render(text, D):
    """The findings text of a dataset with its placeholders filled. An unknown or empty placeholder is an error:
    a README never goes out with a hole in it."""
    values = blocks(D)
    missing = sorted({m.group(1) for m in PLACEHOLDER.finditer(text) if not values.get(m.group(1))})
    if missing:
        raise SystemExit(f"findings text asks for blocks this dataset does not have: {', '.join(missing)}")
    return PLACEHOLDER.sub(lambda m: values[m.group(1)], text)


def readme(name, text, D):
    """runs/<name>/README.md: the findings text of the dataset without its comments, every placeholder filled."""
    note = (f"<!-- Generated by scripts/build_report.py from runs/{name}/report/findings.md and the result files under runs/{name}/raw/. "
            "Change that text or the results, not this file. -->\n")
    return note + render(COMMENT.sub("", text).lstrip("\n"), D)


def top_readme(text, datasets):
    """README.md at the top of the repository: its text (report/readme.md) names a block of a dataset as
    {{dataset.block}}, for example {{small.hot}}. datasets: {name: data block}."""
    values = {name: blocks(D) for name, D in datasets.items()}
    text = COMMENT.sub("", text).lstrip("\n")
    missing = sorted({m.group(0) for m in PLACEHOLDER_OF.finditer(text) if not values.get(m.group(1), {}).get(m.group(2))})
    if missing:
        raise SystemExit(f"report/readme.md asks for blocks that do not exist: {', '.join(missing)}")
    note = ("<!-- Generated by scripts/build_report.py from report/readme.md and the result files of the datasets under runs/. "
            "Change that text or the results, not this file. -->\n")
    return note + PLACEHOLDER_OF.sub(lambda m: values[m.group(1)][m.group(2)], text)

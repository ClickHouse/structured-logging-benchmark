# Superseded timings

These files hold query timings taken on 2026-12-03 between 12:49 and 14:40 UTC, before it was found that the
service applies parallel replicas automatically from the second execution of a query
(`automatic_parallel_replicas_mode = 1` in the service's default profile). Many of the "hot" runs recorded here
were executed by up to three replicas, and on this service such runs can return wrong results
(see methodology.md, "Parallel replicas").

They are kept as a record of what was measured. Nothing in the report uses a timing from this directory.
Sizes in these files (compressed bytes per table and column) do not depend on how a query is executed and are
the same as in the current files one level up, which were re-measured with parallel replicas off.

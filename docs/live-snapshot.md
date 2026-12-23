# Live snapshot

A **live snapshot** is one machine described at one moment: its Claude
sessions, what each is working on, and devagent's records of the issues in
work there.

## The configured machines

The installation config names each machine in a `[machine.<name>]` table, whose
`file` is the path of that machine's snapshot
([the keys](config.md#keys)). `[live] max_age_seconds` says how old a snapshot
may be, two minutes by default.

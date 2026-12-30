# Living environment map

Use this page as an index. Verify reachability and file existence before acting.
Replace placeholders locally and keep private inventory out of shared copies.

| Layer | Contents | Maintenance |
| --- | --- | --- |
| Session | AGENTS.md, at most 100 lines | Keep decisions needed on every task |
| Map | This thin index | Link to canonical sources |
| Domain branches | One line per area pointing to a path or skill | Update when ownership moves |
| Archive | archive/ | Keep retired evidence out of session context |

## Fictional inventory

| Node | Role | Local probe | Source |
| --- | --- | --- | --- |
| host-a | Preview | localhost:8080 | workspace/preview/ |
| host-b | Reports | localhost:9090 | workspace/reports/ |

## Domain branches

- Preview → workspace/preview/SKILL.md
- Reports → workspace/reports/check.py

## Observation time

Treat observations more than 60 seconds ahead of the current time as stale.

Record UTC ISO timestamps with a time zone. Write checked_at on every poll.
Advance observed_at only after successful observation. On failure, keep the
previous observed_at verbatim, including explicit null or invalid values. Only
legacy records missing that key fall back to the previous checked_at. Set stale to
true and include a note. Consumers honor an explicit true flag first, even for
a recent check. Measure age from observed_at, falling back to checked_at when
the observation time is absent or invalid. Age above stale_after_s (default
120 seconds) or no usable time means stale. See [the example](examples/topology_pattern.py).

## Weekly pruning

Review branches weekly. Move unused or broken entries to archive/ with their
last observation, owner and closing incident ID. Remove each archived line
from the active index and verify the remaining links.

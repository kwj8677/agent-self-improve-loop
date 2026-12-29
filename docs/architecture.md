# Architecture

```mermaid
flowchart LR
  A[Source] --> B[v0]
  B --> C[Fresh copy]
  C --> D[Grader]
  D --> E[History]
  E --> F[Mutator]
  F --> C
  E --> G{Passing leader?}
  G -->|yes| H[Digest and recheck]
  H --> I[Backup and replace]
```

    snapshot -> grade -> rank -> propose -> grade
                          |
                          +-> verify -> backup -> replace

Each command holds an exclusive advisory lock. The journal reconstructs the
population using the latest evaluation per version. A proposal branches from
the current leader even after a losing round. No random exploration occurs.

Promotion compares source bytes with v0 and candidate bytes with the recorded
SHA-256. A fresh grade must reproduce both success and score. Exclusive backup
creation precedes same-directory replacement. A crash can leave a backup without
a promotion event. Compare files before retrying. The journal and replacement
are distinct writes. External editors must stay idle.

# 1.0.0

Initial release with temporary project copies for grading, feedback-driven mutation, a local audit journal,
promotion rechecks and offline examples. The CLI reports its version with `--version`.

## Maintenance

- Document both command protocols, byte accounting and recovery procedures.
- Reject symbolic lock paths before opening the lock.
- Exercise malformed scores, timeouts, leader ordering and backup collisions.
- Compile Python sources and simulate media decoding in CI.

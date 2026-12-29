# Trust boundary

Run only reviewed commands in a disposable project. Plugins inherit credentials,
network and filesystem permissions. The temporary copy protects relative writes,
but absolute paths and child processes can escape it. Use a separate restricted
account or container for stronger isolation. Never include secrets in commands,
files or diagnostics. Redaction covers common labeled credentials and token
prefixes only. Snapshots and config are plaintext. Protect backups with umask 077.
Treat journal edits as compromise. Restore from trusted source control.
Report vulnerabilities privately through repository security reporting when enabled.

"""Offline fixture: check that test instructions precede committing."""
import json
from pathlib import Path
import re
import sys

text = Path(sys.argv[1] if len(sys.argv) > 1 else "AGENTS.md").read_text()
checks = [
    (r"(?i)\brun tests\b", "missing test action"),
    (r"(?i)\brun tests before commit\b", "missing order"),
]
missing = [reason for pattern, reason in checks if not re.search(pattern, text)]
print(json.dumps({"pass": not missing, "score": len(checks) - len(missing),
                  "reason": ", ".join(missing) or "order verified"}))

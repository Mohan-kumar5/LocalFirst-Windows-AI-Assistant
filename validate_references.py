"""Validate the checked-in reference catalog without network access."""
import re
from pathlib import Path
from urllib.parse import urlsplit

def validate(path):
    rows = []
    for line in path.read_text(encoding="utf-8-sig").splitlines():
        if not line.startswith("|") or line.startswith("| Reference") or line.startswith("|---"):
            continue
        cells = [cell.strip() for cell in line.strip("|").split("|")]
        if len(cells) != 5:
            raise ValueError(f"Malformed row: {line}")
        name, url, license_note, purpose, revision = cells
        u = urlsplit(url)
        if u.scheme != "https" or u.hostname not in {"github.com", "huggingface.co"} or not u.path.strip("/"):
            raise ValueError(f"Unexpected source: {url}")
        if not all((name, license_note, purpose)) or not re.fullmatch("[0-9a-f]{40}", revision):
            raise ValueError(f"Missing metadata or invalid revision: {name}")
        rows.append((name, url))
    if not rows:
        raise ValueError("No reference rows")
    if len({name.casefold() for name, _ in rows}) != len(rows):
        raise ValueError("Duplicate names")
    if len({url.rstrip("/").casefold() for _, url in rows}) != len(rows):
        raise ValueError("Duplicate URLs")
    print(f"PASS: {len(rows)} unique catalog entries, HTTPS source URLs, license notes, purpose and 40-digit revisions.")
    print("Offline format check only; not a source authenticity, license compliance, model or assistant benchmark.")

if __name__ == "__main__":
    import sys
    validate(Path(sys.argv[1]) if len(sys.argv) > 1 else Path(__file__).with_name("REFERENCES.md"))

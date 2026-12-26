"""Install explicitly mapped policy PDFs into a private, append-only archive."""

import argparse
import hashlib
import json
import os
import re
from datetime import UTC, datetime
from pathlib import Path


def install(root: Path, version: str, files: list[str]) -> None:
    root = root.resolve()
    repo = Path(__file__).resolve().parents[1]
    if root.is_relative_to(repo) or any(
        (p / ".git").exists() for p in (root, *root.parents)
    ):
        raise ValueError("Archive must be outside Git")
    if not re.fullmatch(r"[A-Za-z0-9_.-]{1,80}", version):
        raise ValueError("Invalid version")
    root.mkdir(mode=0o750, parents=True, exist_ok=True)
    index = root / "index.json"
    lock = root / ".index.lock"
    lock.touch(exist_ok=False)
    try:
        entries = json.loads(index.read_text(encoding="utf8")) if index.exists() else {}
        for item in files:
            plan, sep, name = item.partition("=")
            if not sep or not re.fullmatch("[A-Z0-9_-]{1,64}", plan):
                raise ValueError("Use PLAN=path")
            source = Path(name)
            if source.stat().st_size > 20 * 1024 * 1024:
                raise ValueError("File exceeds archive limit")
            data = source.read_bytes()
            if not data.startswith(b"%PDF-") or b"%%EOF" not in data[-2048:]:
                raise ValueError("Expected a complete PDF")
            digest = hashlib.sha256(data).hexdigest()
            prior = entries.setdefault(plan, {}).setdefault(version, digest)
            if prior != digest:
                raise ValueError("Existing version has different bytes")
            target = root / (digest + ".pdf")
            if not target.exists():
                with target.open("xb") as stream:
                    stream.write(data)
                    stream.flush()
                    os.fsync(stream.fileno())
            if target.read_bytes() != data:
                raise ValueError("Archive verification failed")
            record = root / (plan + "." + version + "." + digest + ".json")
            if not record.exists():
                with record.open("x", encoding="utf8") as stream:
                    json.dump(
                        {
                            "plan": plan,
                            "version": version,
                            "sha256": digest,
                            "filename": source.name,
                            "indexed": datetime.now(UTC).isoformat(),
                        },
                        stream,
                    )
            print(plan, version, digest)
        tmp = root / "index.next"
        with tmp.open("w", encoding="utf8") as stream:
            json.dump(entries, stream, indent=2, sort_keys=True)
            stream.flush()
            os.fsync(stream.fileno())
        tmp.replace(index)
    finally:
        lock.unlink()


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--archive", type=Path, required=True)
    parser.add_argument("--version", required=True)
    parser.add_argument("files", nargs="+")
    args = parser.parse_args()
    install(args.archive, args.version, args.files)

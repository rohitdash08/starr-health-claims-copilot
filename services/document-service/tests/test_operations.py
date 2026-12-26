import hashlib
import json
from pathlib import Path
from unittest.mock import MagicMock
from uuid import UUID, uuid4

import psycopg
import pytest
from fastapi import HTTPException

from document_service import evidence, original


def test_provenance(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(original, "ROOT", tmp_path)
    content = b"synthetic"
    digest = hashlib.sha256(content).hexdigest()
    (tmp_path / "index.json").write_text(json.dumps({"plan": {"v1": digest}}))
    file = tmp_path / (digest + ".pdf")
    file.write_bytes(content)
    ref = original.Citation(plan="plan", version="v1", clause="5.1", quote="verified")
    assert original.source(ref) == content
    with pytest.raises(HTTPException):
        original.source(ref.model_copy(update={"version": "v2"}))
    file.write_bytes(b"unverified")
    with pytest.raises(HTTPException):
        original.source(ref)


def test_append_only(monkeypatch: pytest.MonkeyPatch) -> None:
    connect = MagicMock()
    db = connect.return_value.__enter__.return_value
    monkeypatch.setattr(psycopg, "connect", connect)
    monkeypatch.setattr(
        evidence, "decode_files", lambda _: [("new", "pdf", 1, b"bytes")]
    )
    job, batch = uuid4(), uuid4()
    rows: list[tuple[int, str, int, UUID | None, bool]] = [
        (0, "original", 1, None, False)
    ]
    db.execute.return_value.fetchall.return_value = rows
    body = evidence.Upload(files=["synthetic"])
    assert evidence.support(job, batch, body) == {"ordinals": [1]}
    assert db.execute.call_args.args[1] == (job, 1, "new", "pdf", 1, b"bytes", batch)
    rows.append((1, "new", 1, batch, False))
    assert evidence.support(job, batch, body) == {"ordinals": [1]}
    with pytest.raises(HTTPException) as error:
        evidence.support(job, uuid4(), body)
    assert error.value.status_code == 409

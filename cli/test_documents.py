from json import dumps
from pathlib import Path
from typing import Any

from pytest import CaptureFixture, MonkeyPatch, warns

from cli import documents
from cli.documents import _is_up_to_date, _prompt_field_renames, _read_documents


def test_prompt_field_renames_suggests_fitting_fields(
    monkeypatch: MonkeyPatch,
    capsys: CaptureFixture[str],
) -> None:
    document = {
        "id": 42,
        "url": "https://example.com",
        "Title": "Short title",
        "body": "Long text " * 200,
        "tags": ["a", "b"],
        "public": True,
    }
    prompts: list[tuple[str, list[str], str]] = []

    def fake_prompt(text: str, type: Any, default: str, **kwargs: Any) -> str:
        required_field = text.split("'")[1]
        prompts.append((required_field, list(type.choices), default))
        return {"docno": "id", "title": default, "text": "body"}[required_field]

    monkeypatch.setattr(documents, "prompt", fake_prompt)
    renames = _prompt_field_renames(document, ["docno", "title", "text"], "x.jsonl:1")
    assert renames == {"id": "docno", "Title": "title", "body": "text"}
    # Only fields of a fitting type and length (no lists, booleans, or long
    # texts as titles) are offered, with an empty answer to skip.
    assert prompts == [
        ("docno", ["id", "Title", ""], ""),
        ("title", ["Title", ""], "Title"),
        ("text", ["body", ""], ""),
    ]
    output = capsys.readouterr().out
    assert "  id: 42\n" in output
    assert "  body: Long text Long text" in output
    assert "…" in output


def test_read_documents_renames_fields(
    tmp_path: Path,
    monkeypatch: MonkeyPatch,
) -> None:
    path = tmp_path / "documents.jsonl"
    path.write_text(
        "".join(
            dumps({"id": f"d{i}", "url": "u", "title": "T", "text": "B"}) + "\n"
            for i in range(3)
        )
    )
    calls: list[str] = []

    def fake_prompt(text: str, **kwargs: Any) -> str:
        calls.append(text)
        return "id"

    monkeypatch.setattr(documents, "prompt", fake_prompt)
    result = list(_read_documents([path]))
    # Asked once per file.
    assert len(calls) == 1
    assert result == [
        {"url": "u", "title": "T", "text": "B", "docno": f"d{i}"} for i in range(3)
    ]


def test_read_documents_skips_on_empty_answer(
    tmp_path: Path,
    monkeypatch: MonkeyPatch,
) -> None:
    path = tmp_path / "documents.jsonl"
    path.write_text(dumps({"docno": "d0", "url": "u", "text": "B", "name": "T"}) + "\n")
    monkeypatch.setattr(documents, "prompt", lambda *args, **kwargs: "")
    with warns(UserWarning, match="missing fields: title"):
        assert list(_read_documents([path])) == []


def test_is_up_to_date_not_for_empty_collections(tmp_path: Path) -> None:
    (tmp_path / ".sources").write_text("file 42\n")
    (tmp_path / "documents.jsonl").write_text("")
    assert not _is_up_to_date(tmp_path, "file 42\n")
    (tmp_path / "documents.jsonl").write_text('{"docno": "d0"}\n')
    assert _is_up_to_date(tmp_path, "file 42\n")
    assert not _is_up_to_date(tmp_path, "file 43\n")

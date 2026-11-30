import json
import xml.etree.ElementTree as ET
from pathlib import Path

from pytest import raises, warns

from cli.retrieval import DOCNO_LENGTH, concatenate_corpora, pool_retrieval_runs, run_retrievers, write_queries


def test_concatenate_corpora_skips_merged_file_duplicates_and_invalid_lines(tmp_path: Path):
    documents = tmp_path / "documents"
    corpora: dict[str, list[str]] = {
        "a": [
            json.dumps({"docno": "1", "text": "x"}),
            json.dumps({"docno": "2", "text": "y"}),
        ],
        "b": [
            json.dumps({"docno": "2", "text": "dup"}),
            json.dumps({"docno": "3", "text": "z"}),
            "not json",
        ],
    }
    for name, lines in corpora.items():
        (documents / name).mkdir(parents=True)
        (documents / name / "documents.jsonl").write_text("\n".join(lines) + "\n")
    (documents / "documents.jsonl").write_text(json.dumps({"docno": "9", "text": "m"}) + "\n")

    with warns(UserWarning):
        output_dir = concatenate_corpora(tmp_path)

    assert output_dir == tmp_path / "retrieval" / "concatenated-corpus"
    lines = (output_dir / "documents.jsonl").read_text().splitlines()
    written = [json.loads(line) for line in lines]
    assert [(d["docno"], d["text"]) for d in written] == [("1", "x"), ("2", "y"), ("3", "z")]


def test_write_queries_uses_titles_and_skips_topics_without_title(tmp_path: Path):
    topics = tmp_path / "topics.xml"
    topics.write_text(
        "<topics>"
        '<topic number="1"><title>exoplanets</title><description>d</description></topic>'
        '<topic number="2"><description>no title</description></topic>'
        "</topics>"
    )
    queries = tmp_path / "retrieval" / "topics" / "queries.xml"

    with warns(UserWarning):
        assert write_queries(topics, queries) == 1

    topic = ET.parse(queries).getroot().findall("topic")  # noqa: S314
    assert [(t.get("number"), t.findtext("query")) for t in topic] == [("1", "exoplanets")]


def test_concatenate_corpora_keeps_existing_unless_recompute(tmp_path: Path):
    corpus = tmp_path / "documents" / "a"
    corpus.mkdir(parents=True)
    (corpus / "documents.jsonl").write_text(json.dumps({"docno": "1", "text": "x"}) + "\n")
    output = concatenate_corpora(tmp_path) / "documents.jsonl"
    (corpus / "documents.jsonl").write_text("")

    concatenate_corpora(tmp_path, recompute=False)
    assert output.read_text() != ""



def test_run_retrievers_stops_at_first_failure(tmp_path: Path, monkeypatch):
    topics = tmp_path / "topics.xml"
    topics.write_text('<topics><topic number="1"><title>t</title></topic></topics>')
    calls: list[str] = []

    def fake_run(approach: str, input_dir: Path, output_dir: Path, input_run=None):
        calls.append(approach)
        if "DFIC" in approach:
            raise RuntimeError("boom")
        output_dir.mkdir(parents=True)
        (output_dir / "run.txt").write_text("")

    monkeypatch.setattr("cli.retrieval._run_tira_approach", fake_run)

    with raises(RuntimeError, match="boom"):
        run_retrievers(tmp_path, tmp_path / "retrieval" / "index" / "index", topics)

    assert [c.split("/")[-1].split(" ")[0] for c in calls] == ["BM25", "DFIC"]


def test_concatenate_corpora_truncates_docnos_and_requires_them_to_stay_unique(tmp_path: Path):
    prefix = "a" * DOCNO_LENGTH
    corpus = tmp_path / "documents" / "a"
    corpus.mkdir(parents=True)
    path = corpus / "documents.jsonl"
    path.write_text(json.dumps({"docno": prefix + "1", "text": "x"}) + "\n")

    output = concatenate_corpora(tmp_path) / "documents.jsonl"
    assert json.loads(output.read_text())["docno"] == prefix
    mapping = (output.parent / "docno-mapping.jsonl").read_text()
    assert json.loads(mapping) == {"docno": prefix, "original-docno": prefix + "1"}

    path.write_text(
        "".join(json.dumps({"docno": prefix + c, "text": "x"}) + "\n" for c in "12")
    )
    with raises(ValueError, match="not unique"):
        concatenate_corpora(tmp_path)
    # The previous (valid) corpus is left untouched.
    assert json.loads(output.read_text())["docno"] == prefix


def test_pool_retrieval_runs_pools_top_k_of_all_runs(tmp_path: Path):
    (tmp_path / "config.json").write_text(
        json.dumps({"topics": "topics.xml", "team-mapping": "topic-mapping.jsonl"})
    )
    (tmp_path / "topics.xml").write_text(
        '<topics><topic number="1"><title>t</title><description>d</description>'
        "<narrative>n</narrative><relevant_docnos>long-d</relevant_docnos></topic></topics>"
    )
    (tmp_path / "topic-mapping.jsonl").write_text(json.dumps({"account": "g", "topics": ["1"]}) + "\n")
    corpus = tmp_path / "retrieval" / "concatenated-corpus"
    corpus.mkdir(parents=True)
    docs = {"a": "text of a", "b": "text of b", "c": "text of c", "d": "text of d"}
    (corpus / "documents.jsonl").write_text(
        "".join(json.dumps({"docno": k, "url": "u", "title": "T", "text": v}) + "\n" for k, v in docs.items())
    )
    (corpus / "docno-mapping.jsonl").write_text(
        json.dumps({"docno": "d", "original-docno": "long-d"}) + "\n"
    )
    for model, ranking in {"m1": ["a", "b"], "m2": ["c", "a"]}.items():
        output = tmp_path / "retrieval" / "runs" / model / "output"
        output.mkdir(parents=True)
        (output / "run.txt").write_text(
            "".join(f"1 Q0 {d} {i} 1.0 {model}\n" for i, d in enumerate(ranking, 1))
        )

    pool_retrieval_runs(tmp_path, pooling_depth=1)

    lines = (tmp_path / "doccano-judgment-pool.jsonl").read_text().splitlines()
    pooled = [json.loads(line) for line in lines]
    assert [(p["group"], p["query_id"], p["doc_id"], p["query"]) for p in pooled] == [
        ("g", "1", "a", "t"),
        ("g", "1", "c", "t"),
        ("g", "1", "d", "t"),
    ]


def test_pool_retrieval_runs_rejects_empty_team_mapping(tmp_path: Path):
    (tmp_path / "config.json").write_text(json.dumps({"topics": "topics.xml", "team-mapping": "topic-mapping.jsonl"}))
    (tmp_path / "topic-mapping.jsonl").touch()
    with raises(ValueError, match="is empty"):
        pool_retrieval_runs(tmp_path, pooling_depth=1)
    assert not (tmp_path / "doccano-judgment-pool.jsonl").exists()

"""
Retrieval over the concatenation of all submitted document collections:
concatenate `documents/<id>/documents.jsonl`, then build an index via TIRA/TIREx.
"""
import json
import xml.etree.ElementTree as ET
from contextlib import redirect_stderr, redirect_stdout
from io import StringIO
from pathlib import Path
from typing import Sequence
from shutil import rmtree
from warnings import warn

from click import echo
from tqdm import tqdm

DEFAULT_APPROACH = "ir-benchmarks/tira-ir-starter/Index (tira-ir-starter-pyterrier)"
# The retrieval software truncates docnos in its runs (to 49 characters), so the corpus is indexed
# with docnos truncated to a length that survives this unchanged.
DOCNO_LENGTH = 45
RETRIEVAL_MODELS = (
    "BM25",
    "DFIC",
    "DFIZ",
    "DFR_BM25",
    "DFRee",
    "DFReeKLIM",
    "DirichletLM",
    "DLH",
    "DPH",
    "Hiemstra_LM",
    "IFB2",
    "LGD",
    "PL2",
    "TF_IDF",
)


def concatenate_corpora(course_path: Path, recompute: bool = True) -> Path:
    """
    Concatenate the documents of all `documents/<id>/documents.jsonl` files
    (not the pre-merged `documents/documents.jsonl`) to
    `retrieval/concatenated-corpus/documents.jsonl`, skipping documents with
    duplicate docnos and unreadable lines. Docnos are truncated to their first
    `DOCNO_LENGTH` characters (the mapping from short to original docnos is
    written to `docno-mapping.jsonl` next to it), which must stay unique (otherwise a ValueError is
    raised, as ambiguous docnos would make runs unusable). An existing concatenation is kept
    unless `recompute` is set. Returns the output directory.
    """
    output_dir = course_path / "retrieval" / "concatenated-corpus"
    if (
        not recompute
        and (output_dir / "documents.jsonl").is_file()
        and (output_dir / "docno-mapping.jsonl").is_file()
    ):
        echo(f"Concatenated corpus already exists at '{output_dir}', use --recompute to rebuild.")
        return output_dir

    corpus_files = sorted((course_path / "documents").glob("*/documents.jsonl"))
    if not corpus_files:
        raise ValueError(f"No documents.jsonl files found in '{course_path / 'documents'}/*/'.")

    output_dir.mkdir(parents=True, exist_ok=True)
    docnos: dict[str, str] = {}  # truncated docno -> original docno
    num_duplicates = 0
    num_invalid = 0
    # Write to a temporary file so an interrupted run never leaves a truncated corpus behind.
    temporary_path = output_dir / "documents.jsonl.tmp"
    with temporary_path.open("wt", encoding="utf-8") as output:
        for corpus_file in tqdm(corpus_files, "Concatenate corpora"):
            with corpus_file.open("rt", encoding="utf-8") as file:
                for line in file:
                    if not line.strip():
                        continue
                    try:
                        document = json.loads(line)
                        docno = str(document["docno"])
                    except (json.JSONDecodeError, KeyError, TypeError):
                        num_invalid += 1
                        continue
                    short_docno = docno[:DOCNO_LENGTH]
                    if docno == docnos.get(short_docno):
                        num_duplicates += 1
                        continue
                    if short_docno in docnos:
                        raise ValueError(
                            f"Docnos '{docnos[short_docno]}' and '{docno}' are not unique "
                            f"within their first {DOCNO_LENGTH} characters."
                        )
                    docnos[short_docno] = docno
                    document["docno"] = short_docno
                    output.write(json.dumps(document) + "\n")

    mapping_temporary_path = output_dir / "docno-mapping.jsonl.tmp"
    with mapping_temporary_path.open("wt", encoding="utf-8") as mapping_file:
        for short_docno, docno in docnos.items():
            mapping_file.write(json.dumps({"docno": short_docno, "original-docno": docno}) + "\n")
    temporary_path.replace(output_dir / "documents.jsonl")
    # Written last: a missing mapping file makes an interrupted run be redone.
    mapping_temporary_path.replace(output_dir / "docno-mapping.jsonl")

    if num_duplicates > 0:
        warn(f"Skipped {num_duplicates} documents with duplicate docnos.")
    if num_invalid > 0:
        warn(f"Skipped {num_invalid} invalid lines.")
    echo(f"Wrote {len(docnos)} documents from {len(corpus_files)} corpora to '{output_dir}'.")
    return output_dir


def find_index(path: Path) -> Path | None:
    """Return the directory containing `data.properties` below `path`, if any."""
    matches = sorted(path.rglob("data.properties"))
    return matches[0].parent if matches else None


def _run_tira_approach(
    approach: str,
    input_dir: Path,
    output_dir: Path,
    input_run: Path | None = None,
) -> None:
    """
    Run a TIRA approach locally in Docker. Its (very verbose) output is only
    surfaced if the execution fails.
    """
    from tira.check_format import _fmt
    from tira.io_utils import verify_tira_installation
    from tira.rest_api_client import Client

    captured_stdout = StringIO()
    captured_stderr = StringIO()
    with redirect_stdout(captured_stdout):
        status = verify_tira_installation(local_only=True)
    if status != _fmt.OK:
        raise RuntimeError(
            "The TIRA installation check failed, please get "
            "`tira-cli verify-installation --local-only` passing.\n"
            f"{captured_stdout.getvalue()}"
        )

    rmtree(output_dir, ignore_errors=True)
    output_dir.mkdir(parents=True)
    team, software = approach.split("/")[1:]
    try:
        with redirect_stdout(captured_stdout), redirect_stderr(captured_stderr):
            client = Client()
            details = client.public_system_details(team, software)
            client.local_execution.run(
                image=details.get("public_image_name") or details["tira_image_name"],
                command=details["command"],
                input_dir=input_dir,
                output_dir=output_dir,
                input_run=input_run,
                allow_network=False,
                forward_environment_variables=details.get("forward_environment_variable"),
            )
    except Exception as error:
        raise RuntimeError(
            f"Running '{approach}' via TIRA failed.\n--- stdout ---\n{captured_stdout.getvalue()}"
            f"\n--- stderr ---\n{captured_stderr.getvalue()}"
        ) from error


def build_index(
    input_dir: Path,
    output_dir: Path,
    approach: str = DEFAULT_APPROACH,
) -> Path:
    """
    Build an index of `input_dir/documents.jsonl` with a TIRA approach into
    `output_dir`. Returns the index directory.
    """
    _run_tira_approach(approach, input_dir, output_dir)
    index_dir = find_index(output_dir)
    if index_dir is None:
        raise RuntimeError(f"TIRA did not produce an index (no data.properties in '{output_dir}').")
    return index_dir


def write_queries(topics_path: Path, queries_path: Path) -> int:
    """
    Convert the course's topics XML to the `queries.xml` expected by the
    retrieval approaches (one `<query>` per topic, taken from the `<title>`).
    Returns the number of queries.
    """
    root = ET.Element("topics")
    # The topics file is trusted local course data.
    for topic in ET.parse(topics_path).getroot().iter("topic"):  # noqa: S314
        title = (topic.findtext("title") or "").strip()
        if not title:
            warn(f"Skipping topic {topic.get('number')} without a title.")
            continue
        element = ET.SubElement(root, "topic", attrib={"number": str(topic.get("number"))})
        ET.SubElement(element, "query").text = title
    queries_path.parent.mkdir(parents=True, exist_ok=True)
    ET.ElementTree(root).write(queries_path, encoding="unicode")
    return len(root)


def runs_dir(course_path: Path) -> Path:
    """The directory with the runs (`runs` in `config.json`, default `retrieval/runs`)."""
    config_path = course_path / "config.json"
    config = json.loads(config_path.read_text(encoding="utf-8")) if config_path.is_file() else {}
    return course_path / config.get("runs", "retrieval/runs")


def run_retrievers(
    course_path: Path,
    index_dir: Path,
    topics_path: Path,
    models: Sequence[str] = RETRIEVAL_MODELS,
    recompute: bool = False,
) -> dict[str, Path]:
    """
    Run the `tira-ir-starter-pyterrier` retrieval approaches `models` with the
    topics and the index as input. The run files are written to
    `retrieval/runs/<model>/output/run.txt`; existing ones are kept unless
    `recompute` is set.
    """
    input_dir = course_path / "retrieval" / "topics"
    num_queries = write_queries(topics_path, input_dir / "queries.xml")
    echo(f"Wrote {num_queries} queries to '{input_dir}'.")

    run_paths: dict[str, Path] = {}
    for model in tqdm(models, "Run retrieval"):
        output_dir = runs_dir(course_path) / model / "output"
        run_path = output_dir / "run.txt"
        if recompute or not run_path.is_file():
            _run_tira_approach(
                f"ir-benchmarks/tira-ir-starter/{model} (tira-ir-starter-pyterrier)",
                input_dir,
                output_dir,
                # The retrieval software appends "/index" to the given directory.
                input_run=index_dir.parent,
            )
        if not run_path.is_file():
            raise RuntimeError(f"'{model}' did not produce a run file at '{run_path}'.")
        run_paths[model] = run_path
    return run_paths


def run_retrieval(
    course_path: Path,
    approach: str = DEFAULT_APPROACH,
    recompute: bool = False,
) -> None:
    config = json.loads((course_path / "config.json").read_text(encoding="utf-8"))
    topics_path = course_path / config["topics"]
    if not topics_path.is_file():
        raise ValueError(f"Topics file '{topics_path}' does not exist.")

    index_output = course_path / "retrieval" / "index"
    index_dir = find_index(index_output) if index_output.exists() else None
    if recompute or index_dir is None:
        corpus_dir = concatenate_corpora(course_path, recompute=recompute)
        index_dir = build_index(corpus_dir, index_output, approach)
        echo(f"Built index at '{index_dir}'.")
    else:
        echo(f"Index already exists at '{index_dir}', use --recompute to rebuild.")

    run_paths = run_retrievers(course_path, index_dir, topics_path, recompute=recompute)
    echo(f"Wrote {len(run_paths)} runs to '{course_path / 'retrieval' / 'runs'}'.")


def pool_retrieval_runs(course_path: Path, pooling_depth: int) -> None:
    """
    Create `doccano-judgment-pool.jsonl` from the top `pooling_depth` documents
    of all runs in `retrieval/runs/*/output/run.txt` (including a manual run),
    taking the documents from `retrieval/concatenated-corpus`. Documents listed
    in the topics' `relevant_docnos` (original docnos) are added to the pools.
    An existing pool is never overwritten.
    """
    pool_path = course_path / "doccano-judgment-pool.jsonl"
    if pool_path.exists():
        echo(f"Exists '{pool_path}'. I do not override.")
        return

    config = json.loads((course_path / "config.json").read_text(encoding="utf-8"))
    team_mapping_path = course_path / config["team-mapping"]
    if not team_mapping_path.is_file() or not team_mapping_path.read_text(encoding="utf-8").strip():
        raise ValueError(
            f"'{team_mapping_path}' is empty: add one line per group, e.g. "
            '{"account": "ir-26-xyz", "topics": ["1"]}.'
        )
    # The topics file is trusted local course data.
    topics = ET.parse(course_path / config["topics"]).getroot().findall("topic")  # noqa: S314
    run_files = sorted(runs_dir(course_path).glob("*/output/run.txt"))
    if not run_files:
        raise ValueError(f"No runs found in '{course_path / 'retrieval' / 'runs'}'.")

    pool: dict[str, set[str]] = {str(t.get("number")): set() for t in topics}
    for run_file in run_files:
        with run_file.open("rt", encoding="utf-8") as file:
            for line in file:
                run_topic, _, docno, rank, *_ = line.split()
                if int(rank) <= pooling_depth and run_topic in pool:
                    pool[run_topic].add(docno)
    echo(f"Pooled {len(run_files)} runs at depth {pooling_depth}.")

    corpus_path = course_path / "retrieval" / "concatenated-corpus"
    original_to_short: dict[str, str] = {}
    with (corpus_path / "docno-mapping.jsonl").open("rt", encoding="utf-8") as file:
        for line in file:
            mapping = json.loads(line)
            original_to_short[mapping["original-docno"]] = mapping["docno"]
    for topic in topics:
        for original in (topic.findtext("relevant_docnos") or "").split(","):
            if original.strip() in original_to_short:
                pool[str(topic.get("number"))].add(original_to_short[original.strip()])

    wanted = set().union(*pool.values())
    docs: dict[str, dict] = {}
    with (corpus_path / "documents.jsonl").open("rt", encoding="utf-8") as file:
        for line in tqdm(file, "Load pooled documents"):
            document = json.loads(line)
            if document["docno"] in wanted:
                docs[document["docno"]] = document

    topic_info = {
        str(t.get("number")): {
            "query": (t.findtext("title") or "").strip(),
            "description": (t.findtext("description") or "").strip(),
            "narrative": (t.findtext("narrative") or "").strip(),
        }
        for t in topics
    }
    num_documents = 0
    temporary_path = pool_path.with_name(pool_path.name + ".tmp")
    with temporary_path.open("wt", encoding="utf-8") as output:
        with team_mapping_path.open("rt", encoding="utf-8") as file:
            for line in file:
                mapping = json.loads(line)
                for topic_id in mapping["topics"]:
                    for docno in sorted(pool[str(topic_id)]):
                        if docno not in docs:
                            echo(f"Skip document with id {docno}")
                            continue
                        text = docs[docno].get("text") or ""
                        output.write(
                            json.dumps(
                                {
                                    "group": mapping["account"],
                                    "query_id": str(topic_id),
                                    **topic_info[str(topic_id)],
                                    "doc_id": docno,
                                    "url": docs[docno].get("url"),
                                    "title": docs[docno].get("title"),
                                    "text": text[:7000] if len(text) >= 10 else "No Main Content",
                                }
                            )
                            + "\n"
                        )
                        num_documents += 1
    temporary_path.replace(pool_path)
    echo(f"Wrote {num_documents} documents to judge to '{pool_path}'.")

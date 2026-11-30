"""
Helper for creating the manual run (see "Create a manual run with an agent" in teaching.md).
Standard library only; run it directly with python3.

  manual_run_helper.py COURSE candidates TOPIC [--depth 50] [--top 30] [--chars 500]
  manual_run_helper.py COURSE find TOPIC REGEX [--chars 500] [--limit 20]
  manual_run_helper.py COURSE show DOCNO [--chars 3000]
  manual_run_helper.py COURSE validate
"""
import argparse
import json
import re
import sys
import xml.etree.ElementTree as ET
from collections import defaultdict
from pathlib import Path

RUN_PATH = Path("retrieval/runs/manual/output/run.txt")
NUM_DOCS = 15


def topics(course: Path) -> dict[str, dict[str, str]]:
    config = json.loads((course / "config.json").read_text(encoding="utf-8"))
    root = ET.parse(course / config["topics"]).getroot()  # trusted local course data
    return {
        t.get("number", ""): {
            "title": t.findtext("title") or "",
            "description": t.findtext("description") or "",
            "narrative": t.findtext("narrative") or "",
        }
        for t in root.iter("topic")
    }


def documents(course: Path):
    with (course / "retrieval/concatenated-corpus/documents.jsonl").open(encoding="utf-8") as file:
        for line in file:
            yield json.loads(line)


def snippet(doc: dict, chars: int) -> str:
    text = re.sub(r"\s+", " ", doc.get("text") or "")
    return f"[{doc['docno']}] {doc.get('title') or ''!r} {doc.get('url') or ''}\n    {text[:chars]}"


def print_topic(course: Path, topic: str) -> None:
    info = topics(course)[topic]
    print(f"TOPIC {topic}: {info['title']}\nDESCRIPTION: {info['description']}\nNARRATIVE: {info['narrative']}\n")


def candidates(course: Path, topic: str, depth: int, top: int, chars: int) -> None:
    scores: dict[str, float] = defaultdict(float)
    votes: dict[str, int] = defaultdict(int)
    for run in sorted((course / "retrieval/runs").glob("*/output/run.txt")):
        if run.parent.parent.name == "manual":
            continue
        for line in run.read_text(encoding="utf-8").splitlines():
            qid, _, docno, rank, *_ = line.split()
            if qid == topic and int(rank) <= depth:
                scores[docno] += 1 / (60 + int(rank))  # reciprocal rank fusion
                votes[docno] += 1
    best = sorted(scores, key=lambda d: -scores[d])[:top]
    wanted = set(best)
    found = {d["docno"]: d for d in documents(course) if d["docno"] in wanted}
    print_topic(course, topic)
    for docno in best:
        print(f"rrf={scores[docno]:.4f} runs={votes[docno]} {snippet(found[docno], chars)}")


def find(course: Path, topic: str, regex: str, chars: int, limit: int) -> None:
    pattern = re.compile(regex, re.IGNORECASE)
    print_topic(course, topic)
    count = 0
    for doc in documents(course):
        if pattern.search(doc.get("title") or "") or pattern.search(doc.get("url") or ""):
            print(snippet(doc, chars))
            count += 1
            if count >= limit:
                break


def show(course: Path, docno: str, chars: int) -> None:
    for doc in documents(course):
        if doc["docno"] == docno:
            print(snippet(doc, chars))
            return
    sys.exit(f"Unknown docno {docno}")


def validate(course: Path) -> None:
    expected = set(topics(course))
    corpus = {d["docno"] for d in documents(course)}
    ranked: dict[str, list[tuple[int, float, str]]] = defaultdict(list)
    errors = []
    for line in (course / RUN_PATH).read_text(encoding="utf-8").splitlines():
        qid, q0, docno, rank, score, tag = line.split()
        ranked[qid].append((int(rank), float(score), docno))
        if q0 != "Q0" or docno not in corpus:
            errors.append(f"topic {qid}: bad line {line!r}")
    for qid in sorted(expected | set(ranked)):
        entries = sorted(ranked.get(qid, []))
        if [e[0] for e in entries] != list(range(1, NUM_DOCS + 1)):
            errors.append(f"topic {qid}: ranks must be 1..{NUM_DOCS}, got {len(entries)} entries")
        if len({e[2] for e in entries}) != len(entries):
            errors.append(f"topic {qid}: duplicate docnos")
        if [e[1] for e in entries] != sorted((e[1] for e in entries), reverse=True):
            errors.append(f"topic {qid}: scores must not increase with rank")
        if qid not in expected:
            errors.append(f"unknown topic {qid}")
    print("\n".join(errors) or f"OK: {len(expected)} topics x {NUM_DOCS} documents")
    sys.exit(1 if errors else 0)


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("course", type=Path)
    sub = parser.add_subparsers(dest="command", required=True)
    p = sub.add_parser("candidates")
    p.add_argument("topic")
    p.add_argument("--depth", type=int, default=50)
    p.add_argument("--top", type=int, default=30)
    p.add_argument("--chars", type=int, default=500)
    p = sub.add_parser("find")
    p.add_argument("topic")
    p.add_argument("regex")
    p.add_argument("--chars", type=int, default=500)
    p.add_argument("--limit", type=int, default=20)
    p = sub.add_parser("show")
    p.add_argument("docno")
    p.add_argument("--chars", type=int, default=3000)
    sub.add_parser("validate")
    args = parser.parse_args()
    if args.command == "candidates":
        candidates(args.course, args.topic, args.depth, args.top, args.chars)
    elif args.command == "find":
        find(args.course, args.topic, args.regex, args.chars, args.limit)
    elif args.command == "show":
        show(args.course, args.docno, args.chars)
    else:
        validate(args.course)


if __name__ == "__main__":
    main()

import json
import time
from gzip import open as gzip_open
from os import environ
from pathlib import Path
from pandas import read_xml

from ir_datasets import load as irds_load
from tira.rest_api_client import Client
from tqdm import tqdm
from trectools import TrecPoolMaker, TrecRun, TrecQrel


def _fetch_passage_ids(doc_id: str) -> list[str]:
    from elasticsearch_dsl import Search, connections
    from elasticsearch_dsl.query import Prefix

    try:
        connections.get_connection()
    except KeyError:
        # FIXME: The Elasticsearch connection should not be hardcoded.
        connections.configure(
            default={
                "hosts": ["https://elasticsearch.srv.webis.de:9200"],
                "retry_on_timeout": True,
                "http_auth": (environ["ES_USER"], environ["ES_PASSWORD"]),
                "timeout": 30,
            }
        )

    # FIXME: The Elasticsearch index should not be hardcoded.
    results = (
        Search()
        .index("chatnoir_meta_complete_msmarco_document_v2.1_segmented")
        .query(Prefix(warc_trec_id=f"{doc_id}#"))
    )
    ids = {result.warc_trec_id for result in results}
    return sorted(ids)


def read_account_to_topics(path: Path):
    ret = {}
    with open(path / "topic-mapping.jsonl", "r") as f:
        for i in f:
            i = json.loads(i)
            if i["account"] in ret:
                raise ValueError(f"Duplicate account in topic mapping: {i['account']}")
            ret[i["account"]] = i["topics"]
    return ret

def read_tira_invites(invite_path: Path):
    if not invite_path.exists():
        with open(invite_path, "w") as f:
            f.write("{}")

    with open(invite_path, "r") as f:
        return json.load(f)

def to_xml_query(query):
    appendix = ""
    try:
        appendix = f"""  <description>{query.description}</description>
  <narrative>{query.narrative}</narrative>
"""
    except AttributeError:
        # Query has no description/narrative.
        pass

    return f""" <topic number="{query.query_id}">
  <query>
   {query.default_text()}
  </query>
  <original_query>
   <query_id>
     {query.query_id}
   </query_id>{appendix}
   <text>
     {query.default_text()}
   </text>
  </original_query>
 </topic>
"""

def to_jsonl_query(query):
    ret = {"qid": query.query_id, "query": query.default_text()}
    ret["original_query"] = ret.copy()
    return json.dumps(ret)

def subsample_corpus(qrels_path: Path, pooling_path: Path, pooling_depth: int):
    inputs_dir = pooling_path / 'subsampled-dataset' / 'inputs'
    truths_dir = pooling_path / 'subsampled-dataset' / 'truths'
    if (inputs_dir / 'documents.jsonl.gz').exists():
        return
    meta_data = json.load(open(pooling_path / 'metadata.json'))
    dataset = irds_load(meta_data['ir_datasets_id'])
    docs_store = dataset.docs_store()
    queries_dict = {}
    
    if dataset.has_queries():
        for i in dataset.queries_iter():
            if i.query_id in queries_dict:
                raise ValueError(f"Duplicate query ID: {i.query_id}")
            queries_dict[i.query_id] = i
    else:
        queries_df = read_xml(qrels_path.parent / 'topics.xml', dtype=str).rename(columns={"number": "query_id"})
        for _, i in queries_df.iterrows():
            i = i.to_dict()
            class TmpQuery():
                def __init__(self, i):
                    self.title = i["title"]
                    self.query_id = i["query_id"]
                    self.narrative = i["narrative"]
                    self.description = i["description"]

                def default_text(self):
                    return self.title

            i = TmpQuery(i)
            queries_dict[i.query_id] = i

    qrels = TrecQrel(qrels_path)
    query_ids = set([i for i in qrels.qrels_data['query'].unique()])
    qrels_run = TrecRun()
    qrels_run.run_data = qrels.qrels_data.copy()
    del qrels_run.run_data['rel']
    qrels_run.run_data["rank"] = 1
    qrels_run.run_data["rank"] = qrels_run.run_data.groupby("query")["rank"].cumsum()
    qrels_run.run_data["score"] = 1000 - qrels_run.run_data["rank"]

    runs = []
    for run in tqdm(pooling_path.glob("*-run.gz")):
        runs += [TrecRun(run)]

    runs += [qrels_run]
    pool = TrecPoolMaker().make_pool(runs, strategy='topX', topX=pooling_depth).pool
    all_docs = set()

    queries_jsonl_format = []
    queries_xml_format = []
    for q in pool.keys():
        if str(q) not in query_ids:
            continue

        queries_jsonl_format += [to_jsonl_query(queries_dict[q])]
        queries_xml_format += [to_xml_query(queries_dict[q])]

        for doc in pool[q]:
            all_docs.add(doc)

    inputs_dir.mkdir(exist_ok=True, parents=True)
    truths_dir.mkdir(exist_ok=True, parents=True)
    for json_file in [inputs_dir / 'queries.jsonl', truths_dir / 'queries.jsonl' ]:
        with open(json_file, 'w') as f:
            f.write('\n'.join(queries_jsonl_format))

    for xml_file in [inputs_dir / 'queries.xml', truths_dir / 'queries.xml' ]:
        with open(xml_file, 'w') as f:
            f.write('<topics>\n' + ''.join(queries_xml_format) + '\n</topics>')

    print('Docs:' + str(len(all_docs)))
    with gzip_open(inputs_dir / 'documents.jsonl.gz', 'wt') as f:
        for doc in tqdm(all_docs):
            try:
                doc_text = docs_store.get(doc).default_text()
            except Exception:
                print('skip due to error')
                continue
            f.write(json.dumps({"docno": doc, "text": doc_text}) + '\n')
            f.flush()


def create_group(
    invite_path: Path,
    tira_task_id: str,
    group_name: str,
    affiliation: str,
    country: str,
):
    all_invites = read_tira_invites(invite_path)
    tira = Client()
    if group_name not in all_invites:
        metadata_for_task = tira.metadata_for_task(tira_task_id)
        time.sleep(1)
        metadata_for_task = metadata_for_task["context"]["task"]
        allowed_teams = [
            i.strip() for i in metadata_for_task["allowed_task_teams"].split("\n")
        ] + [group_name]
        task_modification = {
            "featured": True,
            "require_registration": True,
            "require_groups": True,
            "restrict_groups": True,
            "task_teams": "\n".join(allowed_teams),
        }
        tira.modify_task(tira_task_id, task_modification)
        time.sleep(1)
        invite = tira.register_group(
            group_name,
            tira_task_id,
            name="no-name",
            email="no-mail",
            affiliation=affiliation,
            country=country,
        )
        all_invites[group_name] = invite

        with open(invite_path, "w") as f:
            f.write(json.dumps(all_invites))
        all_invites = read_tira_invites(invite_path)
        time.sleep(8)

    print(
        group_name
        + ": "
        + json.dumps(all_invites[group_name]["context"]["created_group"])
    )

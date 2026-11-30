# For teachers

The following documentation describes how to use the integrated `teaching-ir` CLI tool to automate most of the administrative tasks of the IR lab.

Please also refer to the `teaching-ir` command's help (i.e., run `teaching-ir --help`) for more detailed options.

## Installation

1. Install [Python 3](https://python.org/downloads/).
2. Create and activate a virtual environment:

    ```shell
    python3 -m venv venv/
    source venv/bin/activate
    ```

3. Install dependencies:

    ```shell
    pip install -e .
    ```


## Setting up a directory with configurations etc. (usually in Ceph)

Create a new directory (usually on Ceph) with the basic configuration files used by all later steps:

```shell
teaching-ir init-directory <PATH-TO-COURSE-DIRECTORY> <COURSE-NAME>
```

COURSE-NAME identifies this course's run (e.g., `wise-2026`) and is later used as the Docker image tag for the ChatNoir image built by `build-chatnoir`.

Run `teaching-ir init-directory --help` for the available options. All subsequent `teaching-ir` commands operate on this directory.

## Setting up document collection submissions

> TODO: Link a Google Forms template.

## Converting and merging submitted document collections

> TODO: Describe CSV download from Google Sheets.

After having downloaded the CSV file of the corpora submissions from Google, download the submitted `documents.jsonl` files from Google Drive and convert them like so:

```shell
teaching-ir convert-documents-csv /path/to/documents.csv <PATH-TO-COURSE-DIRECTORY>/corpora/
```

Files uploaded via the Google Form are private to the form owner, so the command cannot download them as is. Make the uploads temporarily public while running the command:

1. In the Google Form, open the *Responses* tab and click *View in Drive* (or *View folder*) to open the uploads folder (named like `<FORM-TITLE> (File responses)` in the form owner's *My Drive*).
2. Right-click the folder, choose *Share* → *Share*, set *General access* to *Anyone with the link* (Viewer), and click *Done*. The files in the folder and its sub-folders inherit this setting.
3. Run the command above. Downloaded files are cached in `.drive_cache/` in the current directory, so re-runs do not need the folder to be public again.
4. Set *General access* of the folder back to *Restricted*.

This creates one sub-directory per submitted corpus (with its `documents.jsonl` and `metadata.yml`), plus a merged `documents.jsonl` and `metadata.yml` for the joined document collection. Use `--release` (and optionally `--coauthors-path coauthors.txt`) to only export the document collections with consent to release and without author information (just as for the [topics below](#topics-for-public-release)).

## Setting up ChatNoir for the submitted document collections

After you have bundled the document collections, next, build the ChatNoir indexes and container to be deployed for data exploration:

```shell
teaching-ir build-chatnoir <PATH-TO-COURSE-DIRECTORY>
```

This starts an all-in-one ChatNoir container, indexes all the corpora above
into it, then commits the result to a Docker image (tagged with this
course's course-name) and removes the container again. The command's
output tells you how to start that image locally and how to push it
(e.g., to `ghcr.io`) so others can use it.

It also writes a Kubernetes manifest (Deployment, Service, Ingress) to
`kubernetes.yaml` in the course directory, exposing the search UI and the
cache/document view on two public hostnames. Once the image has been
pushed, deploy it with:

```shell
kubectl apply -f <PATH-TO-COURSE-DIRECTORY>/kubernetes.yaml
```

## Setting up topic submission

> TODO: Link a Google Forms template.

## Collecting and converting topics

Now, we want to export the topics from Google Forms and convert it to a machine-readable, TREC-compatible XML format.

> TODO: Describe CSV download from Google Sheets.

After having downloaded the CSV file from Google, convert the topics to an XML file like so:

```shell
teaching-ir convert-topics-csv-to-xml /path/to/topics.csv topics.xml
```

The script will convert the ChatNoir URLs back to the document IDs and assign topic IDs based on the submission timestamp.

### Topics for public release

Optionally, if you want to release the topics, export the consent-filtered and anonymized release version:

```shell
teaching-ir convert-topics-csv-to-xml --release /path/to/topics.csv topics-release.xml
```

To also export a list of all students who wanted to be listed as coauthors of the released topics file, run:

```shell
teaching-ir convert-topics-csv-to-xml --release --coauthors-path coauthors.txt /path/to/topics.csv topics-release.xml
```

This will then also export a list with newline-separated names of coauthors to include.


## Build a retrieval index and run retrieval models over all document collections

Concatenate all `documents/<id>/documents.jsonl` files (skipping duplicate docnos) to `retrieval/concatenated-corpus/documents.jsonl` (docnos truncated to their first 45 characters, which must stay unique, with the mapping to the original docnos in `docno-mapping.jsonl` next to it; this works around the retrieval software truncating longer docnos in its runs), build a PyTerrier index of them with TIRA/TIREx, and run 14 `tira-ir-starter-pyterrier` retrieval models (BM25, DFIC, DFIZ, DFR_BM25, DFRee, DFReeKLIM, DirichletLM, DLH, DPH, Hiemstra_LM, IFB2, LGD, PL2, TF_IDF) with the index and the course topics (`topics` in `config.json`, using each topic's `<title>`) as input. Needs Docker; check with `tira-cli verify-installation --local-only`:

```shell
teaching-ir run-retrieval <PATH-TO-COURSE-DIRECTORY>
```

The index is written to `retrieval/index/` and the runs to `retrieval/runs/<model>/output/run.txt`; pass `--recompute` to redo the concatenation and index and rerun all models (otherwise existing results are reused).

### Create a manual run with an agent

After `run-retrieval` has finished, a coding agent can produce a manual run as an additional baseline. Give it the following instructions (replace `COURSE` with the course directory, e.g., `ir-ws26`):

> Create a manual run for all topics of `COURSE` and write it to `COURSE/retrieval/runs/manual/output/run.txt`.
>
> Inputs: the topics (file named by `topics` in `COURSE/config.json`; use title, description, and narrative), the 14 automatic runs in `COURSE/retrieval/runs/*/output/run.txt`, the corpus `COURSE/retrieval/concatenated-corpus/documents.jsonl` (`docno`/`url`/`title`/`text` per line), and the PyTerrier index in `COURSE/retrieval/index/`. Use `scripts/manual_run_helper.py COURSE ...` (Python standard library only; `candidates TOPIC` shows the documents most retrieved by the automatic runs, fused via reciprocal rank; `find TOPIC REGEX` searches titles/URLs; `show DOCNO` prints a document). You may also use grep or the index to find documents the automatic runs missed.
>
> For **every** topic, go through the candidates and actually read them. Judge each against the topic's description and narrative (respect what the narrative marks as not relevant), and select **exactly 15 distinct documents** that are relevant. Rank them by their probability of being relevant (most probably relevant first).
>
> Write one line per selected document in TREC format `TOPIC Q0 DOCNO RANK SCORE manual-agent`, with `RANK` from 1 to 15 and `SCORE` your estimated probability of relevance (between 0 and 1, not increasing with rank). Do not invent docnos, and do not fill topics with documents you have not read. Finally, run `python3 scripts/manual_run_helper.py COURSE validate` and fix all reported problems.


## Run the pooling

If you want to look at some recent iterations of this pattern, please have a look here: [https://github.com/OpenWebSearch/wows-code/tree/main/ecir26/collection#setting-up-doccano-step-by-step](https://github.com/OpenWebSearch/wows-code/tree/main/ecir26/collection#setting-up-doccano-step-by-step).

Create top-k pools of documents from the runs of `run-retrieval` (all `retrieval/runs/*/output/run.txt`, including a [manual run](#create-a-manual-run-with-an-agent)), with the documents taken from `retrieval/concatenated-corpus`. Run [`run-retrieval`](#build-a-retrieval-index-and-run-retrieval-models-over-all-document-collections) first.

Please make sure that the `config.json` file contains the following details (written by `init-directory`; `runs` is where `run-retrieval` writes the runs):

```json
{
    "topics": "THE_NAME_OF_THE_TOPICS_FILE",
    "runs": "retrieval/runs",
    "team-mapping": "topic-mapping.jsonl"
}
```

Please create a file `topic-mapping.jsonl` with lines like:

```json
{"account": "ir-25-fsu-51", "topics": ["51"]}
```

Documents listed in the topics' `relevant_docnos` (original docnos) are added to the pools. Now, you can run the pooling

```shell
teaching-ir pool-documents --pooling-depth XX directory
```

## Prepare relevance judgments on Doccano

We also include tools that ease uploading pooled documents and downloading relevance judgments to/from the Doccano annotation platform.

Create a file `doccano-label-configs.json` with contents like:

```json
[
  {
    "id": 11340,
    "text": "Not Relevant (0)",
    "prefixKey": null,
    "suffixKey": "0",
    "backgroundColor": "#D33115",
    "textColor": "#ffffff"
  },
  {
    "id": 11351,
    "text": "Relevant (1)",
    "prefixKey": null,
    "suffixKey": "1",
    "backgroundColor": "#194D33",
    "textColor": "#ffffff"
  }
]
```

Simply prepare the relevance judgments in Doccano like so:

```shell
teaching-ir prepare-relevance-judgments --doccano-url https://doccano.web.webis.de/ --doccano-username <USERNAME> --doccano-password <PASSWORD> <PREFIX> doccano-judgment-pool.jsonl
```

This will use the pooled documents from the `doccano-judgment-pool.jsonl` file to create for each account of the `topic-mapping.jsonl` file an account to log in to Doccano together with the batch of query-document pairs to judge.

The student teams can now work on their relevance judgments.

## Export relevance judgments

Export the relevance judgments as [qrels](https://trec.nist.gov/data/qrels_eng/) from Doccano like so:

```shell
teaching-ir export-relevance-judgments --doccano-url https://doccano.web.webis.de/ --doccano-username <USERNAME> --doccano-password <PASSWORD> <PREFIX> directory
```

## Clean up

Once the semester is over and when you have exported all data, clean up the projects and users on Doccano like so:

```shell
teaching-ir clean-up <PREFIX>
```

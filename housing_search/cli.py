import argparse
import json
import sys

from housing_search import NOT_LEGAL_ADVICE
from housing_search.answer import answer_question
from housing_search.ingest import ingest_all
from housing_search.openai_client import OpenAIClient
from housing_search.report import results_table
from housing_search.search import METHODS, build_index, load_index
from housing_search.sources import download_all

DEFAULT_CHUNK_WORDS = 0


def command_download(args):
    download_all()


def command_ingest(args):
    print(f"{ingest_all()} pages extracted")


def command_index(args):
    index = build_index(args.chunk_words, OpenAIClient())
    print(f"{len(index.chunks)} chunks indexed at {args.chunk_words} words")


def print_hits(hits):
    for hit in hits:
        print(f"{hit['doc']} page {hit['page']}: {hit['text'][:110]}...")


def command_search(args):
    index = load_index(args.chunk_words, with_vectors=args.method != "keyword")
    vector = None if args.method == "keyword" else OpenAIClient().embed([args.question])[0]
    print_hits(index.search(args.question, args.method, k=args.k, query_vector=vector))
    print(NOT_LEGAL_ADVICE)


def command_ask(args):
    client = OpenAIClient()
    index = load_index(args.chunk_words)
    hits = index.search(args.question, args.method, k=5, query_vector=client.embed([args.question])[0])
    result = answer_question(args.question, hits, client)
    print(result["text"])
    if not result["answered"]:
        print(NOT_LEGAL_ADVICE)


def command_sweep(args):
    from housing_search.evalrun import run_chunk_sweep
    print(json.dumps(run_chunk_sweep(OpenAIClient(), args.sizes), indent=1))


def command_eval(args):
    from housing_search.evalrun import run_evaluation
    results = run_evaluation(OpenAIClient(), args.chunk_words, args.runs)
    print(results_table(results))


def command_report(args):
    from housing_search.evalrun import load_results
    print(results_table(load_results(args.file)))


def build_parser():
    parser = argparse.ArgumentParser(prog="housing-search", description="Search NYC housing documents and answer from them.")
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("download").set_defaults(run=command_download)
    commands.add_parser("ingest").set_defaults(run=command_ingest)
    index = commands.add_parser("index")
    index.add_argument("--chunk-words", type=int, default=DEFAULT_CHUNK_WORDS)
    index.set_defaults(run=command_index)
    search = commands.add_parser("search")
    search.add_argument("question")
    search.add_argument("--method", choices=METHODS, default="hybrid")
    search.add_argument("--k", type=int, default=5)
    search.add_argument("--chunk-words", type=int, default=DEFAULT_CHUNK_WORDS)
    search.set_defaults(run=command_search)
    ask = commands.add_parser("ask")
    ask.add_argument("question")
    ask.add_argument("--method", choices=METHODS, default="hybrid")
    ask.add_argument("--chunk-words", type=int, default=DEFAULT_CHUNK_WORDS)
    ask.set_defaults(run=command_ask)
    sweep = commands.add_parser("sweep", help="compare chunk sizes on the dev questions, retrieval only")
    sweep.add_argument("--sizes", type=int, nargs="+", default=[0, 250, 120])
    sweep.set_defaults(run=command_sweep)
    evaluate = commands.add_parser("eval", help="run every question through every method and save the results")
    evaluate.add_argument("--chunk-words", type=int, default=DEFAULT_CHUNK_WORDS)
    evaluate.add_argument("--runs", type=int, default=3)
    evaluate.set_defaults(run=command_eval)
    report = commands.add_parser("report")
    report.add_argument("--file", default="latest.json")
    report.set_defaults(run=command_report)
    return parser


def main(argv=None):
    args = build_parser().parse_args(argv)
    args.run(args)


if __name__ == "__main__":
    sys.exit(main())

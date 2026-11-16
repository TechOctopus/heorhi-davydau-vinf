import argparse
import importlib
import json
import logging

from crawler import CrawlStopped

# Imported on use: the Spark and PyLucene containers have different libraries.
COMMANDS = {"crawl": ("crawler", "crawl"), "stats": ("stats", "corpus_stats"), "extract": ("extractor", "extract"),
            "index": ("indexer", "build_index"), "tokens": ("stats", "count_tokens"),
            "spark-extract": ("spark_jobs", "spark_extract"), "wiki": ("spark_jobs", "spark_wiki"),
            "join": ("spark_jobs", "spark_join"), "lucene-index": ("lucene_index", "build_lucene_index")}
SEARCHES = {"search": ("indexer", "search"), "lucene-search": ("lucene_index", "lucene_search")}


def main():
    parser = argparse.ArgumentParser(description="Paintings search engine over WikiArt data.")
    parser.add_argument("command", choices=[*COMMANDS, *SEARCHES])
    parser.add_argument("query", nargs="*", help="query (search and lucene-search only)")
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    module, function = {**COMMANDS, **SEARCHES}[args.command]
    command = getattr(importlib.import_module(module), function)
    try:
        if args.command in SEARCHES:
            print(command(" ".join(args.query)))
            return 0
        summary = command()
    except KeyboardInterrupt:
        print("\nStopped. Progress saved; run the same command to resume.")
        return 0
    except (CrawlStopped, OSError) as error:
        logging.error("%s", error)
        return 1
    print(json.dumps(summary, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

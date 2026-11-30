# heorhi davydau vinf project

Paintings search engine over WikiArt and English Wikipedia (FIIT STU, VINF)

## Run

```bash
uv sync --locked                                         # install dependencies
nohup uv run src/main.py crawl >> data/crawl.log 2>&1 &  # crawl; rerun to resume
uv run src/main.py extract                               # pages -> data/artworks.tsv
uv run src/main.py index                                 # own index -> data/index/
uv run src/main.py search van gogh sunflowers            # top 10 by idf and iaf
uv run src/main.py search 'impressionism AND paris NOT post'  # AND, OR, NOT, +word, -word, ( )
uv run src/main.py stats                                 # crawl and index statistics
uv run src/main.py tokens                                # tiktoken counts (~15 min)
uv run python -m unittest discover -s tests -v           # extractor tests
```

Spark and Lucene run in Docker, see below.

## Crawl (`data/wikiart/`)

Starts from the WikiArt artist lists in `SEEDS` (`src/crawler.py`). Ctrl+C stops it; the same command continues.

| File | Content |
|---|---|
| `frontier.txt` | discovered URLs (append-only) |
| `pages.tsv` | one row per fetched URL (append-only) |
| `artists.txt` | artists from the seed lists |
| `raw/*.html` | raw HTML, named by SHA-256 of the URL |
| `summary.json` | statistics |

## Records and own index

`extract` writes one row per artwork page to `data/artworks.tsv`, fields found with regexes
(`src/extractor.py`). Tests compare `tests/pages/` with `tests/pages/expected.tsv`.

`index` writes `data/index/postings.tsv` (term, df, af, `doc:tf`) and `documents.tsv`
(url, vector length); rebuild it after `extract`. `search` ranks by tf-idf (lecture 06) with two weights:

- `idf = log10(N / df)`, N = documents;
- `iaf = log10(A / af)`, A = artists: a word is specific when few artists use it.

Words are optional by default (OR), as in Lucene. `AND` or `+word` makes a word required, `NOT` or
`-word` excludes it, parentheses group words: `romanticism AND (shipwreck OR storm)`. Only documents
that satisfy the query are ranked; excluded words do not change the score.

## Spark (`data/spark/`)

Official `apache/spark:4.3.0` image, 9 GB memory limit. Run `spark-extract`, `wiki`, `join` in this order:

```bash
curl -L -C - --create-dirs -o data/wiki/enwiki-20261001-pages-articles.xml.bz2 \
  https://dumps.wikimedia.org/enwiki/20261001/enwiki-20261001-pages-articles.xml.bz2
docker build -t vinf-spark .
docker run --rm --memory=9g --memory-swap=9g --user "$(id -u):$(id -g)" -e HOME=/tmp \
  -v /etc/passwd:/etc/passwd:ro -v "$PWD/data:/app/data" vinf-spark join
```

| Output | Content |
|---|---|
| `artworks/` | same rows as `artworks.tsv` |
| `wiki/redirects/` | all redirects of the dump |
| `wiki/pages/` | parsed candidate articles (`src/wiki.py`) |
| `wiki/links/` | Wikipedia page of every artist, artwork, style and museum |
| `artworks_wiki/` | artwork records + Wikipedia attributes |

Outputs are directories of `part-*` files with headerless TSV.

## Lucene (`data/lucene/`)

Named `coady/pylucene` container with the repository mounted:

```bash
docker run -it --name pylucene --memory=4g --user "$(id -u):$(id -g)" -e HOME=/tmp \
  -v /etc/passwd:/etc/passwd:ro -v "$PWD":/app -w /app coady/pylucene bash
docker start -i pylucene                     # next time
python src/main.py lucene-index              # artworks_wiki -> data/lucene/
python src/main.py lucene-search 'artist:"vincent van gogh" AND sunflowers'
```

Fields (`src/lucene_index.py`): text (`title`, `tags`, `artist_birth_place`, …), exact values
(`style`, `genre`, `museum_wiki`, …) and numbers (`year_from`, `year_to`, `artist_birth_year`, …).
Words without a field search `all` (the text of the old index), `style` and `genre`.

Queries: `AND`/`OR`/`NOT`, `field:value`, `"phrase"`, `"woman umbrella"~3`,
`year_from:[1850 TO 1900]`, `artist:gaugin~1`, `sunflow*`.

import time

import lucene

from crawler import DATA, read_lines
from indexer import TEXT_FIELDS
from wiki import JOINED_FIELDS

JOINED = DATA.parent / "spark" / "artworks_wiki"
LUCENE_INDEX = DATA.parent / "lucene"
TEXT = ["title", "artist", "original_title", "place", "location", "period", "series", "theme", "tags",
        "description", "artist_birth_place", "artist_description", "artist_movement", "artist_categories",
        "artist_abstract", "artwork_abstract", "museum_location"]
# Exact values: style:impressionism does not match Post-Impressionism.
KEYWORD = ["url", "artist_id", "style", "genre", "media", "artist_wiki", "style_wiki", "museum_wiki"]
LISTS = {"style", "genre", "media", "style_wiki"}
INTS = ["year_from", "year_to", "artist_birth_year", "artist_death_year"]
STORED = ["artist_wikipedia", "date", "dimensions", "wikipedia", "artist_birth_date", "artwork_wiki"]
ALL = TEXT_FIELDS + ["artwork_abstract"]
# One text field keeps one df per word; with separate fields a word rare in titles ("d") outweighed the rest.
DEFAULT_FIELDS = ["all", "style", "genre"]


def start_vm():
    if not lucene.getVMEnv():
        lucene.initVM(vmargs=["-Djava.awt.headless=true"])


def analyzer():
    from java.util import HashMap
    from org.apache.lucene.analysis.custom import CustomAnalyzer
    from org.apache.lucene.analysis.miscellaneous import PerFieldAnalyzerWrapper

    # Apostrophes split words as in the old index (d'Orsay -> d orsay); the minimal stemmer only removes
    # plurals, Porter would turn impressionism into impression.
    words = (CustomAnalyzer.builder()
             .addCharFilter("patternReplace", ["pattern", "['’`]", "replacement", " "])
             .withTokenizer("standard", []))
    for name in ("lowercase", "asciiFolding", "englishMinimalStem"):
        words = words.addTokenFilter(name, [])
    keyword = CustomAnalyzer.builder().withTokenizer("keyword", [])
    for name in ("lowercase", "asciiFolding"):
        keyword = keyword.addTokenFilter(name, [])
    keyword = keyword.build()
    per_field = HashMap()
    for field in KEYWORD:
        per_field.put(field, keyword)
    return PerFieldAnalyzerWrapper(words.build(), per_field)


def read_joined(source=JOINED):
    for part in sorted(source.glob("part-*")):
        for line in read_lines(part):
            record = dict(zip(JOINED_FIELDS, line.split("\t")))
            record["artist_id"] = record["url"].split("/")[4]
            yield record


def document(record, normalize):
    from org.apache.lucene.document import Document, Field, IntPoint, StoredField, StringField, TextField

    doc = Document()
    for field in TEXT:
        if record[field]:
            doc.add(Field(field, record[field], TextField.TYPE_STORED))
    doc.add(Field("all", " ".join(record[field] for field in ALL), TextField.TYPE_NOT_STORED))
    for field in KEYWORD:
        if record[field]:
            doc.add(StoredField(field, record[field]))
            values = record[field].split(", ") if field in LISTS else [record[field]]
            for value in values:
                doc.add(StringField(field, normalize(field, value), Field.Store.NO))
    for field in INTS:
        if record[field]:
            doc.add(IntPoint(field, int(record[field])))
            doc.add(StoredField(field, record[field]))
    for field in STORED:
        if record[field]:
            doc.add(StoredField(field, record[field]))
    return doc


def build_lucene_index(source=JOINED, target=LUCENE_INDEX):
    start_vm()
    from java.nio.file import Paths
    from org.apache.lucene.index import IndexWriter, IndexWriterConfig
    from org.apache.lucene.search.similarities import ClassicSimilarity
    from org.apache.lucene.store import FSDirectory

    started = time.perf_counter()
    words = analyzer()
    config = IndexWriterConfig(words).setOpenMode(IndexWriterConfig.OpenMode.CREATE)
    config.setSimilarity(ClassicSimilarity())
    writer = IndexWriter(FSDirectory.open(Paths.get(str(target.resolve()))), config)
    # StringField is not analyzed, so its values get the same normalization as keyword queries.
    normalize = lambda field, value: words.normalize(field, value).utf8ToString()
    count = 0
    for record in read_joined(source):
        writer.addDocument(document(record, normalize))
        count += 1
    writer.commit()
    writer.close()
    return {"documents": count, "seconds": round(time.perf_counter() - started, 1),
            "bytes": sum(path.stat().st_size for path in target.iterdir()), "output": str(target)}


def query_parser(words):
    from java.lang import Integer
    from java.text import NumberFormat
    from java.util import HashMap, Locale
    from org.apache.lucene.queryparser.flexible.standard import StandardQueryParser
    from org.apache.lucene.queryparser.flexible.standard.config import PointsConfig, StandardQueryConfigHandler

    parser = StandardQueryParser(words)
    # setMultiFields(CharSequence[]) cannot be called through JCC.
    parser.getQueryConfigHandler().set(StandardQueryConfigHandler.ConfigurationKeys.MULTI_FIELDS,
                                       lucene.JArray("string")(DEFAULT_FIELDS))
    # Without points config, year_from:[1850 TO 1900] would compare numbers as text.
    number = NumberFormat.getIntegerInstance(Locale.ROOT)
    number.setGroupingUsed(False)
    points = HashMap()
    for field in INTS:
        points.put(field, PointsConfig(number, Integer.class_))
    parser.setPointsConfigMap(points)
    return parser


def lucene_search(query, index=LUCENE_INDEX, limit=10):
    start_vm()
    from java.nio.file import Paths
    from org.apache.lucene.index import DirectoryReader
    from org.apache.lucene.search import IndexSearcher
    from org.apache.lucene.search.similarities import ClassicSimilarity
    from org.apache.lucene.store import FSDirectory

    reader = DirectoryReader.open(FSDirectory.open(Paths.get(str(index.resolve()))))
    searcher = IndexSearcher(reader)
    searcher.setSimilarity(ClassicSimilarity())
    started = time.perf_counter()
    parsed = query_parser(analyzer()).parse(query, None)
    found = searcher.search(parsed, limit)
    total = searcher.count(parsed)  # found.totalHits stops counting at 1000
    milliseconds = (time.perf_counter() - started) * 1000
    stored = searcher.storedFields()
    lines = [f"Query: {query}", f"Lucene: {parsed}",
             f"{total} matching documents, found in {milliseconds:.1f} ms", ""]
    for place, hit in enumerate(found.scoreDocs, 1):
        doc = stored.document(hit.doc)
        lines.append(f"{place:2}. {hit.score:.4f}  {doc.get('title')} - {doc.get('artist')}, "
                     f"{doc.get('date') or '?'} ({doc.get('style') or '?'})  {doc.get('url')}")
        details = [f"{label}: {doc.get(field)}" for label, field in (
            ("museum", "location"), ("artist born", "artist_birth_place"), ("movement", "artist_movement"))
            if doc.get(field)]
        if details:
            lines.append("    " + "; ".join(details))
    reader.close()
    return "\n".join(lines)

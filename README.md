# Swarmholler

Search a local book catalog by title, author or MD5. The browser and CLI read the same SQLite database. Ordinary searches work offline.

```sh
./swarmholler --open
./swarmholler --author 'Le Guin' --title darkness
./swarmholler 'cryptograph*' --json -n 5
```

On macOS you can also double-click **Swarmholler.command**. The web interface only listens on loopback. Stop it with Ctrl-C in its terminal.

## Build the catalog

Use Python 3.11 or newer with SQLite FTS5, curl and about 11 GiB free. Run from the checkout. DuckDB is needed only for importing Parquet.

```sh
python3 -m venv .venv
.venv/bin/python -m pip install duckdb==2.0.1
.venv/bin/python fetch.py
.venv/bin/python build.py
python3 -m unittest
```

The importer checks each of the 18 Parquet shards against its pinned SHA-256. The [third-party Z-Library snapshot](https://huggingface.co/datasets/P1ayer-1/annas-archive-index) has 11,783,153 records with additions through August 2022. The [Project Gutenberg catalog](https://www.gutenberg.org/cache/epub/feeds/pg_catalog.csv.gz) changes over time. The initial build included 78,518 Gutenberg texts. These are source records, including duplicates, missing fields and occasional bad data. Positive source IDs refer to Z-Library and negative IDs encode Gutenberg numbers.

The first build produced a 1.71 GiB database. Keep the roughly 4.3 GiB of inputs for rebuilding or mapping releases. To run elsewhere, copy the database alongside the code. Build updates in a fresh directory. A failed build can leave an incomplete building.db.

Search matches all supplied words in catalog order with optional trailing prefix stars. Text without word boundaries may require a prefix from the beginning of the indexed token. Only the source's md5 field is indexed. The separately reported hash can differ.

## Optional release metadata

Given a local [inventory snapshot](https://web.archive.org/web/20261210013814id_/https://annas-archive.gl/dyn/torrents.json), join exact release names to infohashes. Restart the local server after building the mapping.

```sh
.venv/bin/python map_torrents.py /path/to/torrents.json
./swarmholler --json 'elliptic curves'
./swarmholler --manifest "$MD5" --source-id "$SOURCE_ID"
```

The December 10 inventory matched 5,998,794 records across 126 releases. Supply source_id from the JSON result if a hash occurs in several releases. The manifest command uses aria2c to check the infohash and identify a numeric file path. It consults the cache first, then Wayback over HTTPS. Add --peers to use public BitTorrent discovery instead of Wayback on a cache miss. Peers can see your IP and the requested infohash. Neither mode requests book content. Archive availability and peer coverage vary. A path match does not verify the contents of a book.

## Optional Scry lookup

```sh
./swarmholler --scry -a 'Le Guin' -t darkness
```

This CLI option sends search terms to Scry using SCRY_API_KEY or ~/.scry-key. Queries can use account credits. It searches the file-backed portion of books.catalog, up to 100 results per call. Scry results are separate from the local index.

The repository contains code and source checksums. Catalog data, manifests and credentials stay outside version control.

## Retrieve a mapped book

Use this for material you have permission to download. Install aria2 and build the release mapping above. Inspect the catalog results to get the MD5 and positive source ID for the edition you want.

```sh
./swarmholler --json --title "$TITLE"
./swarmholler --get "$MD5" --source-id "$SOURCE_ID" --output-dir ./downloads
```

This contacts a public BitTorrent swarm, which exposes your IP and the release infohash to peers. The client may upload pieces during transfer. It stops seeding on completion. The --peers switch controls discovery of the manifest only. The payload always uses BitTorrent.

The client verifies the manifest infohash and requires a unique numeric file path for the source ID. It requests the selected file, including any overlapping pieces, in temporary storage. The default transfer timeout is 600 seconds. Set --timeout to change it. Only a file matching both the manifest length and catalog MD5 is kept. The output is named by MD5 and extension. Existing files are never replaced. This checks consistency with the catalog and does not establish authorship or file safety. Incomplete transfers are discarded. Availability depends on active peers.

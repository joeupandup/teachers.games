# Lesson search generation

MariaDB is the store of record. The serving process reads a derived index of
listed, editor-reviewed versions. The builder uses the same tables on SQLite
for development and tests. It never uses a SQL full-text query for ranking.

The design supplies the taxonomy, token rules, detectors and ranker. The port
uses CMUdict 1.1.3 for English dictionary membership and Jieba 0.42.1 for
Mandarin word boundaries. The checked-in Unicode conversion table keeps the
typed text and its lookup forms separate. The package does not need the
operating system word lists or the macOS segmenter.

## Building and serving

Use the portal's configured environment and run `python -B scripts/build_lesson_search.py`
for the read-only database identity and epoch. Schedule the verified command
with `--build --expect-database <identity>` once a minute. The job closes
its database transaction before ranking and uses a nonblocking builder lock.
It reads the current eligibility
epoch and the eligible versions, builds the projection, and publishes a new
file. Record changes touch one eligibility epoch and write the affected public
ID in the same database transaction. A listing or a changed version should
appear in the next generation, within two minutes. A withdrawal denies the
affected ID from the older generation immediately. A direct Lesson page checks
the database again, including owner status and revocations.

The generation is named `lesson-search.jsonl`. Its first line holds the
format `cbg-lesson-search/1`, sequence, eligibility epoch, ranking date, and
projection and posting counts. Next come the public projections in public ID
order. A projection describes one version. Its zero-based line position is
the ordinal used in the postings. Each following line has a posting key and a
value. Sparse values are ordered ordinal lists. Dense values are base64
bitmaps in little-endian byte order. The file also contains ranking features
and contains neither private Lesson IDs nor private notes. It lives in the
server's storage, outside publicly served files.

The builder writes one temporary generation in the destination directory,
flushes it, and atomically replaces the previous file. The publication lock
serialises competing writes. An older epoch, or an older sequence in the same
epoch, cannot displace a newer generation. A request uses one complete
generation. The worker caches one generation and discards it when a new file
appears. During handover, a request already in flight may still hold the old
generation until it finishes. The serving job must account for the memory of
both at rollover. Every worker serving the library holds its own copy, so the
host gate must record the actual worker count and memory per worker. Host
limits at 200,000 representative lessons have yet to be measured locally or
on the host as deployment evidence.

## Ranking features

The tier comes from the visible reading and precedes score. An exact result
matches every slot. A named category or alignment carries one slot. A matching
grade or AND text condition carries half a slot. The index selects at most
1,000 candidates across all interpretations and suggestions. A known group
of near copies has up to three candidate places when the cap applies. Section
and filter counts use the eligible masks before folding and pagination.

| Feature | Full scoring weight | Indexed score, in units of 1/500 |
|---|---:|---:|
| Best category strength and mean requested strength | 70% and 30% of facet weight | same using strength at 0.001 precision |
| Facet weights | topic, grammar, phonics 10, book 12, type and game fit 6, first day 8, primary subject 5 | full weight × 500 |
| A matching category named in the title | up to 1, weighted by title variety | 500 |
| Alignment, or unit without a book | up to 12, or 2 | up to 6,000, or 1,000 |
| Grade match, adjacent grade or missing grade | 3, 1.2 or 0.5, with −1 for the other grades | 2,000, 1,100 or 750 above the nonmatching baseline |
| A grammar or phonics focus in a topic-only search | −1.5 | 750 for the complementary mask |
| English instruction in a bilingual reading | 1.5, with −3 for other languages | 2,250 above the other-language baseline |
| Skill, level, subject and soft lesson type | up to 1.5, 1.5, 1 and 1.5 | up to 750, 750, 500 and 750 |
| Short-lesson intent | 0.5 in addition to the intent weights | 250 in addition to the intent weights |
| Beginner phonics teaching order | 4 × (1 − stage / 8) | 2,000 × (1 − stage / 8) |
| Native fit for the chosen game | 2 | 1,000 |
| Text | up to 4 for strict text and 2 for bonus text | 13-bit impacts accumulated with document frequency and scaled to 2,000 and 1,000 |
| Prior | up to 1, from merits, use, recency and breadth | prior × 500 |

Both paths break ties by public Lesson ID. The cap gate compares indexed first
page results against the full-precision ranker with the cap removed. The
published ranking weights do not make a weaker match exact.

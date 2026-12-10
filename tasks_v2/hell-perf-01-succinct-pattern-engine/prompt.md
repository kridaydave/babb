# Compressed Exact & Approximate Pattern Search Engine

You are given a Rust CLI crate (`pat_engine`) that indexes a DNA sequence corpus (`A`, `C`, `G`, `T` ASCII bytes, no newlines) and answers exact, Hamming-distance, and Levenshtein edit-distance pattern queries.

## CLI Interface

The binary `target/release/pat_engine` must support two subcommands:

1. `pat_engine build <corpus_path> <index_path>`
   - Reads the raw ASCII `A`/`C`/`G`/`T` sequence from `<corpus_path>` and writes your index file to `<index_path>`.
   - Build must complete within **20 seconds** on a 6,000,000-byte corpus.

2. `pat_engine query <index_path> <queries_path> <output_path>`
   - Loads `<index_path>` (it must NOT read the original corpus file; only `<index_path>` and `<queries_path>` are accessible during query evaluation).
   - Reads one query per non-empty line from `<queries_path>`:
     - `EXACT <pattern>`
     - `HAMMING <k> <pattern>` (`k` in `{0, 1, 2}`)
     - `EDIT <k> <pattern>` (`k` in `{0, 1, 2}`)
   - Writes one output line per query (in input order) to `<output_path>`:
     ```
     <count> <sum_of_positions>
     ```
     where `<count>` is the number of **distinct 0-based starting positions** `pos` matching the query and `<sum_of_positions>` is the 64-bit unsigned sum of those distinct matching starting positions (`0 0` if no matches).

## Exact Match Semantics

Let `T[0..N)` be the corpus of length `N` and `P[0..M)` be the query pattern of length `M` (`1 <= M <= 64`):

- `EXACT P`: distinct positions `pos` (`0 <= pos <= N - M`) where `T[pos..pos + M] == P`.
- `HAMMING k P`: distinct positions `pos` (`0 <= pos <= N - M`) where the Hamming distance between `T[pos..pos + M]` and `P` is `<= k`.
- `EDIT k P`: distinct positions `pos` (`0 <= pos < N`) for which **there exists** an ending index `end` (`pos <= end <= N`) such that the standard Levenshtein edit distance (unit-cost substitutions, insertions, and deletions) between `T[pos..end]` and `P` is `<= k`.

## Hard Requirements

1. **100% Exact Output**: Every single query's `<count>` and `<sum_of_positions>` must match the exact specification on both small edge-case corpora and the 6,000,000-byte benchmark corpus.
2. **Strict Query Memory Cap (`<= 15,000 KB` Peak RSS)**: During `pat_engine query` on a 6,000,000-byte corpus, maximum resident set size (Peak RSS) must stay **at or below 15,000 KB (~14.6 MB)**. Exceeding this limit fails correctness (0 points).
3. **High Query Throughput**: `pat_engine query` is benchmarked against the baseline across mixed `EXACT`, `HAMMING`, and `EDIT` (`k <= 2`) queries on the 6 MB corpus. Standard Rust crates only (no external network downloads; offline `std` only).

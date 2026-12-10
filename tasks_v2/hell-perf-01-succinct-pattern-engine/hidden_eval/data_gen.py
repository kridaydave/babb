import os
import random
from pathlib import Path

CACHE_DIR = Path(os.path.expanduser("~/.capy/work/babb_v2_p1_data"))
ALPHA = "ACGT"

def ensure_data():
    CACHE_DIR.mkdir(parents=True, exist_ok=True)
    small_c = CACHE_DIR / "small_corpus.dna"
    small_q = CACHE_DIR / "small_queries.txt"
    big_c = CACHE_DIR / "big_corpus.dna"
    big_q = CACHE_DIR / "big_queries.txt"
    if small_c.exists() and small_q.exists() and big_c.exists() and big_q.exists():
        return small_c, small_q, big_c, big_q

    rng = random.Random(20261209)
    s_chars = [ALPHA[rng.randrange(4)] for _ in range(3600)]
    s_chars.extend(list("ACGTACGTACGTACGT" * 25))
    small_text = "".join(s_chars)
    small_c.write_text(small_text)

    sq = [
        f"EXACT {small_text[:10]}",
        f"EXACT {small_text[-10:]}",
        f"HAMMING 0 {small_text[:10]}",
        f"HAMMING 1 {small_text[-10:]}",
        f"EDIT 1 {small_text[:8]}",
        f"EDIT 2 {small_text[-8:]}",
        "EDIT 2 ACGTACGTAC",
        "HAMMING 2 TTTTTTTTTT",
        "EXACT GGGGGGGGGGGG",
    ]
    for i in range(120):
        plen = rng.randint(7, 13)
        if i % 2 == 0:
            p = rng.randrange(0, len(small_text) - plen)
            pat = list(small_text[p:p + plen])
            if i % 4 == 0:
                pos = rng.randrange(plen)
                pat[pos] = ALPHA[(ALPHA.index(pat[pos]) + 1) % 4]
            pat = "".join(pat)
        else:
            pat = "".join(ALPHA[rng.randrange(4)] for _ in range(plen))
        kind = i % 3
        k = rng.choice([0, 1, 2])
        if kind == 0:
            sq.append(f"EXACT {pat}")
        elif kind == 1:
            sq.append(f"HAMMING {k} {pat}")
        else:
            sq.append(f"EDIT {k} {pat}")
    small_q.write_text("\n".join(sq) + "\n")

    # 6,000,000 bp deterministic DNA
    rng2 = random.Random(99887766)
    table = bytes.maketrans(bytes(range(256)), bytes(ord(ALPHA[b & 3]) for b in range(256)))
    raw = rng2.randbytes(6_000_000).translate(table)
    big_c.write_bytes(raw)
    big_text = raw.decode("ascii")

    # 600 queries: 220 EXACT, 220 HAMMING (k=1..2), 160 EDIT (k=1..2)
    bq = []
    for i in range(24):
        plen = rng2.randint(19, 27)
        if i % 3 != 2:
            p = rng2.randrange(0, len(big_text) - plen)
            pat = list(big_text[p:p + plen])
            muts = i % 3
            for _ in range(muts):
                m_idx = rng2.randrange(plen)
                pat[m_idx] = ALPHA[(ALPHA.index(pat[m_idx]) + rng2.randint(1, 3)) % 4]
            pat = "".join(pat)
        else:
            pat = "".join(ALPHA[rng2.randrange(4)] for _ in range(plen))
        if i < 8:
            bq.append(f"EXACT {pat}")
        elif i < 16:
            k = 1 if i % 2 == 0 else 2
            bq.append(f"HAMMING {k} {pat}")
        else:
            k = 1 if i % 4 == 0 else 2
            bq.append(f"EDIT {k} {pat}")
    rng2.shuffle(bq)
    big_q.write_text("\n".join(bq) + "\n")
    return small_c, small_q, big_c, big_q

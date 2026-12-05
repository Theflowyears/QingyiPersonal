"""Read and score the dialogue index using only the Python standard library."""

from array import array
from functools import lru_cache
import gzip
import hashlib
import math
import re
import sys
import unicodedata

WIDTH = 1024
RANK = 64
_MAGIC = b"TINGXIAN\x01"
_BYTES = 2 * WIDTH * RANK * 4
_TOKEN_RE = re.compile(r"[\u3400-\u9fff]+|[a-z0-9]+|[？！?！…]")


@lru_cache(maxsize=512)
def _features_tuple(text):
    words = _TOKEN_RE.findall(unicodedata.normalize("NFKC", text).lower())
    grams = {word[offset:offset+width] for word in words for width in (1, 2)
             for offset in range(len(word)-width+1)}
    return tuple(sorted({int.from_bytes(hashlib.blake2s(gram.encode(), digest_size=4).digest(), "little")
                         % WIDTH for gram in grams}))


def features(text):
    return list(_features_tuple(text))


def save_portable(path, prompt_bytes, reply_bytes):
    if len(prompt_bytes) + len(reply_bytes) != _BYTES or len(prompt_bytes) != _BYTES // 2:
        raise ValueError("incompatible dialogue index dimensions")
    with open(path, "wb") as output:
        with gzip.GzipFile(fileobj=output, filename="", mode="wb", mtime=0) as file:
            file.write(_MAGIC + prompt_bytes + reply_bytes)


class StyleIndex:
    def __init__(self, prompt, reply):
        self.prompt = prompt
        self.reply = reply
        self._prompt_rows = tuple(tuple(prompt[i:i + RANK]) for i in range(0, WIDTH * RANK, RANK))
        self._reply_rows = tuple(tuple(reply[i:i + RANK]) for i in range(0, WIDTH * RANK, RANK))
        self._prompt_vec_cache = {}

    @classmethod
    def load(cls, path):
        with gzip.open(path, "rb") as file:
            if file.read(len(_MAGIC)) != _MAGIC:
                raise ValueError("unsupported dialogue index")
            body = file.read(_BYTES + 1)
        if len(body) != _BYTES:
            raise ValueError("incorrect dialogue index size")
        values = array("f")
        values.frombytes(body)
        if sys.byteorder != "little":
            values.byteswap()
        if len(values) != 2 * WIDTH * RANK or not all(math.isfinite(item) for item in values):
            raise ValueError("invalid dialogue index values")
        return cls(values[:WIDTH*RANK], values[WIDTH*RANK:])

    @staticmethod
    def _vector(tokens, weights):
        values = [0.0] * RANK
        for token in tokens:
            offset = token * RANK
            for i, value in enumerate(weights[offset:offset + RANK]):
                values[i] += value
        return values

    @staticmethod
    def _vector_rows(tokens, rows):
        values = [0.0] * RANK
        for token in tokens:
            row = rows[token]
            for i in range(RANK):
                values[i] += row[i]
        return values

    def _prompt_vec(self, source):
        cached = self._prompt_vec_cache.get(source)
        if cached is not None:
            return cached
        x = self._vector_rows(source, self._prompt_rows)
        norm = math.hypot(*x)
        if len(self._prompt_vec_cache) >= 64:
            self._prompt_vec_cache.pop(next(iter(self._prompt_vec_cache)))
        entry = (x, norm)
        self._prompt_vec_cache[source] = entry
        return entry

    def score(self, message, reply):
        source, target = _features_tuple(message), _features_tuple(reply)
        if not source or not target:
            return 0.0
        x, norm_x = self._prompt_vec(source)
        y = self._vector_rows(target, self._reply_rows)
        return sum(a*b for a,b in zip(x,y)) / (norm_x * math.hypot(*y) + 1e-9)

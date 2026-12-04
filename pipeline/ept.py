"""Minimal Entwine Point Tile reader for the public USGS 3DEP bucket (no PDAL needed).
Fetches every node intersecting a 3857 bbox down to a given depth, in parallel, and returns numpy arrays."""
import json, io, requests, numpy as np, laspy
from concurrent.futures import ThreadPoolExecutor

class EPT:
    def __init__(self, url, cache):
        self.url = url.rstrip("/"); self.cache = cache; cache.mkdir(parents=True, exist_ok=True)
        self.info = self._json("ept.json")
        self.b = self.info["bounds"]

    def _get(self, rel):
        p = self.cache / rel.replace("/", "__")
        if not p.exists():
            import time
            for attempt in range(5):           # the proxy drops the odd transfer; retry with backoff
                try:
                    r = requests.get(f"{self.url}/{rel}", timeout=300); r.raise_for_status()
                    tmp = p.with_suffix(p.suffix + ".part"); tmp.write_bytes(r.content); tmp.rename(p)
                    break
                except (requests.ConnectionError, requests.exceptions.ChunkedEncodingError, requests.Timeout):
                    if attempt == 4: raise
                    time.sleep(2 * (attempt + 1))
        return p.read_bytes()

    def _json(self, rel): return json.loads(self._get(rel))

    def node_bounds(self, key):
        d, x, y, z = map(int, key.split("-")); s = (self.b[3] - self.b[0]) / 2 ** d
        return self.b[0] + x * s, self.b[1] + y * s, self.b[0] + (x + 1) * s, self.b[1] + (y + 1) * s

    def keys(self, bbox, depth):
        out, todo = [], ["0-0-0-0"]
        while todo:
            h = self._json(f"ept-hierarchy/{todo.pop()}.json")
            for k, n in h.items():
                d = int(k.split("-")[0])
                if d > depth: continue
                x0, y0, x1, y1 = self.node_bounds(k)
                if x1 < bbox[0] or x0 > bbox[2] or y1 < bbox[1] or y0 > bbox[3]: continue
                if n == -1: todo.append(k)
                elif n > 0: out.append(k)
        return sorted(set(out))

    def read(self, key, dims=("x", "y", "z", "classification", "return_number", "number_of_returns")):
        las = laspy.read(io.BytesIO(self._get(f"ept-data/{key}.laz")))
        return {d: np.asarray(las[d]) for d in dims}

    def read_all(self, keys, workers=8):
        with ThreadPoolExecutor(workers) as ex:
            return list(ex.map(self.read, keys))

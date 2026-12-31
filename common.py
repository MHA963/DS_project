"""Shared helpers: config, version parsing, throttled sending."""
import os, re, time, hashlib, zlib, tempfile
import pyxdelta


REPLICAS = 3                       # task 1: three full copies on three distinct nodes
BASE_PORT = 8001                   # storage node i listens on BASE_PORT + i
LEAD_PORT = 8000
CHUNK = 64 * 1024

ZLEVEL = 6                           # task 2: compression level for zlib

# "report_v3.txt" -> ("report.txt", 3);  "report.txt" -> ("report.txt", None)
_VER = re.compile(r"^(?P<stem>.*?)(?:_v(?P<ver>\d+))?(?P<ext>\.[^.]*)?$")

def parse_name(filename):
    m = _VER.match(filename)
    stem, ver, ext = m.group("stem"), m.group("ver"), m.group("ext") or ""
    return stem + ext, (int(ver) if ver is not None else None)

def blob_key(base, version):
    """Name under which a given version is stored on a node (filesystem safe)."""
    safe = base.replace("/", "_")
    return f"{safe}__v{version}"

def sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()

def throttled(data: bytes, rate_bps):
    """Yield data in chunks no faster than rate_bps bits/s (emulates a link of bandwidth R).
    rate_bps=None -> full speed."""
    if not rate_bps:
        yield data
        return
    t0 = time.perf_counter()
    sent = 0
    for i in range(0, len(data), CHUNK):
        chunk = data[i:i + CHUNK]
        yield chunk
        sent += len(chunk)
        due = t0 + sent * 8 / rate_bps
        d = due - time.perf_counter()
        if d > 0:
            time.sleep(d)


# task 2: compress and decompress a file with zlib, measure time and compression ratio
def encode(data, codec):
    return zlib.compress(data, ZLEVEL) if codec == "zip" else data
def decode(blob, codec):
    return zlib.decompress(blob) if codec == "zip" else blob


# task 3: VCDIFF delta encoding/decoding via pyxdelta
def xdelta_encode(src: bytes, target: bytes) -> bytes:
    """Compute VCDIFF delta from src bytes to target bytes."""
    with tempfile.TemporaryDirectory() as td:
        sp, tp, dp = os.path.join(td, "src"), os.path.join(td, "tgt"), os.path.join(td, "delta")
        with open(sp, "wb") as f: f.write(src)
        with open(tp, "wb") as f: f.write(target)
        pyxdelta.run(sp, tp, dp)
        with open(dp, "rb") as f: return f.read()


def xdelta_decode(src: bytes, delta: bytes) -> bytes:
    """Reconstruct target bytes from src bytes and VCDIFF delta."""
    with tempfile.TemporaryDirectory() as td:
        sp, dp, op = os.path.join(td, "src"), os.path.join(td, "delta"), os.path.join(td, "out")
        with open(sp, "wb") as f: f.write(src)
        with open(dp, "wb") as f: f.write(delta)
        pyxdelta.decode(sp, dp, op)
        with open(op, "rb") as f: return f.read()
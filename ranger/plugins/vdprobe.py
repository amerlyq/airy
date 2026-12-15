#!/usr/bin/env python3
"""vdprobe: duration + video codec of media files; fast, with an inode-keyed cache.
Put vdprobe.py in ~/.config/ranger/plugins/. The plugins import it as ranger.plugins.vdprobe, then as plain vdprobe.

CLI   vdprobe.py [-v[v]] [-d SPEC] [-0] [--] [PATH | -]... > dur.txt     lines "<ms>\\t<codec>\\t<path>", video files only
        PATH   any number of dirs (walked; pruning rules: "CLI scan policy" below) and/or files (taken as given,
               scan policy does NOT apply: you named them).  Default ".".  Duplicates are listed once.
        -      read paths from stdin (newline separated, or NUL with -0)
        -v     explain on stderr: targets, cache hit/miss, who parses what, why a file is deferred, slow-path
               engines + timings.  -vv adds one line per probed / deferred / slow file.  stdout is unchanged.
        -d SPEC  keep only files whose duration matches (inclusive, ms).  SPEC = [+-]N[..N]
               N        equal: everything its least significant digit covers  (334s = 334000..334999 ms)
               +N  N..  more:  >= N          -N  ..N  less: <= N          N..M  range: N .. M(+its digit)
               N forms: 1500 (ms) | 13.013 (float = s) | 334s 2m 1h | 1m22s | 22s34ms | 1.5s (decimals scale the unit)
               negative SPEC: write "-d -90s" (separate arg) or "-d-90s".  "--" ends options.
lib   from ranger.plugins import vdprobe        (or: import vdprobe)
        lookup(path, st=None) -> (res, hit)      res = (ms, codec) | None; codec "" = audio only
        info / duration / codec                  thin wrappers around lookup
        many(paths)                              dir-sized batch: ONE sql query, probe misses only
        flush()                                  persist pending rows (also runs atexit)

cache  inocache.Store; media keyed by inode, valid while (mtime_ns, size) match
       directory aggregates use a separate directory-validity store
formats  mp4/mov, mkv/webm, flv, animated webp natively; anything else odd -> slow path (below)
slow     one daemon-thread pool (_Pool) runs all three engines side by side:
           mediainfo CLI batches   only for paths passing _mi_ok (no glob/control chars: it chokes/freezes)
           pymediainfo | ffprobe   per file, for the rest and for anything a batch failed to answer
         every answer is re-checked against a fresh stat before it is cached
"""

import json
import marshal
import math
import os
import queue
import re
import subprocess
import sys
import threading
import time
from fractions import Fraction
from importlib.util import find_spec
from struct import Struct

try:
    from plugins import inocache
except ImportError:
    import inocache

# ── config ────────────────────────────────────────────────────────────────────
VERSION = 2  # bump when parser output changes (ALL_VIDEO / WEBP_ANIM are hashed in too)
W = 4096  # one page per read; re-window only when the walk leaves it
ALL_VIDEO = (
    False  # True: walk everything, list every video track (cover-art mjpeg etc.)
)
WEBP_ANIM = "WebP"  # label for animated webp (None: ignore them)
FLUSH_EVERY = 64  # lib: rows buffered before one sqlite transaction
WORKERS = min(4, os.cpu_count() or 1)  # CLI only; the lib never forks
PAR_MIN = 2048  # CLI: fork only if at least this many files are still unprocessed ...
SLOW = 30e-6  # ... and the last 256 files cost more than this each (cold stat / real probing)
FMT = "General;%Duration%\t%Video_Format_List%\t%CompleteName%\\n"

# CLI scan policy (yours)
ANIM_ROOT = "/media/lexar/vd_ssdt5"  # under it: keep everything, incl. *-pics dirs
SKIP_EXT = (".~1~", ".~2~", ".~3~", ".part", ".gif")  # never opened
# ADD(gallery kinds): kept in sync with vdserver.py GALLERY_KINDS / dl-pics. DIAG: gallery dir still scanned => no date prefix / unknown kind.
#   RISK(manga): '<date>-manga-<artist>' is shared with the sorter kind "manga": its files are skipped too; drop "manga" to scan them.
_GALLERY_KINDS = ("pics", "apics", "manga", "cos")
_GALLERY_RX = re.compile(r"^\d{4}([-._]?)\d{2}\1\d{2}-(?:" + "|".join(_GALLERY_KINDS) + r")(?:-.+)?$", re.I)
# non-native video containers worth sending to mediainfo (AVI is matched separately);
# every other unknown magic (jpeg/png/gif/text/...) is "not media" without fallback
## ALT: FLV went to mediainfo (exact, ~ms per file via subprocess); replaced by native _flv, see probe_fd
# FB_MAGIC = (b"\x30\x26\xb2\x75", b"FLV", b"OggS", b"\x00\x00\x01\xba")
FB_MAGIC = (b"\x30\x26\xb2\x75", b"OggS", b"\x00\x00\x01\xba")

# FLV (native parser)
FLV_TAGS = (
    256  # max tags walked from the head looking for the first video tag (+ onMetaData)
)
FLV_TAIL = (
    3  # last N tags inspected for the end timestamp (audio/video interleave lags a bit)
)
FLV_SLACK = 5000  # ms: onMetaData duration trusted only if within [tail, tail+SLACK]; else tail wins

# slow path (mediainfo batches | pymediainfo | ffprobe), one shared pool
MI_BATCH = (
    200  # upper bound of files per mediainfo process (smaller when the pool is wide)
)
MI_TMO_BASE, MI_TMO_FILE = (
    20.0,
    0.5,
)  # s: batch timeout = base + per-file; freezes get killed
FF_TMO = 30.0  # s per ffprobe call
# characters that mediainfo CLI treats as glob / breaks its line output on  (## UNVERIFIED which exactly
# trigger the freeze; deliberately a superset: a false "unsafe" only costs speed, never correctness)
MI_BAD = re.compile(r"[\x00-\x1f\x7f*?\[\]%\\\ud800-\udfff]")

BOX = Struct(">I4s").unpack_from
T4 = Struct("4x4s").unpack_from
U64 = Struct(">Q").unpack_from
V0 = Struct(">II").unpack_from
V1 = Struct(">IQ").unpack_from
LE = Struct("<4sI").unpack_from
F32 = Struct(">f").unpack_from
F64 = Struct(">d").unpack_from

TOP = {b"ftyp", b"moov", b"mdat", b"free", b"skip", b"wide"}
DESC = {b"moov", b"trak", b"mdia", b"minf", b"stbl"}
MP4V = {
    b"avc1": "AVC",
    b"avc3": "AVC",
    b"hvc1": "HEVC",
    b"hev1": "HEVC",
    b"dvh1": "HEVC",
    b"dvhe": "HEVC",
    b"vp09": "VP9",
    b"av01": "AV1",
    b"mp4v": "MPEG-4 Visual",
}
EB_DESC = {0x18538067, 0x1549A966, 0x1654AE6B, 0xAE}  # Segment Info Tracks TrackEntry
MKV = {
    b"V_VP9": "VP9",
    b"V_VP8": "VP8",
    b"V_AV1": "AV1",
    b"V_MPEG4/ISO/AVC": "AVC",
    b"V_MPEGH/ISO/HEVC": "HEVC",
}
_fadvise = getattr(os, "posix_fadvise", None)


# ── verbose ───────────────────────────────────────────────────────────────────
VERBOSE = 0  # CLI -v / -vv; lib stays silent unless set


def _vlog(level, msg):
    if VERBOSE >= level:
        print("vdprobe: " + msg, file=sys.stderr, flush=True)


def _magic(path):
    """first 12 bytes, for -vv explanations of deferrals"""
    try:
        with open(path, "rb") as f:
            return f.read(12)
    except OSError as e:
        return repr(e)


# ── parsers ───────────────────────────────────────────────────────────────────
# each: -> (ms, codec) | None (not media / still image) | False (can't tell: ask mediainfo)
# codec "" = valid container, no video track.  b/mv = per-call buffer => thread-safe.
def _mp4(fd, b, mv, n):
    preadv = os.preadv
    base = pos = moov_end = 0
    dur = None
    codecs = []
    vid = False
    while not moov_end or pos < moov_end:
        j = pos - base
        if j < 0 or j + 40 > n:
            n = preadv(fd, (mv,), pos)
            base = pos
            j = 0
            if n < 40:
                break
        size, t = BOX(b, j)
        h = 8
        if size == 1:
            size = U64(b, j + 8)[0]
            h = 16
        elif size == 0:
            size = 1 << 62
        if size < h:
            return False
        if t in DESC:
            if t == b"moov":
                moov_end = pos + size
            elif t == b"trak":
                vid = False
            pos += h
            continue
        if t == b"mvhd":
            ts, d = V1(b, j + 28) if b[j + 8] else V0(b, j + 20)
            if not ts or not d:
                return False  # fragmented / unknown
            dur = (d * 1000 + ts // 2) // ts
        elif t == b"hdlr":
            if b[j + 16 : j + 20] == b"vide":
                vid = True
        elif t == b"stsd" and vid:
            c = MP4V.get(bytes(b[j + 20 : j + 24]))
            if c is None:
                return False
            if c not in codecs:
                codecs.append(c)
            if dur is not None and not ALL_VIDEO:
                break
        pos += size
    if dur is None:
        return False
    if codecs:
        return dur, " / ".join(codecs)
    return (dur, "") if moov_end and pos >= moov_end else False


def _ebml(fd, b, mv, n):
    preadv = os.preadv
    base = pos = 0
    dur = None
    scale = 1000000
    codecs = []
    ttype = cid = None
    tracks = False
    while True:
        j = pos - base
        if j < 0 or j + 32 > n:
            n = preadv(fd, (mv,), pos)
            base = pos
            j = 0
            if n < 16:
                break
        b0 = b[j]
        l1 = 9 - b0.bit_length()
        b1 = b[j + l1]
        if not b0 or not b1:
            return False
        l2 = 9 - b1.bit_length()
        eid = int.from_bytes(b[j : j + l1], "big")
        sz = int.from_bytes(b[j + l1 : j + l1 + l2], "big") & ((1 << 7 * l2) - 1)
        h = l1 + l2
        if eid in EB_DESC:
            if eid == 0xAE:
                ttype = cid = None
            elif eid == 0x1654AE6B:
                tracks = True
            pos += h
            continue
        if eid == 0x1F43B675:  # Cluster: headers are behind us
            break
        p = j + h
        if eid == 0x4489:
            dur = (F32 if sz == 4 else F64)(b, p)[0]
        elif eid == 0x2AD7B1:
            scale = int.from_bytes(b[p : p + sz], "big")
        elif eid == 0x83:
            ttype = b[p]
        elif eid == 0x86:
            cid = bytes(b[p : p + sz])
        if ttype == 1 and cid is not None:
            c = MKV.get(cid)
            if c is None:
                return False
            if c not in codecs:
                codecs.append(c)
            ttype = 0
            if dur is not None and not ALL_VIDEO:
                break
        pos += h + sz
    if not dur:
        return False  # no Duration (live webm)...
    ms = round(dur * scale / 1e6)
    if codecs:
        return ms, " / ".join(codecs)
    return (ms, "") if tracks else False


def _webp(fd, b, mv, n):
    if n < 30 or b[12:16] != b"VP8X" or not b[20] & 2:
        return None  # still image
    end = 8 + int.from_bytes(b[4:8], "little")
    base, pos, total = 0, 12, 0
    while pos < end:
        j = pos - base
        if j < 0 or j + 24 > n:
            n = os.preadv(fd, (mv,), pos)
            base = pos
            j = 0
            if n < 24:
                break
        t, size = LE(b, j)
        if t == b"ANMF":
            total += int.from_bytes(b[j + 20 : j + 23], "little")
        pos += 8 + size + (size & 1)
    return (total, WEBP_ANIM) if total else False


# ── FLV ───────────────────────────────────────────────────────────────────────
# header: "FLV" ver flags(b0 video, b2 audio) dataoffset(u32) | PrevTagSize0 | tags...
# tag: type(1: 8 audio, 9 video, 18 script) datasize(3) ts(3)+tsext(1) streamid(3) | data | PrevTagSize(4)
# video codec: first video tag's first byte (low nibble = CodecID) | enhanced header (b7 set): FourCC
# duration: last tag timestamp - first a/v timestamp (walk back via PrevTagSize); onMetaData only as
#   cross-check / fallback, since muxers write 0 or stale values there.
# WHY tail instead of metadata: live-recorded / cut / unfinished files lie in metadata; tail is O(1) preads.
# DIAG: anything not provably well-formed -> False (mediainfo decides), never a guess.
FLV_V = {
    2: "Sorenson Spark",
    3: "Screen Video",
    4: "VP6",
    5: "VP6",
    6: "Screen Video 2",
    7: "AVC",
    12: "HEVC",
}
# ^ names as mediainfo prints them (2 and 7 verified against pymediainfo 7.0.1; 3,4,5,6,12 from memory, UNVERIFIED)
FLV_X = {
    b"avc1": "AVC",
    b"hvc1": "HEVC",
    b"av01": "AV1",
    b"vp09": "VP9",
}  # enhanced-RTMP FourCC
# EXTEND: more codecs -> add to FLV_V / FLV_X; unknown id returns False so mediainfo answers instead.


def _amf_skip(b, p, e):
    """-> position after the AMF0 value at p, or -1 (truncated by window / unknown type)"""
    if p >= e:
        return -1
    t = b[p]
    if t == 0:
        p += 9
    elif t == 1:
        p += 2
    elif t == 2:
        if p + 3 > e:
            return -1
        p += 3 + ((b[p + 1] << 8) | b[p + 2])
    elif t in (3, 8):
        p += 1 if t == 3 else 5
        while True:
            if p + 3 > e:
                return -1
            kl = (b[p] << 8) | b[p + 1]
            if not kl and b[p + 2] == 9:
                return p + 3
            p = _amf_skip(b, p + 2 + kl, e)
            if p < 0:
                return -1
    elif t == 10:
        return -1  # strict array: never seen at top level of onMetaData; stop, keep what we have
    elif t == 11:
        p += 11
    elif t == 12:
        if p + 5 > e:
            return -1
        p += 5 + int.from_bytes(b[p + 1 : p + 5], "big")
    elif t in (5, 6):
        p += 1
    elif t == 7:
        p += 3
    else:
        return -1
    return p if p <= e else -1


def _amf_duration(b, p, e):
    """onMetaData seconds from the script tag payload b[p:e] (window may cut it); None if absent"""
    if (
        e - p < 16
        or b[p] != 2
        or b[p + 1]
        or b[p + 2] != 10
        or b[p + 3 : p + 13] != b"onMetaData"
    ):
        return None
    p += 13
    t = b[p]
    p += (
        5 if t == 8 else 1 if t == 3 else e
    )  # anything but ECMA array / object: give up
    while p + 3 <= e:
        kl = (b[p] << 8) | b[p + 1]
        if not kl and b[p + 2] == 9:
            break
        k = bytes(b[p + 2 : p + 2 + kl])
        p += 2 + kl
        if p + 9 <= e and b[p] == 0 and k == b"duration":
            return F64(b, p + 1)[0]
        p = _amf_skip(b, p, e)
        if p < 0:
            break
    return None


def _flv_tail(fd, size, lo):
    """max a/v timestamp (ms) among the last FLV_TAIL tags, walking back by PrevTagSize; None if the
    tail is not a clean tag chain (truncated download, trailing junk)"""
    end, best = size, None
    for _ in range(FLV_TAIL):
        if end - 4 < lo:
            break
        prev = int.from_bytes(os.pread(fd, 4, end - 4), "big")
        st = end - 4 - prev
        if prev < 11 or st < lo:
            break
        h = os.pread(fd, 11, st)
        if (
            len(h) < 11
            or h[0] not in (8, 9, 18)
            or int.from_bytes(h[1:4], "big") + 11 != prev
        ):
            break
        if h[0] != 18:
            ts = int.from_bytes(h[4:7], "big") | (h[7] << 24)
            best = ts if best is None or ts > best else best
        elif best is None:
            break  # script tag at the very end and nothing valid before it: can't tell
        end = st
    return best


def _flv(fd, b, mv, n):
    if n < 13 or b[3] != 1:
        return False
    do = int.from_bytes(b[5:9], "big")
    if do < 9:
        return False
    flags = b[4]
    size = os.fstat(fd).st_size
    preadv = os.preadv
    pos = do + 4
    base = 0
    meta = codec = t0 = None
    for _ in range(FLV_TAGS):
        j = pos - base
        if j < 0 or j + 32 > n:
            n = preadv(fd, (mv,), pos)
            base = pos
            j = 0
            if n < 11:
                break
        t = b[j]
        dsz = int.from_bytes(b[j + 1 : j + 4], "big")
        if t == 18:
            if meta is None:
                meta = _amf_duration(b, j + 11, min(j + 11 + dsz, n))
        elif t == 8 or t == 9:
            if t0 is None:
                t0 = int.from_bytes(b[j + 4 : j + 7], "big") | (b[j + 7] << 24)
            if t == 9 and dsz and j + 16 <= n:
                b0 = b[j + 11]
                if b0 & 0x80:  # enhanced header: packet type = low nibble, then FourCC
                    if b0 & 15 == 6:  # multitrack
                        return False
                    codec = FLV_X.get(bytes(b[j + 12 : j + 16]))
                    if codec is None:
                        return False
                    break
                if b0 >> 4 != 5:  # 5 = info/command frame: carries no codec data
                    codec = FLV_V.get(b0 & 15)
                    if codec is None:
                        return False
                    break
        else:
            return False  # encrypted / garbage tag type
        pos += 11 + dsz + 4
        if pos >= size:
            break
    if t0 is None:
        return False
    if codec is None:
        # no video tag seen: audio-only only if header agrees AND we ran off the end or out of budget
        if flags & 1:
            return False
        codec = ""
    tail = _flv_tail(fd, size, do + 4)
    mm = round(meta * 1000) if meta and math.isfinite(meta) and meta > 0 else None
    if tail is not None:
        ms = tail - t0
        if mm is not None and ms <= mm <= ms + FLV_SLACK:
            ms = mm
    elif mm is not None:
        ms = mm
    else:
        return False
    return (ms, codec) if ms > 0 else False


def probe_fd(fd):
    b = bytearray(W)
    mv = memoryview(b)
    n = os.preadv(fd, (mv,), 0)
    if n < 12:
        return None
    if T4(b)[0] in TOP:
        return _mp4(fd, b, mv, n)
    m = bytes(b[:4])
    if m[:3] == b"FLV":
        return _flv(fd, b, mv, n)
    if m == b"\x1aE\xdf\xa3":
        return _ebml(fd, b, mv, n)
    if m == b"RIFF":
        t = bytes(b[8:12])
        if t == b"WEBP":
            return _webp(fd, b, mv, n) if WEBP_ANIM else None
        return False if t[:3] == b"AVI" else None
    return False if m.startswith(FB_MAGIC) else None


def probe_path(path):
    try:
        fd = os.open(path, os.O_RDONLY)
    except OSError:
        return False  # unreadable now; don't cache a verdict
    try:
        if _fadvise:
            _fadvise(fd, 0, 0, os.POSIX_FADV_RANDOM)  # no readahead
        return probe_fd(fd)
    except Exception:  # OSError, struct.error, IndexError...
        return False
    finally:
        os.close(fd)


def _mediainfo_one(path):
    """exact but slow (library mode). False = couldn't ask / failed"""
    try:
        from pymediainfo import MediaInfo

        g = MediaInfo.parse(path).general_tracks
    except Exception:
        return False
    if not g:
        return None
    dur, vf = g[0].duration, g[0].video_format_list
    ms = int(round(float(dur))) if dur else 0
    if vf:
        return ms, vf
    return (ms, "") if dur else None


# ── cache ─────────────────────────────────────────────────────────────────────
_CACHE_ROOT = os.environ.get("VDPROBE_CACHE_ROOT") or "/media/lexar/irome_db"
_STORE_ROOT = os.path.join(_CACHE_ROOT, "stores")
_STORE_DB = os.path.join(_STORE_ROOT, "vdprobe.sqlite3")
_media_store = inocache.Store(
    "mediainfo",
    version=VERSION + (1 if ALL_VIDEO else 0) + (1 if WEBP_ANIM else 0),
    validate="file",
    database=_STORE_DB,
)
_dir_store = inocache.Store(
    "vdprobe-dirs", version=1, validate="dir", database=_STORE_DB
)


def _duration_index_key(value):
    return (
        value[3][0]
        if isinstance(value, tuple) and len(value) == 4 and value[3]
        else None
    )


_duration_store = inocache.Store(
    "duration-paths",
    version=1,
    validate="path",
    database=_STORE_DB,
    range_index=_duration_index_key,
)
_DURATION_INDEX_MARKER = "\0vdprobe-duration-index-complete"
_ABSENT = (0, -1, None)  # never matches a real file (size >= 0): "known not in db"
_mem = {}  # ino -> (mtime_ns, size, res)       process memo, validated on every use
_defer = None  # CLI: list collecting files for one batched mediainfo call
_dmem = {}  # dir ino -> (mtime_ns, obj)   directory aggregates (see dir_get)
_dstats = {}
stats = [0, 0]  # hits, misses (approximate under threads)
_pending = 0
_worker_new = None
_duration_index_complete = None
_duration_index_building = False


def _duration_index_put(path, st, res, force=False):
    global _duration_index_complete
    if path is None or not res:
        return
    if _duration_index_complete is None:
        marker, found = _duration_store.get_with_status(_DURATION_INDEX_MARKER)
        _duration_index_complete = found and marker == 1
    if not _duration_index_complete and not _duration_index_building:
        return
    if _duration_index_complete and not force:
        return
    _duration_store.put(path, (st.st_ino, st.st_mtime_ns, st.st_size, res))


def build_duration_index(roots):
    """Seed the path index once from vdprobe's existing inode cache."""
    global _duration_index_complete, _duration_index_building
    marker, found = _duration_store.get_with_status(_DURATION_INDEX_MARKER)
    _duration_index_complete = found and marker == 1
    if _duration_index_complete:
        return
    _duration_store.flush_every = 1 << 60
    _duration_index_building = True
    try:
        for root in roots:
            if os.path.isdir(root):
                paths = scan(root)
                resolve(paths)
        _duration_store.put(_DURATION_INDEX_MARKER, 1)
        _duration_store.flush()
    finally:
        _duration_index_building = False
        _duration_store.flush_every = inocache.FLUSH_EVERY
    _duration_index_complete = True


def duration_matches(ms, tolerance):
    """Return cached media paths within +/- tolerance, validating only indexed candidates."""
    rows = _duration_store.query_range(ms - tolerance, ms + tolerance)
    matches = []
    for path, (_, _, value) in rows.items():
        ino, mt, sz, cached = value
        try:
            st = os.stat(path)
        except OSError:
            _duration_store.put(path, None)
            continue
        res = info(path, st)
        if res is not None:
            _duration_index_put(path, st, res, force=True)
        if res is not None and abs(res[0] - ms) <= tolerance:
            matches.append(path)
    return matches


def _put(ino, mt, sz, res, st=None, path=None):
    global _pending
    _mem[ino] = (mt, sz, res)
    if st is not None:
        if _worker_new is not None:
            _worker_new[ino] = (mt, sz, res)
        else:
            _media_store.put(st, res)
            _duration_index_put(path, st, res, force=True)
            _pending += 1
            if _pending >= FLUSH_EVERY:
                flush()


def _after_fork():
    global _pending, _pool
    _pool = None  # worker threads don't exist in the child; rebuilt lazily
    _mem.clear()
    _pending = 0


os.register_at_fork(after_in_child=_after_fork)


def flush():
    global _pending
    _media_store.flush()
    _dir_store.flush()
    _duration_store.flush()
    _pending = 0


def checkpoint():
    """Compatibility no-op; Store owns SQLite connections and checkpoints."""


# ── library API ───────────────────────────────────────────────────────────────
def lookup(path, st=None):
    """-> (res, hit). st: stat of the *followed* path if the caller already has it."""
    if st is None:
        try:
            st = os.stat(path)
        except OSError:
            return None, True
    if st.st_mode & 0o170000 != 0o100000:
        return None, True
    ino, mt, sz = st.st_ino, st.st_mtime_ns, st.st_size
    r = _mem.get(ino)
    if r is None:
        value, found = _media_store.get_with_status(st)
        r = _mem[ino] = (mt, sz, value) if found else _ABSENT
    if r is not None and r[0] == mt and r[1] == sz:
        stats[0] += 1
        _duration_index_put(path, st, r[2])
        return r[2], True
    stats[1] += 1
    res = probe_path(path)
    if VERBOSE > 1:
        _vlog(
            2,
            f"probe {path}: {'native cannot tell, magic ' + repr(_magic(path)) if res is False else res}",
        )
    if res is False:
        if _defer is not None:
            _defer.append((path, ino, mt, sz))
            return None, False
        res = _slow_one(
            path
        )  ## ALT: _mediainfo_one(path) (pymediainfo only; no ffprobe)
        if res is False:  # no pymediainfo / failed: remember for this session only
            _mem[ino] = (mt, sz, None)
            return None, False
    _put(ino, mt, sz, res, st, path)
    return res, False


def info(path, st=None):
    return lookup(path, st)[0]


def duration(path, st=None):
    """ms, or -1 if not media"""
    r = lookup(path, st)[0]
    return -1 if r is None else r[0]


def codec(path, st=None):
    """first video codec ('' if none / not media)"""
    r = lookup(path, st)[0]
    return r[1].partition(" / ")[0] if r else ""


def dir_get(ino):
    """-> (mtime_ns, obj) | None.  Opaque per-directory aggregate; the caller decides validity
    (a directory's mtime changes when entries are added/removed/renamed, NOT on in-place edits)."""
    return _dmem.get(ino)


def dir_get_stat(st):
    _dstats[st.st_ino] = st
    r = _dmem.get(st.st_ino)
    if r is None:
        obj = _dir_store.get(st)
        r = _dmem[st.st_ino] = (st.st_mtime_ns, obj) if obj is not None else None
    if r is None:
        return None
    return r if r[1] is not None else None


def dir_put(ino, mt, obj, st=None):
    """obj: anything marshal can dump (tuples/lists/dicts/str/int/None)"""
    _dmem[ino] = (mt, obj)
    st = st or _dstats.get(ino)
    if st is not None:
        _dstats[ino] = st
        _dir_store.put(st, obj)


def many(paths):
    """{path: res} for the regular files among paths. One batched query, serial probes."""
    sts = {}
    need = []
    for p in paths:
        try:
            s = os.stat(p)
        except OSError:
            continue
        if s.st_mode & 0o170000 != 0o100000:
            continue
        sts[p] = s
        if s.st_ino not in _mem:
            need.append(s)
    if need:
        for ino, row in _media_store.get_many_records(need).items():
            _mem[ino] = row
        for st in need:
            _mem.setdefault(st.st_ino, _ABSENT)
    return {p: lookup(p, s)[0] for p, s in sts.items()}


def _prime(paths):
    """Batch-load persisted hits before a CLI resolve pass."""
    stats_by_path = []
    unique = {}
    for path in paths:
        try:
            st = os.stat(path)
        except OSError:
            stats_by_path.append(None)
            continue
        stats_by_path.append(st)
        if st.st_mode & 0o170000 == 0o100000 and st.st_ino not in _mem:
            unique.setdefault(st.st_ino, st)
    if unique:
        records = _media_store.get_many_records(unique.values())
        for ino in unique:
            _mem[ino] = records.get(ino, _ABSENT)
    return stats_by_path


# ── CLI ───────────────────────────────────────────────────────────────────────
def _level(t, out, subs):
    """one directory: files -> out, kept subdirs -> subs"""
    d, ad, keep = t
    try:
        with os.scandir(d) as it:
            for e in it:
                try:
                    name = e.name
                    if e.is_dir(follow_symlinks=False):
                        ak = ad + "/" + name
                        k = keep or "-anim" in name or ak == ANIM_ROOT
                        # CHG(gallery kinds): + '<date>-<kind>[-<artist>]' for kind in pics|apics|manga|cos (same rule as vdserver.is_gallery_dir); the loose pics test stays.
                        # ## ALT: if not k and (name.endswith("-pics") or "-pics-" in name):
                        if not k and (name.endswith("-pics") or "-pics-" in name or _GALLERY_RX.match(name)):
                            continue  # whole subtree: only webp/gif
                        subs.append((e.path, ak, k))
                    elif name.endswith(SKIP_EXT) or (
                        not keep and name.endswith(".webp")
                    ):
                        continue
                    else:
                        out.append(e.path)  # files AND symlinks; stat() filters
                except OSError:
                    pass
    except OSError:
        pass


def scan(root):
    ra = os.path.realpath(root)
    stack = [(root, ra, ra == ANIM_ROOT or ra.startswith(ANIM_ROOT + "/"))]
    out = []
    while stack:
        _level(stack.pop(), out, stack)
    return out


def _parallel(paths, n):
    global _defer, _worker_new
    """fork n workers over paths; they only read _mem and probe, the parent owns sqlite"""
    library_mode = _defer is None
    library_deferred = []
    step = -(-len(paths) // n)
    kids = []
    for k in range(n):
        r, w = os.pipe()
        pid = os.fork()
        if pid == 0:
            try:
                os.close(r)
                _worker_new = {}
                if library_mode:
                    _defer = []
                chunk = paths[k * step : (k + 1) * step]
                out = [lookup(p)[0] for p in chunk]
                with os.fdopen(w, "wb") as f:
                    f.write(marshal.dumps((out, _worker_new, _defer)))
                _duration_store.flush()
            except BaseException:
                import traceback

                traceback.print_exc()
                os._exit(1)
            os._exit(0)
        os.close(w)
        kids.append((pid, r))
    res = []
    for worker_index, (pid, r) in enumerate(kids):
        with os.fdopen(r, "rb") as f:
            data = f.read()
        if os.waitpid(pid, 0)[1] or not data:
            sys.exit("vdprobe: worker failed (traceback above); nothing written")
        out, new, dfr = marshal.loads(data)
        res.extend(out)
        chunk = paths[worker_index * step : (worker_index + 1) * step]
        stats_by_key = {}
        path_by_key = {}
        for path in chunk:
            try:
                st = os.stat(path)
            except OSError:
                continue
            key = (st.st_ino, st.st_mtime_ns, st.st_size)
            stats_by_key[key] = st
            path_by_key[key] = path
        for ino, (mt, sz, value) in new.items():
            key = (ino, mt, sz)
            st = stats_by_key.get(key)
            if st is not None:
                _put(ino, mt, sz, value, st, path_by_key[key])
        if library_mode:
            library_deferred.extend(dfr)
        else:
            _defer.extend(dfr)
    if library_mode and library_deferred:
        got = _resolve_deferred(library_deferred)
        positions = {}
        for i, path in enumerate(paths):
            positions.setdefault(path, []).append(i)
        ## ALT: serial batch + per-file pymediainfo, inline in _parallel (superseded by _resolve_deferred)
        #         got = dict(_mediainfo_batch(library_deferred))
        #         positions = {}
        #         for i, path in enumerate(paths):
        #             positions.setdefault(path, []).append(i)
        #         for item in library_deferred:
        #             path, ino, mt, sz = item
        #             if path not in got:
        #                 result = _mediainfo_one(path)
        #                 try:
        #                     st = os.stat(path)
        #                 except OSError:
        #                     continue
        #                 if (st.st_ino, st.st_mtime_ns, st.st_size) != (ino, mt, sz):
        #                     continue
        #                 if result is False:
        #                     result = None
        #                     _mem[ino] = (mt, sz, None)
        #                 else:
        #                     _put(ino, mt, sz, result, st, path)
        #                 got[path] = result
        for path, result in got.items():
            for i in positions.get(path, ()):
                res[i] = result
    return res


def resolve(paths, workers=WORKERS, stated=None):
    """serial while it's cheap (warm cache = ~6us/file); fork only when it stops being"""
    out = []
    n = len(paths)
    i = 0
    stat, get = os.stat, _mem.get
    while i < n:
        t = time.perf_counter()
        j = min(n, i + 256)
        for index, p in enumerate(paths[i:j], i):
            if stated is not None:
                s = stated[index]
            else:
                try:
                    s = stat(p)
                except OSError:
                    s = None
            if s is None:
                out.append(None)
                continue
            if s.st_mode & 0o170000 != 0o100000:
                out.append(None)
                continue
            r = get(s.st_ino)
            if r is not None and r[0] == s.st_mtime_ns and r[1] == s.st_size:
                _duration_index_put(p, s, r[2])
                out.append(r[2])
            else:
                out.append(lookup(p, s)[0])
        dt = time.perf_counter() - t
        k, i = i, j
        if workers > 1 and n - i >= PAR_MIN and dt / (j - k) > SLOW:
            _vlog(
                1,
                f"resolve: {dt / (j - k) * 1e6:.0f}us/file > {SLOW * 1e6:.0f}us with {n - i} left (>= {PAR_MIN}) -> forking {workers} workers",
            )
            out += _parallel(paths[i:], workers)
            break
    return out


# ── slow path: pool + mediainfo batches | pymediainfo | ffprobe ───────────────
# flow:  deferred (path, ino, mt, sz) ─┬ _mi_ok  ─> mediainfo batch ─┐ (answered)  ──────────────┐
#                                      └ !_mi_ok ─> per-file ────────┴ (missed/timeout) ─> per-file ┴> re-stat -> cache
#        per-file = pymediainfo (if importable) -> ffprobe.  Both phases use the SAME _Pool.
# WHY threads: all engines run outside the GIL (subprocess / ctypes), so no fork + no pickling of results.
# WHY daemon threads, not ThreadPoolExecutor: pymediainfo can't be killed; a hung worker must not block
#   interpreter exit in ranger (executor threads are joined at exit).  Cost: a hung worker stays lost.
# ASSUMPTION (UNVERIFIED): concurrent MediaInfo.parse() in one process is safe (separate handles).
# DIAG: stats go to stderr via VDPROBE_DEBUG=1.
_TMO = object()  # map(): task missed the deadline
_pool = None
_have_pymi = None
FF_NAMES = {
    "h264": "AVC",
    "hevc": "HEVC",
    "vp9": "VP9",
    "vp8": "VP8",
    "av1": "AV1",
    "mpeg4": "MPEG-4 Visual",
    "flv1": "Sorenson Spark",
    "vp6f": "VP6",
    "vp6": "VP6",
    "theora": "Theora",
}  # ffprobe codec_name -> mediainfo Format; unknown -> upper-cased ffprobe name (EXTEND here)


class _Pool:
    def __init__(self, n):
        self.q = queue.SimpleQueue()
        self.n = n
        for _ in range(n):
            threading.Thread(target=self._run, daemon=True).start()

    def _run(self):
        while True:
            fn, i, arg, out, dead = self.q.get()
            if dead.is_set():
                continue  # submitter gave up already
            try:
                r = fn(arg)
            except Exception:
                r = False
            out.put((i, r))

    def map(self, fn, args, deadline):
        """[fn(a) for a in args] run on the pool; _TMO where the overall deadline (s) passed"""
        out, dead = queue.SimpleQueue(), threading.Event()
        for i, a in enumerate(args):
            self.q.put((fn, i, a, out, dead))
        res = [_TMO] * len(args)
        end = time.monotonic() + deadline
        try:
            for _ in args:
                i, r = out.get(timeout=max(0.0, end - time.monotonic()))
                res[i] = r
        except queue.Empty:
            pass
        dead.set()
        return res


def _get_pool():
    global _pool
    if _pool is None:
        _pool = _Pool(max(1, WORKERS))
    return _pool


def _mi_ok(path):
    """True if the mediainfo CLI can be trusted with this path"""
    return not MI_BAD.search(path)


def _pymi_ok():
    global _have_pymi
    if _have_pymi is None:
        _have_pymi = find_spec("pymediainfo") is not None
    return _have_pymi


def _ffprobe_one(path):
    """-> (ms, codec) | None (still image / no duration) | False (couldn't ask / failed)"""
    try:
        # "file:" pins the protocol: no pipe:/http:/concat: reinterpretation of odd names
        r = subprocess.run(
            [
                "ffprobe",
                "-v",
                "error",
                "-of",
                "json",
                "-show_entries",
                "format=duration:stream=codec_type,codec_name:stream_disposition=attached_pic",
                "-i",
                "file:" + os.path.abspath(path),
            ],
            capture_output=True,
            stdin=subprocess.DEVNULL,
            timeout=FF_TMO,
        )
        if r.returncode:
            return (
                False  # ## ALT: None (cache "not media"); False = retry next run, safer
            )
        j = json.loads(r.stdout)
    except OSError, ValueError, subprocess.TimeoutExpired:
        return False  # no ffprobe / junk output / frozen
    try:
        dur = float(j.get("format", {}).get("duration"))
    except TypeError, ValueError:
        return None
    if not math.isfinite(dur) or dur < 0:
        return None
    codecs = []
    for st in j.get("streams", ()):
        if st.get("codec_type") != "video":
            continue
        if st.get("disposition", {}).get("attached_pic") and not ALL_VIDEO:
            continue  # cover art
        c = FF_NAMES.get(st.get("codec_name"), str(st.get("codec_name")).upper())
        if c not in codecs:
            codecs.append(c)
    return round(dur * 1000), " / ".join(codecs)


def _slow_one(path):
    """per-file engines in order: pymediainfo -> ffprobe.  -> (ms, codec) | None | False (nobody could tell)"""
    t = time.perf_counter()
    if _pymi_ok():
        r = _mediainfo_one(path)
        if r is not False and not (r and r[1] and not r[0]):
            _vlog(2, f"pymediainfo {path}: {r}  {time.perf_counter() - t:.3f}s")
            return r
        # WHY: pymediainfo reports "video, duration unknown" as (0, codec) (seen: ogv); never cache a fake 0
        _vlog(
            2,
            f"pymediainfo {path}: {'failed' if r is False else 'no duration'} -> ffprobe",
        )
    else:
        _vlog(2, f"pymediainfo not importable -> ffprobe {path}")
    r = _ffprobe_one(path)
    _vlog(2, f"ffprobe {path}: {r}  {time.perf_counter() - t:.3f}s")
    return r


def _mi_batch(items):
    """one mediainfo process over pre-vetted paths -> {path: res}; absent = not answered (timeout/crash)"""
    meta = {
        os.path.abspath(it[0]): it[0] for it in items
    }  # CompleteName echoes the (absolute) arg
    out = {}
    t = time.perf_counter()
    try:
        r = subprocess.run(
            ["mediainfo", "--ParseSpeed=0", "--Inform=" + FMT, "--", *meta],
            capture_output=True,
            stdin=subprocess.DEVNULL,
            timeout=MI_TMO_BASE + MI_TMO_FILE * len(meta),
        )
    except FileNotFoundError:
        print("vdprobe: mediainfo not found; per-file fallback", file=sys.stderr)
        return out
    except subprocess.TimeoutExpired:
        _vlog(
            1,
            f"mediainfo batch of {len(meta)}: TIMEOUT after {time.perf_counter() - t:.1f}s, killed; files re-asked one by one",
        )
        return out  # run() killed it; caller re-asks these one by one
    for l in r.stdout.splitlines():
        f = l.split(b"\t")
        p = meta.get(os.fsdecode(b"\t".join(f[2:]))) if len(f) > 2 else None
        if p is None:
            continue
        d, c = f[0].decode(), f[1].decode("utf-8", "surrogateescape")
        out[p] = (int(d), c) if d.isdigit() else ((0, c) if c else None)
    _vlog(
        1,
        f"mediainfo batch: asked {len(meta)} answered {len(out)} rc={r.returncode} {time.perf_counter() - t:.2f}s",
    )
    return out


def _slow_task(t):
    return _mi_batch(t[1]) if t[0] == "B" else _slow_one(t[1][0][0])


def _resolve_deferred(items):
    """items [(path, ino, mt, sz)] -> {path: res}; res None when nobody could tell (not cached to disk).
    Replaces the serial _mediainfo_batch (kept below as ## ALT)."""
    uniq = {it[0]: it for it in items}
    if not uniq:
        return {}
    pool = _get_pool()
    safe = [it for it in uniq.values() if _mi_ok(it[0])]
    unsafe = [it for it in uniq.values() if not _mi_ok(it[0])]
    if VERBOSE:
        _vlog(
            1,
            f"slow path: {len(uniq)} files -> {len(safe)} mediainfo-safe, {len(unsafe)} unsafe; pool {pool.n} threads",
        )
        for it in unsafe[: None if VERBOSE > 1 else 3]:
            _vlog(
                1,
                f"  unsafe for mediainfo CLI (char {MI_BAD.search(it[0]).group()!r}): {it[0]}",
            )
    step = max(
        25, min(MI_BATCH, -(-len(safe) // (pool.n * 4)))
    )  # keep every worker busy
    tasks = [("B", safe[i : i + step]) for i in range(0, len(safe), step)]
    tasks += [("S", [it]) for it in unsafe]
    tmo = (
        max(MI_TMO_BASE + MI_TMO_FILE * step, FF_TMO) * (-(-len(tasks) // pool.n)) + 10
    )
    got = {}
    for t, r in zip(tasks, pool.map(_slow_task, tasks, tmo)):
        if t[0] == "B":
            if isinstance(r, dict):
                got.update(r)
        elif r is not _TMO:
            got[t[1][0][0]] = r
    # phase 2: safe files that mediainfo left unanswered -> per-file engines, same pool
    redo = [("S", [it]) for it in safe if it[0] not in got]
    if redo:
        for t, r in zip(
            redo,
            pool.map(
                _slow_task,
                redo,
                (max(FF_TMO, MI_TMO_BASE) * (-(-len(redo) // pool.n)) + 10),
            ),
        ):
            got[t[1][0][0]] = False if r is _TMO else r
    if os.environ.get("VDPROBE_DEBUG"):
        print(
            f"vdprobe: slow {len(uniq)} (mi batches {len(tasks) - len(unsafe)}, unsafe {len(unsafe)}, redo {len(redo)})",
            file=sys.stderr,
        )
    res = {}
    for path, ino, mt, sz in uniq.values():
        r = got.get(path, False)
        try:
            st = os.stat(path)
        except OSError:
            res[path] = None
            continue
        if (st.st_ino, st.st_mtime_ns, st.st_size) != (ino, mt, sz):
            res[path] = (
                None  # changed under us: don't cache a verdict for a different file
            )
            continue
        if r is False:
            _mem[ino] = (mt, sz, None)  # session-only memo, never persisted
            res[path] = None
        else:
            _put(ino, mt, sz, r, st, path)
            res[path] = r
    return res


## ALT: serial, unsanitized mediainfo batches (benefit: no threads, ~30 lines). Dropped: freezes on
## glob/odd paths, no timeout, no fallback, 1 process at a time (the TODO below is what _Pool does now).
# # TODO: run mediainfo in parallel -- for e.g. irome_root with 4k .flv
# def _mediainfo_batch(items):
#     got = []
#     for i in range(0, len(items), 200):
#         part = items[i : i + 200]
#         meta = {it[0]: it for it in part}
#         try:
#             r = subprocess.run(
#                 ["mediainfo", "--ParseSpeed=0", "--Inform=" + FMT, "--", *meta],
#                 capture_output=True,
#             )
#         except FileNotFoundError:
#             print("vdprobe: mediainfo not found; fallback skipped", file=sys.stderr)
#             break
#         for l in r.stdout.splitlines():
#             f = l.split(b"\t")
#             it = meta.get(os.fsdecode(b"\t".join(f[2:]))) if len(f) > 2 else None
#             if it is None:
#                 continue
#             d, c = f[0].decode(), f[1].decode("utf-8", "surrogateescape")
#             res = (int(d), c) if d.isdigit() else ((0, c) if c else None)
#             try:
#                 st = os.stat(it[0])
#             except OSError:
#                 continue
#             if (st.st_ino, st.st_mtime_ns, st.st_size) != it[1:]:
#                 continue
#             _put(it[1], it[2], it[3], res, st, it[0])
#             got.append((it[0], res))
#     return got


# ── CLI args ──────────────────────────────────────────────────────────────────
_DU = {"h": 3600000, "m": 60000, "s": 1000, "ms": 1}
_D1 = re.compile(
    r"(\d+)(?:\.(\d+))?(ms|h|m|s)?"
)  # one number [+ unit]: 1500  13.013  334s  1.5m
_DN = re.compile(
    r"(?:(\d+)h)?(?:(\d+)m(?!s))?(?:(\d+)s)?(?:(\d+)ms)?"
)  # compound: 1m22s  22s34ms
_INF = 1 << 62


def _dur_atom(t):
    """'334s' | '1m22s' | '22s34ms' | '13.013' (s) | '1500' (ms) -> (lo, hi) ms covered by its last digit.
    Fraction arithmetic: no float fuzz (13.013 must be exactly 13013 ms)."""
    m = _D1.fullmatch(t)
    if m:
        whole, frac, u = m.groups()
        unit = (
            _DU[u] if u else (1 if frac is None else 1000)
        )  # bare int = ms, bare float = s
        fr = frac or ""
        val = Fraction(int(whole + fr), 10 ** len(fr)) * unit
        q = Fraction(unit, 10 ** len(fr))
    else:
        m = _DN.fullmatch(t)
        if not m or not any(m.groups()):
            raise ValueError(t)
        pairs = [
            (int(x), u) for x, u in zip(m.groups(), (3600000, 60000, 1000, 1)) if x
        ]
        val, q = sum(x * u for x, u in pairs), min(u for _, u in pairs)
    lo = math.ceil(val)
    return lo, max(lo, math.ceil(val + q) - 1)


def parse_dur(spec):
    """[+-]N[..N] | N.. | ..N -> inclusive (lo, hi) ms"""
    t = spec.strip()
    try:
        if t[:1] in ("+", "-"):
            lo, hi = _dur_atom(
                t[1:]
            )  # "+1..2" / "-1..2": ValueError (the dots don't parse as an atom)
            return (lo, _INF) if t[0] == "+" else (0, hi)
        if ".." in t:
            x, y = t.split("..", 1)
            return (_dur_atom(x)[0] if x else 0, _dur_atom(y)[1] if y else _INF)
        return _dur_atom(t)
    except ValueError, KeyError:
        sys.exit(
            f"vdprobe: bad -d {spec!r}; expected [+-]N[..N], N like 1500 | 13.013 | 334s | 1m22s | 22s34ms"
        )


def _args(argv):
    nul, verbose, dur, targets = False, 0, None, []
    it = iter(argv)
    for a in it:
        if a == "--":
            targets.extend(it)
        elif a == "-0":
            nul = True
        elif a == "-d" or (a.startswith("-d") and len(a) > 2):
            v = a[2:] if len(a) > 2 else next(it, None)
            if v is None:
                sys.exit("vdprobe: -d needs a value")
            dur = parse_dur(v)
        elif re.fullmatch(r"-v+", a):
            verbose += len(a) - 1
        elif a in ("-h", "--help"):
            print(__doc__.split("cache ")[0])
            sys.exit(0)
        elif a == "-" or not a.startswith("-"):
            targets.append(a)
        else:
            sys.exit(
                f"vdprobe: unknown option {a!r} (a path starting with '-' goes after --)"
            )
    return nul, verbose, dur, targets or ["."]


def main(argv):
    global FLUSH_EVERY, _defer, VERBOSE
    import gc

    gc.disable()
    t0 = time.perf_counter()
    FLUSH_EVERY = 1 << 60  # one transaction at the end; workers never touch sqlite
    _media_store.flush_every = FLUSH_EVERY
    _dir_store.flush_every = FLUSH_EVERY
    nul, VERBOSE, dur, targets = _args(argv[1:])
    sys.stdout.reconfigure(errors="surrogateescape")
    checkpoint()
    _defer = []
    _vlog(
        1,
        f"cache {_STORE_DB}; targets {targets}; -d {dur if dur else 'off'}; workers {WORKERS}",
    )
    paths = []
    for tg in targets:
        t = time.perf_counter()
        if tg == "-":
            got = [p for p in sys.stdin.read().split("\0" if nul else "\n") if p]
            what = "stdin"
        elif os.path.isdir(tg):
            got = scan(tg)
            what = "walked (scan policy applied)"
        else:
            got = [tg]
            what = "file as given"
        _vlog(
            1,
            f"target {tg!r}: {len(got)} paths, {what}, {time.perf_counter() - t:.2f}s",
        )
        paths += got
    n0 = len(paths)
    paths = list(dict.fromkeys(paths))  # same file via two targets: one line
    _vlog(1, f"{n0} paths, {n0 - len(paths)} duplicates dropped")
    t = time.perf_counter()
    stated = _prime(paths)
    if VERBOSE:
        reg = [s for s in stated if s is not None and s.st_mode & 0o170000 == 0o100000]
        warm = sum(
            1
            for s in reg
            if (r := _mem.get(s.st_ino)) and r[0] == s.st_mtime_ns and r[1] == s.st_size
        )
        _vlog(
            1,
            f"stat+cache load {time.perf_counter() - t:.2f}s: {len(paths) - len(reg)} missing/non-regular, "
            f"{warm} cache hits, {len(reg) - warm} to probe",
        )
    t = time.perf_counter()
    out = resolve(paths, stated=stated)
    _vlog(
        1,
        f"resolve {time.perf_counter() - t:.2f}s: native probes {stats[1]}, deferred to slow path {len(_defer)}",
    )
    ndefer = len(_defer)
    by_path = {}
    for i, p in enumerate(paths):
        by_path.setdefault(p, []).append(i)
    t = time.perf_counter()
    for p, r in _resolve_deferred(
        _defer
    ).items():  ## ALT: _mediainfo_batch(_defer) (serial)
        for i in by_path.get(p, ()):
            out[i] = r
    if ndefer:
        _vlog(1, f"slow path total {time.perf_counter() - t:.2f}s")
    lines = []
    for p, r in zip(paths, out):
        if r and r[1]:
            if dur and not dur[0] <= r[0] <= dur[1]:
                continue
            lines.append(f"{r[0]}\t{r[1]}\t{p}\n")
    _vlog(
        1,
        f"output {len(lines)} of {sum(1 for r in out if r and r[1])} video files"
        + (
            f" after -d {dur[0]}..{dur[1] if dur[1] < _INF else 'inf'} ms"
            if dur
            else ""
        ),
    )
    sys.stdout.write("".join(lines))
    sys.stdout.flush()
    flush()
    checkpoint()
    print(
        f"vdprobe: files {len(paths)}  probed {stats[1]}  mediainfo {ndefer}  "
        f"{time.perf_counter() - t0:.2f}s",
        file=sys.stderr,
    )
    os._exit(0)  # skip tearing down a few hundred thousand objects


if __name__ == "__main__":
    main(sys.argv)

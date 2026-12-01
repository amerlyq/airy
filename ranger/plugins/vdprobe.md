

# FLV (native parser)

WARN: - `pymediainfo` gave the same codec names and durations within a few hundred ms on the three files I compared. It reports 3218 ms where native gives 3200 on `h264.flv`.

Duration comes from the last 3 tags timestamps, found by walking back through each tag's trailing previous-tag-size field.
The first audio/video timestamp is subtracted so live-recorded files with an offset start are correct.

- `onMetaData` duration is only a cross-check, accepted when it is within 5 s above the tail value, and a fallback when the tail isn't a clean tag chain.
- Codec comes from the first video tag, including the newer HEVC/AV1/VP9 header form.
- Anything it can't prove returns `False` and goes to the slow path: unknown codec ids, multitrack, bad tag types, header says video but none found, no usable duration.
- A truncated download reports the full metadata duration, same as `ffprobe`.
- I didn't bump `VERSION`, because that would drop your whole mediainfo table. Existing `.flv` rows from mediainfo stay valid.

**Slow path**
- `_mi_ok` sends only paths without `[\x00-\x1f\x7f*?[]%\\]` or surrogates to mediainfo batches. Everything else goes per file to `pymediainfo`, then `ffprobe`.
- A mediainfo batch has a timeout and is killed if it freezes. Files it didn't answer, or that were never sent to it, are retried per file.
- One daemon-thread pool (`_Pool`) runs batches and per-file jobs together. Every answer is re-stat'ed before it is cached.
- The old serial `_mediainfo_batch` and the inline fallback in `_parallel` are kept as `## ALT` comments.
- Besides the slow path, I fixed a bug in the old mediainfo path: a relative scan root never matched mediainfo's output. It now sends absolute paths.
- `ffprobe` is called with `file:` and the absolute path so odd names aren't read as `pipe:`/`http:`. It skips cover art unless `ALL_VIDEO` is set.

**Open risks**
- It is unverified which characters actually freeze mediainfo; `MI_BAD` is a deliberate superset, so a false "unsafe" only costs speed.
- Codec names for Screen Video, VP6 and the non-standard HEVC id are from memory; unknown ids fall back to mediainfo anyway.
- A hung `pymediainfo` call can't be killed, so that worker thread is lost for the session.
- Concurrent `MediaInfo.parse` calls are assumed thread-safe.
- `many()` still resolves slow files serially; I can route it through the pool if you want.
- A non-zero `ffprobe` exit isn't cached as "not media" (marked `## ALT` in `_ffprobe_one`).


===============

`vdprobe.py` now has `-v`/`-vv`, `-d` and multiple path arguments. I tested the spec parser, multi-target runs, `-d` filtering and the verbose slow path in the sandbox. I did not test against the real mediainfo CLI.

**Usage**
```
vdprobe.py [-v[v]] [-d SPEC] [-0] [--] [PATH | -]...
```

**Paths**
- Any mix of dirs, files and `-` (stdin) works, and the default is `.`.
- Dirs get the scan policy. Files you name explicitly skip it, since you asked for them.
- Duplicates across targets are listed once.
- `--` ends options. An unknown option errors out.

**`-d SPEC`**
- It filters inclusively in ms, on video files only, as before.
- `-d -90s` and `-d-90s` both work.

| SPEC | Matches |
|---|---|
| `N` | equal, covering everything its least significant digit spans |
| `+N` or `N..` | at least N |
| `-N` or `..N` | at most N |
| `N..M` | from start of N through end of M's digit |

- `N` forms are `1500` (ms), `13.013` (float, seconds), `334s`, `2m`, `1h`, `1m22s`, `22s34ms` and `1.5s`.
- Examples: `334s` → 334000..334999 ms, `1.5s` → 1500..1599 ms, `13.013` → exactly 13013 ms, `2s..3s` → 2000..3999 ms.
- Decimals are exact (no float fuzz).
- That "equal" rule is my reading of your spec. If you want exact-ms equality instead, say so.

**`-v` (stderr only, stdout unchanged)**
- Prints targets and file counts, the cache load (hits, misses, non-regular) and resolve timing.
- Explains why it goes serial or forks, and which paths the mediainfo CLI can't be trusted with, with the offending char.
- Reports each mediainfo batch (asked, answered, rc, time or timeout), the slow-path total and how many lines `-d` kept.
- `-vv` adds one line per probed file, with the magic bytes for files the native parser can't handle, and one per engine call in the slow path with its result and time.
- Cache hits are counted at load time, not logged per file.

**Extra fix:** `pymediainfo` returns duration 0 for files like Ogg/Theora, which would have been cached as `0`. When it gives a codec but no duration, `_slow_one` now asks `ffprobe` instead; `d2/ok.ogv` now reports 2000 ms.

Files are in /mnt/user-data/outputs:
- vdprobe.py

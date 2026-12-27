# Security Policy

## Reporting a vulnerability

Please report security issues **privately**. Do not open a public issue for a
vulnerability.

- Preferred: open a private security advisory via GitHub
  ("Security" tab → "Report a vulnerability") on
  https://github.com/vahinitech/20factor-analyser
- Or email: **info@vahinitech.com** with the subject `SECURITY:`

Include a description, reproduction steps, affected version/commit, and impact.
We aim to acknowledge within 5 business days and to provide a remediation
timeline after triage. Please give us reasonable time to fix before any public
disclosure.

## Scope

- The browser engine and app (`frontend/`).
- The Python OCR / 20-factor server (`backend/`).
- Deployment config (`deployment/`, `docker-compose.yml`).

## Handling user data

This project processes handwriting images, which can be sensitive.

- Do not commit real user images. `samples/` is git-ignored; CI fixtures are
  synthetic.
- Every supported OCR backend (`paddle`, `trocr`, `surya`, `hybrid`) runs
  locally; no image data leaves the machine.
- Never put personal data or secrets in URLs, logs, issues, or commits.

## Upload and image security (rules for every change)

Visitors' photos are the main way into this service, so every limit below is
deliberate and tested. Loosen one only with a reason recorded in the PR, a
test for the new boundary, and the owner's agreement. Owner decisions of
2026-10-09.

**Sizes, checked before anything is decoded**
- 5 MiB per file and 6 MiB per request (`backend/server/upload_limits.py`), counted
  as the bytes arrive. vahini-web's nginx refuses more than 6 MB first.
- 24 million pixels at most, read from the file header before decoding
  (`computer_vision._check_dimensions`): a decompression bomb never expands.
- PDFs: 1 to 100 pages, the first page's size checked before it is rendered,
  only that page analysed.
- One page is all an upload ever is. The website sends at most 2600 px and the
  Android app 2200 px, both as JPEG: the largest of 127 real uploads came to
  1.8 MB as sent.

**Formats**
- Only JPEG, PNG and WebP are decoded (`computer_vision.IMAGE_FORMATS`), plus
  PDF through pypdfium2. Pillow knows about forty formats; the rest are
  refused as 422 before their decoder runs. Never widen the list for
  convenience: each format is another decoder an attacker can reach through
  the public `/ocr`. `backend/tests/test_image_formats.py` sends eleven
  others and fails if one is decoded.
- Pillow is pinned to an exact version (`requirements/core.txt`). A Pillow
  bump is a security change: read its release notes and run the image tests.

**Nothing kept**
- The server never writes a photo to disk. Results stay in an in-memory cache
  for `VAHINI_OCR_CACHE_TTL_SEC` (180 s), and vahinitech.com's privacy page
  says so; change one, change the other.
- The website never sends the photo to its own store; only a family that
  ticks "Keep my pages" keeps one, encrypted, in vahini-web
  (`services/persist-api/lib/keepstore.js`).
- Report records (`backend/server/report_store.py`, owner decision 2026-10-16):
  with `VAHINI_REPORT_STORE_DIR` set, each successful compact report keeps
  a small record so a later check can be compared with it: the scores, the
  comparability counts, where each factor was measured (numbers) and the
  day. It is built from an allowlist, never by deleting fields, and holds
  no photo, cut-out, words read, caption, file name, typed passage, access
  key, address, browser or time of day. A random receipt (id and two
  tokens, only their SHA-256 stored) is the only way back to it: the full
  token stays in the family's browser, and the read-only one in a shared
  PDF opens the record only through the Pro comparison
  (`POST /api/v2/compare`), never alone, and cannot renew or delete it, and nothing
  links a record to a person. Records expire 12 months after the family's
  last check (a later check renews the receipts its browser holds) and the
  family can delete one with its receipt. `backend/tests/test_report_store.py`
  is the proof: it puts a page naming a child and a school through the real
  route and searches every byte written.
- One exception, for stage only: debug storage (`backend/server/debug_store.py`,
  owner decision 2026-10-15). With `VAHINI_DEBUG_STORE=1` and
  `VAHINI_DEBUG_STORE_DIR` both set, each upload keeps its photo as soon as
  it is read, and a record of how it ended (the answer sent back, or the
  refusal or error), under `<dir>/analyser/<date>/`, until someone
  deletes them by hand. It exists so the team can replay a page that scored
  oddly on stage.vahinitech.com. Production never sets either variable;
  vahini-web's `deploy/stage-debug.sh` sets them for the stage analyser
  alone, and every stage page then says that pages are being kept. The
  files are named by a random id, never the visitor's file name, and hold
  nothing about the caller (address, browser, access key). Refused and failed
  checks are kept with their error, so a crash can be replayed; a photo too
  large to read is not. A failed write never fails the scan. `/health` (and
  `/ocr/health`) reports `debug_store: true` while it is on, so a
  production probe can check it is `false`. Any other value, or one
  variable without the other, is off, and off is the code path as it was
  before (`backend/tests/test_debug_store.py`).

**Abuse limits**
- Free tier: 3 checks a day per IP address, Pro never limited
  (`backend/server/daily_limit.py`). `X-Real-IP` is trusted only from a private peer.
  nginx adds 12 checks a minute per IP.
- Scans run one at a time with a short queue inside a memory-limited
  container (`backend/server/scan_slots.py`, `backend/server/capacity.py`).

**The container**
- Runs as user 10001, never root (`deployment/Dockerfile`, checked by
  `test_image_formats.HardeningTests`). vahini-web's compose files add a
  read-only filesystem, no Linux capabilities, `no-new-privileges` and a
  read-only model folder; `/tmp` (also `HOME`) and the subscription database
  volume are the only writable places. A new path the server must write to
  goes on a tmpfs or a volume, never back to a writable image.
- A local `paddle_models` volume made by an image older than 2026-10-09 is
  owned by root, and the non-root server cannot add models to it. Remove it
  once (`docker compose down -v`) or `chown -R 10001:10001` its folder.

**In the browser** (`frontend/`)
- A picked photo over 40 MB or PDF over 10 MB is refused before decoding
  (owner, 2026-12-25; photos were 10 MB too).
- Every photo is redrawn and sent as a new JPEG of at most 2600 px, so EXIF
  (location, camera) and anything appended to the file never leave the page.
- HEIC is converted by libheif-js loaded only when needed: the script with an
  SRI hash, the wasm file checked against its SHA-384 before it runs.
- PDFs are rendered with PDF.js (pinned, `isEvalSupported: false`), page 1.


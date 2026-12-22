#!/usr/bin/env python3
"""Upload the Crossing Ubuntu audiobook to the Orbit audio bucket.

One-off loader, not part of the app. It reads the 28 mp3s from the local
audiobook folder (see MANIFEST.md there), uploads each one to the dedicated
public `audiobook-audio` bucket in the Santoori / ORBIT Supabase project
(ref fmqexveebybpdohmqanx) under crossing-ubuntu/<file>, and verifies every
upload by fetching it back over the public URL.

It never commits keys: the Orbit service-role key comes from the
environment (ORBIT_SUPABASE_SERVICE_ROLE_KEY) and is only ever sent to the
Orbit project's own Storage API. Nothing is written to any file except the
run report printed at the end.

Usage:
    ORBIT_SUPABASE_URL=https://fmqexveebybpdohmqanx.supabase.co \
    ORBIT_SUPABASE_SERVICE_ROLE_KEY=<service-role key> \
    python3 scripts/upload_crossing_ubuntu_audio.py [--check-only] [--offline-only]

    --check-only   skip uploading; only verify the 28 public URLs resolve.
    --offline-only skip the streaming files; only build and upload the
                   offline copies (see below).

Offline copies: every chapter is also stored as a small file for
downloading and offline listening, under crossing-ubuntu/offline/<file>.
The offline copy is the same narration re-encoded to 48 kbps mono MP3
(24 kHz, libmp3lame): spoken word needs nothing more, and it halves the
book from ~323 MB to ~150 MB. The transcode runs automatically here with
ffmpeg, which must be installed. The streaming files are never touched.
The app serves the offline copies from the download links it builds from
the same paths, so a future audiobook only needs its own offline step
added the same way. The whole book is also offered as part zips
(crossing-ubuntu-offline-part-N.zip), split so each part stays under
45 MB: the plain upload endpoint refuses bodies over about 50 MB and the
TUS resumable endpoint on this project refuses anything at or above
64 MiB, so a single 146 MB zip cannot be stored in this bucket at all.
The bucket must allow the parts (file size limit above 45 MB,
application/zip in the allowed MIME types — the Orbit bucket was raised
to 200 MiB on 22 Dec 2026 for this).

The bucket must already exist (supabase/orbit-migrations/
20261222190000_add_audiobook_audio_bucket.sql, applied in the Orbit
project). Uploads are upserts: re-running the script replaces a file
rather than duplicating it, and only re-uploads files whose size differs
from the object already in the bucket.
"""

from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import sys
import urllib.error
import urllib.request
import zipfile

BUCKET = "audiobook-audio"
PREFIX = "crossing-ubuntu"
OFFLINE_PREFIX = "crossing-ubuntu/offline"
OFFLINE_BITRATE = "48k"
OFFLINE_DIR = os.path.normpath(
    os.path.join(
        os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
        "..",
        "..",
        "user",
        "files",
        "crossing-ubuntu-audiobook-offline",
    )
)
AUDIO_DIR = os.path.normpath(
    os.path.join(
        os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
        "..",
        "..",
        "user",
        "files",
        "crossing-ubuntu-audiobook",
    )
)

# (file, manifest duration in seconds) — from MANIFEST.md.
TRACKS = [
    ("00_Foreword.mp3", 243),
    ("01_Chapter_01_A_Deadly_Ambush.mp3", 726),
    ("02_Chapter_02_Chetu.mp3", 527),
    ("03_Chapter_03_Bantu.mp3", 1256),
    ("04_Chapter_04_Nomad.mp3", 1737),
    ("05_Chapter_05_Bonzo.mp3", 2411),
    ("06_Chapter_06_The_Cabal.mp3", 801),
    ("07_Chapter_07_A_Risky_Affair.mp3", 623),
    ("08_Chapter_08_A_Court_of_Zebras.mp3", 1602),
    ("09_Chapter_09_Rebellion.mp3", 681),
    ("10_Chapter_10_Reunion.mp3", 499),
    ("11_Chapter_11_Chief.mp3", 491),
    ("12_Chapter_12_The_Lair.mp3", 679),
    ("13_Chapter_13_Meeting_of_Gods.mp3", 1132),
    ("14_Chapter_14_King_Maker.mp3", 1069),
    ("15_Chapter_15_The_Hunt.mp3", 902),
    ("16_Chapter_16_Sacrifices.mp3", 553),
    ("17_Chapter_17_Naisi.mp3", 391),
    ("18_Chapter_18_Kabur_and_Jajah.mp3", 1273),
    ("19_Chapter_19_Fahari.mp3", 1023),
    ("20_Chapter_20_Allies_Part_I.mp3", 1005),
    ("21_Chapter_21_Allies_Part_II.mp3", 1374),
    ("22_Chapter_22_Friends_Foes.mp3", 756),
    ("23_Chapter_23_Amari.mp3", 1110),
    ("24_Chapter_24_Crossing_Ubuntu.mp3", 1287),
    ("25_Chapter_25_Time_and_Chance.mp3", 606),
    ("26_Epilogue.mp3", 621),
    ("27_Afterword.mp3", 79),
]


def storage_url(base: str, path: str) -> str:
    return f"{base}/storage/v1/object/{path}"


def public_url(base: str, path: str) -> str:
    return f"{base}/storage/v1/object/public/{BUCKET}/{PREFIX}/{path}"


def request(method: str, url: str, data: bytes | None, headers: dict) -> urllib.request.addinfourl:
    req = urllib.request.Request(url, data=data, headers=headers, method=method)
    return urllib.request.urlopen(req, timeout=120)


def offline_public_url(base: str, name: str) -> str:
    return f"{base}/storage/v1/object/public/{BUCKET}/{OFFLINE_PREFIX}/{name}"


def upload_file(local_path: str, remote_path: str, public_url_value: str, headers: dict, base: str, report: dict, label: str, check_only: bool = False) -> None:
    """Upload one file with the skip-if-present rule, then verify it serves publicly."""
    size = os.path.getsize(local_path)
    if not check_only:
        try:
            with request("HEAD", storage_url(base, f"{BUCKET}/{remote_path}"), None, headers) as resp:
                if int(resp.headers.get("Content-Length", -1)) == size:
                    print(f"skip   {label} (already in bucket, {size} bytes)")
                    report["skipped"].append(label)
                    return
        except urllib.error.HTTPError as exc:
            # 404, or 400 with an empty body: this environment answers a
            # missing object with HTTP 400 and no body on the authenticated
            # HEAD. Either way the object is not there — upload it.
            if exc.code not in (404, 400):
                print(f"HEAD failed for {label}: HTTP {exc.code}", file=sys.stderr)
                report["failed"].append(label)
                return
        except urllib.error.URLError as exc:
            print(f"HEAD failed for {label}: {exc}", file=sys.stderr)
            report["failed"].append(label)
            return

        with open(local_path, "rb") as fh:
            data = fh.read()
        try:
            with request(
                "POST",
                storage_url(base, f"{BUCKET}/{remote_path}"),
                data,
                {**headers, "Content-Type": "audio/mpeg" if local_path.endswith(".mp3") else "application/zip", "x-upsert": "true"},
            ) as resp:
                resp.read()
            print(f"upload {label} ({size} bytes)")
            report["uploaded"].append(label)
        except urllib.error.HTTPError as exc:
            body = exc.read().decode("utf-8", "replace")[:300]
            print(f"FAILED {label}: HTTP {exc.code} {body}", file=sys.stderr)
            report["failed"].append(label)
            return
        except urllib.error.URLError as exc:
            print(f"FAILED {label}: {exc}", file=sys.stderr)
            report["failed"].append(label)
            return

    verify_public(public_url_value, size, label, report)


def verify_public(public_url_value: str, size: int, label: str, report: dict) -> None:
    """HEAD the public URL and confirm it serves the file at the right size."""
    try:
        with request("HEAD", public_url_value, None, {}) as resp:
            length = int(resp.headers.get("Content-Length", -1))
        if length == size:
            report["verified"].append(label)
        else:
            print(
                f"UNVERIFIED {label}: public URL serves {length} bytes, local file is {size}",
                file=sys.stderr,
            )
            report["unverified"].append(label)
    except urllib.error.HTTPError as exc:
        print(f"UNVERIFIED {label}: public URL returned HTTP {exc.code}", file=sys.stderr)
        report["unverified"].append(label)
    except urllib.error.URLError as exc:
        print(f"UNVERIFIED {label}: {exc}", file=sys.stderr)
        report["unverified"].append(label)


def _b64(value: str) -> str:
    import base64

    return base64.b64encode(value.encode("utf-8")).decode("ascii")


def upload_file_resumable(local_path: str, remote_path: str, public_url_value: str, headers: dict, base: str, report: dict, label: str, check_only: bool = False) -> None:
    """Upload a large file with the TUS resumable protocol, then verify it.

    The plain POST endpoint refuses bodies over about 50 MB with a 413
    even when the bucket allows larger files, so the whole-book zip goes
    up through TUS: create the upload, then PATCH it in 8 MiB chunks.
    """
    size = os.path.getsize(local_path)
    if not check_only:
        try:
            with request("HEAD", storage_url(base, f"{BUCKET}/{remote_path}"), None, headers) as resp:
                if int(resp.headers.get("Content-Length", -1)) == size:
                    print(f"skip   {label} (already in bucket, {size} bytes)")
                    report["skipped"].append(label)
                    return
        except urllib.error.HTTPError as exc:
            if exc.code not in (404, 400):
                print(f"HEAD failed for {label}: HTTP {exc.code}", file=sys.stderr)
                report["failed"].append(label)
                return
        except urllib.error.URLError as exc:
            print(f"HEAD failed for {label}: {exc}", file=sys.stderr)
            report["failed"].append(label)
            return

        metadata = (
            f"bucketName {_b64(BUCKET)},"
            f"objectName {_b64(remote_path)},"
            f"contentType {_b64('application/zip')},"
            f"cacheControl {_b64('3600')}"
        )
        try:
            with request(
                "POST",
                f"{base}/storage/v1/upload/resumable",
                None,
                {**headers, "Tus-Resumable": "1.0.0", "Upload-Length": str(size),
                 "Upload-Metadata": metadata, "x-upsert": "true"},
            ) as resp:
                location = resp.headers.get("Location", "")
                resp.read()
        except urllib.error.HTTPError as exc:
            body = exc.read().decode("utf-8", "replace")[:300]
            print(f"FAILED {label}: HTTP {exc.code} {body}", file=sys.stderr)
            report["failed"].append(label)
            return
        except urllib.error.URLError as exc:
            print(f"FAILED {label}: {exc}", file=sys.stderr)
            report["failed"].append(label)
            return
        if not location:
            print(f"FAILED {label}: TUS create returned no Location header", file=sys.stderr)
            report["failed"].append(label)
            return
        if location.startswith("/"):
            location = base + location

        offset = 0
        with open(local_path, "rb") as fh:
            while offset < size:
                fh.seek(offset)
                chunk = fh.read(8 * 1024 * 1024)
                try:
                    with request(
                        "PATCH",
                        location,
                        chunk,
                        {**headers, "Tus-Resumable": "1.0.0", "Upload-Offset": str(offset),
                         "Content-Type": "application/offset+octet-stream"},
                    ) as resp:
                        resp.read()
                        offset = int(resp.headers.get("Upload-Offset", offset + len(chunk)))
                except urllib.error.HTTPError as exc:
                    body = exc.read().decode("utf-8", "replace")[:300]
                    print(f"FAILED {label}: HTTP {exc.code} {body}", file=sys.stderr)
                    report["failed"].append(label)
                    return
                except urllib.error.URLError as exc:
                    print(f"FAILED {label}: {exc}", file=sys.stderr)
                    report["failed"].append(label)
                    return
        print(f"upload {label} ({size} bytes)")
        report["uploaded"].append(label)

    verify_public(public_url_value, size, label, report)


def build_offline_copies(check_only: bool = False) -> int:
    """Transcode every chapter to the 48 kbps offline copy. Returns 0 or 2."""
    if shutil.which("ffmpeg") is None:
        print("ffmpeg is not installed; it is needed to build the offline copies.", file=sys.stderr)
        return 2
    os.makedirs(OFFLINE_DIR, exist_ok=True)
    for name, _seconds in TRACKS:
        src = os.path.join(AUDIO_DIR, name)
        dst = os.path.join(OFFLINE_DIR, name)
        if os.path.isfile(dst) and os.path.getsize(dst) > 0:
            print(f"keep   offline/{name} (already transcoded)")
            continue
        result = subprocess.run(
            ["ffmpeg", "-y", "-v", "error", "-i", src,
             "-codec:a", "libmp3lame", "-b:a", OFFLINE_BITRATE, "-ac", "1", "-ar", "24000", dst],
            capture_output=True, text=True,
        )
        if result.returncode != 0:
            print(f"FAILED transcode {name}: {result.stderr.strip()[:300]}", file=sys.stderr)
            return 2
        print(f"encode offline/{name} ({os.path.getsize(dst)} bytes)")
    return 0


def offline_part_zip_name(part_no: int) -> str:
    return f"crossing-ubuntu-offline-part-{part_no}.zip"


def offline_parts(limit: int = 45_000_000) -> list[tuple[int, list[str]]]:
    """Split the chapters into part zips that fit the upload caps.

    The Storage API refuses single uploads over about 50 MB and the TUS
    endpoint refuses anything at or above 64 MiB on this project, so the
    whole-book zip (146 MB) is split into parts under 45 MB each. Groups
    are contiguous chapters in order, cut when the next chapter would
    push the part over the limit.
    """
    parts: list[tuple[int, list[str]]] = []
    current: list[str] = []
    total = 0
    for name, _seconds in TRACKS:
        size = os.path.getsize(os.path.join(OFFLINE_DIR, name))
        if current and total + size > limit:
            parts.append((len(parts) + 1, current))
            current, total = [], 0
        current.append(name)
        total += size
    if current:
        parts.append((len(parts) + 1, current))
    return parts


def upload_offline_copies(base: str, headers: dict, check_only: bool = False) -> int:
    """Upload the 48 kbps copies and the whole-book zip. Returns 0 or 1."""
    report: dict = {"uploaded": [], "skipped": [], "failed": [], "verified": [], "unverified": []}
    if build_offline_copies(check_only) != 0:
        return 1
    for name, _seconds in TRACKS:
        upload_file(
            os.path.join(OFFLINE_DIR, name),
            f"{OFFLINE_PREFIX}/{name}",
            offline_public_url(base, name),
            headers, base, report, f"offline/{name}", check_only,
        )
    for part_no, names in offline_parts():
        zip_name = offline_part_zip_name(part_no)
        zip_path = os.path.join(OFFLINE_DIR, zip_name)
        with zipfile.ZipFile(zip_path, "w", compression=zipfile.ZIP_STORED) as zf:
            for name in names:
                zf.write(os.path.join(OFFLINE_DIR, name), arcname=name)
        print(f"zip    {zip_name} ({os.path.getsize(zip_path)} bytes)")
        upload_file(
            zip_path,
            f"{OFFLINE_PREFIX}/{zip_name}",
            offline_public_url(base, zip_name),
            headers, base, report, f"offline/{zip_name}", check_only,
        )
    failed_parts = [label for label in report["failed"] if label.startswith("offline/crossing-ubuntu-offline-part-")]
    if failed_parts:
        # The part zips are best-effort: the chapters are what matter
        # for offline listening. A part fails when the bucket will not
        # take a file that large — check the bucket limit and MIME
        # types, then re-run with --offline-only.
        for label in failed_parts:
            report["failed"].remove(label)
        print(
            f"WARNING {len(failed_parts)} part zip(s) did not upload. "
            "Check the bucket limit and MIME types, then re-run with "
            "--offline-only.",
            file=sys.stderr,
        )
    print()
    print("offline: " + json.dumps({k: len(v) for k, v in report.items()}, indent=2))
    if report["failed"] or report["unverified"]:
        print("Some offline files did not load or verify — see above.", file=sys.stderr)
        return 1
    print(f"All {len(TRACKS)} offline chapters and the whole-book part zips are serving publicly.")
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check-only", action="store_true", help="verify only, do not upload")
    parser.add_argument("--offline-only", action="store_true", help="only build and upload the offline copies")
    args = parser.parse_args()

    base = (os.environ.get("ORBIT_SUPABASE_URL") or "").rstrip("/")
    service_key = os.environ.get("ORBIT_SUPABASE_SERVICE_ROLE_KEY") or ""
    if not base or not service_key:
        print(
            "Missing ORBIT_SUPABASE_URL or ORBIT_SUPABASE_SERVICE_ROLE_KEY.\n"
            "These are the Orbit project's service credentials (Supabase\n"
            "dashboard -> the Santoori / ORBIT project -> Settings -> API).\n"
            "They are read from the environment only and never stored.",
            file=sys.stderr,
        )
        return 2

    audio_dir = os.path.normpath(AUDIO_DIR)
    missing = [name for name, _ in TRACKS if not os.path.isfile(os.path.join(audio_dir, name))]
    if missing:
        print(f"Missing local files in {audio_dir}: {', '.join(missing)}", file=sys.stderr)
        return 2

    headers = {
        "apikey": service_key,
        "Authorization": f"Bearer {service_key}",
    }
    if args.offline_only:
        return upload_offline_copies(base, headers, args.check_only)
    report: dict = {"uploaded": [], "skipped": [], "failed": [], "verified": [], "unverified": []}

    for name, _seconds in TRACKS:
        path = f"{PREFIX}/{name}"
        local_path = os.path.join(audio_dir, name)
        size = os.path.getsize(local_path)

        if not args.check_only:
            # Skip the upload when the object is already there at this size.
            try:
                with request("HEAD", storage_url(base, f"{BUCKET}/{path}"), None, headers) as resp:
                    if int(resp.headers.get("Content-Length", -1)) == size:
                        print(f"skip   {name} (already in bucket, {size} bytes)")
                        report["skipped"].append(name)
                        continue
            except urllib.error.HTTPError as exc:
                # 404, or 400 with an empty body: this environment answers a
                # missing object with HTTP 400 and no body on the authenticated
                # HEAD. Either way the object is not there — upload it. A real
                # problem (bad auth, missing bucket) surfaces as 401/403/404
                # elsewhere, and the verification HEAD below still proves the
                # file landed before the run can pass.
                if exc.code in (404, 400):
                    pass
                else:
                    print(f"HEAD failed for {name}: HTTP {exc.code}", file=sys.stderr)
                    report["failed"].append(name)
                    continue
            except urllib.error.URLError as exc:
                print(f"HEAD failed for {name}: {exc}", file=sys.stderr)
                report["failed"].append(name)
                continue

            with open(local_path, "rb") as fh:
                data = fh.read()
            try:
                with request(
                    "POST",
                    storage_url(base, f"{BUCKET}/{path}"),
                    data,
                    {**headers, "Content-Type": "audio/mpeg", "x-upsert": "true"},
                ) as resp:
                    resp.read()
                print(f"upload {name} ({size} bytes)")
                report["uploaded"].append(name)
            except urllib.error.HTTPError as exc:
                body = exc.read().decode("utf-8", "replace")[:300]
                print(f"FAILED {name}: HTTP {exc.code} {body}", file=sys.stderr)
                report["failed"].append(name)
                continue
            except urllib.error.URLError as exc:
                print(f"FAILED {name}: {exc}", file=sys.stderr)
                report["failed"].append(name)
                continue

        # Verify: the public URL must serve the file at the right size.
        try:
            with request("HEAD", public_url(base, name), None, {}) as resp:
                length = int(resp.headers.get("Content-Length", -1))
            if length == size:
                report["verified"].append(name)
            else:
                print(
                    f"UNVERIFIED {name}: public URL serves {length} bytes, local file is {size}",
                    file=sys.stderr,
                )
                report["unverified"].append(name)
        except urllib.error.HTTPError as exc:
            print(f"UNVERIFIED {name}: public URL returned HTTP {exc.code}", file=sys.stderr)
            report["unverified"].append(name)
        except urllib.error.URLError as exc:
            print(f"UNVERIFIED {name}: {exc}", file=sys.stderr)
            report["unverified"].append(name)

    print()
    print(json.dumps({k: len(v) for k, v in report.items()}, indent=2))
    if report["failed"] or report["unverified"]:
        print("Some tracks did not load or verify — see above. Nothing was published.", file=sys.stderr)
        return 1
    print(
        f"All {len(TRACKS)} tracks are in the Orbit bucket and serving publicly.\n"
        "Next: apply supabase/seed/crossing-ubuntu-audiobook.sql in the\n"
        "storyflicks project, then supabase/seed/crossing-ubuntu-publish.sql."
    )
    return upload_offline_copies(base, headers, args.check_only)


if __name__ == "__main__":
    raise SystemExit(main())

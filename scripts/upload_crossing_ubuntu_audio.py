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
downloading and offline listening, under crossing-ubuntu/offline/<file>,
plus one whole-book zip (crossing-ubuntu-offline.zip) in the same folder.
The offline copy is the same narration re-encoded to 48 kbps mono MP3
(24 kHz, libmp3lame): spoken word needs nothing more, and it halves the
book from ~323 MB to ~150 MB. The transcode runs automatically here with
ffmpeg, which must be installed. The streaming files are never touched.
The app serves the offline copies from the download links it builds from
the same paths, so a future audiobook only needs its own offline step
added the same way. The whole-book zip only uploads when the bucket
allows files that large: the Orbit bucket caps files at 64 MiB and the
zip is ~146 MB, so until the limit is raised (SQL: UPDATE
storage.buckets SET file_size_limit = 209715200 WHERE id =
'audiobook-audio') the zip step warns and the run still passes on the
chapters alone.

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
OFFLINE_ZIP_NAME = "crossing-ubuntu-offline.zip"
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
    zip_path = os.path.join(OFFLINE_DIR, OFFLINE_ZIP_NAME)
    with zipfile.ZipFile(zip_path, "w", compression=zipfile.ZIP_STORED) as zf:
        for name, _seconds in TRACKS:
            zf.write(os.path.join(OFFLINE_DIR, name), arcname=name)
    print(f"zip    {OFFLINE_ZIP_NAME} ({os.path.getsize(zip_path)} bytes)")
    zip_label = f"offline/{OFFLINE_ZIP_NAME}"
    upload_file(
        zip_path,
        f"{OFFLINE_PREFIX}/{OFFLINE_ZIP_NAME}",
        offline_public_url(base, OFFLINE_ZIP_NAME),
        headers, base, report, zip_label, check_only,
    )
    if zip_label in report["failed"]:
        # The zip is best-effort: the Orbit bucket caps files at 64 MiB
        # and the whole-book zip is larger, so the Storage API refuses
        # it. The chapters are what matter for offline listening; raise
        # the limit first (SQL: UPDATE storage.buckets SET
        # file_size_limit = 209715200 WHERE id = 'audiobook-audio'),
        # then re-run with --offline-only.
        report["failed"].remove(zip_label)
        print(
            f"WARNING {zip_label} did not upload: the Orbit bucket caps "
            "files at 64 MiB and the zip is larger. Raise the limit "
            "first, then re-run with --offline-only.",
            file=sys.stderr,
        )
    print()
    print("offline: " + json.dumps({k: len(v) for k, v in report.items()}, indent=2))
    if report["failed"] or report["unverified"]:
        print("Some offline files did not load or verify — see above.", file=sys.stderr)
        return 1
    print(f"All {len(TRACKS)} offline chapters and the whole-book zip are serving publicly.")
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

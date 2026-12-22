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
    python3 scripts/upload_crossing_ubuntu_audio.py [--check-only]

    --check-only   skip uploading; only verify the 28 public URLs resolve.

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
import sys
import urllib.error
import urllib.request

BUCKET = "audiobook-audio"
PREFIX = "crossing-ubuntu"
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


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check-only", action="store_true", help="verify only, do not upload")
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
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

#!/usr/bin/env python3
"""
Bambu Lab Timelapse Downloader

Downloads timelapse videos from a Bambu Lab printer over implicit FTPS.
No external dependencies required — stdlib only.

Usage:
    python get_timelapse.py                        # download latest timelapse
    python get_timelapse.py --all                   # download all timelapses
    python get_timelapse.py --all --delete           # download all, then delete from printer
    python get_timelapse.py --list                   # just list available timelapses
    python get_timelapse.py --out /path/to/folder    # custom output directory

Configuration:
    Create a config.json next to this script with:
    {
        "printer_ip": "192.168.x.x",
        "access_code": "your_access_code"
    }
"""

import ftplib
from ftplib import all_errors
import ssl
import os
import sys
import json
import argparse
from datetime import datetime


# ---------------------------------------------------------------------------
# Configuration
# ---------------------------------------------------------------------------

CONFIG_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "config.json")


def load_config():
    if not os.path.exists(CONFIG_PATH):
        print(f"Error: config.json not found at {CONFIG_PATH}")
        print('Create one with: {{"printer_ip": "x.x.x.x", "access_code": "your_code"}}')
        sys.exit(1)
    with open(CONFIG_PATH, "r") as f:
        cfg = json.load(f)
    if not cfg.get("printer_ip") or not cfg.get("access_code"):
        print("Error: config.json must contain 'printer_ip' and 'access_code'.")
        sys.exit(1)
    return cfg


# ---------------------------------------------------------------------------
# Implicit FTPS (port 990) — Bambu printers require this
# ---------------------------------------------------------------------------

class ImplicitFTPS(ftplib.FTP_TLS):
    """FTP_TLS subclass that wraps the socket in SSL immediately (implicit FTPS)."""

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self._sock = None

    @property
    def sock(self):
        return self._sock

    @sock.setter
    def sock(self, value):
        if value is not None and not isinstance(value, ssl.SSLSocket):
            value = self.context.wrap_socket(value)
        self._sock = value


# ---------------------------------------------------------------------------
# FTP listing helpers
# ---------------------------------------------------------------------------

def parse_ftp_line(line):
    """Parse one line of a Unix-style FTP LIST response."""
    parts = line.split(maxsplit=8)
    if len(parts) < 9:
        return None
    return {
        "permissions": parts[0],
        "size": int(parts[4]),
        "month": parts[5],
        "day": int(parts[6]),
        "time_or_year": parts[7],
        "name": parts[8],
    }


def parse_date(item):
    """Best-effort date parse from an FTP listing entry."""
    try:
        year = datetime.now().year
        date_str = f"{item['month']} {item['day']} {item['time_or_year']}"
        dt = datetime.strptime(f"{year} {date_str}", "%Y %b %d %H:%M")
        if dt > datetime.now():
            dt = datetime.strptime(f"{year - 1} {date_str}", "%Y %b %d %H:%M")
        return dt
    except ValueError:
        return None


def basename_no_ext(name):
    return name.rsplit(".", 1)[0]


def human_size(nbytes):
    for unit in ("B", "KB", "MB", "GB"):
        if nbytes < 1024:
            return f"{nbytes:.1f} {unit}"
        nbytes /= 1024
    return f"{nbytes:.1f} TB"


# ---------------------------------------------------------------------------
# Progress bar (pure stdlib)
# ---------------------------------------------------------------------------

def print_progress(downloaded, total, width=40):
    if total <= 0:
        return
    pct = downloaded / total
    filled = int(width * pct)
    bar = "#" * filled + "-" * (width - filled)
    sys.stdout.write(f"\r  [{bar}] {pct:6.1%}  {human_size(downloaded)} / {human_size(total)}")
    sys.stdout.flush()


# ---------------------------------------------------------------------------
# Core logic
# ---------------------------------------------------------------------------

def connect(printer_ip, access_code):
    """Establish an implicit FTPS connection to the printer."""
    ftp = ImplicitFTPS()
    ftp.set_pasv(True)
    print(f"Connecting to {printer_ip}:990 ...")
    ftp.connect(host=printer_ip, port=990, timeout=15)
    ftp.login("bblp", access_code)
    ftp.prot_p()
    print("Connected.")
    return ftp


def list_timelapses(ftp):
    """Return a sorted list of timelapse file entries (newest first)."""
    raw = []
    ftp.cwd("/timelapse")
    ftp.retrlines("LIST", raw.append)
    items = [parse_ftp_line(line) for line in raw]
    items = [i for i in items if i is not None]

    # Also grab thumbnails so we can clean them up on delete
    raw_tn = []
    ftp.cwd("/timelapse/thumbnail")
    ftp.retrlines("LIST", raw_tn.append)
    thumbnails = [parse_ftp_line(line) for line in raw_tn]
    thumbnails = [t for t in thumbnails if t is not None]
    tn_bases = {basename_no_ext(t["name"]): t["name"] for t in thumbnails}

    # Only include videos that have a matching thumbnail (same logic as original)
    matched = [i for i in items if basename_no_ext(i["name"]) in tn_bases]
    matched.sort(key=lambda x: parse_date(x) or datetime.min, reverse=True)

    return matched, tn_bases


def download_file(ftp, remote_path, local_path, file_size):
    """Download a single file with a progress bar."""
    downloaded = 0

    with open(local_path, "wb") as f:
        def callback(data):
            nonlocal downloaded
            f.write(data)
            downloaded += len(data)
            print_progress(downloaded, file_size)

        ftp.retrbinary(f"RETR {remote_path}", callback)

    # Finish the progress line
    print_progress(file_size, file_size)
    print()  # newline after progress bar


def delete_remote(ftp, video_name, tn_bases):
    """Delete a timelapse video and its thumbnail from the printer."""
    video_path = f"/timelapse/{video_name}"
    try:
        ftp.delete(video_path)
        print(f"  Deleted remote: {video_path}")
    except all_errors as e:
        print(f"  Failed to delete {video_path}: {e}")

    base = basename_no_ext(video_name)
    if base in tn_bases:
        tn_path = f"/timelapse/thumbnail/{tn_bases[base]}"
        try:
            ftp.delete(tn_path)
            print(f"  Deleted remote: {tn_path}")
        except all_errors as e:
            print(f"  Failed to delete {tn_path}: {e}")


# ---------------------------------------------------------------------------
# Main
# ---------------------------------------------------------------------------

def main():
    default_out = os.path.join(os.path.dirname(os.path.abspath(__file__)), "timelapse")
    parser = argparse.ArgumentParser(
        description="Download timelapse videos from a Bambu Lab printer.",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="With no flags, downloads the latest timelapse to ./timelapse/",
    )
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--last", action="store_true", help="Download only the latest timelapse [default]")
    mode.add_argument("--all", action="store_true", help="Download all timelapse videos")
    mode.add_argument("--list", action="store_true", help="List available timelapses, don't download")
    parser.add_argument("--delete", action="store_true",
                        help="Delete downloaded timelapse(s) from the printer [default: keep]")
    parser.add_argument("--out", default=default_out, metavar="DIR",
                        help=f"Output directory [default: ./timelapse]")
    args = parser.parse_args()

    config = load_config()

    ftp = None
    try:
        ftp = connect(config["printer_ip"], config["access_code"])
        files, tn_bases = list_timelapses(ftp)

        if not files:
            print("No timelapse videos found on the printer.")
            return

        # --list: just print and exit
        if args.list:
            print(f"\n{'#':>3}  {'Date':>16}  {'Size':>10}  Name")
            print("  " + "-" * 60)
            for idx, item in enumerate(files, 1):
                dt = parse_date(item)
                date_str = dt.strftime("%Y-%m-%d %H:%M") if dt else "unknown"
                print(f"{idx:>3}  {date_str:>16}  {human_size(item['size']):>10}  {item['name']}")
            print(f"\n{len(files)} timelapse(s) available.")
            return

        # Decide which files to download
        targets = files if args.all else [files[0]]

        os.makedirs(args.out, exist_ok=True)

        total_size = sum(f["size"] for f in targets)
        print(f"\n{len(targets)} file(s) to download ({human_size(total_size)} total)\n")

        downloaded_items = []

        for idx, item in enumerate(targets, 1):
            name = item["name"]
            local_path = os.path.join(args.out, name)
            remote_path = f"/timelapse/{name}"
            dt = parse_date(item)
            date_str = dt.strftime("%Y-%m-%d %H:%M") if dt else ""

            print(f"[{idx}/{len(targets)}] {name}  ({human_size(item['size'])})  {date_str}")

            try:
                download_file(ftp, remote_path, local_path, item["size"])
                print(f"  Saved to {local_path}")
                downloaded_items.append(item)
            except all_errors as e:
                print(f"  Download failed: {e}")
            except OSError as e:
                print(f"  File write error: {e}")

        # Bulk delete after all downloads succeed
        if args.delete and downloaded_items:
            print(f"\nDeleting {len(downloaded_items)} file(s) from printer...")
            for item in downloaded_items:
                delete_remote(ftp, item["name"], tn_bases)

        print(f"\nDone. {len(downloaded_items)} file(s) downloaded to {args.out}")

    except OSError as e:
        print(f"Network error: {e}")
        sys.exit(1)
    except all_errors as e:
        print(f"FTP error: {e}")
        sys.exit(1)
    finally:
        if ftp is not None:
            try:
                ftp.quit()
            except Exception:
                pass
            try:
                ftp.close()
            except Exception:
                pass


if __name__ == "__main__":
    main()

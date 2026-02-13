#!/usr/bin/env python3
"""
als_tempo_scan.py
Batch-scan Ableton Live .als files to extract tempo (BPM) without opening Ableton.

Typical usage:
  python als_tempo_scan.py "/path/to/projects" --target-bpm 115 --tolerance 0.01
  python als_tempo_scan.py "/path/to/projects" --csv out.csv
"""

from __future__ import annotations

import argparse
import csv
import gzip
import io
import os
import sys
import xml.etree.ElementTree as ET
from dataclasses import dataclass
from pathlib import Path
from typing import Optional, Iterable, Tuple


GZIP_MAGIC = b"\x1f\x8b"


@dataclass
class AlsTempoInfo:
    path: Path
    bpm: Optional[float]
    has_tempo_automation: Optional[bool]
    error: Optional[str] = None


def is_gzipped(path: Path) -> bool:
    try:
        with path.open("rb") as f:
            head = f.read(2)
        return head == GZIP_MAGIC
    except OSError:
        return False


def read_als_xml_bytes(path: Path, max_bytes: int = 50_000_000) -> bytes:
    """
    Read .als content as XML bytes. Most are gzipped XML.
    max_bytes is a safety cap.
    """
    if is_gzipped(path):
        with gzip.open(path, "rb") as f:
            data = f.read(max_bytes + 1)
    else:
        with path.open("rb") as f:
            data = f.read(max_bytes + 1)

    if len(data) > max_bytes:
        raise ValueError(f"File too large (>{max_bytes} bytes) after decompress; refusing to load.")
    return data


def _try_float(s: Optional[str]) -> Optional[float]:
    if s is None:
        return None
    # Ableton sometimes stores numbers as strings; decimal separator is '.' in XML. :contentReference[oaicite:2]{index=2}
    try:
        return float(s)
    except ValueError:
        return None


def extract_base_tempo(root: ET.Element) -> Optional[float]:
    """
    Ableton XML varies by version. We use a robust heuristic:
    - Prefer MasterTrack subtree tempo nodes
    - Look for common attributes that hold numeric tempo values
    - Fall back to first plausible Tempo element anywhere

    This is intentionally heuristic because Ableton doesn't publish a stable spec.
    """
    candidate_paths = [
        ".//MasterTrack//Tempo",
        ".//LiveSet//Tempo",
        ".//Tempo",
    ]

    candidate_attrs = [
        "Value",
        "Manual",
        "Tempo",
        "Current",
        "Coarse",
        "Fine",
    ]

    best: Optional[float] = None

    for xpath in candidate_paths:
        for el in root.findall(xpath):
            # 1) Attribute-based candidates
            for attr in candidate_attrs:
                v = _try_float(el.get(attr))
                if v and 20.0 <= v <= 300.0:
                    return v

            # 2) Sometimes value is stored in a nested element <Manual Value="120"/>
            for sub in list(el):
                for attr in candidate_attrs:
                    v = _try_float(sub.get(attr))
                    if v and 20.0 <= v <= 300.0:
                        return v

            # 3) Sometimes the element text is the value
            v = _try_float(el.text.strip() if el.text else None)
            if v and 20.0 <= v <= 300.0:
                return v

            # Track the first plausible-ish value if we found one but didn't return
            # (kept as a weak fallback).
            for attr in candidate_attrs:
                v = _try_float(el.get(attr))
                if v is not None:
                    best = best or v

    # Weak fallback if it looks like BPM, otherwise None
    if best and 20.0 <= best <= 300.0:
        return best
    return None


def detect_tempo_automation(root: ET.Element) -> Optional[bool]:
    """
    Detect whether master tempo automation exists.

    A known pattern: MasterTrack > AutomationEnvelopes ... EnvelopeTarget > PointeeId == 8
    (commonly representing tempo). :contentReference[oaicite:3]{index=3}

    This could vary, so we treat this as "best effort".
    """
    # Find all automation envelopes and check if any target PointeeId is '8'
    # (Seen in community reverse-engineering discussions.)
    found_any = False
    for env in root.findall(".//MasterTrack//AutomationEnvelope"):
        found_any = True
        pid = env.findtext(".//EnvelopeTarget//PointeeId")
        if pid is not None and pid.strip() == "8":
            return True

    if not found_any:
        # Could still have automation elsewhere; unknown.
        return None

    return False


def parse_als(path: Path) -> AlsTempoInfo:
    try:
        xml_bytes = read_als_xml_bytes(path)
        # ElementTree expects str/bytes; bytes is fine.
        root = ET.fromstring(xml_bytes)
        bpm = extract_base_tempo(root)
        has_auto = detect_tempo_automation(root)
        return AlsTempoInfo(path=path, bpm=bpm, has_tempo_automation=has_auto)
    except Exception as e:
        return AlsTempoInfo(path=path, bpm=None, has_tempo_automation=None, error=str(e))


def iter_als_files(folder: Path) -> Iterable[Path]:
    for p in folder.rglob("*.als"):
        if p.is_file():
            yield p


def bpm_matches(bpm: Optional[float], target: Optional[float], tol: float) -> bool:
    if target is None:
        return True
    if bpm is None:
        return False
    return abs(bpm - target) <= tol


def main() -> int:
    ap = argparse.ArgumentParser(description="Batch scan Ableton .als files and extract tempo.")
    ap.add_argument("folder", type=str, help="Folder to scan (recursively).")
    ap.add_argument("--target-bpm", type=float, default=None, help="Only show files matching this BPM.")
    ap.add_argument("--tolerance", type=float, default=0.01, help="BPM match tolerance (default: 0.01).")
    ap.add_argument("--csv", type=str, default=None, help="Write results to CSV at this path.")
    ap.add_argument("--show-errors", action="store_true", help="Print parse errors.")
    args = ap.parse_args()

    folder = Path(args.folder).expanduser().resolve()
    if not folder.exists():
        print(f"Folder not found: {folder}", file=sys.stderr)
        return 2

    results = []
    for als in iter_als_files(folder):
        info = parse_als(als)
        results.append(info)

    # Filter for display
    shown = [r for r in results if bpm_matches(r.bpm, args.target_bpm, args.tolerance)]

    # Sort: known BPM first, then by BPM, then name
    def sort_key(r: AlsTempoInfo) -> Tuple[int, float, str]:
        unknown = 1 if r.bpm is None else 0
        bpm_val = r.bpm if r.bpm is not None else 0.0
        return (unknown, bpm_val, str(r.path).lower())

    shown.sort(key=sort_key)

    for r in shown:
        bpm_str = "??" if r.bpm is None else f"{r.bpm:.6g}"
        auto_str = (
            "auto:?"
            if r.has_tempo_automation is None
            else ("auto:yes" if r.has_tempo_automation else "auto:no")
        )
        print(f"{bpm_str:>10}  {auto_str:>8}  {r.path}")

        if args.show_errors and r.error:
            print(f"           ERROR: {r.error}", file=sys.stderr)

    if args.csv:
        out_path = Path(args.csv).expanduser().resolve()
        out_path.parent.mkdir(parents=True, exist_ok=True)
        with out_path.open("w", newline="", encoding="utf-8") as f:
            w = csv.writer(f)
            w.writerow(["path", "bpm", "has_tempo_automation", "error"])
            for r in results:
                w.writerow([
                    str(r.path),
                    "" if r.bpm is None else r.bpm,
                    "" if r.has_tempo_automation is None else r.has_tempo_automation,
                    r.error or "",
                ])
        print(f"\nWrote CSV: {out_path}")

    return 0


if __name__ == "__main__":
    raise SystemExit(main())

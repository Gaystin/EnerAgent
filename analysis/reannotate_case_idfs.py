#!/usr/bin/env python3
"""Re-annotate all IDFs in Case/ using the EnergyPlus IDD and write them to Casenew/.

This script rebuilds each object with field-name comments taken from the IDD.
It is designed for the common EnergyPlus IDF layout where each field appears on
its own line, and it preserves all field values while replacing outdated comments.
"""

from __future__ import annotations

import argparse
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Dict, List, Optional, Tuple


FIELD_DECL_RE = re.compile(r"^\s*([AN]\d+)\s*[,;]\s*(.*)$", re.IGNORECASE)
FIELD_NAME_RE = re.compile(r"\\field\s+(.+)$", re.IGNORECASE)
EXTENSIBLE_RE = re.compile(r"\\extensible\s*:??\s*(\d+)", re.IGNORECASE)


@dataclass
class IddObject:
    name: str
    fields: List[str] = field(default_factory=list)
    begin_extensible_index: Optional[int] = None
    extensible_group_size: Optional[int] = None


def _normalize_object_name(name: str) -> str:
    return re.sub(r"\s+", "", name.strip()).upper()


def _split_inline_comment(line: str) -> Tuple[str, str]:
    """Split a line into value part and comment part, ignoring ! inside quotes."""
    in_quotes = False
    for index, ch in enumerate(line):
        if ch == '"':
            in_quotes = not in_quotes
        elif ch == '!' and not in_quotes:
            return line[:index], line[index:]
    return line, ""


def _has_terminator_outside_quotes(line: str) -> bool:
    in_quotes = False
    for ch in line:
        if ch == '"':
            in_quotes = not in_quotes
        elif ch == ';' and not in_quotes:
            return True
    return False


def parse_idd(idd_text: str) -> Dict[str, IddObject]:
    objects: Dict[str, IddObject] = {}
    current: Optional[IddObject] = None
    pending_field_pos: Optional[int] = None

    for raw in idd_text.splitlines():
        line = raw.rstrip("\n")
        stripped = line.strip()

        if not stripped or stripped.startswith("!"):
            continue

        if line == line.lstrip() and stripped.endswith(",") and "\\" not in stripped:
            obj_name = stripped[:-1].strip()
            if obj_name:
                current = IddObject(name=obj_name)
                objects[_normalize_object_name(obj_name)] = current
                pending_field_pos = None
            continue

        if current is None:
            continue

        ext_match = EXTENSIBLE_RE.search(stripped)
        if ext_match:
            current.extensible_group_size = int(ext_match.group(1))

        if "\\begin-extensible" in stripped.lower():
            current.begin_extensible_index = len(current.fields) + 1

        field_decl = FIELD_DECL_RE.match(line)
        if field_decl:
            rest = field_decl.group(2)
            current.fields.append("")
            field_pos = len(current.fields) - 1

            field_name_match = FIELD_NAME_RE.search(rest)
            if field_name_match:
                current.fields[field_pos] = field_name_match.group(1).strip()
                pending_field_pos = None
            else:
                pending_field_pos = field_pos
            continue

        if pending_field_pos is not None:
            field_name_match = FIELD_NAME_RE.search(stripped)
            if field_name_match:
                current.fields[pending_field_pos] = field_name_match.group(1).strip()
                pending_field_pos = None

    return objects


def split_object_tokens(object_text: str) -> Tuple[List[str], List[str]]:
    tokens: List[str] = []
    delims: List[str] = []
    buf: List[str] = []
    in_quotes = False

    for ch in object_text:
        if ch == '"':
            in_quotes = not in_quotes
            buf.append(ch)
            continue

        if ch in ',;' and not in_quotes:
            tokens.append("".join(buf).strip())
            delims.append(ch)
            buf = []
            continue

        buf.append(ch)

    trailing = "".join(buf).strip()
    if trailing:
        tokens.append(trailing)

    return tokens, delims


def get_field_name(obj: Optional[IddObject], field_index: int) -> str:
    if obj is None:
        return f"Field {field_index}"

    if field_index <= len(obj.fields) and obj.fields[field_index - 1]:
        return obj.fields[field_index - 1]

    if (
        obj.begin_extensible_index is not None
        and obj.extensible_group_size
        and obj.begin_extensible_index <= len(obj.fields)
    ):
        start = obj.begin_extensible_index - 1
        end = start + obj.extensible_group_size
        pattern = [f for f in obj.fields[start:end] if f]
        if pattern:
            return pattern[(field_index - obj.begin_extensible_index) % len(pattern)]

    return f"Field {field_index}"


def format_annotated_object(obj_name: str, fields: List[str], idd_obj: Optional[IddObject]) -> str:
    out: List[str] = [f"{obj_name},"]
    comment_col = 42

    for idx, value in enumerate(fields, start=1):
        is_last = idx == len(fields)
        sep = ";" if is_last else ","
        left = f"  {value}{sep}"
        if len(left) < comment_col:
            left = left.ljust(comment_col)
        out.append(f"{left}!- {get_field_name(idd_obj, idx)}")

    return "\n".join(out)


def annotate_idf(idf_text: str, idd_objects: Dict[str, IddObject]) -> Tuple[str, Dict[str, int]]:
    lines = idf_text.splitlines()
    out_lines: List[str] = []
    stats = {
        "objects": 0,
        "annotated_objects": 0,
        "fallback_objects": 0,
        "missing_idd_objects": 0,
    }

    i = 0
    while i < len(lines):
        line = lines[i]
        stripped = line.strip()

        if not stripped or stripped.startswith("!"):
            out_lines.append(line)
            i += 1
            continue

        raw_object_lines: List[str] = []
        while i < len(lines):
            current = lines[i]
            value_part, _ = _split_inline_comment(current)
            raw_object_lines.append(value_part.rstrip())
            if _has_terminator_outside_quotes(value_part):
                i += 1
                break
            i += 1

        object_text = "\n".join(raw_object_lines)
        tokens, delims = split_object_tokens(object_text)

        if not tokens or not delims or delims[0] != ",":
            out_lines.extend(raw_object_lines)
            stats["fallback_objects"] += 1
            continue

        obj_name = tokens[0]
        fields = tokens[1: len(delims)]
        norm_name = _normalize_object_name(obj_name)
        idd_obj = idd_objects.get(norm_name)

        stats["objects"] += 1
        if idd_obj is None:
            stats["missing_idd_objects"] += 1

        out_lines.append(format_annotated_object(obj_name, fields, idd_obj))
        stats["annotated_objects"] += 1

    return "\n".join(out_lines).rstrip() + "\n", stats


def process_folder(input_dir: Path, output_dir: Path, idd_path: Path) -> None:
    idd_text = idd_path.read_text(encoding="utf-8", errors="ignore")
    idd_objects = parse_idd(idd_text)

    if not input_dir.exists():
        raise FileNotFoundError(f"Input directory not found: {input_dir}")

    output_dir.mkdir(parents=True, exist_ok=True)

    idf_files = sorted(input_dir.glob("*.idf"))
    if not idf_files:
        raise FileNotFoundError(f"No IDF files found in: {input_dir}")

    total_objects = 0
    total_missing = 0
    total_fallback = 0

    for idf_path in idf_files:
        idf_text = idf_path.read_text(encoding="utf-8", errors="ignore")
        annotated_text, stats = annotate_idf(idf_text, idd_objects)

        out_path = output_dir / idf_path.name
        out_path.write_text(annotated_text, encoding="utf-8", newline="\n")

        total_objects += stats["annotated_objects"]
        total_missing += stats["missing_idd_objects"]
        total_fallback += stats["fallback_objects"]

        print(
            f"[OK] {idf_path.name}: objects={stats['annotated_objects']}, "
            f"missing_idd={stats['missing_idd_objects']}, fallback={stats['fallback_objects']}"
        )

    print("\n" + "=" * 80)
    print(f"IDD objects parsed: {len(idd_objects)}")
    print(f"IDF files processed: {len(idf_files)}")
    print(f"Objects annotated: {total_objects}")
    print(f"Objects without IDD match: {total_missing}")
    print(f"Fallback objects: {total_fallback}")
    print(f"Output directory: {output_dir}")
    print("=" * 80)


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Re-annotate all Case/ IDFs with field names from Energy+v24.2.idd and write to Casenew/."
    )
    parser.add_argument(
        "--idd",
        default="Energy+v24.2.idd",
        help="Path to the EnergyPlus IDD file (default: Energy+v24.2.idd)",
    )
    parser.add_argument(
        "--input",
        default="Caseold",
        help="Input directory containing source IDF files (default: Caseold)",
    )
    parser.add_argument(
        "--output",
        default="Casenew2",
        help="Output directory for annotated IDFs (default: Casenew2)",
    )
    return parser.parse_args()


def main() -> None:
    args = parse_args()
    process_folder(Path(args.input), Path(args.output), Path(args.idd))


if __name__ == "__main__":
    main()
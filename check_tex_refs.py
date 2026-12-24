#!/usr/bin/env python3
"""Vypíše identifikátory objektov, na ktoré chýba odkaz v LaTeX zdrojoch."""

import argparse
import os
from pathlib import Path
import re
import sys


FLOAT_ENVIRONMENTS = {
    "figure",
    "figure*",
    "wrapfigure",
    "sidewaysfigure",
    "subfigure",
    "table",
    "table*",
    "wraptable",
    "sidewaystable",
    "longtable",
    "longtblr",
    "xltabular",
    "subtable",
    "algorithm",
    "algorithm*",
    "algorithm2e",
    "algorithm2e*",
    "listing",
    "listing*",
    "lstlisting",
    "minted",
    "minted*",
}

LITERAL_ENVIRONMENTS = {
    "lstlisting",
    "minted",
    "minted*",
    "tcblisting",
    "verbatim",
    "verbatim*",
    "Verbatim",
    "BVerbatim",
    "LVerbatim",
    "SaveVerbatim",
    "comment",
}

OTHER_NUMBERED_ENVIRONMENTS = {
    "equation",
    "align",
    "alignat",
    "flalign",
    "gather",
    "multline",
    "eqnarray",
    "enumerate",
    "theorem",
    "lemma",
    "proposition",
    "corollary",
    "definition",
    "example",
    "remark",
}

# Príkaz zahŕňa aj jednoznakové riadiace sekvencie, napríklad \%.
TOKEN = re.compile(r"\\(?:[A-Za-z]+|[^\n])|%[^\n]*")
GROUP_TOKEN = re.compile(r"\\(?:[A-Za-z]+|[^\n])|%[^\n]*|[{}\[\]]")
OPTION_TOKEN = re.compile(r"\\(?:[A-Za-z]+|[^\n])|%[^\n]*|[{},]")


def skip_space(source, position):
    while position < len(source):
        if source[position].isspace():
            position += 1
        elif source[position] == "%":
            newline = source.find("\n", position)
            position = len(source) if newline == -1 else newline + 1
        else:
            break
    return position


def read_group(source, position, opening="{"):
    """Vráti obsah argumentu a pozíciu za ním, ak je argument uzavretý."""
    start = skip_space(source, position)
    if source[start : start + 1] != opening:
        return None, position

    depth = 0
    pieces = []
    cursor = start + 1
    for token in GROUP_TOKEN.finditer(source, cursor):
        pieces.append(source[cursor : token.start()])
        value = token.group()
        cursor = token.end()
        if value.startswith("%"):
            if source[cursor : cursor + 1] == "\n":
                cursor += 1
                while source[cursor : cursor + 1] in (" ", "\t"):
                    cursor += 1
            continue
        if value == "}" and depth == 0:
            if opening == "{":
                return "".join(pieces), cursor
            return None, position
        if value == "]" and opening == "[" and depth == 0:
            return "".join(pieces), cursor
        if value == "{":
            depth += 1
        elif value == "}":
            depth -= 1
        pieces.append(value)
    return None, position


def listing_label(options):
    """Vyberie voľbu label aj vtedy, keď iné voľby obsahujú čiarky."""
    depth = 0
    start = 0
    boundaries = []
    for token in OPTION_TOKEN.finditer(options):
        value = token.group()
        if value == "{":
            depth += 1
        elif value == "}":
            depth -= 1
        elif value == "," and depth == 0:
            boundaries.append(token.start())
    boundaries.append(len(options))

    label = None
    for end in boundaries:
        key, separator, value = options[start:end].partition("=")
        if separator and key.strip() == "label":
            value = value.strip()
            if value.startswith("{") and value.endswith("}"):
                value = value[1:-1].strip()
            label = value
        start = end + 1
    return label


def skip_inline_code(source, position, command):
    if source[position : position + 1] == "*":
        position += 1
    if command != r"\verb":
        _, position = read_group(source, position, "[")
        if command == r"\mintinline":
            language, position = read_group(source, position)
            if language is None:
                return position
        position = skip_space(source, position)

    end_of_line = source.find("\n", position)
    if end_of_line == -1:
        end_of_line = len(source)
    if position >= end_of_line:
        return position

    delimiter = source[position]
    if delimiter == "{" and command != r"\verb":
        depth = 1
        for index in range(position + 1, end_of_line):
            if source[index] == "{":
                depth += 1
            elif source[index] == "}":
                depth -= 1
                if depth == 0:
                    return index + 1
        return end_of_line

    end = source.find(delimiter, position + 1, end_of_line)
    return end + 1 if end != -1 else end_of_line


def scan_source(source, float_environments):
    labels = set()
    references = set()
    environments = []
    position = 0

    while (token := TOKEN.search(source, position)) is not None:
        command = token.group()
        position = token.end()

        if command in (r"\verb", r"\lstinline", r"\mintinline"):
            position = skip_inline_code(source, position, command)
            continue

        if command in (r"\begin", r"\end"):
            name, position = read_group(source, position)
            if name is None:
                continue
            name = name.strip()
            if command == r"\end":
                if name == "document" and "document" in environments:
                    break
                if environments and environments[-1] == name:
                    environments.pop()
                continue
            if name == "document":
                # Samostatné fragmenty spracujeme celé. Hlavný súbor má preambulu.
                labels.clear()
                references.clear()
                environments.clear()
            if name in LITERAL_ENVIRONMENTS:
                if name == "lstlisting":
                    options, position = read_group(source, position, "[")
                    label = (
                        listing_label(options) if options is not None else None
                    )
                    if label:
                        labels.add(label)
                end_pattern = re.compile(
                    r"(?m)^[ \t]*\\end[ \t]*\{" + re.escape(name) + r"\}"
                )
                end_token = end_pattern.search(source, position)
                position = end_token.end() if end_token else len(source)
            else:
                environments.append(name)
            continue

        if command in (r"\label", r"\ref", r"\cref", r"\Cref"):
            if command != r"\label" and source[position : position + 1] == "*":
                position += 1
            identifier, position = read_group(source, position)
            if identifier is None or not (identifier := identifier.strip()):
                continue
            if command == r"\ref":
                references.add(identifier)
                continue
            if command in (r"\cref", r"\Cref"):
                for item in identifier.split(","):
                    if label := item.strip():
                        references.add(label)
                continue
            for name in reversed(environments):
                if name in float_environments:
                    labels.add(identifier)
                    break
                if name.rstrip("*") in OTHER_NUMBERED_ENVIRONMENTS:
                    break

    return labels, references


def raise_walk_error(error):
    raise error


def collect_labels_and_references(root, float_environments, encoding):
    labels = set()
    references = set()
    for directory, _, filenames in os.walk(root, onerror=raise_walk_error):
        for filename in filenames:
            path = Path(directory) / filename
            if path.suffix.lower() != ".tex":
                continue
            try:
                source = path.read_text(encoding=encoding)
            except UnicodeError as error:
                raise ValueError(f"{path}: {error}") from error
            file_labels, file_references = scan_source(
                source, float_environments
            )
            labels.update(file_labels)
            references.update(file_references)
    return labels, references


def main():
    parser = argparse.ArgumentParser(
        description="Nájde objekty bez odkazu v .tex súboroch aktuálneho priečinka."
    )
    parser.add_argument(
        "--env",
        action="append",
        default=[],
        metavar="PROSTREDIE",
        help="pridá vlastné prostredie. Voľbu možno použiť opakovane.",
    )
    parser.add_argument(
        "--encoding",
        default="utf-8-sig",
        metavar="KÓDOVANIE",
        help="kódovanie zdrojových súborov (predvolené UTF-8, aj s BOM)",
    )
    args = parser.parse_args()
    try:
        labels, references = collect_labels_and_references(
            Path.cwd(), FLOAT_ENVIRONMENTS.union(args.env), args.encoding
        )
    except (OSError, ValueError, LookupError) as error:
        parser.exit(2, f"Chyba pri čítaní .tex súborov: {error}\n")

    missing = sorted(labels - references)
    print("\n".join(missing) if missing else "OK")
    print(
        f"Celkový počet plávajúcich objektov s identifikátorom: {len(labels)}"
    )
    print(
        f"Počet referencovaných plávajúcich objektov: {len(labels & references)}"
    )
    return 1 if missing else 0


if __name__ == "__main__":
    sys.exit(main())

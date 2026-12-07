#!/usr/bin/env python3
"""Translate an SRT using Church Cap's CTranslate2 SMaLL-100 provider."""
from __future__ import annotations

import argparse
import re
import sys
import time
from pathlib import Path
from typing import Callable


TIMING = re.compile(
    r"^(\d{2,}):([0-5]\d):([0-5]\d),(\d{3}) --> "
    r"(\d{2,}):([0-5]\d):([0-5]\d),(\d{3})$"
)
SOUND_LABEL = re.compile(r"\[([^\[\]\n]+)\]")


def parse_srt(text: str) -> list[tuple[str, str, str]]:
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    cues = []
    for position, block in enumerate(re.split(r"\n[ \t]*\n", text.strip()), 1):
        lines = block.splitlines()
        if len(lines) < 3 or not lines[0].strip().isdigit():
            raise ValueError(f"Invalid SRT cue {position}: expected a number, timing, and text")
        timing = TIMING.fullmatch(lines[1])
        if not timing:
            raise ValueError(f"Invalid timing in SRT cue {position}: {lines[1]}")
        values = [int(value) for value in timing.groups()]
        start = ((values[0] * 60 + values[1]) * 60 + values[2]) * 1000 + values[3]
        end = ((values[4] * 60 + values[5]) * 60 + values[6]) * 1000 + values[7]
        if end <= start:
            raise ValueError(f"Invalid timing in SRT cue {position}: end must follow start")
        cue_text = " ".join(line.strip() for line in lines[2:]).strip()
        if not cue_text:
            raise ValueError(f"Invalid SRT cue {position}: text is empty")
        cues.append((lines[0], lines[1], cue_text))
    return cues


def translate_text(text: str, translate: Callable[[str], str]) -> str:
    def translate_part(part: str) -> str:
        if not part.strip():
            return part
        translated = translate(part.strip()).strip()
        if not translated:
            raise ValueError("Translation was empty.")
        prefix = part[:len(part) - len(part.lstrip())]
        suffix = part[len(part.rstrip()):]
        return prefix + translated + suffix

    pieces = []
    previous = 0
    for match in SOUND_LABEL.finditer(text):
        pieces.append(translate_part(text[previous:match.start()]))
        pieces.append(f"[{translate_part(match.group(1)).strip()}]")
        previous = match.end()
    pieces.append(translate_part(text[previous:]))
    return "".join(pieces)


def translate_srt(cues: list[tuple[str, str, str]], translate: Callable[[str], str]) -> str:
    output = []
    for index, (number, timing, text) in enumerate(cues, 1):
        try:
            translated = translate_text(text, translate)
        except ValueError as exc:
            raise ValueError(f"Cue {number}: {exc}") from exc
        output.append(f"{number}\n{timing}\n{translated}")
        if index % 25 == 0 or index == len(cues):
            print(f"Translated {index}/{len(cues)} cues", flush=True)
    return "\n\n".join(output) + "\n"


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("input", type=Path, help="Input SRT file")
    parser.add_argument("--output", type=Path, required=True, help="New translated SRT file")
    parser.add_argument(
        "--source-language", choices=("en", "es"), default="en",
        help="Input language; the output is the other language (default: en).",
    )
    args = parser.parse_args()

    try:
        if args.output.exists():
            raise FileExistsError(f"Output already exists: {args.output}")
        cues = parse_srt(args.input.read_text(encoding="utf-8-sig"))

        sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
        from app.i18n import CT2_SMALL100_PROVIDER, LocalTranslator

        translator = LocalTranslator(source_language=args.source_language)
        status = translator.provider_status(CT2_SMALL100_PROVIDER)
        if not status.get("ready"):
            raise RuntimeError(str(status.get("message") or "SMaLL-100 is not ready."))
        target_language = "es" if args.source_language == "en" else "en"

        def translate(text: str) -> str:
            result = translator.translate(text, target_language, enabled=True, provider=CT2_SMALL100_PROVIDER)
            if not result.applied:
                if result.warning == "Recommended package translation returned the source caption.":
                    print("Warning: SMaLL-100 returned unchanged text; review the output.", file=sys.stderr)
                else:
                    raise ValueError(result.warning or "SMaLL-100 did not apply a translation.")
            return result.text

        started = time.perf_counter()
        print(f"Translating {args.source_language} -> {target_language} with Church Cap SMaLL-100.", flush=True)
        result = translate_srt(cues, translate)
        created = False
        completed = False
        try:
            with args.output.open("x", encoding="utf-8", newline="\n") as output:
                created = True
                output.write(result)
            completed = True
        finally:
            if created and not completed:
                args.output.unlink()
        print(f"Saved {len(cues)} cues to {args.output}; elapsed: {time.perf_counter() - started:.2f} seconds")
        return 0
    except (OSError, UnicodeError, ValueError, RuntimeError) as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())

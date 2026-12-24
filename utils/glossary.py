"""Shared vocabulary: names the recognizer should listen for and how to
translate them.

One entry per line:  source | readings | translation
e.g.                 シマジロウ | しまじろう | 巧虎

Readings (comma-separated kana) and translation are both optional. Lines
starting with # are comments.
"""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class GlossaryEntry:
    source: str
    readings: tuple[str, ...] = ()
    target: str = ""


def parse_glossary(text: str) -> list[GlossaryEntry]:
    entries: dict[str, GlossaryEntry] = {}
    for line in text.replace("｜", "|").splitlines():
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        parts = [p.strip() for p in line.split("|")] + ["", ""]
        source, readings, target = parts[:3]
        if source:
            split = readings.replace("、", ",").replace("，", ",").split(",")
            entries[source] = GlossaryEntry(
                source, tuple(r.strip() for r in split if r.strip()), target
            )
    return list(entries.values())


def recognizer_keywords(entries: list[GlossaryEntry]) -> list[str]:
    """Format entries as Haas keywords ("written=reading,reading").

    The recognizer only finds a name through its readings: without one,
    シマジロウ keeps coming out as 島次郎. Entries without readings get one
    derived from the source.
    """
    result = []
    for e in entries:
        readings = e.readings or (_hiragana(e.source),)
        usable = [r for r in readings if r and r != e.source]
        result.append(f"{e.source}={','.join(usable)}" if usable else e.source)
    return result


def matching_terms(entries: list[GlossaryEntry], text: str) -> list[GlossaryEntry]:
    """Entries with a translation whose source occurs in text."""
    return [e for e in entries if e.target and e.source in text]


def prompt_suffix(entries: list[GlossaryEntry]) -> str:
    """Glossary instructions to append to a general LLM's system prompt."""
    terms = [f"{e.source} → {e.target}" for e in entries if e.target]
    if not terms:
        return ""
    return "\nAlways use these translations for names and terms:\n" + "\n".join(terms)


def _hiragana(text: str) -> str:
    from utils.romaji import to_hiragana
    return to_hiragana(text)

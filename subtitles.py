import sys

# Force UTF-8 so Windows cp1252 consoles/pipes can never crash on a print().
try:
    sys.stdout.reconfigure(encoding='utf-8', errors='replace')
    sys.stderr.reconfigure(encoding='utf-8', errors='replace')
except Exception:
    pass

import os
import re


def format_ass_time(seconds: float) -> str:
    seconds = max(0.0, float(seconds))
    hrs = int(seconds // 3600)
    mins = int((seconds % 3600) // 60)
    secs = int(seconds % 60)
    centis = int(round((seconds - int(seconds)) * 100))
    if centis >= 100:
        secs += 1
        centis = 0
    if secs >= 60:
        secs = 0
        mins += 1
    if mins >= 60:
        mins = 0
        hrs += 1
    return f"{hrs:d}:{mins:02d}:{secs:02d}.{centis:02d}"


def _clean_word(raw) -> str:
    """Uppercases a word and removes characters that would break ASS override parsing."""
    text = str(raw).strip().upper()
    text = re.sub(r"[{}\\]", "", text)
    text = text.replace("\r", " ").replace("\n", " ")
    return text.strip()


def generate_kinetic_ass(words, output_ass_path="subtitles.ass"):
    """
    Takes a list of word dicts: [{'word': '...', 'start': float, 'end': float}]
    Renders 3-4 word phrases with active word karaoke highlights.
    """
    ass_header = (
        "[Script Info]\n"
        "ScriptType: v4.00+\n"
        "PlayResX: 1080\n"
        "PlayResY: 1920\n"
        "ScaledBorderAndShadow: yes\n"
        "\n"
        "[V4+ Styles]\n"
        "Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, "
        "Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, "
        "Alignment, MarginL, MarginR, MarginV, Encoding\n"
        "Style: Kinetic,Impact,72,&H00FFFFFF,&H0000FFFF,&H00000000,&H80000000,-1,0,0,0,100,100,2,0,1,6,3,2,40,40,650,1\n"
        "\n"
        "[Events]\n"
        "Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text\n"
    )

    # Drop words that are empty after cleaning so we never emit blank highlights.
    usable = []
    for w in words:
        cleaned = _clean_word(w.get('word', ''))
        if not cleaned:
            continue
        usable.append({
            "word": cleaned,
            "start": max(0.0, float(w['start'])),
            "end": max(0.0, float(w['end'])),
        })

    events = []
    chunk_size = 4
    for i in range(0, len(usable), chunk_size):
        chunk = usable[i:i + chunk_size]
        if not chunk:
            continue

        # Build kinetic line where active word pops yellow
        for w_idx, target_word in enumerate(chunk):
            w_start = target_word['start']
            # Hold the highlight until the next word starts so the line never flickers off between words.
            if w_idx + 1 < len(chunk):
                w_end = max(chunk[w_idx + 1]['start'], target_word['end'])
            else:
                w_end = target_word['end']
            # Guarantee a visible duration for zero-length words.
            w_end = max(w_end, w_start + 0.08)

            line_parts = []
            for j, w in enumerate(chunk):
                if j == w_idx:
                    # Active highlighted word: Yellow &H0000FFFF with slight size pop
                    line_parts.append(f"{{\\c&H0000FFFF&\\fscx110\\fscy110}}{w['word']}{{\\r}}")
                else:
                    # Inactive word: Plain white
                    line_parts.append(f"{{\\c&H00FFFFFF&}}{w['word']}{{\\r}}")

            line_text = " ".join(line_parts)
            events.append(
                f"Dialogue: 0,{format_ass_time(w_start)},{format_ass_time(w_end)},Kinetic,,0,0,0,,{line_text}"
            )

    with open(output_ass_path, "w", encoding="utf-8", newline="\n") as f:
        f.write(ass_header + "\n".join(events) + "\n")

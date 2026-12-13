"""Basic music theory helpers: note names, keys, scales, chords."""
from __future__ import annotations

NOTE_NAMES = ["C", "C#", "D", "D#", "E", "F", "F#", "G", "G#", "A", "A#", "B"]

SCALES = {
    "major": [0, 2, 4, 5, 7, 9, 11],
    "minor": [0, 2, 3, 5, 7, 8, 10],
    "dorian": [0, 2, 3, 5, 7, 9, 10],
    "phrygian": [0, 1, 3, 5, 7, 8, 10],
    "mixolydian": [0, 2, 4, 5, 7, 9, 10],
    "harmonic_minor": [0, 2, 3, 5, 7, 8, 11],
    "minor_pentatonic": [0, 3, 5, 7, 10],
    "major_pentatonic": [0, 2, 4, 7, 9],
    "blues": [0, 3, 5, 6, 7, 10],
}


def pc_of(name: str) -> int:
    """'C#' -> 1, 'Bb' -> 10, 'e' -> 4."""
    name = name.strip()
    pc = NOTE_NAMES.index(name[0].upper())
    for ch in name[1:]:
        if ch == "#":
            pc += 1
        elif ch == "b":
            pc -= 1
        else:
            break
    return pc % 12


def midi_to_name(pitch: int) -> str:
    return f"{NOTE_NAMES[pitch % 12]}{pitch // 12 - 1}"


def name_to_midi(name: str) -> int:
    """'E2' -> 40, 'F#3' -> 54, 'Bb1' -> 34."""
    name = name.strip()
    i = 2 if len(name) > 1 and name[1] in "#b" else 1
    pc = pc_of(name[:i])
    octave = int(name[i:])
    return pc + (octave + 1) * 12


def parse_key(key: str) -> tuple[int, str]:
    """'A minor' -> (9, 'minor'). Accepts 'Am', 'A min', 'F# major', 'D dorian'."""
    key = key.strip()
    parts = key.replace("_", " ").split()
    if len(parts) == 1:
        token = parts[0]
        if token.endswith("m") and not token.endswith("maj"):
            return pc_of(token[:-1]), "minor"
        return pc_of(token), "major"
    mode = "_".join(parts[1:]).lower()
    mode = {"min": "minor", "maj": "major"}.get(mode, mode)
    if mode not in SCALES:
        mode = "major"
    return pc_of(parts[0]), mode


def key_name(tonic: int, mode: str) -> str:
    return f"{NOTE_NAMES[tonic % 12]} {mode}"


def scale_pcs(tonic: int, mode: str) -> list[int]:
    return [(tonic + s) % 12 for s in SCALES.get(mode, SCALES["major"])]


def snap_to_scale(pitch: int, tonic: int, mode: str) -> int:
    pcs = scale_pcs(tonic, mode)
    for delta in (0, -1, 1, -2, 2):
        if (pitch + delta) % 12 in pcs:
            return pitch + delta
    return pitch


def diatonic_step(pitch: int, steps: int, tonic: int, mode: str) -> int:
    """Move a pitch by scale steps (snapping it into the scale first)."""
    pcs = sorted(scale_pcs(tonic, mode))
    p = snap_to_scale(pitch, tonic, mode)
    direction = 1 if steps > 0 else -1
    for _ in range(abs(steps)):
        p += direction
        while p % 12 not in pcs:
            p += direction
    return p


def diatonic_triads(tonic: int, mode: str) -> list[tuple[int, str]]:
    """Return (root_pc, quality) for each scale degree; quality in maj/min/dim/aug."""
    steps = SCALES.get(mode, SCALES["major"])
    if len(steps) != 7:
        steps = SCALES["minor" if "minor" in mode or mode == "blues" else "major"]
    out = []
    for i in range(7):
        r = steps[i]
        third = (steps[(i + 2) % 7] - r) % 12
        fifth = (steps[(i + 4) % 7] - r) % 12
        q = {(4, 7): "maj", (3, 7): "min", (3, 6): "dim", (4, 8): "aug"}.get((third, fifth), "maj")
        out.append(((tonic + r) % 12, q))
    return out


CHORD_INTERVALS = {"maj": [0, 4, 7], "min": [0, 3, 7], "dim": [0, 3, 6], "aug": [0, 4, 8], "5": [0, 7]}


def chord_name(root: int, quality: str) -> str:
    suffix = {"maj": "", "min": "m", "dim": "dim", "aug": "aug", "5": "5"}.get(quality, "")
    return NOTE_NAMES[root % 12] + suffix


def parse_chord(name: str) -> tuple[int, str] | None:
    if not name or name == "N":
        return None
    i = 2 if len(name) > 1 and name[1] in "#b" else 1
    root = pc_of(name[:i])
    rest = name[i:]
    quality = {"": "maj", "m": "min", "dim": "dim", "aug": "aug", "5": "5"}.get(rest, "maj")
    return root, quality

"""Score file formats: which extensions are accepted and whether the bytes really are that format. Pure functions."""
from dataclasses import dataclass

MAX_SCORE_BYTES = 5_000_000

_ZIP = b"PK\x03\x04"
_GP345 = b"FICHIER GUITAR PRO"
_GPX = (b"BCFS", b"BCFZ")


class ScoreValidationError(ValueError):
    """The upload is not an accepted score (extension, size or content); the message says why."""


@dataclass(frozen=True)
class ScoreFormat:
    name: str  # what the X-Score-Format header and the portal player see
    media_type: str


FORMATS: dict[str, ScoreFormat] = {
    "gp": ScoreFormat("gp", "application/octet-stream"),
    "gp3": ScoreFormat("gp", "application/octet-stream"),
    "gp4": ScoreFormat("gp", "application/octet-stream"),
    "gp5": ScoreFormat("gp", "application/octet-stream"),
    "gpx": ScoreFormat("gp", "application/octet-stream"),
    "musicxml": ScoreFormat("musicxml", "application/vnd.recordare.musicxml+xml"),
    "xml": ScoreFormat("musicxml", "application/vnd.recordare.musicxml+xml"),
    "mxl": ScoreFormat("musicxml", "application/vnd.recordare.musicxml"),
    "alphatex": ScoreFormat("alphatex", "text/plain; charset=utf-8"),
}
ALPHATEX = FORMATS["alphatex"]


def extension_of(filename: str | None) -> str:
    ext = (filename or "").rsplit(".", 1)[-1].lower() if "." in (filename or "") else ""
    if ext not in FORMATS:
        raise ScoreValidationError(
            "A score must be a Guitar Pro (.gp, .gp3, .gp4, .gp5, .gpx), MusicXML (.musicxml, .xml, .mxl) "
            "or alphaTex (.alphatex) file"
        )
    return ext


def _looks_like(ext: str, data: bytes) -> bool:
    if ext in ("gp3", "gp4", "gp5"):
        return data[1:1 + len(_GP345)] == _GP345
    if ext == "gpx":
        return data[:4] in _GPX
    if ext in ("gp", "mxl"):
        return data.startswith(_ZIP)
    if ext in ("musicxml", "xml"):
        head = data[:4096].lstrip(b"\xef\xbb\xbf \t\r\n")
        return head.startswith(b"<") and (b"score-partwise" in head or b"score-timewise" in head)
    try:
        text = data.decode("utf-8")
    except UnicodeDecodeError:
        return False
    return "\x00" not in text and bool(text.strip())


def check_score(filename: str | None, data: bytes) -> str:
    """The file's extension when the upload is an accepted score, else ScoreValidationError."""
    ext = extension_of(filename)
    if not data:
        raise ScoreValidationError("The file is empty")
    if len(data) > MAX_SCORE_BYTES:
        raise ScoreValidationError(f"The score is larger than {MAX_SCORE_BYTES // 1_000_000} MB")
    if not _looks_like(ext, data):
        raise ScoreValidationError(f"The file's content is not a .{ext} score")
    return ext

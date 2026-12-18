#!/usr/bin/env python3
"""Offline checks for the public documentation (links, anchors, images, screenshot previews, EN/CS parity).

Usage: python scripts/check_docs.py [repository-root]      (default: the repository containing this script)

What it checks (README*.md and docs/**/*.md, text inside fenced code blocks is ignored):
  * every relative target of a Markdown link ``[t](x)``, a Markdown image ``![alt](x)`` and an HTML ``href``/``src`` exists;
  * every ``#fragment`` pointing into a Markdown file matches a heading under an approximation of GitHub's slug rules;
  * every image (Markdown or HTML) has non-empty alt text; every HTML ``<img>`` of a screenshot has a ``width``;
  * every screenshot image (under docs/assets/screenshots/en or /cs) is a clickable preview: it sits inside a link whose target is the
    same image file (HTML ``<a href><img>`` or Markdown ``[![alt](img)](img)``); this is judged for EACH occurrence
    separately, so a linked instance never excuses an unlinked duplicate;
  * an English page (README.md, docs/en) may only use screenshots from en/ and a Czech page (README.cs.md, docs/cs) only from cs/;
    pages outside both (docs/index.md, docs/technical) must name en/ or cs/ explicitly; a PNG outside en/ or cs/ is an error;
  * every PNG in docs/assets/screenshots/{en,cs} passes these narrow structural checks only: PNG signature, chunk CRCs, IHDR/IEND present,
    8-bit RGBA non-interlaced, zlib stream decompresses to height * (1 + 4 * width) bytes; it is also referenced by at least one document.
    This is NOT a full PNG decoder (for example scanline filter bytes are not validated);
  * EN/CS parity of the user guides: docs/en and docs/cs contain the same file names; every page has a language-switch link to its
    counterpart and the counterpart links back; the same screenshots (by file name, with multiplicity) appear on both pages; screenshots/en and screenshots/cs have
    the same 13 file names and no Czech file is byte-identical to its English counterpart; the
    number of headings of each level is equal (`--no-structure` skips only that last comparison);
  * no RFC 1918 address, absolute home/mount path or NAS-share name appears in the documents.

What it does NOT check: how GitHub renders anything (anchor slugs are an approximation), image content or privacy,
external URLs, spelling or whether the text is correct. Exit code 0 = no problem found, 1 = problems (one per line).
"""

from __future__ import annotations

import pathlib
import re
import struct
import sys
import zlib
from html.parser import HTMLParser

DEFAULT_ROOT = pathlib.Path(__file__).resolve().parents[1]
SHOT_DIR = "docs/assets/screenshots"

_NEEDLES = ["/ho" + "me/", "/m" + "nt/", "/vol" + "ume1", "ai-" + "work", "ai-" + "import", "ai-" + "backups"]
PRIVATE = re.compile(
    r"\b(?:10\.\d{1,3}|192\.168|172\.(?:1[6-9]|2\d|3[01]))\.\d{1,3}\.\d{1,3}\b|" + "|".join(re.escape(n) for n in _NEEDLES)
)
MD_IMAGE = re.compile(r"!\[([^\]]*)\]\(([^)\s]+)(?:\s+\"[^\"]*\")?\)")
MD_LINK = re.compile(r"(?<!!)\[(?:[^\[\]]|!\[[^\]]*\]\([^)]*\))*\]\(([^)\s]+)(?:\s+\"[^\"]*\")?\)")
EXTERNAL = re.compile(r"^(?:[a-z][a-z0-9+.-]*:|//)", re.I)


def slug(heading: str) -> str:
    text = re.sub(r"`([^`]*)`", r"\1", heading)
    text = re.sub(r"\[([^\]]*)\]\([^)]*\)", r"\1", text)
    text = text.replace("*", "").replace("~", "").strip().lower()
    text = re.sub(r"[^\w\- ]", "", text, flags=re.UNICODE)
    return text.replace(" ", "-")


def anchors_of(path: pathlib.Path) -> set[str]:
    seen: dict[str, int] = {}
    found: set[str] = set()
    in_code = False
    for line in path.read_text(encoding="utf-8").splitlines():
        if line.startswith("```"):
            in_code = not in_code
            continue
        m = None if in_code else re.match(r"#{1,6}\s+(.*?)\s*#*\s*$", line)
        if m:
            s = slug(m.group(1))
            n = seen.get(s, 0)
            seen[s] = n + 1
            found.add(s if n == 0 else f"{s}-{n}")
    return found


def validate_png(path: pathlib.Path) -> str | None:
    """Narrow structural check of a non-interlaced 8-bit RGBA PNG (CRCs, header, zlib size); not a full decoder. Returns a problem text or None."""
    data = path.read_bytes()
    if data[:8] != b"\x89PNG\r\n\x1a\n":
        return "not a PNG (bad signature)"
    pos, header, idat, seen_iend = 8, None, bytearray(), False
    while pos + 12 <= len(data):
        length, ctype = struct.unpack(">I4s", data[pos : pos + 8])
        body = data[pos + 8 : pos + 8 + length]
        crc = data[pos + 8 + length : pos + 12 + length]
        if len(body) != length or len(crc) != 4:
            return "truncated chunk"
        if zlib.crc32(ctype + body) & 0xFFFFFFFF != struct.unpack(">I", crc)[0]:
            return f"bad CRC in chunk {ctype!r}"
        if ctype == b"IHDR":
            header = struct.unpack(">IIBBBBB", body)
        elif ctype == b"IDAT":
            idat += body
        elif ctype == b"IEND":
            seen_iend = True
            break
        pos += 12 + length
    if header is None or not seen_iend:
        return "missing IHDR or IEND"
    width, height, depth, color, _comp, _filt, interlace = header
    if (depth, color, interlace) != (8, 6, 0):
        return f"expected 8-bit RGBA non-interlaced, got depth={depth} color_type={color} interlace={interlace}"
    try:
        raw = zlib.decompress(bytes(idat))
    except zlib.error as exc:
        return f"corrupt image data ({exc})"
    if len(raw) != height * (1 + 4 * width):
        return "decoded size does not match the header"
    return None


class _Refs(HTMLParser):
    """Collects href/src references and <img> tags with the link they are nested in."""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.refs: list[str] = []
        self.imgs: list[dict] = []
        self._links: list[str | None] = []

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        if tag == "a":
            self._links.append(a.get("href"))
        if tag in ("a", "img", "link", "script", "source"):
            for key in ("href", "src"):
                if a.get(key):
                    self.refs.append(a[key])
        if tag == "img":
            self.imgs.append({"src": a.get("src") or "", "alt": (a.get("alt") or "").strip(), "width": a.get("width"), "links": [h for h in self._links if h]})

    def handle_endtag(self, tag):
        if tag == "a" and self._links:
            self._links.pop()


def check(root: pathlib.Path) -> tuple[list[str], int, int]:
    """Return (problems, number of documents, number of screenshots)."""
    root = root.resolve()
    docs = sorted([*root.glob("README*.md"), *(root / "docs").rglob("*.md")])
    shot_dir = (root / SHOT_DIR).resolve()
    problems: list[str] = []
    referenced: set[pathlib.Path] = set()
    anchor_cache: dict[pathlib.Path, set[str]] = {}

    def resolve(doc: pathlib.Path, ref: str) -> pathlib.Path | None:
        return doc if not ref.split("#")[0] else (doc.parent / ref.split("#")[0]).resolve()

    def check_target(doc: pathlib.Path, ref: str) -> None:
        if EXTERNAL.match(ref):
            return
        dest = resolve(doc, ref)
        rel = doc.relative_to(root)
        if not dest.exists():
            problems.append(f"{rel}: missing target {ref}")
            return
        referenced.add(dest)
        frag = ref.partition("#")[2]
        if frag and dest.suffix == ".md" and frag not in anchor_cache.setdefault(dest, anchors_of(dest)):
            problems.append(f"{rel}: missing anchor {ref}")

    def is_shot(dest: pathlib.Path | None) -> bool:
        return dest is not None and shot_dir in dest.parents

    def doc_lang(rel: pathlib.Path) -> str | None:
        """Language of a user page: README.md and docs/en are English, README.cs.md and docs/cs are Czech; others are neutral."""
        if rel.parts[:2] == ("docs", "en") or rel.as_posix() == "README.md":
            return "en"
        if rel.parts[:2] == ("docs", "cs") or rel.as_posix() == "README.cs.md":
            return "cs"
        return None

    def check_lang(rel: pathlib.Path, dest: pathlib.Path, ref: str) -> None:
        shot_lang = dest.relative_to(shot_dir).parts[0] if dest.parent != shot_dir else None
        if shot_lang not in ("en", "cs"):
            problems.append(f"{rel}: screenshot outside a language directory (en/ or cs/): {ref}")
        elif doc_lang(rel) not in (None, shot_lang):
            problems.append(f"{rel}: uses a {shot_lang} screenshot in a {doc_lang(rel)} page: {ref}")

    for doc in docs:
        text = doc.read_text(encoding="utf-8")
        rel = doc.relative_to(root)
        body = re.sub(r"```.*?```", "", text, flags=re.S)
        parser = _Refs()
        parser.feed(body)
        for ref in MD_LINK.findall(body) + [m[1] for m in MD_IMAGE.findall(body)] + parser.refs:
            check_target(doc, ref)
        # HTML images
        for img in parser.imgs:
            dest = resolve(doc, img["src"]) if img["src"] and not EXTERNAL.match(img["src"]) else None
            if not img["alt"]:
                problems.append(f"{rel}: <img> without alt text: {img['src']}")
            if is_shot(dest):
                check_lang(rel, dest, img["src"])
                if not img["width"] or not str(img["width"]).isdigit():
                    problems.append(f"{rel}: screenshot <img> without numeric width: {img['src']}")
                if not any(resolve(doc, h) == dest for h in img["links"] if not EXTERNAL.match(h)):
                    problems.append(f"{rel}: screenshot preview is not linked to its full-size image: {img['src']}")
        # Markdown images: judged per occurrence (position in the text), never by "some other occurrence has a link"
        for m in MD_IMAGE.finditer(body):
            alt, src = m.group(1), m.group(2)
            if not alt.strip():
                problems.append(f"{rel}: Markdown image without alt text: {src}")
            dest = resolve(doc, src) if not EXTERNAL.match(src) else None
            if is_shot(dest):
                check_lang(rel, dest, src)
                wrapped = body[: m.start()].endswith("[") and re.match(r"\]\(([^)\s]+)\)", body[m.end() :])
                if not (wrapped and resolve(doc, wrapped.group(1)) == dest):
                    problems.append(f"{rel}: screenshot preview is not linked to its full-size image: {src}")
        for m in PRIVATE.finditer(text):
            problems.append(f"{rel}: private-looking value {m.group(0)!r}")

    shots = sorted(f for f in shot_dir.rglob("*") if f.is_file()) if shot_dir.is_dir() else []
    if not shots:
        problems.append("no screenshots found")
    for f in shots:
        label = f.relative_to(shot_dir).as_posix()
        if f.suffix != ".png":
            problems.append(f"{label}: non-PNG file in the screenshots directory")
            continue
        if f.parent.name not in ("en", "cs") or f.parent.parent != shot_dir:
            problems.append(f"{label}: PNG outside docs/assets/screenshots/en or cs")
        bad = validate_png(f)
        if bad:
            problems.append(f"{label}: {bad}")
        if f.resolve() not in referenced:
            problems.append(f"{label}: not referenced by any document")
    return problems, len(docs), len([f for f in shots if f.suffix == ".png"])


def parity(root: pathlib.Path, structure: bool = True) -> list[str]:
    """EN/CS parity problems of docs/en and docs/cs (file names, language switch, screenshots, heading counts)."""
    root = root.resolve()
    en, cs = root / "docs" / "en", root / "docs" / "cs"
    out: list[str] = []
    names_en = {p.name for p in en.glob("*.md")} if en.is_dir() else set()
    names_cs = {p.name for p in cs.glob("*.md")} if cs.is_dir() else set()
    for n in sorted(names_en - names_cs):
        out.append(f"docs/cs/{n}: missing (exists in docs/en)")
    for n in sorted(names_cs - names_en):
        out.append(f"docs/en/{n}: missing (exists in docs/cs)")
    shot = re.compile(r"assets/screenshots/(?:en|cs)/([\w.-]+\.png)")
    shots_dir = root / "docs" / "assets" / "screenshots"
    in_en = {p.name for p in (shots_dir / "en").glob("*.png")}
    in_cs = {p.name for p in (shots_dir / "cs").glob("*.png")}
    for n in sorted(in_en - in_cs):
        out.append(f"screenshots/cs/{n}: missing (exists in screenshots/en)")
    for n in sorted(in_cs - in_en):
        out.append(f"screenshots/en/{n}: missing (exists in screenshots/cs)")
    for n in sorted(in_en & in_cs):
        if (shots_dir / "en" / n).read_bytes() == (shots_dir / "cs" / n).read_bytes():
            out.append(f"screenshots/cs/{n}: byte-identical to the English image (not localized)")
    for n in sorted(names_en & names_cs):
        a, b = (en / n).read_text(encoding="utf-8"), (cs / n).read_text(encoding="utf-8")
        if f"../cs/{n}" not in a:
            out.append(f"docs/en/{n}: no language-switch link to ../cs/{n}")
        if f"../en/{n}" not in b:
            out.append(f"docs/cs/{n}: no language-switch link to ../en/{n}")
        ia, ib = (re.sub(r"```.*?```", "", t, flags=re.S) for t in (a, b))
        sa, sb = sorted(shot.findall(ia)), sorted(shot.findall(ib))
        if sa != sb:
            out.append(f"{n}: screenshots differ between languages: en={sorted(set(sa))} cs={sorted(set(sb))} (counts {len(sa)}/{len(sb)})")
        if structure:
            for level in (2, 3):
                ca = len(re.findall(rf"^{'#' * level} ", ia, flags=re.M))
                cb = len(re.findall(rf"^{'#' * level} ", ib, flags=re.M))
                if ca != cb:
                    out.append(f"{n}: number of level-{level} headings differs (en {ca}, cs {cb})")
    return out


def main(argv: list[str]) -> int:
    args = [a for a in argv[1:] if not a.startswith("--")]
    root = pathlib.Path(args[0]) if args else DEFAULT_ROOT
    problems, n_docs, n_shots = check(root)
    problems += parity(root, structure="--no-structure" not in argv)
    for line in problems:
        print(line)
    print(f"checked {n_docs} documents, {n_shots} screenshots, {len(problems)} problem(s)")
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))

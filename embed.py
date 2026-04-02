#!/usr/bin/env python3
"""
embed.py — Universal HTML self-containment tool.

Takes any HTML file (including Chrome "Save As" pages) and produces a single
self-contained HTML file with all external resources embedded inline:

  - <link rel="stylesheet"> → inlined <style> with embedded fonts/images
  - <script src="...">      → inlined <script> with source contents
  - <img src="...">         → base64 data URI
  - <link rel="icon/shortcut icon"> → base64 data URI
  - CSS url() references    → base64 data URIs (fonts, background images)
  - <source>, <video poster>, <audio src> → base64 data URIs
  - Google Fonts / external font services → downloaded & embedded

Handles both local file references (relative paths, Chrome _files folders)
and remote URLs (https:// CDN, font services, etc.).

Usage:
    python3 embed.py input.html                    # outputs input-embedded.html
    python3 embed.py input.html -o output.html     # custom output path
    python3 embed.py input.html --verbose          # show detailed progress
"""

import argparse
import base64
import mimetypes
import os
import re
import subprocess
import sys
import urllib.parse
from pathlib import Path
from typing import Optional

# ── MIME type map (supplements mimetypes module) ──────────────────────────────

EXTRA_MIME = {
    ".svg":   "image/svg+xml",
    ".png":   "image/png",
    ".jpg":   "image/jpeg",
    ".jpeg":  "image/jpeg",
    ".gif":   "image/gif",
    ".webp":  "image/webp",
    ".avif":  "image/avif",
    ".ico":   "image/x-icon",
    ".bmp":   "image/bmp",
    ".woff2": "font/woff2",
    ".woff":  "font/woff",
    ".ttf":   "font/ttf",
    ".otf":   "font/otf",
    ".eot":   "application/vnd.ms-fontobject",
    ".js":    "application/javascript",
    ".mjs":   "application/javascript",
    ".css":   "text/css",
    ".mp4":   "video/mp4",
    ".webm":  "video/webm",
    ".ogg":   "audio/ogg",
    ".mp3":   "audio/mpeg",
    ".wav":   "audio/wav",
    ".json":  "application/json",
    ".xml":   "application/xml",
    ".pdf":   "application/pdf",
}

# ── Globals ───────────────────────────────────────────────────────────────────

VERBOSE = False
_fetch_cache: dict[str, bytes] = {}
_stats = {"fetched": 0, "cached": 0, "failed": 0, "embedded": 0}


# ── Utility functions ─────────────────────────────────────────────────────────

def log(msg: str):
    if VERBOSE:
        print(f"  {msg}", file=sys.stderr)


def info(msg: str):
    print(msg, file=sys.stderr)


def guess_mime(ref: str) -> str:
    """Guess MIME type from a URL or file path."""
    # Strip query string / fragment
    clean = ref.split("?")[0].split("#")[0]
    ext = os.path.splitext(clean)[1].lower()

    if ext in EXTRA_MIME:
        return EXTRA_MIME[ext]

    mime, _ = mimetypes.guess_type(clean)
    if mime:
        return mime

    # Heuristics for common CDN patterns
    lower = ref.lower()
    if "woff2" in lower:
        return "font/woff2"
    if "woff" in lower:
        return "font/woff"
    if ".ttf" in lower or "truetype" in lower:
        return "font/ttf"

    return "application/octet-stream"


def is_remote(ref: str) -> bool:
    """Check whether a reference is a remote URL."""
    return ref.startswith(("http://", "https://", "//"))


def normalize_url(ref: str) -> str:
    """Ensure protocol-relative URLs get https."""
    if ref.startswith("//"):
        return "https:" + ref
    return ref


def fetch(url: str) -> Optional[bytes]:
    """Download a URL (with caching) and return raw bytes, or None on failure."""
    url = normalize_url(url)
    if url in _fetch_cache:
        _stats["cached"] += 1
        return _fetch_cache[url]

    try:
        result = subprocess.run(
            [
                "curl", "-sS", "-L",
                "--max-time", "30",
                "--retry", "2",
                "-H", "User-Agent: Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
                      "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120 Safari/537.36",
                url,
            ],
            capture_output=True,
        )
        if result.returncode != 0:
            log(f"WARN: curl failed for {url}: {result.stderr.decode()[:200]}")
            _stats["failed"] += 1
            return None

        data = result.stdout
        _stats["fetched"] += 1
        _fetch_cache[url] = data
        return data
    except Exception as e:
        log(f"WARN: fetch error for {url}: {e}")
        _stats["failed"] += 1
        return None


def read_local(path: str, base_dir: Path) -> Optional[bytes]:
    """Read a local file relative to base_dir. Returns None if not found."""
    # Handle URL-encoded paths
    decoded = urllib.parse.unquote(path)
    candidate = base_dir / decoded
    if candidate.is_file():
        return candidate.read_bytes()

    # Try without leading slash
    if decoded.startswith("/"):
        candidate = base_dir / decoded.lstrip("/")
        if candidate.is_file():
            return candidate.read_bytes()

    return None


def resolve_ref(ref: str, base_dir: Path, css_base_url: str = "") -> Optional[bytes]:
    """Resolve a reference (local or remote) to bytes."""
    if not ref or ref.startswith("data:"):
        return None

    if is_remote(ref):
        return fetch(ref)

    # For relative refs inside remote CSS, resolve against the CSS URL
    if css_base_url and not os.path.isabs(ref):
        full_url = urllib.parse.urljoin(css_base_url, ref)
        return fetch(full_url)

    return read_local(ref, base_dir)


def to_data_uri(data: bytes, mime: str) -> str:
    """Convert raw bytes to a base64 data URI string."""
    b64 = base64.b64encode(data).decode("ascii")
    return f"data:{mime};base64,{b64}"


# ── CSS processing ────────────────────────────────────────────────────────────

def embed_css_urls(css_text: str, base_dir: Path, css_base_url: str = "") -> str:
    """Find all url(...) references in CSS and replace with data URIs."""

    def replace_url(match):
        full_match = match.group(0)
        ref = match.group(1).strip("'\"")

        if not ref or ref.startswith("data:"):
            return full_match

        data = resolve_ref(ref, base_dir, css_base_url)
        if data is None:
            log(f"WARN: could not resolve CSS url({ref})")
            return full_match

        mime = guess_mime(ref)
        data_uri = to_data_uri(data, mime)
        _stats["embedded"] += 1
        log(f"Embedded CSS url: {ref[:80]} ({len(data):,} bytes)")
        return f"url({data_uri})"

    return re.sub(r'url\(([^)]+)\)', replace_url, css_text)


# ── HTML processing ───────────────────────────────────────────────────────────

def embed_link_stylesheets(html: str, base_dir: Path) -> str:
    """Replace <link rel="stylesheet" href="..."> with inline <style> blocks."""

    def replace_link(match):
        tag = match.group(0)
        href_match = re.search(r'href="([^"]*)"', tag)
        if not href_match:
            return tag

        href = href_match.group(1)
        data = resolve_ref(href, base_dir)
        if data is None:
            log(f"WARN: could not resolve stylesheet {href}")
            return tag

        css_text = data.decode("utf-8", errors="replace")

        # Determine base URL for resolving relative paths within this CSS
        if is_remote(href):
            css_base_url = normalize_url(href)
        else:
            css_base_url = ""
            # Adjust base_dir for local CSS relative paths
            css_file = base_dir / urllib.parse.unquote(href)
            if css_file.exists():
                css_dir = css_file.parent
                css_text = embed_css_urls(css_text, css_dir, css_base_url)
                _stats["embedded"] += 1
                info(f"  Inlined stylesheet: {href}")
                return f"<style>\n{css_text}\n</style>"

        css_text = embed_css_urls(css_text, base_dir, css_base_url)
        _stats["embedded"] += 1
        info(f"  Inlined stylesheet: {href}")
        return f"<style>\n{css_text}\n</style>"

    # Match <link> tags with rel="stylesheet"
    return re.sub(
        r'<link\b[^>]*\brel="stylesheet"[^>]*/?>',
        replace_link,
        html,
        flags=re.IGNORECASE,
    )


def embed_link_preconnect(html: str) -> str:
    """Remove <link rel="preconnect"> tags (no longer needed when everything is inline)."""
    return re.sub(
        r'<link\b[^>]*\brel="preconnect"[^>]*/?>',
        "",
        html,
        flags=re.IGNORECASE,
    )


def embed_link_icons(html: str, base_dir: Path) -> str:
    """Embed <link rel="icon"> and <link rel="shortcut icon"> as data URIs."""

    def replace_icon(match):
        tag = match.group(0)
        href_match = re.search(r'href="([^"]*)"', tag)
        if not href_match:
            return tag

        href = href_match.group(1)
        data = resolve_ref(href, base_dir)
        if data is None:
            return tag

        mime = guess_mime(href)
        data_uri = to_data_uri(data, mime)
        _stats["embedded"] += 1
        log(f"Embedded icon: {href}")
        return tag.replace(f'href="{href}"', f'href="{data_uri}"')

    return re.sub(
        r'<link\b[^>]*\brel="(?:shortcut )?icon"[^>]*/?>',
        replace_icon,
        html,
        flags=re.IGNORECASE,
    )


def embed_scripts(html: str, base_dir: Path) -> str:
    """Replace <script src="..."></script> with inline <script> blocks."""

    def replace_script(match):
        tag_open = match.group(1)
        tag_close = match.group(2)

        src_match = re.search(r'src="([^"]*)"', tag_open)
        if not src_match:
            return match.group(0)

        src = src_match.group(1)
        data = resolve_ref(src, base_dir)
        if data is None:
            log(f"WARN: could not resolve script {src}")
            return match.group(0)

        js_text = data.decode("utf-8", errors="replace")
        # Remove the src attribute from the opening tag
        new_open = re.sub(r'\s*src="[^"]*"', '', tag_open)
        _stats["embedded"] += 1
        info(f"  Inlined script: {src}")
        return f"{new_open}\n{js_text}\n{tag_close}"

    return re.sub(
        r'(<script\b[^>]*\bsrc="[^"]*"[^>]*>)(</script>)',
        replace_script,
        html,
        flags=re.IGNORECASE,
    )


def embed_img_sources(html: str, base_dir: Path) -> str:
    """Replace <img src="..."> with base64 data URIs."""

    def replace_img(match):
        full = match.group(0)
        src = match.group(1)

        if src.startswith("data:"):
            return full

        data = resolve_ref(src, base_dir)
        if data is None:
            log(f"WARN: could not resolve image {src}")
            return full

        mime = guess_mime(src)
        data_uri = to_data_uri(data, mime)
        _stats["embedded"] += 1
        log(f"Embedded image: {src[:80]} ({len(data):,} bytes)")
        return full.replace(f'src="{src}"', f'src="{data_uri}"')

    return re.sub(r'<img\b[^>]*\bsrc="([^"]*)"[^>]*/?>',
                  replace_img, html, flags=re.IGNORECASE)


def embed_media_sources(html: str, base_dir: Path) -> str:
    """Embed <source src>, <video poster>, <audio src>, <video src>."""

    # <source src="...">
    def replace_source(match):
        full = match.group(0)
        src = match.group(1)
        if src.startswith("data:"):
            return full
        data = resolve_ref(src, base_dir)
        if data is None:
            return full
        mime = guess_mime(src)
        data_uri = to_data_uri(data, mime)
        _stats["embedded"] += 1
        log(f"Embedded media source: {src[:80]}")
        return full.replace(f'src="{src}"', f'src="{data_uri}"')

    html = re.sub(r'<source\b[^>]*\bsrc="([^"]*)"[^>]*/?>',
                  replace_source, html, flags=re.IGNORECASE)

    # poster="..."
    def replace_poster(match):
        full = match.group(0)
        src = match.group(1)
        if src.startswith("data:"):
            return full
        data = resolve_ref(src, base_dir)
        if data is None:
            return full
        mime = guess_mime(src)
        data_uri = to_data_uri(data, mime)
        _stats["embedded"] += 1
        return full.replace(f'poster="{src}"', f'poster="{data_uri}"')

    html = re.sub(r'<video\b[^>]*\bposter="([^"]*)"[^>]*/?>',
                  replace_poster, html, flags=re.IGNORECASE)

    return html


def embed_inline_style_urls(html: str, base_dir: Path) -> str:
    """Embed url() references found inside inline style attributes and <style> blocks."""

    # Inline <style> blocks
    def replace_style_block(match):
        css = match.group(1)
        embedded = embed_css_urls(css, base_dir)
        return f"<style>{embedded}</style>"

    html = re.sub(r'<style[^>]*>(.*?)</style>',
                  replace_style_block, html, flags=re.DOTALL | re.IGNORECASE)

    # Inline style="..." attributes
    def replace_style_attr(match):
        prefix = match.group(1)
        css = match.group(2)
        embedded = embed_css_urls(css, base_dir)
        return f'{prefix}"{embedded}"'

    html = re.sub(r'(style=)"([^"]*url\([^)]+\)[^"]*)"',
                  replace_style_attr, html, flags=re.IGNORECASE)

    return html


# ── Main ──────────────────────────────────────────────────────────────────────

def embed_html(input_path: Path, output_path: Path):
    """Main pipeline: read HTML, embed everything, write output."""

    base_dir = input_path.parent.resolve()
    html = input_path.read_text(encoding="utf-8", errors="replace")

    info(f"Input:  {input_path} ({input_path.stat().st_size / 1024:.0f} KB)")
    info(f"Output: {output_path}")
    info(f"Base directory: {base_dir}")
    info("")

    # ── Phase 1: External stylesheets (must happen first so CSS url() inside them get processed) ──
    info("Phase 1: Embedding external stylesheets...")
    html = embed_link_stylesheets(html, base_dir)
    html = embed_link_preconnect(html)

    # ── Phase 2: External scripts ──
    info("Phase 2: Embedding external scripts...")
    html = embed_scripts(html, base_dir)

    # ── Phase 3: Images ──
    info("Phase 3: Embedding images...")
    html = embed_img_sources(html, base_dir)

    # ── Phase 4: Icons (favicon etc.) ──
    info("Phase 4: Embedding icons...")
    html = embed_link_icons(html, base_dir)

    # ── Phase 5: Media (<source>, <video poster>, etc.) ──
    info("Phase 5: Embedding media sources...")
    html = embed_media_sources(html, base_dir)

    # ── Phase 6: CSS url() inside inline styles and <style> blocks ──
    info("Phase 6: Embedding CSS url() references in inline styles...")
    html = embed_inline_style_urls(html, base_dir)

    # ── Write ──
    output_path.write_text(html, encoding="utf-8")

    size_kb = output_path.stat().st_size / 1024
    unit = "KB"
    size_val = size_kb
    if size_kb > 1024:
        size_val = size_kb / 1024
        unit = "MB"

    info("")
    info(f"Done!")
    info(f"  Output:   {output_path} ({size_val:.1f} {unit})")
    info(f"  Embedded: {_stats['embedded']} resources")
    info(f"  Fetched:  {_stats['fetched']} remote files ({_stats['cached']} cache hits)")
    if _stats["failed"]:
        info(f"  Failed:   {_stats['failed']} resources (left as original references)")

    # ── Verify: report any remaining external refs ──
    remaining_ext = re.findall(r'(?:src|href)="(https?://[^"]*)"', html)
    # Filter out intentional hyperlinks (only flag resource-loading refs)
    remaining_resources = [
        r for r in remaining_ext
        if not any(r in line for line in html.splitlines()
                   if '<a ' in line and f'href="{r}"' in line)
    ]
    if remaining_resources:
        info(f"\n  Note: {len(remaining_resources)} external reference(s) still present "
             f"(may be intentional hyperlinks or unfetchable resources)")


def main():
    global VERBOSE

    parser = argparse.ArgumentParser(
        prog="embed.py",
        description=(
            "Embed all external resources into a single, self-contained HTML file.\n"
            "\n"
            "Takes an HTML file and produces a standalone version with every external\n"
            "dependency — stylesheets, scripts, images, fonts, icons, and media —\n"
            "inlined as base64 data URIs. The output file can be opened in any browser\n"
            "with no internet connection and no companion files."
        ),
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog=(
            "examples:\n"
            "  %(prog)s page.html                        Outputs page-embedded.html\n"
            "  %(prog)s page.html -o standalone.html      Custom output filename\n"
            "  %(prog)s saved_page.html -v                Show every resource as it embeds\n"
            "\n"
            "supported inputs:\n"
            '  Chrome "Save As -> Webpage, Complete"      HTML + _files folder\n'
            '  Chrome "Save As -> Webpage, HTML Only"     Fetches remote resources via curl\n'
            "  Any HTML file with local or remote refs    Mixed local/CDN resources\n"
            "\n"
            "what gets embedded:\n"
            "  <link rel=\"stylesheet\">        CSS inlined, with all url() inside resolved\n"
            "  <script src=\"...\">             JavaScript source inlined\n"
            "  <img src=\"...\">               Base64 data URI\n"
            "  <link rel=\"icon\">             Favicon/icons as data URIs\n"
            "  <source>, <video poster>       Media as data URIs\n"
            "  CSS url() in @font-face        Fonts downloaded & embedded\n"
            "  CSS url() in style=\"...\"       Background images etc. embedded\n"
            "  Google Fonts & CDN resources    Downloaded, cached, and inlined\n"
            "\n"
            "requirements:\n"
            "  Python 3.9+, curl (used for fetching remote resources)\n"
        ),
    )
    parser.add_argument(
        "input",
        type=Path,
        help="path to the input HTML file",
    )
    parser.add_argument(
        "-o", "--output",
        type=Path,
        default=None,
        metavar="FILE",
        help="output file path (default: <input>-embedded.html)",
    )
    parser.add_argument(
        "-v", "--verbose",
        action="store_true",
        help="log every individual resource as it is embedded",
    )

    # Show help on no arguments
    if len(sys.argv) == 1:
        parser.print_help(sys.stderr)
        sys.exit(1)

    args = parser.parse_args()
    VERBOSE = args.verbose

    input_path = args.input.resolve()
    if not input_path.is_file():
        parser.error(f"input file not found: {input_path}")

    if not input_path.suffix.lower() in (".html", ".htm", ".xhtml", ".svg"):
        info(f"Warning: {input_path.name} does not look like an HTML file, proceeding anyway...")

    # Check that curl is available
    try:
        subprocess.run(["curl", "--version"], capture_output=True, check=True)
    except (FileNotFoundError, subprocess.CalledProcessError):
        parser.error("curl is required but was not found on PATH")

    if args.output:
        output_path = args.output.resolve()
    else:
        stem = input_path.stem
        output_path = input_path.with_name(f"{stem}-embedded{input_path.suffix}")

    if output_path == input_path:
        parser.error("output path cannot be the same as input (would overwrite source)")

    embed_html(input_path, output_path)


if __name__ == "__main__":
    main()

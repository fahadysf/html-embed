# html-embed

A single-file Python tool that converts any HTML page into a fully self-contained HTML file. All external dependencies — stylesheets, scripts, images, fonts, icons, and media — are downloaded and inlined as base64 data URIs.

The output file opens in any browser **with no internet connection and no companion files**.

## Quick Start

```bash
# Basic usage — produces page-embedded.html
python3 embed.py page.html

# Custom output filename
python3 embed.py page.html -o standalone.html

# See every resource as it's embedded
python3 embed.py page.html --verbose
```

## What It Does

`embed.py` processes an HTML file in six phases:

| Phase | What's processed | How it's embedded |
|-------|-----------------|-------------------|
| 1 | `<link rel="stylesheet">` | CSS inlined in `<style>`, all `url()` inside recursively resolved |
| 2 | `<script src="...">` | JavaScript source inlined in `<script>` |
| 3 | `<img src="...">` | Replaced with base64 `data:` URI |
| 4 | `<link rel="icon">` | Favicon/icons as base64 `data:` URIs |
| 5 | `<source>`, `<video poster>` | Media embedded as base64 `data:` URIs |
| 6 | CSS `url()` in inline styles | Background images, fonts in `style=""` attributes |

Fonts from Google Fonts and other CDN services are automatically downloaded and embedded. Duplicate fetches are cached to avoid redundant downloads.

## Supported Inputs

| Source | What happens |
|--------|-------------|
| **Chrome "Save As → Webpage, Complete"** | Reads the HTML and resolves resources from the `_files` companion folder |
| **Chrome "Save As → Webpage, HTML Only"** | Fetches remote resources (CDN stylesheets, images, fonts) via `curl` |
| **Any HTML file** | Handles any mix of local relative paths and remote URLs |

## Requirements

- **Python 3.9+** (uses `pathlib`, type hints, and standard library only — no pip dependencies)
- **curl** (used for fetching remote resources; pre-installed on macOS and most Linux distributions)

## Installation

No installation needed. Download `embed.py` and run it:

```bash
curl -O https://raw.githubusercontent.com/fahadysf/html-embed/main/embed.py
chmod +x embed.py
```

Or clone the repo:

```bash
git clone https://github.com/fahadysf/html-embed.git
cd html-embed
python3 embed.py --help
```

## Usage

```
usage: embed.py [-h] [-o FILE] [-v] input

positional arguments:
  input              path to the input HTML file

options:
  -h, --help         show this help message and exit
  -o, --output FILE  output file path (default: <input>-embedded.html)
  -v, --verbose      log every individual resource as it is embedded
```

### Examples

**Embed a page saved from Chrome:**

```bash
# Chrome "Save As → Webpage, Complete" creates:
#   my-page.html
#   my-page_files/
#     style.css
#     logo.png
#     app.js

python3 embed.py my-page.html
# → my-page-embedded.html (single file, everything inlined)
```

**Embed a page with Google Fonts and CDN resources:**

```bash
python3 embed.py dashboard.html -o dashboard-standalone.html -v
```

```
Input:  dashboard.html (42 KB)
Output: dashboard-standalone.html
Base directory: /home/user/project

Phase 1: Embedding external stylesheets...
  Inlined stylesheet: https://fonts.googleapis.com/css2?family=Inter:wght@400;700&display=swap
  Embedded CSS url: https://fonts.gstatic.com/s/inter/v18/... (24,072 bytes)
Phase 2: Embedding external scripts...
  Inlined script: assets/app.js
Phase 3: Embedding images...
  Embedded image: img/logo.svg (3,421 bytes)
  Embedded image: img/hero.jpg (187,234 bytes)
Phase 4: Embedding icons...
Phase 5: Embedding media sources...
Phase 6: Embedding CSS url() references in inline styles...

Done!
  Output:   dashboard-standalone.html (1.2 MB)
  Embedded: 28 resources
  Fetched:  12 remote files (8 cache hits)
```

## How It Works

1. **Local files** are read directly from disk relative to the HTML file's directory.
2. **Remote URLs** are downloaded via `curl` with a Chrome-like User-Agent (required by services like Google Fonts to serve woff2 format). Results are cached in memory so the same URL is only fetched once.
3. **CSS is processed recursively** — when a stylesheet is inlined, any `url()` references inside it (font files, background images, etc.) are also resolved and embedded before the CSS is inserted.
4. **Intentional hyperlinks are preserved** — `<a href="...">` links are not modified; only resource-loading attributes (`src`, CSS `url()`, icon `href`) are embedded.

## Limitations

- Very large media files (video/audio) will produce very large output files due to base64 encoding (~33% size overhead).
- Resources behind authentication or CORS restrictions that reject `curl` requests cannot be embedded.
- Inline `<script>` code that dynamically loads resources at runtime (e.g., lazy-loaded images via JavaScript) is not modified.
- The tool does not execute JavaScript — only statically referenced resources in the HTML source are embedded.

## License

[MIT](LICENSE.md)

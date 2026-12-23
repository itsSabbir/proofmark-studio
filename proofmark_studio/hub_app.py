"""ProofMark Studio hub — thin FastAPI that serves the React SPA + orchestrates sibling tools.

Architecture note: the hub does NOT import PDF or text-cleaner. Sibling apps run as
independent FastAPI processes on their own ports; the hub just serves the catalog UI
and forwards clicks via redirects. See docs/architecture.md.
"""
from __future__ import annotations

import argparse
import html
import logging
import os
import socket
import subprocess
import webbrowser
from pathlib import Path
from threading import Timer
from typing import Dict, Optional

import uvicorn
from fastapi import FastAPI, HTTPException, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse, Response
from fastapi.staticfiles import StaticFiles
from starlette.exceptions import HTTPException as StarletteHTTPException

try:  # pragma: no cover - env loading is best-effort
    from dotenv import load_dotenv

    load_dotenv()
except ImportError:
    pass

from proofmark_studio import __version__, discovery
from proofmark_studio import feature_flags as _flags
from proofmark_studio import markdown_lite as _md
from proofmark_studio import og_image as _og
from proofmark_studio import tool_registry as _registry

# ─── Constants ────────────────────────────────────────────────────────────
APP_NAME = "ProofMark Studio"
APP_DESCRIPTION = "ProofMark Studio is the working hub for the ProofMark product line."
APP_KICKER = "Working hub"
CREATOR_NAME = "Sabbir Hossain"
CREATOR_SITE = os.environ.get("CREATOR_SITE", "https://sabbir.ca/")

# Sibling tool base URLs — overridable via env for prod. Empty Vercel values use
# the same-origin /pdf and /text rewrites in the redirect handlers below.
PROOFMARK_PDF_BASE = os.environ.get("PROOFMARK_PDF_BASE", "http://127.0.0.1:8010")
PROOFMARK_TEXT_BASE = os.environ.get("PROOFMARK_TEXT_BASE", "http://127.0.0.1:8000")
PROOFMARK_SITE_URL = os.environ.get("PROOFMARK_SITE_URL", CREATOR_SITE)

DEFAULT_HOST = "127.0.0.1"
DEFAULT_PORT = 8020
# Fallback chain — avoids stepping on sibling ports (8000, 8010)
KNOWN_PORTS = (8020, 8021, 8022, 8030, 8040)

PACKAGE_ROOT = Path(__file__).resolve().parent
STATIC_DIR = PACKAGE_ROOT / "static"
HUB_INDEX = STATIC_DIR / "hub" / "index.html"
EDITOR_INDEX = PACKAGE_ROOT / "editor.html"
DOCS_DIR = PACKAGE_ROOT.parent / "docs"

# ─── FastAPI app ──────────────────────────────────────────────────────────
app = FastAPI(title=APP_NAME, description=APP_DESCRIPTION)

# CSP relaxed enough for React UMD + Babel standalone + Google Fonts.
# Tightening for prod happens in Phase 9 once the React hub is built to a static bundle.
SECURITY_HEADERS = {
    "X-Content-Type-Options": "nosniff",
    "Referrer-Policy": "strict-origin-when-cross-origin",
    "Content-Security-Policy": (
        "default-src 'self'; "
        "script-src 'self' 'unsafe-inline' https://unpkg.com; "
        "style-src 'self' 'unsafe-inline' https://fonts.googleapis.com; "
        "font-src 'self' https://fonts.gstatic.com; "
        "img-src 'self' data:; "
        "connect-src 'self'; "
        "object-src 'none'; base-uri 'self'; form-action 'self';"
    ),
}
EDITOR_WORKER_CSP = (
    "default-src 'none'; "
    "script-src 'self' 'wasm-unsafe-eval' blob:; "
    "connect-src 'self' https://cdn.jsdelivr.net/npm/@embedpdf/pdfium@2.15.1/dist/; "
    "object-src 'none'; base-uri 'none';"
)


@app.middleware("http")
async def security_middleware(request: Request, call_next):
    response = await call_next(request)
    for header, value in SECURITY_HEADERS.items():
        response.headers[header] = value
    if request.url.path == "/static/editor/worker.js":
        logging.info("[tool:edit] Applying editor worker security policy")
        response.headers["Content-Security-Policy"] = EDITOR_WORKER_CSP
    if request.url.path == "/edit-pdf":
        # Flag changes must take effect after both successful and disabled visits.
        response.headers["Cache-Control"] = "no-store"
    return response


# ─── Static assets (JSX + HTML + images) ──────────────────────────────────
# Mounted at /static so index.html references /static/hub/src/app.jsx etc.
app.mount("/static", StaticFiles(directory=str(STATIC_DIR)), name="static")


# ─── Routes ───────────────────────────────────────────────────────────────
def _studio_donations_enabled() -> bool:
    # A standalone hub with separate sibling ports has no /text checkout proxy.
    return not PROOFMARK_TEXT_BASE and _flags.is_enabled("donations")


def _with_donation_link(html: str) -> str:
    link = (
        '<a class="donation-link" href="/donate" target="_blank" rel="noopener noreferrer" '
        'aria-label="Donate (opens in a new tab)">Donate</a>'
    )
    return html.replace("<!--donation-link-->", link if _studio_donations_enabled() else "")


@app.get("/", response_class=HTMLResponse)
def hub_index() -> HTMLResponse:
    """Serve the React SPA shell."""
    if not HUB_INDEX.exists():
        raise HTTPException(status_code=500, detail="Hub assets missing; reinstall required.")
    html = _with_donation_link(discovery.render_home(HUB_INDEX.read_text(encoding="utf-8")))
    return HTMLResponse(html, headers={"Cache-Control": "no-store"})


@app.get("/edit-pdf", response_class=HTMLResponse)
def edit_pdf() -> HTMLResponse:
    """Serve the hub-native editor when its feature flag is enabled."""
    if not _flags.is_enabled("edit-pdf"):
        logging.info("[tool:edit] Direct editor request rejected: feature disabled")
        raise HTTPException(status_code=404, detail="Unknown tool: edit-pdf")
    if not EDITOR_INDEX.exists():
        logging.error("[tool:edit] Editor shell is missing")
        raise HTTPException(status_code=500, detail="Editor assets missing; reinstall required.")
    logging.info("[tool:edit] Serving the editor")
    html = EDITOR_INDEX.read_text(encoding="utf-8").replace(
        "<!--editor-head-->", discovery.editor_head()
    ).replace("__EDITOR_VERSION__", __version__)
    html = _with_donation_link(html).replace("<!--editor-related-->", discovery.editor_related_links())
    return HTMLResponse(html, headers={"Cache-Control": "no-store"})


@app.get("/merge-pdf", include_in_schema=False)
@app.get("/split-pdf", include_in_schema=False)
def pdf_shortcut(request: Request) -> RedirectResponse:
    """Keep navigation from PDF tool pages behind the catalog feature flags."""
    return RedirectResponse("/tool" + request.url.path)


@app.get("/donate", response_class=HTMLResponse, include_in_schema=False)
def donate() -> HTMLResponse:
    """Keep the original document open while the donor chooses an amount."""
    headers = {"Cache-Control": "no-store", "X-Robots-Tag": "noindex"}
    if not _studio_donations_enabled():
        logging.info("[donate] Donations paused")
        page = _minimal_page("Donations paused", "<p>Please try again later.</p>")
        page.status_code = 503
        page.headers.update(headers)
        return page
    return HTMLResponse((PACKAGE_ROOT / "donate.html").read_text(encoding="utf-8"), headers=headers)


@app.get("/donate/cancel", include_in_schema=False)
def donation_cancel() -> RedirectResponse:
    return RedirectResponse("/")


@app.get("/donate/success", include_in_schema=False)
def donation_return() -> HTMLResponse:
    page = _minimal_page(
        "Thank you for visiting ProofMark",
        "<p>Check your Stripe receipt to confirm the payment and amount.</p>",
    )
    page.headers["X-Robots-Tag"] = "noindex"
    return page


@app.get("/go/proofmark-pdf", include_in_schema=False)
def go_pdf() -> RedirectResponse:
    return RedirectResponse(url=PROOFMARK_PDF_BASE or "/pdf", status_code=307)


@app.get("/go/text-inspection", include_in_schema=False)
def go_text() -> RedirectResponse:
    return RedirectResponse(url=PROOFMARK_TEXT_BASE or "/text", status_code=307)


@app.get("/go/proofmark-site", include_in_schema=False)
def go_site() -> RedirectResponse:
    return RedirectResponse(url=PROOFMARK_SITE_URL, status_code=307)


@app.get("/api/health")
def api_health() -> JSONResponse:
    return JSONResponse({
        "status": "ok",
        "service": "proofmark-studio",
        "hub_version": __version__,
    })


@app.get("/api/studio-map")
def api_studio_map() -> JSONResponse:
    """Live platform components only — no speculative 'planned' lanes."""
    spokes = [
        {"id": "text", "title": "Text Inspection", "tone": "live", "url": "/go/text-inspection"},
        {"id": "pdf", "title": "ProofMark PDF", "tone": "live", "url": "/go/proofmark-pdf"},
        {"id": "site", "title": "ProofMark Site", "tone": "live", "url": "/go/proofmark-site"},
    ]
    return JSONResponse({"service": "proofmark-studio", "spokes": spokes})


@app.get("/api/local-projects")
def api_local_projects() -> JSONResponse:
    """Project inventory — preserved for backward compat with pre-React callers."""
    projects = [
        {"slug": "proofmark-studio", "title": APP_NAME, "status": "hub"},
        {"slug": "proofmark-pdf", "title": "ProofMark PDF", "status": "live"},
        {"slug": "proofmark-text-inspection-studio", "title": "Text Inspection", "status": "live"},
    ]
    return JSONResponse({"service": "proofmark-studio", "projects": projects})


@app.get("/api/tools")
def api_tools() -> JSONResponse:
    """Runtime tool registry — React catalog merges this into its display metadata.

    Keeping URL+status server-side means the React catalog can't drift from reality.
    Per-tool env flags (TOOL_<SLUG>_ENABLED=false) demote the tile to 'planned'.
    PROOFMARK_SHOW_ALL_TILES toggles roadmap-view (default: live-only).

    Contract:
      * ``counts`` — raw registry view, unchanged since Phase 10.5. Sums over
        effective status (live/beta/planned) after per-tool flag demotion.
      * ``display_counts`` — post-filter view. What the catalog actually shows.
      * ``tools[slug].display`` — True if the tile should appear on user-facing
        surfaces (catalog, sitemap, router redirect).
    """
    tools: Dict[str, Dict[str, object]] = {}
    counts = {"total": 0, "live": 0, "beta": 0, "planned": 0}
    display_counts = {"total": 0, "live": 0, "beta": 0, "planned": 0}
    for slug, t in _registry.TOOLS.items():
        entry: Dict[str, object] = {
            "status": t["status"], "parent": t["parent"], "url": t["url"],
            "title": t["title"], "group": t["group"],
        }
        if not _flags.is_enabled(slug):
            # Flag-demoted: hide the live URL and mark paused for the React catalog badge.
            entry["status"] = "planned"
            entry["paused"] = True
            entry["url"] = None
        entry["display"] = _flags.is_displayed(slug, entry)
        tools[slug] = entry
        counts["total"] += 1
        counts[entry["status"]] = counts.get(entry["status"], 0) + 1
        if entry["display"]:
            display_counts["total"] += 1
            display_counts[entry["status"]] = display_counts.get(entry["status"], 0) + 1
    return JSONResponse({
        "service": "proofmark-studio",
        "tools": tools,
        "counts": counts,
        "display_counts": display_counts,
    })


# ─── Tool router ─────────────────────────────────────────────────────────
@app.get("/tool/{slug}", response_class=HTMLResponse)
def tool_router(slug: str, request: Request):
    """Route to sibling app (live) or render a stub (beta/planned/flag-off).

    Live-only mode (``PROOFMARK_SHOW_ALL_TILES=false``, default) 404s on
    inherently non-live tiles so crawlers/bookmarks can't surface half-built
    tools. Flag-off on a live tile still renders the paused stub so returning
    users see *why* a previously-working tool is temporarily down.
    """
    entry = _registry.TOOLS.get(slug)
    if entry is None:
        raise HTTPException(status_code=404, detail=f"Unknown tool: {slug}")
    # Non-live tiles stay invisible unless roadmap mode is on.
    if not _flags.show_all_tiles() and entry["status"] != "live":
        raise HTTPException(status_code=404, detail=f"Unknown tool: {slug}")
    if entry["status"] == "live" and entry["url"] and _flags.is_enabled(slug):
        return RedirectResponse(url=entry["url"], status_code=307)
    # Beta, planned, or flag-demoted → stub page
    demoted = dict(entry)
    if not _flags.is_enabled(slug):
        demoted["status"] = "planned"
    return HTMLResponse(content=_render_stub(slug, demoted))


def _render_stub(slug: str, entry: Dict[str, object]) -> str:
    """Server-render the 'Return to hub / Open parent tool' stub matching tool-stub.png."""
    group_meta = _registry.GROUPS.get(entry["group"], {"label": entry["group"], "tone": "#7cb0ff"})
    parent = entry["parent"]
    parent_label = _registry.PARENT_LABELS.get(parent, "parent app") if parent else None
    parent_url = _registry.PARENT_URLS.get(parent) if parent else None
    status_label = {"beta": "Beta", "planned": "Planned"}.get(entry["status"], "Stub")
    tone = group_meta["tone"]

    open_btn = (
        f'<a class="btn btn-ghost" href="{parent_url}">Open {parent_label}</a>'
        if parent_url else ""
    )

    desc = entry["desc"]
    if entry["status"] == "beta":
        note = f"{entry['title']} is in beta. The working preview lives inside {parent_label or 'its parent app'}."
    else:
        note = (
            f"This slot is reserved inside ProofMark Studio so the hub already has a clean product slot "
            f"and navigation model. The working implementation can land here without reshaping the hub."
        )

    title_full = f"{entry['title']} \u2014 {APP_NAME}"
    meta_desc = html.escape(desc, quote=True)
    meta_title = html.escape(title_full, quote=True)
    return f"""<!doctype html>
<html lang="en">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width,initial-scale=1">
  <title>{title_full}</title>
  <meta name="description" content="{meta_desc}">
  <meta property="og:title" content="{meta_title}">
  <meta property="og:description" content="{meta_desc}">
  <meta property="og:type" content="website">
  <meta property="og:site_name" content="{APP_NAME}">
  <meta property="og:image" content="/og/{slug}.png">
  <meta property="og:image:width" content="1200">
  <meta property="og:image:height" content="630">
  <meta name="twitter:card" content="summary_large_image">
  <meta name="twitter:title" content="{meta_title}">
  <meta name="twitter:description" content="{meta_desc}">
  <meta name="twitter:image" content="/og/{slug}.png">
  <link rel="preconnect" href="https://fonts.googleapis.com">
  <link rel="preconnect" href="https://fonts.gstatic.com" crossorigin>
  <link href="https://fonts.googleapis.com/css2?family=Instrument+Serif:ital@0;1&family=Geist:wght@300;400;500;600;700&family=Geist+Mono:wght@400;500&display=swap" rel="stylesheet">
  <style>
    :root {{
      --bg: #0a0a0b; --bg-elev: #111113; --bg-elev-2: #16161a;
      --border: #1f1f24; --border-strong: #2a2a31;
      --text: #f1f1f3; --text-muted: #8a8a94; --text-dim: #5e5e68;
      --accent: #7cb0ff; --accent-ink: #0a0a0b;
      --font-sans: 'Geist', system-ui, sans-serif;
      --font-serif: 'Instrument Serif', serif;
      --font-mono: 'Geist Mono', ui-monospace, monospace;
      --tone: {tone};
    }}
    * {{ box-sizing: border-box; }}
    body {{ margin: 0; font-family: var(--font-sans); background: var(--bg); color: var(--text); -webkit-font-smoothing: antialiased; }}
    a {{ color: inherit; text-decoration: none; }}
    .topbar {{ display: flex; align-items: center; gap: 22px; padding: 16px 28px; border-bottom: 1px solid var(--border); background: color-mix(in oklab, var(--bg) 90%, transparent); backdrop-filter: blur(14px); position: sticky; top: 0; z-index: 10; }}
    .brand {{ display: flex; align-items: center; gap: 10px; font-weight: 600; letter-spacing: -0.01em; }}
    .brand .dot {{ width: 28px; height: 28px; border-radius: 7px; background: var(--accent); color: var(--accent-ink); display: grid; place-items: center; font-weight: 800; }}
    .brand .tag {{ color: var(--text-dim); font-family: var(--font-mono); font-size: 10.5px; letter-spacing: 0.08em; text-transform: uppercase; }}
    .nav {{ margin-left: auto; display: flex; gap: 18px; font-size: 13px; color: var(--text-muted); }}
    .nav a:hover {{ color: var(--text); }}

    .main {{ max-width: 980px; margin: 0 auto; padding: 40px 32px 60px; }}
    .breadcrumb {{ display: flex; align-items: center; gap: 10px; font-family: var(--font-mono); font-size: 10.5px; color: var(--text-dim); text-transform: uppercase; letter-spacing: 0.1em; margin-bottom: 18px; }}
    .breadcrumb .dotsep {{ width: 3px; height: 3px; border-radius: 99px; background: var(--text-dim); }}
    .breadcrumb .group {{ color: var(--tone); }}

    .card {{ padding: 36px 36px 30px; border-radius: 20px; background: linear-gradient(180deg, color-mix(in oklab, var(--tone) 10%, var(--bg-elev)) 0%, var(--bg-elev) 100%); border: 1px solid color-mix(in oklab, var(--tone) 40%, var(--border)); box-shadow: 0 18px 50px rgba(0,0,0,0.35); }}
    .pill {{ display: inline-flex; align-items: center; gap: 6px; padding: 4px 10px; border-radius: 999px; font-size: 10.5px; font-weight: 700; font-family: var(--font-mono); letter-spacing: 0.08em; text-transform: uppercase; color: var(--tone); background: color-mix(in oklab, var(--tone) 14%, transparent); border: 1px solid color-mix(in oklab, var(--tone) 30%, transparent); }}
    h1 {{ font-family: var(--font-serif); font-weight: 400; font-size: clamp(40px, 5vw, 64px); line-height: 1; letter-spacing: -0.02em; margin: 18px 0 14px; }}
    .desc {{ font-size: 14.5px; line-height: 1.6; color: var(--text-muted); max-width: 54ch; margin: 0 0 24px; }}
    .note {{ font-size: 13.5px; line-height: 1.65; color: var(--text-muted); max-width: 60ch; margin: 0 0 28px; font-style: italic; }}
    .row {{ display: flex; gap: 12px; flex-wrap: wrap; }}
    .btn {{ display: inline-flex; align-items: center; gap: 8px; padding: 11px 16px; border-radius: 11px; font-size: 13px; font-weight: 600; cursor: pointer; border: 1px solid transparent; transition: transform .15s, border-color .15s; }}
    .btn:hover {{ transform: translateY(-1px); }}
    .btn-primary {{ background: var(--accent); color: var(--accent-ink); }}
    .btn-ghost {{ background: var(--bg-elev-2); color: var(--text); border-color: var(--border-strong); }}

    .footer {{ max-width: 980px; margin: 60px auto 0; padding: 24px 32px 40px; border-top: 1px solid var(--border); color: var(--text-muted); font-size: 12.5px; display: flex; gap: 18px; flex-wrap: wrap; }}
    .footer a:hover {{ color: var(--text); }}
  </style>
</head>
<body>
  <header class="topbar">
    <a href="/" class="brand"><span class="dot">\u25C7</span><span>ProofMark<br><span class="tag">Studio \u00b7 Working hub</span></span></a>
    <nav class="nav">
      <a href="/">Studio</a>
      <a href="/#tools">Tools</a>
      <a href="/go/text-inspection">Text Inspection</a>
      <a href="/go/proofmark-pdf">ProofMark PDF</a>
      <a href="/go/proofmark-site">ProofMark site</a>
    </nav>
  </header>

  <main class="main">
    <div class="breadcrumb">
      <span>PROOFMARK STUDIO</span>
      <span class="dotsep"></span>
      <span class="group">{group_meta['label']}</span>
      <span class="dotsep"></span>
      <span>{status_label}</span>
    </div>

    <section class="card">
      <span class="pill">{status_label}</span>
      <h1>{entry['title']}</h1>
      <p class="desc">{desc}</p>
      <p class="note">{note}</p>
      <div class="row">
        <a class="btn btn-primary" href="/">Return to the hub</a>
        {open_btn}
      </div>
    </section>
  </main>

  <footer class="footer">
    <span>ProofMark Studio</span>
    <span style="margin-left:auto">/tool/{slug}</span>
    <a href="/privacy">Privacy</a>
    <a href="/terms">Terms</a>
  </footer>
</body>
</html>"""


# ─── Minimal legacy pages ────────────────────────────────────────────────
# Kept as thin server-rendered HTML. Replaced by in-SPA views in a later phase.
def _minimal_page(title: str, body_html: str, metadata: str = "") -> HTMLResponse:
    html = (
        f"<!doctype html><html><head><meta charset='utf-8'>"
        f"<title>{title} · {APP_NAME}</title>{metadata}"
        f"<meta name='viewport' content='width=device-width,initial-scale=1'>"
        f"<style>body{{font-family:system-ui,sans-serif;max-width:720px;margin:3rem auto;padding:0 1rem;"
        f"color:#18181b;line-height:1.6}}a{{color:#1e4fd6}}</style></head>"
        f"<body><p><a href='/'>\u2190 ProofMark Studio</a></p><h1>{title}</h1>{body_html}</body></html>"
    )
    return HTMLResponse(content=html)


def _content_metadata(path: str, description: str) -> str:
    canonical = html.escape(discovery.public_origin() + path, quote=True)
    return (
        f'<link rel="canonical" href="{canonical}">'
        f'<meta property="og:url" content="{canonical}">'
        f'<meta name="description" content="{html.escape(description, quote=True)}">'
    )


@app.get("/privacy", response_class=HTMLResponse)
def privacy() -> HTMLResponse:
    body = (
        "<p><strong>How the tools work.</strong> Edit PDF processes your document "
        "in your browser. Other PDF tools send uploaded files to our PDF service. "
        "Text inspection sends your input to our text service for analysis. "
        "Avoid submitting sensitive material to hosted tools.</p>"
        "<p><strong>Site data.</strong> Your preferences are saved in this browser. "
        "Our hosting provider may retain standard access logs, such as IP address, "
        "request path and timestamp. Stripe handles checkout on its own site.</p>"
        "<p><strong>What we do not do.</strong> We do not train models on your "
        "files. We do not sell or share data. We do not embed marketing pixels.</p>"
        "<p><strong>AI tools (currently disabled).</strong> If and when AI-backed "
        "tiles return, this page will be updated to disclose any third-party model "
        "providers (e.g. Anthropic) that file content would be sent to.</p>"
        "<p><strong>Contact.</strong> Questions or takedown requests: open an "
        "issue at <a href='https://github.com/itsSabbir/proofmark-studio/issues'>"
        "github.com/itsSabbir/proofmark-studio</a>.</p>"
    )
    return _minimal_page("Privacy Policy", body, _content_metadata(
        "/privacy", "See where ProofMark Studio processes files, how browser preferences work and what site data is stored."
    ))


@app.get("/terms", response_class=HTMLResponse)
def terms() -> HTMLResponse:
    body = (
        "<p><strong>As-is service.</strong> ProofMark Studio is provided as-is, "
        "with no warranty of any kind, express or implied. The maintainers are "
        "not liable for any loss, damage, or corruption of files or data arising "
        "from use of this service.</p>"
        "<p><strong>Your content, your responsibility.</strong> You retain all "
        "rights to files you upload. You are responsible for ensuring you have "
        "the legal right to process those files, and for the lawfulness of the "
        "content itself. Do not upload content that infringes third-party rights, "
        "violates applicable law, or contains malware.</p>"
        "<p><strong>Acceptable use.</strong> No automated abuse, scraping, or "
        "denial-of-service. Reasonable per-request size and rate limits may be "
        "enforced at the network layer; sustained abuse may result in IP-level "
        "blocks.</p>"
        "<p><strong>Reliability.</strong> The service is best-effort. There is no "
        "uptime SLA. Tools may be paused, deprecated, or removed without notice.</p>"
        "<p><strong>Open source.</strong> The hub is open source under its "
        "repository license. Sibling apps may carry their own licenses.</p>"
    )
    return _minimal_page("Terms of Use", body, _content_metadata(
        "/terms", "Read the terms for using ProofMark Studio, including file permissions, acceptable use and service limits."
    ))


@app.exception_handler(StarletteHTTPException)
async def pretty_http_exception(request: Request, exc: StarletteHTTPException):
    """HTML routes get chrome-styled error pages; API/static stay JSON."""
    path = request.url.path
    if path.startswith("/api") or path.startswith("/static"):
        return JSONResponse({"detail": exc.detail}, status_code=exc.status_code)
    return HTMLResponse(
        content=_render_error_page(exc.status_code, exc.detail or ""),
        status_code=exc.status_code,
    )


def _render_error_page(status_code: int, detail: str) -> str:
    headline_map = {
        404: ("404", "Page not found",
              "That tool slug or path doesn't live in the hub. Jump back to the catalog to find what you need."),
        500: ("500", "Something went sideways",
              "An unexpected error hit the hub. Reload, or head back to the catalog while we look into it."),
    }
    code, headline, body_text = headline_map.get(
        status_code,
        (str(status_code), "Something went wrong", detail or "The hub couldn't complete that request."),
    )
    meta_desc = html.escape(f"{headline} \u2014 {APP_NAME}", quote=True)
    page_title = f"{code} \u00b7 {headline} \u2014 {APP_NAME}"
    return f"""<!doctype html>
<html lang="en">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width,initial-scale=1">
  <title>{page_title}</title>
  <meta name="description" content="{meta_desc}">
  <meta name="robots" content="noindex">
  <link rel="preconnect" href="https://fonts.googleapis.com">
  <link rel="preconnect" href="https://fonts.gstatic.com" crossorigin>
  <link href="https://fonts.googleapis.com/css2?family=Instrument+Serif:ital@0;1&family=Geist:wght@300;400;500;600;700&family=Geist+Mono:wght@400;500&display=swap" rel="stylesheet">
  <style>
    :root {{
      --bg: #0a0a0b; --bg-elev: #111113; --border: #1f1f24; --border-strong: #2a2a31;
      --text: #f1f1f3; --text-muted: #8a8a94; --text-dim: #5e5e68;
      --accent: #7cb0ff; --accent-ink: #0a0a0b;
      --font-sans: 'Geist', system-ui, sans-serif;
      --font-serif: 'Instrument Serif', serif;
      --font-mono: 'Geist Mono', ui-monospace, monospace;
    }}
    * {{ box-sizing: border-box; }}
    body {{ margin: 0; font-family: var(--font-sans); background: var(--bg); color: var(--text); min-height: 100vh; display: flex; flex-direction: column; -webkit-font-smoothing: antialiased; }}
    a {{ color: inherit; text-decoration: none; }}
    .topbar {{ display: flex; align-items: center; gap: 22px; padding: 16px 28px; border-bottom: 1px solid var(--border); }}
    .brand {{ display: flex; align-items: center; gap: 10px; font-weight: 600; letter-spacing: -0.01em; }}
    .brand .dot {{ width: 28px; height: 28px; border-radius: 7px; background: var(--accent); color: var(--accent-ink); display: grid; place-items: center; font-weight: 800; }}
    .brand .tag {{ color: var(--text-dim); font-family: var(--font-mono); font-size: 10.5px; letter-spacing: 0.08em; text-transform: uppercase; }}
    main {{ flex: 1; display: grid; place-items: center; padding: 40px 24px; }}
    .card {{ max-width: 520px; text-align: center; }}
    .code {{ font-family: var(--font-mono); font-size: 13px; color: var(--text-dim); letter-spacing: .2em; text-transform: uppercase; margin: 0 0 10px; }}
    h1 {{ font-family: var(--font-serif); font-weight: 400; font-size: clamp(44px, 7vw, 72px); line-height: 1; letter-spacing: -0.02em; margin: 0 0 16px; }}
    p {{ font-size: 15px; line-height: 1.6; color: var(--text-muted); margin: 0 0 28px; }}
    .row {{ display: flex; gap: 10px; justify-content: center; flex-wrap: wrap; }}
    .btn {{ display: inline-flex; align-items: center; padding: 11px 16px; border-radius: 11px; font-size: 13px; font-weight: 600; border: 1px solid transparent; }}
    .btn-primary {{ background: var(--accent); color: var(--accent-ink); }}
    .btn-ghost {{ background: var(--bg-elev); color: var(--text); border-color: var(--border-strong); }}
  </style>
</head>
<body>
  <header class="topbar">
    <a href="/" class="brand"><span class="dot">\u25C7</span><span>ProofMark<br><span class="tag">Studio \u00b7 Working hub</span></span></a>
  </header>
  <main>
    <div class="card">
      <p class="code">{code}</p>
      <h1>{headline}</h1>
      <p>{body_text}</p>
      <div class="row">
        <a class="btn btn-primary" href="/">Return to the hub</a>
        <a class="btn btn-ghost" href="/#tools">Browse tools</a>
      </div>
    </div>
  </main>
</body>
</html>"""


@app.get("/about", response_class=HTMLResponse)
def about_page() -> HTMLResponse:
    return _render_markdown_page(
        slug="about",
        title="About",
        description="About ProofMark Studio — a working hub for proofing, converting, signing, and transforming PDFs.",
    )


@app.get("/changelog", response_class=HTMLResponse)
def changelog_page() -> HTMLResponse:
    return _render_markdown_page(
        slug="changelog",
        title="Changelog",
        description="Release notes and tool-promotion history for ProofMark Studio.",
    )


def _render_markdown_page(slug: str, title: str, description: str) -> HTMLResponse:
    source = (DOCS_DIR / f"{slug}.md").read_text(encoding="utf-8")
    body_html = _md.render(source)
    title_full = f"{title} \u2014 {APP_NAME}"
    meta_desc = html.escape(description, quote=True)
    meta_title = html.escape(title_full, quote=True)
    page = f"""<!doctype html>
<html lang="en">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width,initial-scale=1">
  <title>{title_full}</title>
  {_content_metadata("/" + slug, description)}
  <meta property="og:title" content="{meta_title}">
  <meta property="og:description" content="{meta_desc}">
  <meta property="og:type" content="website">
  <meta property="og:site_name" content="{APP_NAME}">
  <meta property="og:image" content="/og/{slug}.png">
  <meta property="og:image:width" content="1200">
  <meta property="og:image:height" content="630">
  <meta name="twitter:card" content="summary_large_image">
  <meta name="twitter:image" content="/og/{slug}.png">
  <link rel="preconnect" href="https://fonts.googleapis.com">
  <link rel="preconnect" href="https://fonts.gstatic.com" crossorigin>
  <link href="https://fonts.googleapis.com/css2?family=Instrument+Serif:ital@0;1&family=Geist:wght@300;400;500;600;700&family=Geist+Mono:wght@400;500&display=swap" rel="stylesheet">
  <style>
    :root {{
      --bg: #0a0a0b; --bg-elev: #111113; --border: #1f1f24;
      --text: #f1f1f3; --text-muted: #8a8a94; --text-dim: #5e5e68;
      --accent: #7cb0ff; --accent-ink: #0a0a0b;
      --font-sans: 'Geist', system-ui, sans-serif;
      --font-serif: 'Instrument Serif', serif;
      --font-mono: 'Geist Mono', ui-monospace, monospace;
    }}
    * {{ box-sizing: border-box; }}
    body {{ margin: 0; font-family: var(--font-sans); background: var(--bg); color: var(--text); -webkit-font-smoothing: antialiased; }}
    a {{ color: var(--accent); text-decoration: none; }}
    a:hover {{ text-decoration: underline; }}
    .topbar {{ display: flex; align-items: center; gap: 22px; padding: 16px 28px; border-bottom: 1px solid var(--border); position: sticky; top: 0; background: color-mix(in oklab, var(--bg) 90%, transparent); backdrop-filter: blur(14px); z-index: 10; }}
    .brand {{ display: flex; align-items: center; gap: 10px; font-weight: 600; letter-spacing: -0.01em; }}
    .brand .dot {{ width: 28px; height: 28px; border-radius: 7px; background: var(--accent); color: var(--accent-ink); display: grid; place-items: center; font-weight: 800; }}
    .brand .tag {{ color: var(--text-dim); font-family: var(--font-mono); font-size: 10.5px; letter-spacing: 0.08em; text-transform: uppercase; }}
    .nav {{ margin-left: auto; display: flex; gap: 18px; font-size: 13px; color: var(--text-muted); }}
    .nav a {{ color: inherit; }}
    .nav a:hover {{ color: var(--text); text-decoration: none; }}
    main {{ max-width: 760px; margin: 0 auto; padding: 48px 32px 80px; line-height: 1.65; }}
    main h1 {{ font-family: var(--font-serif); font-weight: 400; font-size: clamp(40px, 5vw, 60px); line-height: 1.05; letter-spacing: -0.02em; margin: 0 0 24px; }}
    main h2 {{ font-family: var(--font-serif); font-weight: 400; font-size: 26px; margin: 40px 0 12px; letter-spacing: -0.01em; }}
    main h3 {{ font-size: 16px; margin: 28px 0 8px; font-weight: 600; }}
    main p {{ color: var(--text-muted); font-size: 15px; margin: 0 0 16px; }}
    main ul {{ color: var(--text-muted); font-size: 15px; padding-left: 20px; margin: 0 0 16px; }}
    main li {{ margin-bottom: 6px; }}
    main code {{ font-family: var(--font-mono); background: var(--bg-elev); padding: 2px 6px; border-radius: 4px; font-size: 13px; color: var(--text); }}
    footer {{ max-width: 760px; margin: 0 auto; padding: 24px 32px 40px; border-top: 1px solid var(--border); color: var(--text-muted); font-size: 12.5px; display: flex; gap: 18px; flex-wrap: wrap; }}
  </style>
</head>
<body>
  <header class="topbar">
    <a href="/" class="brand"><span class="dot">\u25C7</span><span>ProofMark<br><span class="tag">Studio \u00b7 Working hub</span></span></a>
    <nav class="nav">
      <a href="/">Studio</a>
      <a href="/#tools">Tools</a>
      <a href="/about">About</a>
      <a href="/changelog">Changelog</a>
    </nav>
  </header>
  <main>{body_html}</main>
  <footer>
    <span>ProofMark Studio</span>
    <span style="margin-left:auto">/{slug}</span>
    <a href="/privacy">Privacy</a>
    <a href="/terms">Terms</a>
  </footer>
</body>
</html>"""
    return HTMLResponse(content=page)


@app.get("/local-projects", response_class=HTMLResponse)
def local_projects_page() -> HTMLResponse:
    body = (
        "<p>Local project inventory \u2014 the apps composing ProofMark Studio on your machine.</p>"
        "<ul>"
        "<li><strong>ProofMark Studio</strong> \u2014 hub (:8020)</li>"
        "<li><a href='/go/proofmark-pdf'>ProofMark PDF</a> \u2014 merge/split/extract (:8010)</li>"
        "<li><a href='/go/text-inspection'>Text Inspection</a> \u2014 hidden chars, whitespace, typography (:8000)</li>"
        "</ul>"
    )
    page = _minimal_page("Local project inventory", body)
    page.headers["X-Robots-Tag"] = "noindex"
    return page


# HEAD support so Twitter/Facebook/LinkedIn validators that ping
# the og:image URL with a HEAD don't get a 405 before fetching the body.
@app.api_route("/og/{slug}.png", methods=["GET", "HEAD"], response_class=Response)
def og_card(slug: str) -> Response:
    """Render a 1200x630 OpenGraph card for a tool slug.

    Slugs that don't exist fall back to the brand-level card so social
    sharing of `/about`, `/changelog`, and the root URL stays branded.
    Cached via in-process LRU keyed on visible content.
    """
    entry = _registry.TOOLS.get(slug)
    if entry is None:
        # Brand-level fallback for /og/proofmark-studio.png et al.
        title = "ProofMark Studio"
        desc = "Edit PDF text, combine files, convert pages and find hidden characters in pasted text."
        status = "live"
        group_label = "PDF and text tools"
        tone = "#7cb0ff"
    else:
        title = str(entry["title"])
        desc = str(entry["desc"])
        status = "live" if _flags.is_enabled(slug) and entry["status"] == "live" else str(entry["status"])
        group_meta = _registry.GROUPS.get(str(entry["group"]), {"label": str(entry["group"]), "tone": "#7cb0ff"})
        group_label = str(group_meta["label"])
        tone = str(group_meta["tone"])

    png = _og.render_cached(slug, title, desc, status, group_label, tone)
    headers = {"Cache-Control": "public, max-age=3600, s-maxage=86400"}
    return Response(content=png, media_type="image/png", headers=headers)


@app.get("/robots.txt", response_class=Response)
def robots() -> Response:
    origin = discovery.public_origin()
    body = f"User-agent: *\nAllow: /\nAllow: /api/tools$\nDisallow: /api/\nSitemap: {origin}/sitemap.xml\n"
    return Response(content=body, media_type="text/plain")


CONTENT_PAGES = ("/", "/about", "/changelog", "/privacy", "/terms")


@app.get("/sitemap.xml", response_class=Response)
def sitemap() -> Response:
    """Publish only final, enabled URLs. Roadmap previews are never search results."""
    origin = discovery.public_origin()
    tool_paths = {
        str(entry["public_path"])
        for slug, entry in _registry.TOOLS.items()
        if entry["status"] == "live" and entry["public_path"] and _flags.is_enabled(slug)
    }
    tags = "".join(
        f"<url><loc>{html.escape(origin + path)}</loc></url>"
        for path in (*CONTENT_PAGES, *sorted(tool_paths))
    )
    body = (
        "<?xml version='1.0' encoding='UTF-8'?>"
        "<urlset xmlns='http://www.sitemaps.org/schemas/sitemap/0.9'>" + tags + "</urlset>"
    )
    return Response(content=body, media_type="application/xml", headers={"Cache-Control": "no-cache"})


# ─── Port selection + launcher (preserved from pre-React hub) ─────────────
def _port_in_use(host: str, port: int) -> bool:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.settimeout(0.2)
        return sock.connect_ex((host, port)) == 0


def _find_port(host: str, requested: int) -> int:
    seen: set[int] = set()
    for port in (requested, *KNOWN_PORTS):
        if port in seen:
            continue
        seen.add(port)
        if not _port_in_use(host, port):
            return port
    for port in range(requested, requested + 25):
        if port in seen:
            continue
        if not _port_in_use(host, port):
            return port
    raise RuntimeError(f"Could not find an open port starting at {requested}.")


def _listening_pid(port: int) -> Optional[int]:
    if os.name != "nt":
        return None
    cmd = [
        "powershell", "-NoProfile", "-Command",
        f"(Get-NetTCPConnection -LocalPort {port} -State Listen -ErrorAction SilentlyContinue | "
        f"Select-Object -First 1 -ExpandProperty OwningProcess) 2>$null",
    ]
    try:
        result = subprocess.run(cmd, capture_output=True, text=True, check=False)
        raw = result.stdout.strip()
        return int(raw) if raw.isdigit() else None
    except Exception:
        return None


def _kill_port(port: int) -> bool:
    pid = _listening_pid(port)
    if not pid:
        return False
    try:
        subprocess.run(["taskkill", "/PID", str(pid), "/T", "/F"], check=False, capture_output=True)
        return True
    except Exception:
        return False


def _schedule_browser(url: str) -> None:
    Timer(0.8, lambda: webbrowser.open(url)).start()


def main() -> int:
    parser = argparse.ArgumentParser(description=f"Run the {APP_NAME} hub.")
    parser.add_argument("--host", default=DEFAULT_HOST)
    parser.add_argument("--port", type=int, default=DEFAULT_PORT)
    parser.add_argument("--kill-port", action="store_true",
                        help="Stop anything listening on the requested port before starting.")
    parser.add_argument("--open-browser", action="store_true",
                        help="Open the hub in your browser after startup.")
    args = parser.parse_args()

    if args.kill_port and _port_in_use(args.host, args.port):
        _kill_port(args.port)
    selected = _find_port(args.host, args.port)
    if selected != args.port:
        print(f"Port {args.port} busy. Starting on {selected} instead.")
    url = f"http://{args.host}:{selected}"
    if args.open_browser:
        _schedule_browser(url)
    print(f"{APP_NAME} running at {url}")
    uvicorn.run("web_app:app", host=args.host, port=selected, reload=False)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

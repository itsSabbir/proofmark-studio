"""Search metadata and the server-rendered live tool directory."""
from __future__ import annotations

from dataclasses import dataclass
from html import escape
import json
import logging
import os
import re
from typing import Mapping
from urllib.parse import quote, urlsplit

from proofmark_studio import feature_flags, tool_registry


DEFAULT_PUBLIC_ORIGIN = "https://proofmarkstudio.com"
_HOSTNAME = re.compile(
    r"(?=.{1,253}$)[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?"
    r"(?:\.[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?)*"
)


@dataclass(frozen=True)
class _PageMetadata:
    title: str
    description: str
    path: str
    image_path: str


_HOME = _PageMetadata(
    title="PDF and Text Tools | ProofMark Studio",
    description="Organize and edit PDFs, convert files, and review text with ProofMark Studio.",
    path="/",
    image_path="/og/proofmark-studio.png",
)
_EDITOR = _PageMetadata(
    title="Edit PDF Text | ProofMark Studio",
    description="Change, add, or remove PDF text in your browser and download an edited copy.",
    path="/edit-pdf",
    image_path="/og/edit-pdf.png",
)


def public_origin() -> str:
    """Return the configured HTTPS origin, independent of the request host."""
    raw = os.environ.get("PROOFMARK_PUBLIC_ORIGIN", "").strip()
    if not raw:
        return DEFAULT_PUBLIC_ORIGIN
    try:
        parsed = urlsplit(raw)
        host = parsed.hostname or ""
        port = parsed.port
    except ValueError:
        logging.warning("[discover] Invalid public origin; using default")
        return DEFAULT_PUBLIC_ORIGIN

    authority = f"{host}:{port}" if port is not None else host
    if (
        parsed.scheme != "https"
        or not _HOSTNAME.fullmatch(host)
        or parsed.netloc.lower() != authority
        or parsed.path not in ("", "/")
        or parsed.query
        or parsed.fragment
        or port == 0
        or any(ord(char) < 33 or ord(char) == 127 for char in raw)
    ):
        logging.warning("[discover] Invalid public origin; using default")
        return DEFAULT_PUBLIC_ORIGIN
    return f"https://{authority}"


def _page_head(page: _PageMetadata, origin: str) -> str:
    title = escape(page.title, quote=True)
    description = escape(page.description, quote=True)
    url = escape(origin + page.path, quote=True)
    image = escape(origin + page.image_path, quote=True)
    return "\n".join((
        f"<title>{title}</title>",
        f'<meta name="description" content="{description}">',
        f'<link rel="canonical" href="{url}">',
        '<meta property="og:type" content="website">',
        '<meta property="og:site_name" content="ProofMark Studio">',
        f'<meta property="og:title" content="{title}">',
        f'<meta property="og:description" content="{description}">',
        f'<meta property="og:url" content="{url}">',
        f'<meta property="og:image" content="{image}">',
        '<meta property="og:image:width" content="1200">',
        '<meta property="og:image:height" content="630">',
        '<meta name="twitter:card" content="summary_large_image">',
        f'<meta name="twitter:title" content="{title}">',
        f'<meta name="twitter:description" content="{description}">',
        f'<meta name="twitter:image" content="{image}">',
    ))


def _structured_data(origin: str) -> str:
    url = origin + "/"
    payload = {
        "@context": "https://schema.org",
        "@graph": [
            {
                "@type": "WebSite",
                "@id": url + "#website",
                "name": "ProofMark Studio",
                "url": url,
                "description": _HOME.description,
            },
            {
                "@type": "WebApplication",
                "@id": url + "#application",
                "name": "ProofMark Studio",
                "url": url,
                "description": _HOME.description,
                "applicationCategory": "UtilitiesApplication",
            },
        ],
    }
    # JSON is script content, so a literal closing script tag must stay encoded.
    data = json.dumps(payload).replace("<", "\\u003c").replace(">", "\\u003e").replace("&", "\\u0026")
    return f'<script type="application/ld+json">{data}</script>'


def _directory_item(slug: str, entry: Mapping[str, object]) -> str:
    href = escape("/tool/" + quote(slug, safe=""), quote=True)
    title = escape(str(entry["title"]))
    description = escape(str(entry["desc"]))
    return (
        '<li class="discovery-item">'
        f'<a class="discovery-link" href="{href}">{title}</a>'
        f'<p class="discovery-description">{description}</p>'
        '</li>'
    )


def _directory() -> str:
    sections = []
    tool_count = 0
    for group_name, group in tool_registry.GROUPS.items():
        items = [
            _directory_item(slug, entry)
            for slug, entry in tool_registry.TOOLS.items()
            if entry["group"] == group_name
            and entry["status"] == "live"
            and entry["url"]
            and feature_flags.is_displayed(slug, entry)
        ]
        if not items:
            continue
        tool_count += len(items)
        group_id = escape("discovery-group-" + group_name, quote=True)
        label = escape(group["label"])
        sections.append(
            f'<section class="discovery-group" aria-labelledby="{group_id}">'
            f'<h2 id="{group_id}">{label}</h2>'
            f'<ul class="discovery-list">{"".join(items)}</ul>'
            '</section>'
        )
    logging.info(
        "[discover] Prepared live tool directory",
        extra={"group_count": len(sections), "tool_count": tool_count},
    )
    groups = (
        f'<div class="discovery-groups">{"".join(sections)}</div>'
        if sections else '<p class="discovery-empty">No tools are currently available.</p>'
    )
    sample = (
        '<a href="/edit-pdf?sample=1">Try the editor with a sample PDF</a>'
        if feature_flags.is_enabled("edit-pdf") else ""
    )
    return (
        '<section class="discovery" aria-label="Available tools">'
        '<div class="discovery-intro">'
        '<p class="discovery-kicker">ProofMark Studio</p>'
        '<h1>PDF and text tools</h1>'
        '<p>Choose a tool to organize PDFs, edit text, or review documents. '
        'Some tools require JavaScript.</p>'
        '<!--donation-link-->'
        '</div>'
        f'{sample}{groups}'
        '</section>'
    )


def render_home(template: str) -> str:
    """Fill the home shell with search metadata and the live tool directory."""
    origin = public_origin()
    head = _page_head(_HOME, origin) + "\n" + _structured_data(origin)
    return template.replace("<!--studio-head-->", head).replace(
        "<!--studio-directory-->", _directory()
    )


def editor_head() -> str:
    """Return metadata for the editor's direct, canonical route."""
    return _page_head(_EDITOR, public_origin())
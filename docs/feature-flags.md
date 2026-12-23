# Feature flags

Every tool in the 49-tool catalog is gated by a per-tool env var. Flipping
`TOOL_<SLUG>_ENABLED=false` (or `0` / `off` / `no` / `disabled`) demotes the
tile to `"planned"` at request time — no redeploy, no code change.

A separate global switch, **`PROOFMARK_SHOW_ALL_TILES`**, chooses whether
non-live tiles (beta / planned) appear in the user-facing catalog at all.
See [Catalog display mode](#catalog-display-mode) below.

## Behavior

- **Default is ON** (opt-out). Missing env var → enabled.
- **Off values** (case-insensitive, trimmed): `false`, `0`, `off`, `no`, `disabled`.
- Anything else — including empty string and `"true"` — is ON.
- The hub's `/api/tools` merges this into the registry each request; the React
  catalog downgrades the tile's status and shows a "paused" badge.

## Pausing donations

The three deployments read `TOOL_DONATIONS_ENABLED` independently. To pause all
new checkout sessions, set it to `false` on Text Inspector first and redeploy.
That service handles all three Studio checkout paths, including the PDF alias.
Then disable it and redeploy PDF and Studio to hide their links and prevent
standalone PDF checkout. These switches do not revoke existing Stripe sessions.
The document tools stay available.

Verify the pause with a valid amount against a local stub. On the site, check
that Donate is hidden and `/donate` returns 503. To resume, restore the service
first, then Studio and PDF. The Studio link requires the same-origin `/text`
proxy (`PROOFMARK_TEXT_BASE` empty). A local hub using separate ports omits it.

## Env var name from slug

`<slug>` → `TOOL_<slug.replace('-','_').upper()>_ENABLED`.

Examples:

| Slug | Env var |
|---|---|
| `merge-pdf` | `TOOL_MERGE_PDF_ENABLED` |
| `split-pdf` | `TOOL_SPLIT_PDF_ENABLED` |
| `extract-pdf-pages` | `TOOL_EXTRACT_PDF_PAGES_ENABLED` |
| `pdf-to-markdown` | `TOOL_PDF_TO_MARKDOWN_ENABLED` |
| `text-inspection` | `TOOL_TEXT_INSPECTION_ENABLED` |

## Full slug index (49 tools)

### Organize
- `merge-pdf` → `TOOL_MERGE_PDF_ENABLED`
- `split-pdf` → `TOOL_SPLIT_PDF_ENABLED`
- `extract-pdf-pages` → `TOOL_EXTRACT_PDF_PAGES_ENABLED`
- `organize-pdf` → `TOOL_ORGANIZE_PDF_ENABLED`
- `compress-pdf` → `TOOL_COMPRESS_PDF_ENABLED`
- `rotate-pdf` → `TOOL_ROTATE_PDF_ENABLED`
- `delete-pdf-pages` → `TOOL_DELETE_PDF_PAGES_ENABLED`

### Convert from PDF
- `pdf-to-word` → `TOOL_PDF_TO_WORD_ENABLED`
- `pdf-to-excel` → `TOOL_PDF_TO_EXCEL_ENABLED`
- `pdf-to-ppt` → `TOOL_PDF_TO_PPT_ENABLED`
- `pdf-to-jpg` → `TOOL_PDF_TO_JPG_ENABLED`
- `pdf-to-png` → `TOOL_PDF_TO_PNG_ENABLED`
- `pdf-to-text` → `TOOL_PDF_TO_TEXT_ENABLED`
- `pdf-to-markdown` → `TOOL_PDF_TO_MARKDOWN_ENABLED`
- `pdf-to-html` → `TOOL_PDF_TO_HTML_ENABLED`

### Convert to PDF
- `word-to-pdf` → `TOOL_WORD_TO_PDF_ENABLED`
- `excel-to-pdf` → `TOOL_EXCEL_TO_PDF_ENABLED`
- `ppt-to-pdf` → `TOOL_PPT_TO_PDF_ENABLED`
- `jpg-to-pdf` → `TOOL_JPG_TO_PDF_ENABLED`
- `html-to-pdf` → `TOOL_HTML_TO_PDF_ENABLED`
- `markdown-to-pdf` → `TOOL_MARKDOWN_TO_PDF_ENABLED`
- `pdf-ocr` → `TOOL_PDF_OCR_ENABLED`

### View & Edit
- `edit-pdf` → `TOOL_EDIT_PDF_ENABLED`. When disabled, the direct `/edit-pdf` page returns 404. An already open editor can still finish local edits.
- `pdf-annotator` → `TOOL_PDF_ANNOTATOR_ENABLED`
- `pdf-reader` → `TOOL_PDF_READER_ENABLED`
- `number-pages` → `TOOL_NUMBER_PAGES_ENABLED`
- `crop-pdf` → `TOOL_CROP_PDF_ENABLED`
- `redact-pdf` → `TOOL_REDACT_PDF_ENABLED`
- `watermark-pdf` → `TOOL_WATERMARK_PDF_ENABLED`
- `pdf-form-filler` → `TOOL_PDF_FORM_FILLER_ENABLED`

### Sign & Secure
- `sign-pdf` → `TOOL_SIGN_PDF_ENABLED`
- `request-signatures` → `TOOL_REQUEST_SIGNATURES_ENABLED`
- `unlock-pdf` → `TOOL_UNLOCK_PDF_ENABLED`
- `protect-pdf` → `TOOL_PROTECT_PDF_ENABLED`
- `flatten-pdf` → `TOOL_FLATTEN_PDF_ENABLED`

### Proofing
- `text-inspection` → `TOOL_TEXT_INSPECTION_ENABLED`
- `inspect-hidden` → `TOOL_INSPECT_HIDDEN_ENABLED`
- `normalize-whitespace` → `TOOL_NORMALIZE_WHITESPACE_ENABLED`
- `review-typography` → `TOOL_REVIEW_TYPOGRAPHY_ENABLED`
- `export-cleanup-report` → `TOOL_EXPORT_CLEANUP_REPORT_ENABLED`

### AI
- `ai-pdf-assistant` → `TOOL_AI_PDF_ASSISTANT_ENABLED`
- `chat-with-pdf` → `TOOL_CHAT_WITH_PDF_ENABLED`
- `ai-pdf-summarizer` → `TOOL_AI_PDF_SUMMARIZER_ENABLED`
- `translate-pdf` → `TOOL_TRANSLATE_PDF_ENABLED`

### Workflow
- `project-intake` → `TOOL_PROJECT_INTAKE_ENABLED`
- `review-queue` → `TOOL_REVIEW_QUEUE_ENABLED`
- `delivery-center` → `TOOL_DELIVERY_CENTER_ENABLED`
- `standards-library` → `TOOL_STANDARDS_LIBRARY_ENABLED`
- `publishing-hub` → `TOOL_PUBLISHING_HUB_ENABLED`

## Rollback flow

The Studio, PDF and Text Inspector deployments have separate environments.
To pause a public tool, set its flag to `false` in both the Studio project
and the service that serves its page, then redeploy both. For example,
set `TOOL_INSPECT_HIDDEN_ENABLED=false` in Text Inspector and Studio.

| Public URL | Set the same flag in |
|---|---|
| `/pdf/<slug>` | PDF and Studio |
| `/text` and the four `/text?focus=...` views | Text Inspector and Studio |
| `/edit-pdf` | Studio only |

Check the direct PDF or text URL for a pause notice and `noindex`.
Check that related tools and the Studio sitemap no longer list it. Studio
keeps a paused notice at the old `/tool/<slug>` link. The editor's direct
URL returns 404 while paused. Restore the flag in both projects and redeploy
to resume. These page switches do not disable underlying processing APIs.

---

## Catalog display mode

The catalog defaults to **live-only**: users see only tools that work
end-to-end. Beta and planned tiles stay in the registry (for the roadmap)
but are hidden from every public surface.

### Env var

| Name | Values | Default | Effect |
|---|---|---|---|
| `PROOFMARK_SHOW_ALL_TILES` | `true` / `1` / `on` / `yes` / `enabled` | _(unset / false)_ | When truthy, beta + planned tiles return to the catalog, palette, and `/tool/{slug}` router. |

### Behaviour matrix

| Mode | Catalog UI | `/sitemap.xml` | `/tool/{beta-or-planned-slug}` | `/tool/{live-slug}` |
|---|---|---|---|---|
| Live-only (default) | Only live+enabled tiles render. Counts, group chips, popular strip, pinned, workflow views all filter. | Enabled live tools only. | `404` | Redirects to sibling app. |
| Roadmap (`PROOFMARK_SHOW_ALL_TILES=true`) | Every tile renders with its status pill. | Enabled live tools only. | Renders the stub with `Return to the hub` + parent-app button. | Redirects to sibling app. |

### Interaction with per-tool flags

Per-tool `TOOL_<SLUG>_ENABLED=false` still demotes a live tile to `paused`.
In live-only mode, a paused tile is **hidden** from the catalog but the
`/tool/{slug}` URL keeps rendering the paused stub so bookmarked links
explain *why* the tool is temporarily down — users don't hit a 404.

### API contract

`GET /api/tools` now returns:

```json
{
  "tools": { "<slug>": { "status": "...", "display": true|false, ... } },
  "counts":         { "total": 49, "live": 36, "beta": 8, "planned": 5 },
  "display_counts": { "total": 36, "live": 36, "beta": 0, "planned": 0 }
}
```

`counts` is the raw registry view — unchanged since Phase 10.5.
`display_counts` is what the user actually sees. The SPA keys off
`tools[slug].display` to decide render visibility.

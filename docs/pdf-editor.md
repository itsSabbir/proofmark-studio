# Edit PDF text

Open **View & Edit** in ProofMark Studio and choose **Edit PDF**. The same editor is available at `/tool/edit-pdf`. The hub can serve it without either sibling app.

1. Choose or drop one unsigned, unlocked PDF up to 25 MB.
2. Select a line on the page or search the **Page text** list. The editor groups compatible letters into lines. For separate, untagged pieces, turn on **Select multiple**, choose the pieces in reading order, then choose **Edit together**.
3. Edit the text and its appearance. **Wrap** breaks at spaces. **Shrink to fit** reduces the font size to fit the given width. The size and positions use PDF points. The X and Y fields locate the start of the first baseline relative to the visible page's top left. Clicking the page during an edit moves that start point.
4. Choose **Preview** to inspect the saved page. **Apply** keeps the change. **Cancel** discards the draft. **Delete** removes the selected text and can be undone.
5. Move between pages and edit as needed. **Download PDF** saves an edited copy. Check it before discarding the original. Closing the tab ends the editing session.

The page text list provides keyboard access to every selectable text item. Use Tab and Enter to choose an item. Ctrl or Command + Enter applies a draft. Escape cancels it. Ctrl or Command + S validates and applies an open draft, then downloads the edited copy. Outside text fields, Ctrl or Command + Z undoes an applied edit and adding Shift redoes it.

## Limits

- The editor changes individual PDF text objects. Other paragraphs do not move to accommodate longer text. Check the preview for overlaps.
- Scans, outlined lettering, nonstandard encodings, invisible OCR text, nested form artwork and some text effects may have no editable text. **Add text** can put new words on a page. Changing words in an image requires another source or OCR.
- Some PDFs only include the original letters used in each font. If the original font drops characters, the editor tries Geist or Geist Bold where the document structure allows it. Preview shows any substitution. Complex script shaping, symbol fonts and emoji have limited support.
- This is not secure redaction. Previous data may remain in the file. Use **Redact PDF** to remove sensitive content.
- Tagged text supports one line at a time. A simple, unique marked-content ID stays attached when changing fonts or clearing the line. Shared or complex tags restrict font changes and deletion. Text with alternate wording or clipping may be unavailable.
- Limits apply to page complexity, individual edits (5,000 characters and 100 lines) and the size of the edited copy (25 MB). Undo stores up to 20 changes within an 80 MB history budget.

## Runtime

```text
Original bytes → temporary PDFium document → modified page → save a copy
                                                           ↓
Current revision ← apply ← preview ← check text and page geometry after reopening
```

The browser fetches the [PDFium JavaScript bindings and WebAssembly](https://www.npmjs.com/package/@embedpdf/pdfium/v/2.15.1) from jsDelivr with SHA-384 integrity checks. It fetches replacement fonts from the hub. These requests use fixed paths. PDF bytes, filenames and edited text stay in memory on the device. A first load needs access to the engine host.

Only the editor worker's response allows WebAssembly compilation and imports from a locally created blob. The hub's other routes keep their existing content security policy. When upgrading the engine, check the published files, both hashes in `static/editor/engine.js`, the worker policy in `hub_app.py` and the corresponding tests together.

The worker modifies a temporary document, regenerates the page content, saves the result and reopens it. It compares the edited page's dimensions, page count and readable text against the expected result before returning the new bytes. A failed operation leaves the prior revision available. This check does not guarantee visual fidelity.

## Verification before release

The regular pytest suite covers the route, feature flag, worker policy and theme contrast. The browser tests in `tests/test_editor_browser.py` require the `dev` and `editor-tests` extras, Chromium and `PROOFMARK_EDITOR_BROWSER=1`. Set `PROOFMARK_BROWSER_CHANNEL=chrome` to use an existing Chrome installation. They use synthetic PDFs and read downloads with a second parser. Only engine assets need network access. For offline checks, point `PROOFMARK_EDITOR_ASSETS` at a directory with the pinned `index.browser.js` and `pdfium.wasm`. Browser integrity checks still apply.

Check three representative documents before promotion, including a multi-page file with embedded fonts, a rotated or cropped page and a scan. Verify the downloaded text, image placement, page count, undo, keyboard access and mobile layout. Disable new editor visits with `TOOL_EDIT_PDF_ENABLED=false` if needed.

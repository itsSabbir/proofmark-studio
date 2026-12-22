import {allocated, requireValue} from './engine.js';
import {groupLines, simpleTag} from './lines.js';

const TEXT = 1;
const FORM = 5;
const MAX_OBJECTS = 30_000;
const MAX_RUNS = 3000;
const MAX_CHARS = 120_000;
const GRID = 100_000;
const GEOMETRY_ERROR = 'This page has an unsupported size or layout.';

// PDFium maps the crop box and the page's intrinsic rotation. Use its transform
// both ways so the cursor, baseline and saved content share one coordinate system.
export function pageSpace({api, page}) {
  const width = api.FPDF_GetPageWidthF(page);
  const height = api.FPDF_GetPageHeightF(page);
  requireValue([width, height].every(n => Number.isFinite(n) && n >= 1 && n <= 100_000),
    GEOMETRY_ERROR);
  function toScreen(x, y) {
    return allocated(api, 8, p => {
      requireValue(api.FPDF_PageToDevice(page, 0, 0, GRID, GRID, 0, x, y, p, p + 4),
        GEOMETRY_ERROR);
      const [u, v] = new Int32Array(api.pdfium.HEAPU8.buffer, p, 2);
      return [u * width / GRID, v * height / GRID];
    });
  }
  function toPage(x, y) {
    return allocated(api, 16, p => {
      const u = Math.round(x * GRID / width);
      const v = Math.round(y * GRID / height);
      requireValue(api.FPDF_DeviceToPage(page, 0, 0, GRID, GRID, 0, u, v, p, p + 8),
        GEOMETRY_ERROR);
      return Array.from(new Float64Array(api.pdfium.HEAPU8.buffer, p, 2));
    });
  }
  return {width, height, toScreen, toPage};
}

export function bounds(api, object, space) {
  return allocated(api, 16, p => {
    requireValue(api.FPDFPageObj_GetBounds(object, p, p + 4, p + 8, p + 12), GEOMETRY_ERROR);
    const [left, bottom, right, top] = new Float32Array(api.pdfium.HEAPU8.buffer, p, 4);
    const [x1, y1] = space.toScreen(left, bottom);
    const [x2, y2] = space.toScreen(right, top);
    return {
      left: Math.min(x1, x2), top: Math.min(y1, y2),
      width: Math.abs(x2 - x1), height: Math.abs(y2 - y1),
    };
  });
}

function fontName(api, object) {
  const font = api.FPDFTextObj_GetFont(object);
  const length = api.FPDFFont_GetBaseFontName(font, 0, 0);
  if (!length || length > 1024) return 'Original';
  return allocated(api, length, p => {
    api.FPDFFont_GetBaseFontName(font, p, length);
    return new TextDecoder().decode(api.pdfium.HEAPU8.subarray(p, p + length - 1))
      .replace(/^[A-Z]{6}\+/, '') || 'Original';
  });
}

function readStyle(api, object, space) {
  return allocated(api, 24, p => {
    if (!api.FPDFPageObj_GetMatrix(object, p)) return null;
    const [a, b, c, d, e, f] = new Float32Array(api.pdfium.HEAPU8.buffer, p, 6);
    const scale = Math.hypot(c, d);
    if (!api.FPDFTextObj_GetFontSize(object, p)) return null;
    const nativeSize = new Float32Array(api.pdfium.HEAPU8.buffer, p, 1)[0];
    const size = nativeSize * scale;
    if (!(size > 0) || ![a, b, c, d, e, f, size].every(Number.isFinite)) return null;
    if (!api.FPDFPageObj_GetFillColor(object, p, p + 4, p + 8, p + 12)) return null;
    const [r, g, blue, alpha] = new Uint32Array(api.pdfium.HEAPU8.buffer, p, 4);
    if (!alpha) return null;
    const color = '#' + [r, g, blue].map(n => n.toString(16).padStart(2, '0')).join('');
    const [x, y] = space.toScreen(e, f);
    return {size, nativeSize, color, alpha, x, y, matrix: [a, b, c, d].map(n => n / scale)};
  });
}

function readText(api, object, textPage) {
  const length = api.FPDFTextObj_GetText(object, textPage, 0, 0);
  if (length <= 2) return '';
  requireValue(length <= MAX_CHARS * 2 + 2, 'A text block on this page is too large to edit.');
  return allocated(api, length, p => {
    requireValue(api.FPDFTextObj_GetText(object, textPage, p, length) === length,
      'Could not read the text on this page.');
    return new TextDecoder('utf-16le').decode(api.pdfium.HEAPU8.subarray(p, p + length - 2));
  });
}

function readRun(ctx, item, space) {
  const {api} = ctx;
  const {object, id, textPage, tagId} = item;
  // Invisible OCR layers and clipping text can look editable while changing unrelated artwork.
  if (api.FPDFTextObj_GetTextRenderMode(object) !== 0) return null;
  const clip = api.FPDFPageObj_GetClipPath(object);
  if (api.FPDFClipPath_CountPaths(clip) >= 0) return null;
  const marks = api.FPDFPageObj_CountMarks(object);
  for (let i = 0; i < marks; i++) {
    const mark = api.FPDFPageObj_GetMark(object, i);
    // Changing visible glyphs alone would leave stale screen-reader content.
    if (api.FPDFPageObjMark_GetParamValueType(mark, 'ActualText') ||
        api.FPDFPageObjMark_GetParamValueType(mark, 'Alt')) return null;
  }
  const text = readText(api, object, textPage);
  if (!text || /[\u0000\ufffd]/.test(text)) return null;
  const style = readStyle(api, object, space);
  if (!style) return null;
  const box = bounds(api, object, space);
  if (box.left + box.width <= 0 || box.top + box.height <= 0 ||
      box.left >= space.width || box.top >= space.height) return null;
  const tagName = marks === 1 ? simpleTag(api, object, tagId) : null;
  return {id, text, box, marks, tagId, tagName, name: fontName(api, object), ...style};
}

export function inspect(ctx, space) {
  const {api, page, count, index} = ctx;
  const total = api.FPDFPage_CountObjects(page);
  const complex = 'This page is too complex to edit safely. Try a simpler PDF.';
  requireValue(total >= 0 && total <= MAX_OBJECTS, complex);
  const textPage = requireValue(api.FPDFText_LoadPage(page), 'Cannot read this page’s text.');
  try {
    requireValue(api.FPDFText_CountChars(textPage) <= MAX_CHARS, complex);
    const runs = [];
    const tagRefs = new Map();
    let partial = false;
    for (let id = 0; id < total; id++) {
      const object = api.FPDFPage_GetObject(page, id);
      const kind = api.FPDFPageObj_GetType(object);
      if (kind === FORM) partial = true;
      // A marked span can also contain artwork or text excluded from editing.
      const tagId = api.FPDFPageObj_GetMarkedContentID(object);
      if (tagId >= 0) tagRefs.set(tagId, (tagRefs.get(tagId) ?? 0) + 1);
      if (kind !== TEXT) continue;
      const run = readRun(ctx, {object, id, textPage, tagId}, space);
      if (run) runs.push(run);
      else partial = true;
    }
    const lines = groupLines(runs, tagRefs);
    requireValue(lines.length <= MAX_RUNS, complex);
    return {count, index, width: space.width, height: space.height, runs: lines, partial, tagRefs};
  } finally {
    api.FPDFText_ClosePage(textPage);
  }
}

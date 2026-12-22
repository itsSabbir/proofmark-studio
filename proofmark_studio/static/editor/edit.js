import {allocated, EditorError, requireValue, serialize} from './engine.js';
import {bounds, inspect, pageSpace} from './page.js';
import {copyTag} from './lines.js';

const FACES = new Map([
  ['regular', 'Geist-Regular'], ['bold', 'Geist-Bold'],
  ['mono', 'GeistMono-Regular'], ['serif', 'InstrumentSerif-Regular'],
]);
const TRUE_TYPE = 2;
const LEADING = 1.22;
const MAX_LINES = 100;
const FONT_ERROR = 'The font could not reproduce this text. Try Geist or another font.';
const PAGE_ERROR = 'The change extends beyond the page. Move the text, wrap it or reduce its size.';
const WRITE_ERROR = 'Could not update this text. The previous version is unchanged.';

export class TextLoss extends EditorError {}

export async function fontData(edit) {
  if (!edit || edit.remove || edit.font === 'original') return null;
  requireValue(FACES.has(edit.font), 'Choose a font from the list.');
  const response = await fetch('/static/fonts/' + FACES.get(edit.font) + '.ttf');
  requireValue(response.ok, 'Could not load the selected font. Check your connection.');
  return new Uint8Array(await response.arrayBuffer());
}

function validate(edit, page) {
  requireValue(Array.isArray(edit.ids) && new Set(edit.ids).size === edit.ids.length,
    'Select the text again.');
  const lookup = new Map(page.runs.map(run => [run.id, run]));
  const selected = edit.ids.map(id => requireValue(lookup.get(id), 'Select the text again.'));
  if (edit.remove) {
    requireValue(selected.length, 'Select text to delete.');
    requireValue(!selected.some(run => run.marks) ||
      (selected.length === 1 && selected[0].tagName && !selected[0].sharedTag),
      'This line shares its document structure with other content and cannot be deleted.');
    return selected;
  }
  if (selected.some(run => run.marks)) {
    requireValue(selected.length === 1 &&
      edit.layout !== 'wrap' && typeof edit.value === 'string' && !edit.value.includes('\n'),
      'Keep tagged text on one line.');
    requireValue(edit.font === 'original' || (selected[0].tagName && !selected[0].sharedTag),
      'This tag requires its original font. Try characters already used in this PDF.');
  }
  requireValue(typeof edit.value === 'string' && edit.value.trim() && edit.value.length <= 5000,
    'Enter up to 5,000 characters. Use Delete to remove text.');
  requireValue(!/[\u0000-\u0009\u000b-\u001f\ud800-\udfff]/.test(edit.value),
    'Remove control characters or unsupported symbols from the text.');
  requireValue(edit.font === 'original' ? selected.length : FACES.has(edit.font), FONT_ERROR);
  requireValue([edit.size, edit.x, edit.y].every(Number.isFinite) && edit.size >= 1 &&
    edit.size <= 512 && /^#[0-9a-f]{6}$/i.test(edit.color), 'Check the type size, position and color.');
  requireValue(edit.x >= 0 && edit.x <= page.width && edit.y >= 0 && edit.y <= page.height,
    PAGE_ERROR);
  requireValue(['natural', 'wrap', 'fit'].includes(edit.layout), 'Choose a text layout.');
  requireValue(edit.layout === 'natural' || (Number.isFinite(edit.width) &&
    edit.width >= 1 && edit.width <= Math.max(page.width, page.height)), 'Check the line width.');
  return selected;
}

function withFont(ctx, change, use) {
  const {api, doc, page} = ctx;
  if (!change.fontBytes) {
    const original = api.FPDFPage_GetObject(page, change.selected[0].id);
    return use(requireValue(api.FPDFTextObj_GetFont(original), FONT_ERROR));
  }
  const bytes = change.fontBytes;
  const font = allocated(api, bytes.length, p => {
    api.pdfium.HEAPU8.set(bytes, p);
    return requireValue(api.FPDFText_LoadFont(doc, p, bytes.length, TRUE_TYPE, true), FONT_ERROR);
  });
  try {
    return use(font);
  } finally {
    api.FPDFFont_Close(font);
  }
}

function setString(api, object, value) {
  allocated(api, (value.length + 1) * 2, p => {
    const units = new Uint16Array(api.pdfium.HEAPU8.buffer, p, value.length + 1);
    for (let i = 0; i < value.length; i++) units[i] = value.charCodeAt(i);
    units[value.length] = 0;
    if (!api.FPDFText_SetText(object, p)) throw new TextLoss(FONT_ERROR);
  });
}

function lineWidth(api, object, text) {
  setString(api, object, text);
  return allocated(api, 16, p => {
    requireValue(api.FPDFPageObj_GetBounds(object, p, p + 4, p + 8, p + 12), FONT_ERROR);
    const [left, , right] = new Float32Array(api.pdfium.HEAPU8.buffer, p, 4);
    return right - left;
  });
}

function wrapLine(text, width, measure) {
  const result = [];
  let line = '';
  for (const word of text.split(/(\s+)/)) {
    if (!word) continue;
    if (word.trim() && measure(line + word) > width) {
      if (line.trim()) result.push(line.trimEnd());
      line = '';
      requireValue(measure(word) <= width, 'A word is wider than the line. Increase the width.');
    }
    line += word;
  }
  result.push(line);
  return result;
}

function arrange(ctx, change, font) {
  const {api, doc} = ctx;
  const {edit, matrix} = change;
  const ruler = requireValue(api.FPDFPageObj_CreateTextObj(doc, font, edit.size), FONT_ERROR);
  try {
    const stretch = Math.hypot(matrix[0], matrix[1]);
    const measure = text => lineWidth(api, ruler, text) * stretch;
    let lines = edit.value.split('\n');
    if (edit.layout === 'wrap') {
      lines = lines.flatMap(line => wrapLine(line, edit.width, measure));
    }
    requireValue(lines.length <= MAX_LINES, 'Use 100 lines or fewer per edit.');
    let size = edit.size;
    if (edit.layout === 'fit') {
      const longest = Math.max(...lines.filter(s => s.trim()).map(measure));
      if (longest > edit.width) size *= edit.width / longest;
      requireValue(size >= 1, 'Increase the width or shorten the text.');
    }
    return {lines, size};
  } finally {
    api.FPDFPageObj_Destroy(ruler);
  }
}

function setAppearance(ctx, object, line) {
  const {api} = ctx;
  const {matrix, edit, origin, selected, space} = line.change;
  const [a, b, c, d] = matrix;
  const scale = line.inPlace ? line.size / selected[0].nativeSize : 1;
  const down = line.number * LEADING * line.size;
  const [x, y] = origin;
  allocated(api, 24, p => {
    new Float32Array(api.pdfium.HEAPU8.buffer, p, 6).set([
      a * scale, b * scale, c * scale, d * scale, x - c * down, y - d * down,
    ]);
    requireValue(api.FPDFPageObj_SetMatrix(object, p), WRITE_ERROR);
  });
  const rgb = edit.color.slice(1).match(/../g).map(hex => parseInt(hex, 16));
  requireValue(api.FPDFPageObj_SetFillColor(object, ...rgb, selected[0]?.alpha ?? 255), WRITE_ERROR);
  const box = bounds(api, object, space);
  // Allow sub-point roundoff when reusing a baseline on a crop edge.
  const tolerance = 0.25;
  requireValue(box.left >= -tolerance && box.top >= -tolerance &&
    box.left + box.width <= space.width + tolerance &&
    box.top + box.height <= space.height + tolerance, PAGE_ERROR);
}

function insertLine(ctx, line, index) {
  const {api, doc, page} = ctx;
  const object = requireValue(api.FPDFPageObj_CreateTextObj(doc, line.font, line.size), FONT_ERROR);
  try {
    setString(api, object, line.text);
    setAppearance(ctx, object, line);
    copyTag(ctx, object, line.change.selected[0]);
  } catch (error) {
    api.FPDFPageObj_Destroy(object);
    throw error;
  }
  // The page takes ownership on insertion. Keep the original stacking position.
  requireValue(api.FPDFPage_InsertObjectAtIndex(page, object, index), WRITE_ERROR);
}

function replace(ctx, change, font) {
  const {api, page} = ctx;
  const {lines, size} = arrange(ctx, change, font);
  // Retain the existing content stream, graphics state and accessibility tags.
  if (change.edit.font === 'original' && change.selected.length === 1 && lines.length === 1) {
    const object = api.FPDFPage_GetObject(page, change.selected[0].id);
    setString(api, object, lines[0]);
    setAppearance(ctx, object, {change, number: 0, size, inPlace: true});
    return {lines, size, inPlace: true};
  }
  let index = change.selected[0]?.id ?? api.FPDFPage_CountObjects(page);
  for (const [number, text] of lines.entries()) {
    if (text.trim()) insertLine(ctx, {change, number, text, font, size}, index++);
  }
  return {lines, size};
}

function screenMatrix(space) {
  const [x, y] = space.toPage(0, 0);
  const [rightX, rightY] = space.toPage(space.width, 0);
  const [topX, topY] = space.toPage(0, space.height);
  return [(rightX - x) / space.width, (rightY - y) / space.width,
    (x - topX) / space.height, (y - topY) / space.height];
}

export function changePage(ctx, edit, fontBytes) {
  const {api, page} = ctx;
  const space = pageSpace(ctx);
  const before = inspect(ctx, space);
  const selected = validate(edit, before);
  const objects = selected.flatMap(run => run.parts).map(id => api.FPDFPage_GetObject(page, id));
  let layout = {lines: [], size: 0};
  if (edit.remove && selected[0].marks) {
    // Leave a space in the existing marked span so its structure-tree reference stays valid.
    setString(api, objects[0], ' ');
    layout.inPlace = true;
  } else if (!edit.remove) {
    const origin = space.toPage(edit.x, edit.y);
    const matrix = selected[0]?.matrix ?? screenMatrix(space);
    const change = {edit, fontBytes, space, origin, matrix, selected};
    layout = withFont(ctx, change, font => replace(ctx, change, font));
  }
  // Handles remain stable when insertion shifts the original page indices.
  for (const object of layout.inPlace ? objects.slice(1) : objects) {
    requireValue(api.FPDFPage_RemoveObject(page, object), WRITE_ERROR);
    api.FPDFPageObj_Destroy(object);
  }
  const remaining = before.runs.filter(run => !edit.ids.includes(run.id)).map(run => run.text);
  const tags = before.runs.filter(run => run.marks && !(edit.remove && edit.ids.includes(run.id))).map(run => ({
    tagId: run.tagId, marks: run.marks, tagName: run.tagName,
    text: edit.ids.includes(run.id) ? layout.lines[0] : run.text,
  }));
  return {bytes: serialize(ctx), expected: remaining.concat(layout.lines), tags, size: layout.size, before};
}

function textInventory(lines) {
  return lines.map(line => line.replace(/\s+/g, ' ').trim()).filter(Boolean).sort();
}

export function verifyChange(change, after) {
  const {before, expected} = change;
  requireValue(before.count === after.count && before.width === after.width &&
    before.height === after.height, 'The saved layout changed unexpectedly. Edit cancelled.');
  const wanted = textInventory(expected);
  const actual = textInventory(after.runs.map(run => run.text));
  if (actual.length !== wanted.length || wanted.some((line, i) => line !== actual[i])) {
    throw new TextLoss('The saved text did not match. Try another font or move the text away from other lines.');
  }
  const tagged = after.runs.filter(run => run.marks);
  requireValue(before.tagRefs.size === after.tagRefs.size &&
    [...before.tagRefs.keys()].every(id => after.tagRefs.has(id)) &&
    change.tags.length === tagged.length && change.tags.every((original, i) =>
    original.tagId === tagged[i].tagId && original.marks === tagged[i].marks &&
    original.tagName === tagged[i].tagName &&
    original.text.trim() === tagged[i].text.trim()), 'The document tags changed. Edit cancelled.');
}

import {allocated, requireValue} from './engine.js';

// Only a single, plain MCID property can be reproduced on a different font.
// Optional content and tags with additional semantics stay attached to their object.
export function simpleTag(api, object, tagId) {
  if (tagId < 0) return null;
  const mark = api.FPDFPageObj_GetMark(object, 0);
  if (api.FPDFPageObjMark_CountParams(mark) !== 1 ||
      !api.FPDFPageObjMark_GetParamValueType(mark, 'MCID')) return null;
  return allocated(api, 140, p => {
    if (!api.FPDFPageObjMark_GetName(mark, p, 136, p + 136)) return null;
    const size = new Uint32Array(api.pdfium.HEAPU8.buffer, p + 136, 1)[0];
    if (size < 4 || size > 136) return null;
    const name = new TextDecoder('utf-16le').decode(api.pdfium.HEAPU8.subarray(p, p + size - 2));
    return /^[A-Za-z][A-Za-z0-9_.-]*$/.test(name) && name !== 'OC' ? name : null;
  });
}

export function copyTag({api, doc}, object, run) {
  if (!run?.marks) return;
  const error = 'Unable to retain this text’s document tag. Keep its original font.';
  const mark = requireValue(api.FPDFPageObj_AddMark(object, run.tagName), error);
  requireValue(api.FPDFPageObjMark_SetIntParam(doc, object, mark, 'MCID', run.tagId), error);
}

function sameLine(last, next) {
  if (last.id + 1 !== next.id || last.tagId !== next.tagId || last.marks !== next.marks ||
      (last.marks && (!last.tagName || last.tagName !== next.tagName))) return false;
  if (last.name !== next.name || last.color !== next.color || last.alpha !== next.alpha ||
      last.size !== next.size || last.matrix.some((v, i) => v !== next.matrix[i])) return false;
  // Leave distinct runs and columns alone. Browser print output often positions each glyph.
  if (last.text.trim().length > 1 && next.text.trim().length > 1) return false;
  if (last.matrix[0] <= 0 || last.matrix[1] || last.matrix[2] || last.matrix[3] <= 0) return false;
  const gap = next.x - last.x - last.box.width;
  return Math.abs(last.y - next.y) < next.size * 0.08 && next.x >= last.x && gap < next.size * 0.65;
}

function append(line, run) {
  const box = line.box;
  const right = Math.max(box.left + box.width, run.box.left + run.box.width);
  const bottom = Math.max(box.top + box.height, run.box.top + run.box.height);
  box.top = Math.min(box.top, run.box.top);
  box.left = Math.min(box.left, run.box.left);
  box.width = right - box.left;
  box.height = bottom - box.top;
  // PDFium can report the same space on the preceding glyph and its own object.
  line.text += /\s$/.test(line.text) ? run.text.trimStart() : run.text;
  line.parts.push(run.id);
}

export function groupLines(items) {
  const lines = [];
  const seen = new Map();
  let last;
  for (const item of items) {
    if (last && sameLine(last, item)) {
      append(lines[lines.length - 1], item);
    } else if (item.text.trim()) {
      const line = {...item, box: {...item.box}, parts: [item.id]};
      if (line.tagName) {
        // A tag spanning several lines cannot be cloned for just one of them.
        const prior = seen.get(line.tagId);
        if (prior) prior.sharedTag = line.sharedTag = true;
        seen.set(line.tagId, line);
      }
      lines.push(line);
    } else {
      last = null;
      continue;
    }
    last = item;
  }
  return lines;
}

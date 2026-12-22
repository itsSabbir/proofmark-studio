// Each edit runs on a disposable copy. Only a reopened, validated PDF leaves the worker.
const DIST = 'https://cdn.jsdelivr.net/npm/@embedpdf/pdfium@2.15.1/dist/';
const BINDINGS = 'sha384-o8Dn8ioVE0jXPi1PMvUswoqzyrKluWxNM1FiVDoPEIDLCQDuZ0P4b8hamukqlzWU';
const BINARY = 'sha384-8x2oOCrgLjVekad372jJmb/CWT9Y1ZhQYXylsxDiyC9oSqWdSr3pCyR4wKg4v636';
export const FILE_LIMIT = 25 * 1024 * 1024;

export class EditorError extends Error {}

export function requireValue(value, reason) {
  if (!value) throw new EditorError(reason);
  return value;
}

async function engineFile(name, integrity) {
  const response = await fetch(DIST + name, {
    integrity, credentials: 'omit', referrerPolicy: 'no-referrer', redirect: 'error',
  });
  requireValue(response.ok, 'The PDF engine could not load. Check your connection and try again.');
  return response.arrayBuffer();
}

export async function startEngine() {
  const [bindings, binary] = await Promise.all([
    engineFile('index.browser.js', BINDINGS),
    engineFile('pdfium.wasm', BINARY),
  ]);
  const url = URL.createObjectURL(new Blob([bindings], {type: 'text/javascript'}));
  try {
    const {init} = await import(url);
    const api = await init({
      wasmBinary: new Uint8Array(binary),
      locateFile: path => DIST + path,
      // Native diagnostics can contain document data. Only report the failure category.
      printErr: () => console.warn('[pdf] Native PDF warning'),
    });
    api.PDFiumExt_Init();
    return api;
  } finally {
    URL.revokeObjectURL(url);
  }
}

// PDFium can grow memory in any call. Never retain a HEAP view across calls.
export function allocated(api, length, use) {
  const ptr = requireValue(api.pdfium._malloc(length), 'Not enough memory. Try a smaller PDF.');
  try {
    return use(ptr);
  } finally {
    api.pdfium._free(ptr);
  }
}

export function withPage(api, source, use) {
  const {bytes, index} = source;
  requireValue(bytes?.byteLength && bytes.byteLength <= FILE_LIMIT, 'Choose a valid PDF.');
  return allocated(api, bytes.byteLength, ptr => {
    api.pdfium.HEAPU8.set(bytes, ptr);
    const doc = api.FPDF_LoadMemDocument(ptr, bytes.byteLength, '');
    if (!doc) {
      throw new EditorError(api.FPDF_GetLastError() === 4
        ? 'This PDF needs a password. Open an unlocked copy to edit it.'
        : 'This PDF cannot be opened. Check the file and try another copy.');
    }
    try {
      requireValue(api.FPDF_GetSecurityHandlerRevision(doc) === -1,
        'This file is protected. Choose an unlocked PDF.');
      requireValue(api.FPDF_GetSignatureCount(doc) === 0,
        'Editing would invalidate the digital signature. Choose an unsigned copy.');
      const count = api.FPDF_GetPageCount(doc);
      requireValue(Number.isInteger(index) && index >= 0 && index < count,
        'The requested page is unavailable.');
      const page = requireValue(api.FPDF_LoadPage(doc, index), 'Could not read this page.');
      try {
        return use({api, doc, page, count, index});
      } finally {
        api.FPDF_ClosePage(page);
      }
    } finally {
      api.FPDF_CloseDocument(doc);
    }
  });
}

export function serialize({api, doc, page}) {
  const failed = 'Could not save those changes. Your previous copy is intact.';
  requireValue(api.FPDFPage_GenerateContent(page), failed);
  const writer = requireValue(api.PDFiumExt_OpenFileWriter(), failed);
  try {
    api.PDFiumExt_SaveAsCopy(doc, writer);
    const size = api.PDFiumExt_GetFileWriterSize(writer);
    requireValue(size > 0, failed);
    requireValue(size <= FILE_LIMIT, 'The edited file exceeds 25 MB. Try editing a smaller PDF.');
    return allocated(api, size, ptr => {
      api.PDFiumExt_GetFileWriterData(writer, ptr, size);
      const bytes = api.pdfium.HEAPU8.slice(ptr, ptr + size);
      requireValue(new TextDecoder().decode(bytes.subarray(0, 5)) === '%PDF-', failed);
      return bytes;
    });
  } finally {
    api.PDFiumExt_CloseFileWriter(writer);
  }
}

const MAX_PIXELS = 6_000_000;
const MAX_EDGE = 4096;
const ANNOTATIONS = 0x01;
const REVERSE_BYTE_ORDER = 0x10;

export function raster({api, page}, size) {
  const scale = Math.min(2.5, MAX_EDGE / Math.max(size.width, size.height),
    Math.sqrt(MAX_PIXELS / (size.width * size.height)));
  const width = Math.max(1, Math.floor(size.width * scale));
  const height = Math.max(1, Math.floor(size.height * scale));
  const bitmap = requireValue(api.FPDFBitmap_Create(width, height, 0),
    'This page is too large to preview.');
  try {
    api.FPDFBitmap_FillRect(bitmap, 0, 0, width, height, 0xffffffff);
    api.FPDF_RenderPageBitmap(bitmap, page, 0, 0, width, height, 0,
      ANNOTATIONS | REVERSE_BYTE_ORDER);
    const start = api.FPDFBitmap_GetBuffer(bitmap);
    const pixels = api.pdfium.HEAPU8.slice(start, start + width * height * 4);
    // PDFium's opaque BGRx format leaves the padding byte unspecified.
    for (let i = 3; i < pixels.length; i += 4) pixels[i] = 255;
    return {pixels, width, height};
  } finally {
    api.FPDFBitmap_Destroy(bitmap);
  }
}

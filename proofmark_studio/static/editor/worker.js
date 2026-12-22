import {EditorError, raster, startEngine, withPage} from './engine.js';
import {inspect, pageSpace} from './page.js';
import {changePage, fontData, TextLoss, verifyChange} from './edit.js';

let engine;

async function processPage(source) {
  engine ??= await startEngine();
  const api = engine;
  let change = null;
  if (source.edit) {
    const bytes = await fontData(source.edit);
    change = withPage(api, source, ctx => changePage(ctx, source.edit, bytes));
  }
  const saved = change ? {bytes: change.bytes, index: source.index} : source;
  return withPage(api, saved, ctx => {
    const page = inspect(ctx, pageSpace(ctx));
    if (change) verifyChange(change, page);
    const bitmap = raster(ctx, page);
    return {page, bitmap, bytes: change?.bytes, size: change?.size};
  });
}

async function prepare(source) {
  try {
    return await processPage(source);
  } catch (error) {
    // Embedded font subsets can silently drop missing characters. Retry on pristine bytes.
    if (!(error instanceof TextLoss) || source.edit?.font !== 'original') throw error;
    const font = source.edit.fallback;
    if (!font) throw error;
    const result = await processPage({...source, edit: {...source.edit, font}});
    return {...result, substitute: font === 'bold' ? 'Geist Bold' : 'Geist'};
  }
}

self.onmessage = async ({data}) => {
  try {
    const result = await prepare(data);
    const transfer = [result.bitmap.pixels.buffer];
    if (result.bytes) transfer.push(result.bytes.buffer);
    self.postMessage({ok: true, result}, transfer);
  } catch (error) {
    const recoverable = error instanceof EditorError;
    const reason = recoverable ? error.message :
      'The PDF engine could not finish. Check your connection and retry, or choose another file.';
    console.warn('[pdf] ' + (recoverable ? 'Change or input rejected' : 'Worker failed'));
    self.postMessage({ok: false, reason, restart: !recoverable});
  }
};

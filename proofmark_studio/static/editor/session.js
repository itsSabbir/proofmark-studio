import {FILE_LIMIT} from './engine.js';

// The main thread retains the last good bytes so a worker timeout never loses edits.
const WORKER_TIMEOUT = 45_000;
const UNDO_LIMIT = 20;
const HISTORY_BYTES = 80 * 1024 * 1024;
let worker;

function stopWorker() {
  worker?.terminate();
  worker = null;
}

export function processPage(source) {
  return new Promise((resolve, reject) => {
    worker ??= new Worker('/static/editor/worker.js', {type: 'module'});
    const reset = message => {
      clearTimeout(timer);
      stopWorker();
      reject(new Error(message));
    };
    const timer = setTimeout(() => reset('The PDF took too long to process. Try a smaller file.'),
      WORKER_TIMEOUT);
    worker.onerror = () => reset('Could not start the PDF editor. Reload the page and try again.');
    worker.onmessageerror = () => reset('The preview could not be read. Please try again.');
    worker.onmessage = ({data}) => {
      clearTimeout(timer);
      if (data.restart) stopWorker();
      if (data.ok) resolve(data.result);
      else reject(new Error(data.reason));
    };
    worker.postMessage(source);
  });
}

export async function readPDF(file) {
  if (!file.size) throw new Error('That file is empty. Choose a PDF with at least one page.');
  if (file.size > FILE_LIMIT) throw new Error('Choose a PDF no larger than 25 MB.');
  const bytes = new Uint8Array(await file.arrayBuffer());
  if (!new TextDecoder().decode(bytes.subarray(0, 1024)).includes('%PDF-')) {
    throw new Error('This does not appear to be a PDF. Choose a PDF file.');
  }
  return bytes;
}

export class History {
  #revisions = [];
  #position = -1;
  #downloaded;

  get current() { return this.#revisions[this.#position]; }
  get canUndo() { return this.#position > 0; }
  get canRedo() { return this.#position + 1 < this.#revisions.length; }
  get dirty() { return this.current && this.current.bytes !== this.#downloaded; }

  start(bytes) {
    this.#revisions = [{bytes, index: 0, edits: 0}];
    this.#position = 0;
    this.#downloaded = bytes;
  }

  commit(bytes, index) {
    this.#revisions.splice(this.#position + 1);
    this.current.index = index;
    this.#revisions.push({bytes, index, edits: this.current.edits + 1});
    let total = this.#revisions.reduce((sum, item) => sum + item.bytes.length, 0);
    while (this.#revisions.length > UNDO_LIMIT + 1 || total > HISTORY_BYTES) {
      total -= this.#revisions.shift().bytes.length;
    }
    this.#position = this.#revisions.length - 1;
  }

  async move(delta) {
    const next = this.#position + delta;
    const result = await processPage(this.#revisions[next]);
    this.#position = next;
    return result;
  }

  download(name) {
    const url = URL.createObjectURL(new Blob([this.current.bytes], {type: 'application/pdf'}));
    const link = document.createElement('a');
    link.href = url;
    link.download = name.replace(/\.pdf$/i, '') + '-edited.pdf';
    document.body.append(link);
    link.click();
    link.remove();
    this.#downloaded = this.current.bytes;
    setTimeout(() => URL.revokeObjectURL(url), 60_000);
  }
}

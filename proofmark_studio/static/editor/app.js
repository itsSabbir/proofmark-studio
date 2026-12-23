import {History, processPage, readPDF} from './session.js';
import {
  draw, el, endDraft, filterRuns, mark, notice, pickPosition, populate, positionMarker,
  readDraft, scalePage, startDraft, theme,
} from './view.js';

const history = new History();
let page;
let originalBitmap;
let preview;
let busy = false;
let ids = [];
let initialDraft;
const editing = () => !el('inspector').hidden;
const draftKey = () => JSON.stringify(readDraft(ids));
const changed = () => editing() && initialDraft !== draftKey();

function updateControls() {
  const locked = editing() || busy;
  el('previous').disabled = locked || !page?.index;
  el('next').disabled = locked || !page || page.index + 1 === page.count;
  el('number').disabled = locked;
  el('add').disabled = locked;
  el('download').disabled = locked || !history.current?.edits;
  el('undo').disabled = locked || !history.canUndo;
  el('redo').disabled = locked || !history.canRedo;
  el('open').disabled = locked;
  el('choose').disabled = busy;
  if (el('sample')) el('sample').disabled = busy;
  el('file').disabled = locked;
  if (page) {
    const count = history.current.edits;
    el('edits').textContent = count + (count === 1 ? ' edit' : ' edits') +
      (history.dirty ? ' · Download to save' : '');
  }
}

async function perform(message, work) {
  if (busy) return;
  const focus = document.activeElement;
  busy = true;
  updateControls();
  el('workspace').inert = true;
  document.body.setAttribute('aria-busy', 'true');
  notice(message);
  try {
    await work();
  } catch (error) {
    console.warn('[pdf] Operation did not complete');
    notice(error instanceof Error ? error.message : 'Could not complete the edit.', true);
  } finally {
    busy = false;
    el('workspace').inert = false;
    document.body.removeAttribute('aria-busy');
    updateControls();
    if (focus?.getClientRects().length && !focus.disabled) focus.focus({preventScroll: true});
    else if (page) el('viewport').focus({preventScroll: true});
    else el('choose').focus({preventScroll: true});
  }
}

function show(result, message, resetScroll = true) {
  page = result.page;
  originalBitmap = result.bitmap;
  preview = null;
  ids = [];
  el('welcome').hidden = true;
  el('workspace').hidden = el('actions').hidden = false;
  endDraft();
  draw(result.bitmap);
  populate(page);
  if (resetScroll) el('viewport').scrollTo(0, 0);
  document.querySelector('aside').scrollTo(0, 0);
  notice(message);
}

async function openFile(file, sample = false) {
  if ((!file && !sample) || busy || editing()) return;
  if (history.dirty && !confirm('Discard the changes you have not downloaded and open another PDF?')) return;
  await perform('Opening PDF in your browser…', async () => {
    if (sample) {
      const response = await fetch('/static/editor/sample.pdf');
      if (!response.ok) throw new Error('Sample unavailable. Try again or choose a PDF.');
      file = new File([await response.blob()], 'sample.pdf', {type: 'application/pdf'});
    }
    const bytes = await readPDF(file);
    const result = await processPage({bytes, index: 0});
    history.start(bytes);
    el('filename').textContent = file.name;
    scalePage(0);
    show(result, 'Choose text to edit or add a new line.');
  });
}

function navigate(index) {
  el('number').value = page.index + 1;
  if (!Number.isInteger(index) || index < 0 || index >= page.count || index === page.index) return;
  perform('Opening page…', async () => {
    const result = await processPage({bytes: history.current.bytes, index});
    show(result, 'Page ' + (index + 1) + ' of ' + page.count);
  });
}

function move(delta) {
  perform('Restoring page…', async () => {
    const result = await history.move(delta);
    show(result, delta < 0 ? 'Edit undone.' : 'Edit restored.', result.page.index !== page.index);
  });
}

function begin(selected) {
  ids = selected;
  const runs = ids.map(id => page.runs.find(run => run.id === id));
  startDraft(page, runs);
  initialDraft = draftKey();
  updateControls();
  notice('Apply to keep changes, or cancel to return to the page.');
}

function chooseRun(event) {
  const item = event.target.closest('[data-run]');
  if (!item || editing()) return;
  const id = Number(item.dataset.run);
  if (el('multiple').checked) {
    if (page.runs.find(run => run.id === id).marks) {
      notice('Tagged text must be edited separately. Turn off Select multiple to edit it.', true);
      return;
    }
    notice();
    ids = ids.includes(id) ? ids.filter(value => value !== id) : ids.concat(id);
    mark(ids);
    return;
  }
  if (item.tagName === 'BUTTON') {
    el('targets').querySelector('[data-run="' + id + '"]')
      .scrollIntoView({block: 'nearest', inline: 'nearest'});
  }
  begin([id]);
}

function invalidatePreview() {
  if (preview) {
    draw(originalBitmap);
    preview = null;
  }
  el('targets').hidden = false;
  el('anchor').hidden = false;
  el('width').disabled = el('layout').value === 'natural';
  positionMarker(page);
  notice();
}

function cancelDraft() {
  const target = ids.length ? el('runs').querySelector('[data-run="' + ids[0] + '"]') : el('add');
  invalidatePreview();
  ids = [];
  endDraft();
  updateControls();
  (target?.getClientRects().length ? target : el('viewport')).focus();
  notice('Draft cancelled.');
}

function save(action) {
  const remove = action === 'delete';
  if (!remove && !el('inspector').reportValidity()) return;
  const edit = remove ? {ids, remove} : readDraft(ids);
  const key = JSON.stringify(edit);
  perform('Checking the saved page…', async () => {
    const result = preview?.key === key ? preview.result :
      await processPage({bytes: history.current.bytes, index: page.index, edit});
    const fontNote = result.substitute ? 'Used ' + result.substitute + ' to keep all characters. ' : '';
    if (action === 'preview') {
      preview = {key, result};
      draw(result.bitmap);
      el('targets').hidden = el('anchor').hidden = true;
      notice('Preview at ' + Number(result.size.toFixed(2)) + ' pt. ' + fontNote + 'Apply to keep this change.');
      if (window.matchMedia('(max-width: 850px)').matches) {
        el('viewport').scrollIntoView({block: 'start'});
      }
      return;
    }
    history.commit(result.bytes, page.index);
    show(result, remove ? 'Text deleted. Undo to restore it.' :
      fontNote + 'Edit applied. Download to save your copy.', false);
    if (action === 'download') downloadCopy(fontNote);
  });
}

function keyboard(event) {
  if (!page || event.isComposing) return;
  const key = event.key.toLowerCase();
  const command = event.ctrlKey || event.metaKey;
  if (command && key === 's') {
    event.preventDefault();
    if (busy) return;
    if (editing()) save('download');
    else if (!el('download').disabled) downloadCopy();
    return;
  }
  if (busy) return;
  if (editing()) {
    if (key === 'escape') cancelDraft();
    else if (command && key === 'enter') save('apply');
    else return;
  } else if (command && !event.target.matches('input, textarea, select')) {
    if (key === 'z' && !event.shiftKey) el('undo').click();
    else if (key === 'y' || (key === 'z' && event.shiftKey)) el('redo').click();
    else return;
  } else return;
  event.preventDefault();
}

theme();
el('choose').onclick = el('open').onclick = () => el('file').click();
el('file').onchange = event => {
  const [file] = event.target.files;
  event.target.value = '';
  openFile(file);
};
window.addEventListener('dragover', event => {
  event.preventDefault();
  if (!page) el('drop').classList.add('over');
});
window.addEventListener('dragleave', () => el('drop').classList.remove('over'));
window.addEventListener('drop', event => {
  event.preventDefault();
  el('drop').classList.remove('over');
  if (editing() || busy) return;
  if (event.dataTransfer.files.length !== 1) notice('Drop one PDF at a time.', true);
  else openFile(event.dataTransfer.files[0]);
});
el('previous').onclick = () => navigate(page.index - 1);
el('next').onclick = () => navigate(page.index + 1);
el('number').onchange = event => navigate(event.target.valueAsNumber - 1);
el('in').onclick = () => scalePage(1);
el('out').onclick = () => scalePage(-1);
el('fit').onclick = () => scalePage(0);
el('runs').onclick = chooseRun;
el('search').oninput = filterRuns;
el('multiple').onchange = () => { ids = []; mark(ids); };
el('combine').onclick = () => begin(ids);
el('add').onclick = () => begin([]);
el('inspector').oninput = invalidatePreview;
el('paper').onclick = event => {
  if (!editing()) return chooseRun(event);
  invalidatePreview();
  pickPosition(event, page);
};
el('cancel').onclick = cancelDraft;
el('inspector').onsubmit = event => { event.preventDefault(); save('apply'); };
el('preview').onclick = () => save('preview');
el('delete').onclick = () => save('delete');
el('undo').onclick = () => move(-1);
el('redo').onclick = () => move(1);
function downloadCopy(fontNote = '') {
  history.download(el('filename').textContent);
  updateControls();
  notice(fontNote + 'Download requested. Keep the original until you review your copy.');
}
el('download').onclick = () => downloadCopy();
el('sample')?.addEventListener('click', () => openFile(null, true));
if (new URLSearchParams(location.search).get('sample') === '1') openFile(null, true);
window.addEventListener('keydown', keyboard);
window.addEventListener('beforeunload', event => {
  if (history.dirty || changed()) {
    event.preventDefault();
    event.returnValue = '';
  }
});

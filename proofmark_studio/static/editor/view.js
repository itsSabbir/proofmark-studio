export const el = id => document.getElementById(id);
const round = value => Number(value.toFixed(2));
const percent = (value, full) => (100 * value / full) + '%';
const zoomLevels = [0.5, 0.75, 1, 1.25, 1.5, 2, 2.5, 3];
let zoom = 2;

export function theme() {
  try {
    const preference = JSON.parse(localStorage.getItem('pm_tweaks') || '{}');
    if (preference.theme === 'light') document.documentElement.dataset.theme = 'light';
  } catch {
    console.info('[pdf] Using default theme');
  }
}

export function notice(message = '', error = false) {
  el('status').textContent = error ? '' : message;
  el('error').textContent = error ? message : '';
  el('error').hidden = !error;
  if (error && el('error').getBoundingClientRect().top < 0) {
    el('error').scrollIntoView({block: 'start'});
  }
}

export function draw(bitmap) {
  const canvas = el('canvas');
  canvas.width = bitmap.width;
  canvas.height = bitmap.height;
  const pixels = new Uint8ClampedArray(bitmap.pixels.buffer);
  canvas.getContext('2d').putImageData(new ImageData(pixels, bitmap.width, bitmap.height), 0, 0);
}

export function scalePage(delta) {
  zoom = delta === 0 ? 2 : Math.max(0, Math.min(zoomLevels.length - 1, zoom + delta));
  el('paper').style.width = (zoomLevels[zoom] * 100) + '%';
  el('fit').textContent = zoom === 2 ? 'Fit width' : (zoomLevels[zoom] * 100) + '%';
  el('fit').setAttribute('aria-label', 'Fit width. Current zoom ' + (zoomLevels[zoom] * 100) + '%');
  el('out').disabled = zoom === 0;
  el('in').disabled = zoom === zoomLevels.length - 1;
}

function hitArea(page, run) {
  const hit = document.createElement('span');
  hit.className = 'hit';
  hit.dataset.run = run.id;
  const {left, top, width, height} = run.box;
  Object.assign(hit.style, {
    left: percent(left, page.width), top: percent(top, page.height),
    width: percent(width, page.width), height: percent(height, page.height),
  });
  return hit;
}

export function populate(page) {
  el('number').max = page.count;
  el('number').value = page.index + 1;
  el('total').textContent = 'of ' + page.count;
  el('targets').replaceChildren(...page.runs.map(run => hitArea(page, run)));
  el('run-count').textContent = String(page.runs.length);
  el('partial').hidden = !page.partial || !page.runs.length;
  el('empty').hidden = !!page.runs.length;
  el('search-label').hidden = !page.runs.length;
  el('hint').hidden = !page.runs.length;
  el('group').hidden = page.runs.length < 2;
  el('search').value = '';
  el('multiple').checked = false;
  el('runs').replaceChildren(...page.runs.map(run => {
    const button = document.createElement('button');
    button.type = 'button';
    button.dataset.run = run.id;
    button.dir = 'auto';
    button.textContent = run.text;
    return button;
  }));
  filterRuns();
  mark([]);
}

export function filterRuns() {
  const needle = el('search').value.trim().toLocaleLowerCase();
  let matches = 0;
  for (const button of el('runs').children) {
    button.hidden = !button.textContent.toLocaleLowerCase().includes(needle);
    if (!button.hidden) matches++;
  }
  el('no-match').hidden = !needle || !!matches;
}

export function mark(ids) {
  const multiple = el('multiple').checked;
  for (const button of el('runs').children) {
    if (multiple) button.setAttribute('aria-pressed', String(ids.includes(Number(button.dataset.run))));
    else button.removeAttribute('aria-pressed');
  }
  for (const hit of el('targets').children) {
    hit.classList.toggle('selected', ids.includes(Number(hit.dataset.run)));
  }
  el('combine').hidden = !multiple;
  el('combine').disabled = ids.length < 2;
  el('combine').textContent = 'Edit together (' + ids.length + ')';
  el('hint').textContent = multiple
    ? 'Select pieces in reading order. They will share one font and position.'
    : 'Select text on the page or in this list.';
}

function joined(runs) {
  let text = '';
  for (const [index, run] of runs.entries()) {
    const previous = runs[index - 1];
    if (previous) {
      if (Math.abs(previous.y - run.y) > run.size / 2) text += '\n';
      else if (run.box.left - previous.box.left - previous.box.width > run.size / 6 &&
        !/\s$/.test(text) && !/^\s/.test(run.text)) text += ' ';
    }
    text += run.text;
  }
  return text;
}

export function positionMarker(page) {
  el('anchor').style.left = percent(el('x').valueAsNumber, page.width);
  el('anchor').style.top = percent(el('y').valueAsNumber, page.height);
}

export function startDraft(page, runs) {
  const first = runs[0];
  el('list').hidden = true;
  el('inspector').hidden = false;
  el('mode').textContent = first ? 'Edit text' : 'Add text';
  el('content').value = joined(runs);
  el('combined').hidden = runs.length < 2;
  el('tagged').hidden = !first?.marks;
  el('delete').disabled = el('font').disabled = !!first?.marks && (!first.tagName || first.sharedTag);
  el('tagged').textContent = el('font').disabled
    ? 'Keep this line in its original font to preserve shared document tags.'
    : 'Edit one line at a time to preserve its accessibility tag.';
  el('layout').querySelector('option[value="wrap"]').disabled = !!first?.marks;
  el('original').disabled = !first;
  el('original').textContent = first ? 'Original · ' + first.name : 'Original';
  el('font').value = first ? 'original' : 'regular';
  el('color').value = first?.color ?? getComputedStyle(document.documentElement)
    .getPropertyValue('--print-ink').trim();
  el('size').value = round(first?.size ?? 14);
  el('x').max = page.width;
  el('y').max = page.height;
  el('x').value = round(first?.x ?? page.width * 0.1);
  el('y').value = round(first?.y ?? page.height * 0.15);
  el('layout').value = 'natural';
  el('width').disabled = true;
  el('width').max = Math.ceil(Math.max(page.width, page.height));
  el('width').value = round(first && runs.length === 1
    ? Math.max(1, first.box.width, first.box.height) : page.width * 0.8);
  el('delete').hidden = !first;
  el('paper').classList.add('placing');
  el('anchor').hidden = false;
  mark(runs.map(item => item.id));
  positionMarker(page);
  el('content').focus();
  el('content').select();
}

export function readDraft(ids) {
  return {
    ids, value: el('content').value, font: el('font').value,
    fallback: el('font').disabled ? null : (/bold/i.test(el('original').textContent) ? 'bold' : 'regular'),
    size: el('size').valueAsNumber, color: el('color').value,
    x: el('x').valueAsNumber, y: el('y').valueAsNumber,
    layout: el('layout').value, width: el('width').valueAsNumber,
  };
}

export function endDraft() {
  el('inspector').hidden = true;
  el('list').hidden = false;
  el('targets').hidden = false;
  el('paper').classList.remove('placing');
  el('anchor').hidden = true;
  el('content').value = '';
  el('multiple').checked = false;
  mark([]);
}

export function pickPosition(event, page) {
  const rect = el('paper').getBoundingClientRect();
  el('x').value = round((event.clientX - rect.left) * page.width / rect.width);
  el('y').value = round((event.clientY - rect.top) * page.height / rect.height);
  positionMarker(page);
}

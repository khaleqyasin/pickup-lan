const el = id => document.getElementById(id);
const FIRST = 256 * 1024;
const MiB = 1024 * 1024;
const size = n => n < 1024 ? n + ' B' : n < MiB ?
  Math.round(n / 1024) + ' KiB' : (n / MiB).toFixed(2) + ' MiB';
const seconds = ms => (ms / 1000).toFixed(2) + 's';
const storage = {
  get(key) { try { return sessionStorage.getItem(key); } catch { return null; } },
  set(key, value) {
    try {
      if (value) sessionStorage.setItem(key, value);
      else sessionStorage.removeItem(key);
    } catch { /* Transfers still work in tabs without persistent storage. */ }
  }
};
let token = storage.get('phone');
let chunkSize;
let queue = [];
let busy = false;
let retryTimer;

class Interrupted extends Error {}
function failure(status, message) {
  if ([408, 502, 503, 504].includes(status) ||
      (status === 409 && message.startsWith('Offset changed'))) {
    return new Interrupted('Resyncing with the computer.');
  }
  return new Error(message || 'Receiver refused the upload.');
}

async function request(path, data, key = token) {
  const controller = new AbortController();
  const timer = setTimeout(() => controller.abort(), 12000);
  try {
    const res = await fetch(path, {method:'POST', headers:{'X-Pickup':key},
      body:data && JSON.stringify(data), signal:controller.signal});
    if (!res.ok) throw failure(res.status, await res.text());
    return await res.json();
  } catch (error) {
    if (error instanceof TypeError || error.name === 'AbortError' || error instanceof SyntaxError) {
      throw new Interrupted('No reply from the computer.');
    }
    throw error;
  } finally {
    clearTimeout(timer);
  }
}

async function connect() {
  const invite = location.hash.slice(1);
  if (invite) {
    storage.set('phone', null);
    const pair = await request('/pair', null, invite);
    token = pair.token;
    storage.set('phone', token);
    history.replaceState(null, '', '/');
    el('code').textContent = pair.code;
  }
  if (!token) throw new Error('Scan a fresh QR code on the computer.');
  const state = await request('/status');
  el('error').textContent = '';
  if (!state.approved) {
    el('connection').textContent = 'Waiting for approval';
    el('code').textContent = state.code;
    setTimeout(() => start(), 500);
    return;
  }
  chunkSize = state.chunk;
  el('pairing').hidden = true;
  el('connection').textContent = 'Connected to computer';
  el('ready').hidden = false;
}

function start(attempt = 0) {
  connect().catch(error => {
    if (error instanceof Interrupted && attempt < 3) {
      el('connection').textContent = 'Reconnecting…';
      setTimeout(() => start(attempt + 1), 1000 * (attempt + 1));
      return;
    }
    el('pairing').hidden = true;
    el('connection').textContent = 'Disconnected';
    el('error').textContent = error.message + ' Check the computer and scan a fresh code.';
  });
}

function createItem(file) {
  const row = document.createElement('div');
  row.className = 'file';
  row.textContent = file.name;
  const info = document.createElement('p');
  info.textContent = 'Queued · ' + size(file.size);
  const meter = document.createElement('progress');
  meter.setAttribute('aria-label', 'Upload progress');
  meter.max = file.size || 1;
  meter.value = 0;
  row.append(info, meter);
  el('items').append(row);
  return {file, info, meter};
}

function sendBlock(path, block, progress) {
  return new Promise((resolve, reject) => {
    const xhr = new XMLHttpRequest();
    let deadline;
    function arm() {
      clearTimeout(deadline);
      deadline = setTimeout(() => xhr.abort(), 15000);
    }
    xhr.upload.onprogress = event => {
      arm();
      progress(event.loaded);
    };
    xhr.onloadend = () => clearTimeout(deadline);
    xhr.onerror = xhr.onabort = () => reject(new Interrupted('Transfer interrupted.'));
    xhr.onload = () => {
      if (xhr.status !== 200) return reject(failure(xhr.status, xhr.responseText));
      try { resolve(JSON.parse(xhr.responseText)); }
      catch { reject(new Interrupted('Incomplete reply.')); }
    };
    xhr.open('POST', path);
    xhr.setRequestHeader('X-Pickup', token);
    arm();
    xhr.send(block);
  });
}

// Transfer each read buffer to a worker after taking an immutable Blob snapshot
// for the network. A slow digest cannot make the progress controls unresponsive.
let useWorker = true;
function verifier() {
  let worker;
  try { if (useWorker) worker = new Worker('/hash-worker.js'); } catch { useWorker = false; }
  let pending;
  let timeout;
  function failed() {
    clearTimeout(timeout);
    useWorker = false;
    pending?.(new Interrupted('Retrying with the local file checker.'));
  }
  if (worker) worker.onerror = failed;
  const hash = worker ? null : sha256.create();
  return {
    close() { clearTimeout(timeout); worker?.terminate(); },
    async update(buffer, last) {
      if (!worker) {
        for (let i = 0; i < buffer.byteLength; i += FIRST) {
          hash.update(new Uint8Array(buffer, i, Math.min(FIRST, buffer.byteLength - i)));
          if (i + FIRST < buffer.byteLength) await new Promise(resolve => setTimeout(resolve, 0));
        }
        return last ? hash.hex() : null;
      }
      return new Promise((resolve, reject) => {
        pending = reject;
        if (!useWorker) return failed();
        timeout = setTimeout(failed, 30000);
        worker.onmessage = event => {
          clearTimeout(timeout);
          pending = null;
          resolve(event.data);
        };
        worker.postMessage({buffer, last}, [buffer]);
      });
    }
  };
}

async function read(file, offset, end) {
  let deadline;
  const stalled = new Promise((_, reject) => {
    deadline = setTimeout(() => reject(new Error(
      'Phone storage did not respond. Download the original to your phone first.'
    )), 60000);
  });
  const buffer = await Promise.race([file.slice(offset, end).arrayBuffer(), stalled])
    .finally(() => clearTimeout(deadline));
  if (buffer.byteLength !== end - offset) throw new Error('File changed. Choose it again.');
  return buffer;
}

async function upload(item) {
  const {file, meter, info} = item;
  if (file.size > 16 * 1024 ** 3) throw new Error('File exceeds the 16 GiB limit.');
  item.started ??= performance.now();
  info.textContent = 'Reading first block · ' + size(file.size);
  const hint = setTimeout(() => {
    info.textContent = 'Waiting for your phone to read the file. Check that it is stored locally.';
  }, 2000);
  let first;
  try {
    first = await read(file, 0, Math.min(file.size, FIRST));
  } finally {
    clearTimeout(hint);
  }
  const sample = sha256(new Uint8Array(first, 0, Math.min(first.byteLength, 65536)));
  // Never store names, content or paths. The id locates a partial upload only.
  const key = sha256(JSON.stringify([token, file.name, file.size, sample]));
  item.id ??= storage.get(key) || sha256(crypto.getRandomValues(new Uint8Array(32)));
  storage.set(key, item.id);
  if (file.size <= 65536) item.digest = sample;
  const begin = () => request('/begin', {id:item.id, sample, size:file.size, name:file.name, digest:item.digest});
  info.textContent = 'Contacting receiver · ' + size(file.size);
  let state = await begin();
  const check = item.digest || state.done ? null : verifier();
  try {
    // Pre-read only when checking a potential duplicate or restoring a prefix.
    const until = state.probe ? file.size : state.offset;
    for (let pos = 0; !item.digest && pos < until;) {
      const end = Math.min(until, pos + chunkSize);
      info.textContent = (state.probe ? 'Checking duplicate' : 'Checking saved bytes') +
        ' · ' + size(pos) + ' / ' + size(until);
      const buffer = await read(file, pos, end);
      const digest = await check.update(buffer, end === file.size);
      if (digest) item.digest = digest;
      pos = end;
    }
    if (state.probe) state = await begin();
    const started = performance.now();
    const baseline = state.offset;
    let nextSize = chunkSize;
    function report(sent) {
      meter.value = sent;
      const elapsed = (performance.now() - started) / 1000;
      const rate = (sent - baseline) / Math.max(elapsed, 0.001);
      let label = sent === file.size ? 'Verifying' : 'Sending ' + Math.floor(sent / file.size * 100) + '%';
      label += ' · ' + size(sent) + ' / ' + size(file.size);
      if (elapsed >= 0.15 && rate > 0) {
        label += ' · ' + size(rate) + '/s';
        if (sent < file.size) label += ' · ~' + Math.ceil((file.size - sent) / rate) + 's left';
      }
      info.textContent = label;
    }
    while (state.offset < file.size) {
      const offset = state.offset;
      report(offset);
      const end = Math.min(file.size, offset + (offset ? nextSize : FIRST));
      const buffer = offset ? await read(file, offset, end) : first;
      const block = new Blob([buffer]);
      const sentAt = performance.now();
      const [reply, digest] = await Promise.all([
        sendBlock('/chunk/' + item.id + '/' + offset, block, loaded => report(offset + loaded)),
        item.digest ? null : check.update(buffer, end === file.size)
      ]);
      if (digest) item.digest = digest;
      // Keep requests manageable on slower connections without shrinking
      // the normal fast path. Aim for roughly two seconds of data.
      const duration = Math.max(performance.now() - sentAt, 1);
      const target = Math.ceil((end - offset) * 2000 / duration / FIRST) * FIRST;
      nextSize = Math.max(FIRST, Math.min(chunkSize, target));
      if (reply.offset !== end) throw new Interrupted('Receiver offset changed.');
      state = reply;
    }
    if (!state.done) {
      report(file.size);
      item.finishing = true;
      state = await request('/finish/' + item.id, {digest:item.digest});
    }
    storage.set(key, null);
    meter.value = meter.max;
    info.parentNode.classList.add('done');
    const duplicate = state.duplicate && !item.finishing;
    info.textContent = (duplicate ? 'Already saved · ' : 'Verified · ') + state.name;
    if (!duplicate) {
      const elapsed = performance.now() - item.started;
      info.textContent += ' · ' + size(file.size) + ' · ' + seconds(elapsed);
      if (elapsed >= 100) info.textContent += ' · ' + size(file.size * 1000 / elapsed) + '/s avg';
    }
  } finally {
    check?.close();
  }
}

async function run(attempt = 0) {
  if (busy || !queue.length) return;
  busy = true;
  clearTimeout(retryTimer);
  el('picker').disabled = el('choose').disabled = true;
  el('resume').hidden = el('skip').hidden = true;
  el('error').textContent = '';
  try {
    while (queue.length) {
      const item = queue[0];
      el('items').scrollTop = item.info.parentNode.offsetTop - el('items').offsetTop;
      el('connection').textContent = queue.length + ' remaining';
      await upload(item);
      queue.shift();
      attempt = 0;
    }
    el('connection').textContent = 'Transfer complete';
  } catch (error) {
    queue[0].info.textContent = 'Paused · waiting to resume';
    el('connection').textContent = 'Transfer paused';
    if (error instanceof Interrupted && attempt < 3) {
      const delay = [1, 2, 4][attempt];
      el('error').textContent = 'Connection interrupted. Retrying in ' + delay + 's…';
      retryTimer = setTimeout(() => run(attempt + 1), delay * 1000);
    } else {
      el('error').textContent = error.message + ' Resume or choose files again.';
    }
    el('resume').hidden = false;
    el('skip').hidden = queue.length < 2;
  } finally {
    el('picker').disabled = el('choose').disabled = false;
    busy = false;
  }
}
el('choose').onclick = () => {
  clearTimeout(retryTimer);
  el('connection').textContent = 'Waiting for file selection…';
  el('picker').click();
};
el('picker').oncancel = () => {
  el('connection').textContent = queue.length ? 'Transfer paused' : 'Connected to computer';
};
el('picker').onchange = () => {
  if (!el('picker').files.length) return;
  clearTimeout(retryTimer);
  el('items').replaceChildren();
  queue = Array.from(el('picker').files, createItem);
  el('picker').value = '';
  run();
};
el('resume').onclick = () => run();
el('skip').onclick = () => {
  if (busy || queue.length < 2) return;
  queue.shift().info.textContent = 'Skipped';
  run();
};
window.addEventListener('online', () => { if (!el('resume').hidden) run(); });
start();

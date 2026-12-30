'use strict';
// Local-only bookmarks. No network writes, HTML injection, or automatic history.
(() => {
  const KEY = 'labyrinth.saved.v1';
  const valid = p => typeof p === 'string' && p.length > 0 && p.length <= 8192 && !/[\\:\u0000-\u001f]/.test(p) && p.split('/').every(x => x && x !== '.' && x !== '..');
  const announce = text => { const n = document.getElementById('notice'); if (n) n.textContent = text; };
  const read = () => { try { const v = JSON.parse(localStorage.getItem(KEY) || '[]'); return Array.isArray(v) ? [...new Set(v.filter(valid))].slice(0,300) : []; } catch { return []; } };
  const write = paths => { try { localStorage.setItem(KEY, JSON.stringify(paths)); return true; } catch { announce('Browser storage is unavailable. File was not saved.'); return false; } };
  const save = document.querySelector('[data-save]');
  if (save && valid(save.dataset.save)) {
    const p = save.dataset.save;
    const refresh = () => { const on = read().includes(p); save.textContent = on ? 'Remove saved file' : 'Save file'; save.setAttribute('aria-pressed',String(on)); };
    refresh();
    save.addEventListener('click', () => { const current = read(), on = current.includes(p); if (!on && current.length >= 300) { announce('Saved list is full. Remove an entry first.'); return; } if(write(on ? current.filter(x=>x!==p) : [p,...current])) {refresh();announce(on?'Removed from saved files.':'Saved in this browser.');} });
  }
  const list = document.getElementById('saved-list');
  function render() {
    if (!list) return;
    list.replaceChildren(); const paths = read();
    if (!paths.length) { const p=document.createElement('p');p.textContent='No saved files yet. Open a file and select Save file.';list.append(p);return; }
    for (const path of paths) { const row=document.createElement('div');row.className='saved-row'; const link=document.createElement('a');link.href='/file?'+new URLSearchParams({p:path});link.textContent=path; const button=document.createElement('button');button.className='secondary';button.textContent='Remove';button.addEventListener('click',()=>{if(write(read().filter(x=>x!==path))) {render();announce('Removed from saved files.');}});row.append(link,button);list.append(row); }
  }
  render();
  const copy=document.getElementById('copy-link');
  if(copy) copy.addEventListener('click',async()=>{try {await navigator.clipboard.writeText(location.origin+location.pathname+location.search);announce('Link copied.');}catch{announce('Clipboard unavailable. Copy the address from your browser.');}});
  document.addEventListener('keydown',e=>{if(e.key==='/' && !e.ctrlKey&&!e.metaKey&&!e.altKey&&!['INPUT','TEXTAREA','SELECT'].includes(document.activeElement?.tagName)&&!document.activeElement?.isContentEditable){e.preventDefault();document.getElementById('global-search')?.focus();}});
})();

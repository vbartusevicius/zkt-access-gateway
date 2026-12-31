import '@fontsource/ibm-plex-sans/400.css';
import '@fontsource/ibm-plex-sans/500.css';
import '@fontsource/ibm-plex-sans/600.css';
import './style.css';
import { get, send, sendDevice, setLoginHandler } from './api.js';
import { html } from './html.js';
import {
  change, changeCount, data, discard, doorName, draftKeys, findProblem, loadLive, loadRead, NETWORK_PARAMS, NEW_USER, saveAll,
  startNewUser,
} from './store.js';
import { confirmAction, ICONS, segments, toast, tone } from './ui.js';
import activity from './views/activity.js';
import controller from './views/controller.js';
import doors from './views/doors.js';
import overview from './views/overview.js';
import people from './views/people.js';
import schedules from './views/schedules.js';

const VIEWS = { overview, activity, people, doors, schedules, controller };
const REFRESH_MS = 15000;
const main = document.getElementById('main');
let route = { name: 'overview', param: null };
let busy = '';

// ---------- Theme ----------

const THEMES = [['auto', 'Auto'], ['light', 'Light'], ['dark', 'Dark']];
const theme = () => document.documentElement.dataset.theme ?? 'auto';

function setTheme(name) {
  if (name === 'auto') delete document.documentElement.dataset.theme;
  else document.documentElement.dataset.theme = name;
  localStorage.setItem('theme', name);
  renderSidebar();
}

// ---------- Rendering ----------

function renderSidebar() {
  document.getElementById('nav').innerHTML = html`${Object.entries(VIEWS).map(([name, view]) => html`
    <a class="nav" href="/${name}" ${name === route.name && html`aria-current="page"`}>${ICONS[name]}<span>${view.title}</span></a>`)}`;
  document.getElementById('foot').innerHTML = html`<span class="stat">${data.status.connected
    ? html`${tone('ok')}Controller online` : html`${tone('bad')}Controller offline`}</span>
    ${segments('Theme', 'theme', THEMES, theme())}
    ${data.session.auth_enabled && html`<button class="nav" data-act="logout">Sign out</button>`}`;
}

function renderSaveBar() {
  const count = changeCount();
  document.getElementById('save').innerHTML = busy
    ? html`<div class="save"><span class="spin" aria-hidden="true"></span><b>${busy}</b></div>`
    : html`${count > 0 && html`<div class="save"><b>${count === 1 ? '1 change' : `${count} changes`} not saved</b>
      <button class="btn" data-act="discard">Discard</button>
      <button class="btn go" data-act="save">Save to controller</button></div>`}`;
}

// Redraws the page and puts the keyboard focus and cursor back where they were
function render() {
  const focused = document.activeElement?.closest('#main') && document.activeElement;
  const attributes = ['data-key', 'data-value', 'data-filter', 'data-act', 'data-arg', 'href'];
  const selector = focused && attributes.filter((name) => focused.hasAttribute(name))
    .map((name) => `[${name}="${CSS.escape(focused.getAttribute(name))}"]`).join('');
  const cursor = focused?.type === 'search' || focused?.type === 'text' ? focused.selectionStart : null;
  const openDetails = main.querySelector('details')?.open;

  main.innerHTML = VIEWS[route.name].render(route.param);

  if (openDetails) main.querySelector('details')?.setAttribute('open', '');
  if (selector) {
    const target = main.querySelector(selector);
    target?.focus({ preventScroll: true });
    if (cursor !== null) target?.setSelectionRange(cursor, cursor);
  }
  renderSidebar();
  renderSaveBar();
}

const isTyping = () => document.activeElement?.matches('#main input, #main select');

// ---------- Navigation ----------

function readLocation() {
  const [name, param] = location.pathname.split('/').filter(Boolean);
  route = { name: name in VIEWS ? name : 'overview', param: param ? decodeURIComponent(param) : null };
}

async function show() {
  readLocation();
  const view = VIEWS[route.name];
  const { name } = route;
  document.title = `${view.title} · Access Gateway`;
  if (view.load) await view.load();
  if (route.name !== name) return;  // the person moved on while this page was loading
  render();
  view.reads.filter((path) => !data.reads[path]?.answer && !data.reads[path]?.loading)
    .forEach((path) => loadRead(path).then(() => { if (route.name === name) render(); }));
}

function go(path) {
  history.pushState(null, '', path);
  window.scrollTo(0, 0);
  return show();
}

// ---------- Actions ----------

function edit(key, next) {
  change(key, next);
  render();
}

async function save() {
  const problem = findProblem();
  if (problem) { toast(problem, true); return; }
  const isNetwork = draftKeys().some((key) => NETWORK_PARAMS.includes(key.replace('device/', '')));
  if (isNetwork && !await confirmAction('Change the connection of the controller?',
    'If a value is wrong, this gateway loses the controller and you must fix it on site.', 'Change connection')) return;
  const { savedCount, failures } = await saveAll((step, total) => {
    busy = total ? `Saving ${step} of ${total}…` : 'Reading back from the controller…';
    renderSaveBar();
  }).finally(() => { busy = ''; });
  failures.forEach((failure) => toast(failure, true));
  if (savedCount) toast(savedCount === 1 ? '1 change saved' : `${savedCount} changes saved`);
  if (route.param === NEW_USER && !draftKeys().some((key) => key.startsWith(`user/${NEW_USER}/`))) await go('/people');
  else render();
}

const ACTIONS = {
  save,
  discard() {
    discard();
    if (route.param === NEW_USER) return go('/people');
    return render();
  },
  theme: setTheme,
  async logout() { await send('/logout'); location.assign('/'); },
  async unlock(id) {
    await sendDevice(`/relays/${id}/trigger`);
    toast(`${doorName(id)} is unlocked for 5 seconds`);
  },
  'add-person'(card) {
    startNewUser(card);
    people.showTab('details');
    return go(`/people/${NEW_USER}`);
  },
  async reload() {
    const { reads } = VIEWS[route.name];
    const loading = reads.map((path) => loadRead(path, true));
    render();
    await Promise.all(loading);
    render();
    const failed = reads.map((path) => data.reads[path].error).find(Boolean);
    if (failed) toast(failed, true);
  },
};

async function run(button) {
  const { act, arg } = button.dataset;
  const action = VIEWS[route.name].actions?.[act] ?? ACTIONS[act];
  const label = button.textContent;
  button.disabled = true;
  const slow = setTimeout(() => { button.textContent = 'Working…'; }, 400);
  try {
    await action(arg, { param: route.param, rerender: render, go });
  } catch (error) {
    toast(error.message, true);
  } finally {
    clearTimeout(slow);
    button.disabled = false;
    if (button.textContent === 'Working…') button.textContent = label;
  }
}

document.addEventListener('click', (event) => {
  const button = event.target.closest('button[data-act]');
  if (button) { run(button); return; }
  const option = event.target.closest('button[data-key]');
  if (option) { edit(option.dataset.key, option.dataset.value); return; }
  const link = event.target.closest('a[href^="/"]');
  if (link && !event.metaKey && !event.ctrlKey && !event.shiftKey) {
    event.preventDefault();
    go(link.getAttribute('href'));
  }
});

let filterTimer;
main.addEventListener('input', ({ target }) => {
  if (target.dataset.key) {
    if (busy) return;
    change(target.dataset.key, target.value);
    renderSaveBar();
  } else if (target.dataset.filter) {
    clearTimeout(filterTimer);
    filterTimer = setTimeout(() => VIEWS[route.name].onFilter?.(target.dataset.filter, target.value, render), 250);
  }
});
// Typing only updates the save bar; bars, summaries and names follow when the field is left
main.addEventListener('change', ({ target }) => {
  if (!target.dataset.key) return;
  // Wait for the click or Tab that ended the edit, or it would hit a replaced element
  setTimeout(render, 150);
});

window.addEventListener('popstate', show);
window.addEventListener('beforeunload', (event) => { if (changeCount()) event.preventDefault(); });

// ---------- Start ----------

function showLogin() {
  const dialog = document.getElementById('login');
  if (!dialog.open) dialog.showModal();
}

document.getElementById('login').addEventListener('cancel', (event) => event.preventDefault());
document.getElementById('login-form').addEventListener('submit', async (event) => {
  event.preventDefault();
  const error = document.getElementById('login-error');
  error.textContent = '';
  try {
    await send('/login', Object.fromEntries(new FormData(event.target)));
    discard();
    location.reload();
  } catch (reason) {
    error.textContent = reason.message;
  }
});

async function refresh() {
  if (busy || document.querySelector('dialog[open]')) return;
  try {
    await loadLive();
    await VIEWS[route.name].load?.();
  } catch {
    data.status = { ...data.status, connected: false };
    renderSidebar();
    return;
  }
  if (isTyping()) renderSidebar();
  else render();
}

async function start() {
  data.session = await get('/session');
  if (data.session.auth_enabled && !data.session.logged_in) { showLogin(); return; }
  [data.schemas] = await Promise.all([get('/schemas'), loadLive()]);
  await show();
  setInterval(refresh, REFRESH_MS);
}

setLoginHandler(showLogin);
start().catch((error) => {
  main.innerHTML = html`<div class="notice bad" role="alert"><b>${error.message}</b>
    <button class="btn" onclick="location.reload()">Try again</button></div>`;
});

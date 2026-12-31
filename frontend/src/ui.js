// Building blocks shared by the views. Each input carries data-key, the name of
// the draft value it edits; each button carries data-act, the action it runs.
import { html } from './html.js';
import { describeEvent } from './model.js';
import { data, doorName, isChanged, scheduleIds, scheduleName, value } from './store.js';

const icon = (paths) => html`<svg width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor"
  stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">${paths}</svg>`;

export const ICONS = {
  overview: icon(html`<path d="M4 11l8-7 8 7v9H4z"/><path d="M10 20v-6h4v6"/>`),
  activity: icon(html`<path d="M4 6h16M4 12h16M4 18h10"/>`),
  people: icon(html`<circle cx="12" cy="8" r="4"/><path d="M4 21c1-5 4-7 8-7s7 2 8 7"/>`),
  doors: icon(html`<path d="M6 21V3h12v18"/><path d="M3 21h18"/><path d="M14 12v1"/>`),
  schedules: icon(html`<circle cx="12" cy="12" r="9"/><path d="M12 7v5l3 2"/>`),
  controller: icon(html`<path d="M4 7h9M17 7h3M4 17h3M11 17h9"/><circle cx="15" cy="7" r="2"/><circle cx="9" cy="17" r="2"/>`),
};

export const tone = (name) => html`<i class="tone ${name}" aria-hidden="true"></i>`;

// ---------- Times ----------

const isToday = (date) => date.toDateString() === new Date().toDateString();

export function formatTime(iso) {
  if (!iso) return 'Never';
  const date = new Date(iso);
  const time = date.toLocaleTimeString([], { hour: '2-digit', minute: '2-digit', hourCycle: 'h23' });
  return isToday(date) ? time : `${date.toLocaleDateString([], { day: 'numeric', month: 'short',
    ...(date.getFullYear() !== new Date().getFullYear() && { year: 'numeric' }) })}, ${time}`;
}

export function formatAge(iso) {
  const minutes = Math.floor((Date.now() - new Date(iso)) / 60000);
  if (minutes < 1) return 'just now';
  if (minutes < 60) return `${minutes} min ago`;
  return minutes < 1440 ? `${Math.floor(minutes / 60)} h ago` : `${Math.floor(minutes / 1440)} days ago`;
}

// ---------- Inputs ----------

const SEGMENTS_MAX = 4;
const SEGMENT_TEXT_MAX = 24;

// A few short options are shown side by side, others become a drop-down
export function choice(key, label, options) {
  const current = value(key);
  if (options.length <= SEGMENTS_MAX && options.every(([, text]) => text.length <= SEGMENT_TEXT_MAX)) {
    return html`<div class="seg" role="group" aria-label="${label}">${options.map(([id, text]) => html`
      <button type="button" data-key="${key}" data-value="${id}" aria-pressed="${String(id) === current}">${text}</button>`)}</div>`;
  }
  // Without its own option, an unexpected value would look like the first choice
  const known = options.some(([id]) => String(id) === current);
  return html`<select class="in" data-key="${key}" aria-label="${label}">
    ${!known && html`<option value="${current}" selected>Not set</option>`}
    ${options.map(([id, text]) => html`<option value="${id}" ${String(id) === current && html`selected`}>${text}</option>`)}
  </select>`;
}

export const scheduleOptions = (noneText) => [['0', noneText], ...scheduleIds().map((id) => [id, scheduleName(id)])];

export const field = (label, help, control, key = '') => html`<div class="field">
  <div class="fl"><div class="flab">${label}${key && isChanged(key) && html`<span class="chg">changed</span>`}</div>
  ${help && html`<div class="help">${help}</div>`}</div><div class="fc">${control}</div></div>`;

export const input = (key, label, { type = 'text', placeholder = '', unit = '', min, max } = {}) => {
  const box = html`<input class="in" type="${type}" data-key="${key}" value="${value(key)}" aria-label="${label}"
    placeholder="${placeholder}" autocomplete="${type === 'password' ? 'new-password' : 'off'}"
    ${min !== undefined && html`min="${min}"`} ${max !== undefined && html`max="${max}"`}>`;
  return unit ? html`<div class="unit">${box}<span>${unit}</span></div>` : box;
};

const ON_OFF = [['false', 'Off'], ['true', 'On']];

function specControl(key, spec) {
  if (spec.editable === false) return html`<span>${value(key) || 'Not available'}</span>`;
  if (spec.schedule) return choice(key, spec.label, scheduleOptions(spec.schedule));
  if (spec.choices) return choice(key, spec.label, spec.choices);
  if (spec.type === 'bool') return choice(key, spec.label, ON_OFF);
  if (spec.type === 'password') return input(key, spec.label, { type: 'password', placeholder: 'Not set' });
  if (spec.type === 'int') return input(key, spec.label, { type: 'number', unit: spec.unit, min: spec.min, max: spec.max });
  return input(key, spec.label);
}

// Settings described by the gateway (spec.py), without the ones that could not be read
export function specFields(specs, keyOf, errors = {}) {
  return html`<div class="fields">${specs.map((spec) => field(spec.label, spec.help,
    errors[spec.name] ? html`<span class="help">The controller does not report this</span>` : specControl(keyOf(spec), spec),
    keyOf(spec)))}</div>`;
}

export const segments = (label, action, options, current) => html`<div class="seg" role="group" aria-label="${label}">
  ${options.map(([id, text]) => html`<button type="button" data-act="${action}" data-arg="${id}"
    aria-pressed="${id === current}">${text}</button>`)}</div>`;

// ---------- Blocks ----------

// Shows a controller read: its content, or why it is missing
export function whenRead(path, content) {
  const read = data.reads[path] ?? { loading: true };
  if (read.answer) return content(read.answer);
  if (read.error) {
    return html`<div class="notice bad" role="alert"><div><b>This could not be read from the controller</b>
      <div class="help">${read.error}</div></div><button class="btn" data-act="reload">Try again</button></div>`;
  }
  return html`<p class="help loading"><span class="spin" aria-hidden="true"></span>Reading from the controller…</p>`;
}

export const reloadButton = (path) => {
  const read = data.reads[path];
  const age = read?.answer?.fetched_at ? `Read ${formatAge(read.answer.fetched_at)}` : read?.answer ? 'Read just now' : '';
  return html`<span class="help">${age}</span><button class="btn" data-act="reload" ${read?.loading && html`disabled`}>
    ${read?.loading ? 'Reading…' : 'Read again'}</button>`;
};

export function eventRow(event) {
  const { text, tone: toneName, unknownCard } = describeEvent(event);
  const who = event.user_name || (event.pin ? `Person ${event.pin}` : event.card_id ? `Card ${event.card_id}` : '');
  return { event, text, toneName, unknownCard, who, where: event.door_id ? doorName(event.door_id) : 'Controller' };
}

export const addCardButton = (row) => row.unknownCard
  && html`<button class="btn sm" data-act="add-person" data-arg="${row.event.card_id}">Add person</button>`;

// ---------- Dialogs and messages ----------

function openDialog(content) {
  const dialog = document.createElement('dialog');
  dialog.innerHTML = content;
  document.body.append(dialog);
  dialog.showModal();
  return new Promise((resolve) => {
    dialog.addEventListener('close', () => {
      const form = dialog.querySelector('form');
      resolve(dialog.returnValue === 'ok' ? Object.fromEntries(new FormData(form)) : null);
      dialog.remove();
    });
  });
}

const dialogForm = (title, body, yes, { danger = false, no = 'Cancel' } = {}) => html`<form method="dialog">
  <h2>${title}</h2>${body}<div class="bar end">
  <button class="btn" value="cancel" formnovalidate>${no}</button>
  <button class="btn ${danger ? 'danger solid' : 'go'}" value="ok">${yes}</button></div></form>`;

// Escape and "keep" resolve to false. The safe button comes first, so Enter never deletes.
export const confirmAction = async (title, text, yes, no = 'Cancel') =>
  Boolean(await openDialog(dialogForm(title, html`<p>${text}</p>`, yes, { danger: true, no })));

export const askForm = (title, body, yes) => openDialog(dialogForm(title, body, yes));

export const showList = (title, body) => openDialog(html`<form method="dialog"><h2>${title}</h2>${body}
  <div class="bar end"><button class="btn" value="cancel">Close</button></div></form>`);

export function toast(text, isError = false) {
  const element = document.createElement('div');
  element.className = isError ? 'toast bad' : 'toast';
  element.textContent = text;
  document.getElementById('toasts').append(element);
  setTimeout(() => element.remove(), isError ? 10000 : 4000);
}

// List, add, edit and delete for the small rule tables of the controller,
// built from the table schemas in spec.py
import { sendDevice } from './api.js';
import { html } from './html.js';
import { answerOf, data, doorName, doors, loadRead, scheduleIds, scheduleName } from './store.js';
import { askForm, confirmAction, toast, whenRead } from './ui.js';

const pathOf = (table) => `/tables/${table}`;
const NUMBERS = ['int', 'select'];

// Fields that point at something the gateway knows are picked by name
const PICKS = {
  door: () => doors().map(({ door_id: id }) => [id, doorName(id)]),
  pin: () => data.users.map((user) => [user.pin, user.name || `Person ${user.pin}`]),
  timezone_id: () => scheduleIds().map((id) => [id, scheduleName(id)]),
  event_type: () => Object.entries(data.schemas.event_types),
};
const fieldsOf = (table) => data.schemas.tables[table].fields
  .map((spec) => (PICKS[spec.name] ? { ...spec, choices: PICKS[spec.name]() } : spec));

const isSame = (a, b) => String(a) === String(b);

function cell(spec, value) {
  if (value === undefined || value === '') return '';
  return spec.choices?.find(([id]) => isSame(id, value))?.[1] ?? value;
}

export const rowsPane = (table, help) => {
  const fields = fieldsOf(table);
  return html`<section class="pane"><div class="bar"><h2 class="grow">${data.schemas.tables[table].label}</h2>
    <button class="btn sm" data-act="add-row" data-arg="${table}">Add</button></div><p class="help">${help}</p>
    ${whenRead(pathOf(table), ({ rows }) => (rows.length ? html`<div class="scroll"><table class="t"><thead><tr>
      ${fields.map((spec) => html`<th scope="col">${spec.label}</th>`)}<th scope="col">Action</th></tr></thead><tbody>
      ${rows.map((row, i) => html`<tr>${fields.map((spec) => html`<td>${cell(spec, row[spec.name])}</td>`)}
        <td><div class="bar"><button class="btn sm" data-act="edit-row" data-arg="${table}/${i}">Edit</button>
        <button class="btn sm danger" data-act="delete-row" data-arg="${table}/${i}">Delete</button></div></td></tr>`)}
      </tbody></table></div>` : html`<p class="pad">None yet.</p>`))}</section>`;
};

function optionsOf({ choices, key }, value) {
  if (value === undefined) return choices;
  if (key) return choices.filter(([id]) => isSame(id, value)).concat([[value, value]]).slice(0, 1);  // a key never changes
  return choices.some(([id]) => isSame(id, value)) ? choices : [[value, value], ...choices];
}

function formField(spec, value, isNew) {
  const common = html`class="in" name="${spec.name}" ${spec.key && html`required`} ${spec.key && !isNew && html`readonly`}`;
  const control = spec.choices ? html`<select ${common}>${optionsOf(spec, value).map(([id, text]) => html`
      <option value="${id}" ${isSame(id, value) && html`selected`}>${text}</option>`)}</select>`
    : html`<input ${common} type="${spec.type === 'int' ? 'number' : 'text'}" value="${value}">`;
  return html`<label class="lab">${spec.label}${control}${spec.help && html`<span class="help">${spec.help}</span>`}</label>`;
}

async function saveRow(table, row) {
  const fields = fieldsOf(table);
  const isNew = !row;
  const form = await askForm(`${isNew ? 'Add to' : 'Edit'} ${data.schemas.tables[table].label.toLowerCase()}`,
    fields.map((spec) => formField(spec, row?.[spec.name], isNew)), 'Save to controller');
  if (!form) return;
  const filled = fields.filter((spec) => form[spec.name]);
  await sendDevice(pathOf(table), { data: Object.fromEntries(filled.map((spec) =>
    [spec.name, NUMBERS.includes(spec.type) ? Number(form[spec.name]) : form[spec.name]])) });
  await loadRead(pathOf(table));
  toast('Saved');
}

function find(arg) {
  const [table, index] = arg.split('/');
  return [table, answerOf(pathOf(table)).rows[index]];
}

export const rowActions = {
  async 'add-row'(table, { rerender }) { await saveRow(table); rerender(); },
  async 'edit-row'(arg, { rerender }) { await saveRow(...find(arg)); rerender(); },
  async 'delete-row'(arg, { rerender }) {
    const [table, row] = find(arg);
    const { label } = data.schemas.tables[table];
    const keys = fieldsOf(table).filter((spec) => spec.key).map((spec) => `${spec.label} ${cell(spec, row[spec.name])}`).join(', ');
    if (!await confirmAction(`Delete from ${label.toLowerCase()}?`, `${keys}. This cannot be undone.`, 'Delete', 'Keep')) return;
    await sendDevice(`${pathOf(table)}/row`, { key: row }, 'DELETE');
    await loadRead(pathOf(table));
    rerender();
    toast('Deleted');
  },
};

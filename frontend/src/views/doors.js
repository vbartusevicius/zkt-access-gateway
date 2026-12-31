import { sendDevice } from '../api.js';
import { html } from '../html.js';
import { summarize } from '../model.js';
import { data, DOOR_PARAMS, doorName, doors, scheduleTexts, SCHEDULES, value } from '../store.js';
import { field, input, reloadButton, segments, specFields, toast, whenRead } from '../ui.js';
import { doorState, unlockButton } from './overview.js';

const TABS = [['everyday', 'Everyday'], ['hours', 'Schedules'], ['special', 'Special']];
let tab = 'everyday';

// Says in words what the picked schedule means
function withHours(spec, key) {
  const id = value(key);
  return spec.schedule && Number(id) ? { ...spec, help: `${spec.help}. Now: ${summarize(scheduleTexts(id))}` } : spec;
}

function settings(id, answer) {
  const door = answer.doors.find((item) => item.door_id === id);
  if (!door) return html`<p class="help">The controller reports no settings for this door.</p>`;
  const keyOf = (spec) => `door/${id}/${spec.name}`;
  const specs = data.schemas.door_params.filter((spec) => spec.section === tab).map((spec) => withHours(spec, keyOf(spec)));
  const nameKey = `door/${id}/name`;
  return html`${tab === 'everyday' && field('Door name', 'Kept on the gateway',
    input(nameKey, 'Door name', { placeholder: `Door ${id}` }), nameKey)}
    ${specFields(specs, keyOf, door.param_errors)}`;
}

const doorRow = (selected) => ({ door_id: id }) => html`<tr class="${id === selected ? 'sel' : ''}">
  <th scope="row"><a href="/doors/${id}">${doorName(id)}</a></th><td>${doorState(id)}</td></tr>`;

export default {
  title: 'Doors',
  reads: [DOOR_PARAMS, SCHEDULES],
  render(param) {
    const id = Number(param) || doors()[0]?.door_id;
    const door = doors().find((item) => item.door_id === id);
    return html`<div class="bar"><h1 class="grow">Doors</h1>${reloadButton(DOOR_PARAMS)}
        <button class="btn" data-act="cancel-alarm">Cancel alarm</button></div>
      <div class="split"><div class="list"><table class="t"><thead><tr><th scope="col">Door</th><th scope="col">State</th></tr></thead>
        <tbody>${doors().map(doorRow(id))}</tbody></table></div>
      ${door && html`<aside class="insp" aria-label="Door settings"><div class="bar"><h2 class="grow">${doorName(id)}</h2>${unlockButton(id)}
        ${door.aux_relay_count > 0 && html`<button class="btn sm" data-act="aux" data-arg="${id}">Switch extra output</button>`}</div>
        <div>${segments('Part', 'tab', TABS, tab)}</div>
        ${whenRead(DOOR_PARAMS, (answer) => whenRead(SCHEDULES, () => settings(id, answer)))}</aside>`}</div>`;
  },
  actions: {
    tab: (name, { rerender }) => { tab = name; rerender(); },
    async aux(id) {
      await sendDevice(`/aux/${id}/trigger`);
      toast(`Extra output of ${doorName(id)} is on for 5 seconds`);
    },
    async 'cancel-alarm'() {
      await sendDevice('/device/cancel-alarm');
      toast('Alarm cancelled');
    },
  },
};

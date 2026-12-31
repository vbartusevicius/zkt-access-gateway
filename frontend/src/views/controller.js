import { sendDevice } from '../api.js';
import { html } from '../html.js';
import { rowActions, rowsPane } from '../rows.js';
import { data, DEVICE_PARAMS, FIRST_CARD, SCHEDULES } from '../store.js';
import { confirmAction, reloadButton, showList, specFields, toast, whenRead } from '../ui.js';

const CLOCK_UNSET = '2000-01-01';  // what some models answer when they do not report the time

function statusItems({ params }) {
  const { hw } = data.hardware;
  const clock = params.datetime?.startsWith(CLOCK_UNSET) ? '' : params.datetime?.replace('T', ' ');
  return [
    ['Model', hw.device_name], ['Serial number', params.serial_number], ['Doors', params.lock_count],
    ['Readers', params.reader_count], ['Extra inputs and outputs', `${params.aux_in_count} and ${params.aux_out_count}`],
    ['People', data.status.users_count], ['Controller clock', clock || 'Not reported by this model'],
    ['Home Assistant (MQTT)', data.status.mqtt_connected ? 'Connected' : 'Not connected'],
  ];
}

function section(answer, name, title, help) {
  const specs = data.schemas.device_params.filter((spec) => spec.section === name)
    // The controller model decides which rules exist, so they come with the answer
    .map((spec) => ({ ...spec, choices: answer.choices?.[spec.name] ?? spec.choices }));
  return html`<section class="pane"><h2>${title}</h2>${help && html`<p class="help">${help}</p>`}
    ${specFields(specs, (spec) => `device/${spec.name}`, answer.param_errors)}</section>`;
}

const settings = (answer) => html`<div class="cols">
  <section class="pane"><h2>Status</h2><dl>${statusItems(answer).map(([label, text]) => html`<div><dt>${label}</dt><dd>${text}</dd></div>`)}</dl>
    <div class="bar"><button class="btn" data-act="set-clock">Set clock</button>
      <button class="btn" data-act="find">Find controllers</button>
      <button class="btn danger" data-act="restart">Restart controller</button></div></section>
  ${section(answer, 'network', 'Network', 'A wrong value disconnects the controller from this gateway.')}
  ${section(answer, 'rules', 'Rules between doors')}
  ${section(answer, 'clock', 'Daylight saving')}
  ${section(answer, 'advanced', 'Advanced')}</div>`;

export default {
  title: 'Controller',
  reads: [DEVICE_PARAMS, FIRST_CARD, SCHEDULES, '/tables/MultiCard', '/tables/InOutFun'],
  render: () => html`<div class="bar"><h1 class="grow">Controller</h1>${reloadButton(DEVICE_PARAMS)}</div>
    ${whenRead(DEVICE_PARAMS, settings)}
    ${rowsPane('FirstCard', 'People whose first swipe of the day unlocks a door for everyone.')}
    ${rowsPane('MultiCard', 'Groups of people who must swipe together to open a door.')}
    ${rowsPane('InOutFun', 'When something happens, the controller switches an output by itself.')}`,
  actions: {
    ...rowActions,
    async 'set-clock'() {
      await sendDevice('/device/sync-time');
      toast('The controller now has the time of the gateway');
    },
    async restart() {
      const sure = await confirmAction('Restart the controller?',
        'Cards and passwords do not work until it is back, usually within a minute.', 'Restart controller');
      if (!sure) return;
      await sendDevice('/device/reboot');
      toast('The controller is restarting');
    },
    async find() {
      const { devices } = await sendDevice('/device/search');
      showList('Controllers on this network', devices.length
        ? html`<dl>${devices.map((item) => html`<div><dt>${item.ip}</dt><dd>${item.model}, ${item.serial_number}<br>${item.mac}</dd></div>`)}</dl>`
        : html`<p>No controller answered. Docker hides the network by default, see “Network search” in the README.</p>`);
    },
  },
};

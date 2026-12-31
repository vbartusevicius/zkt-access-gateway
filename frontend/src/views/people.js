import { html } from '../html.js';
import { NO_ACCESS, SEVERAL, summarize } from '../model.js';
import {
  ACCESS, SCHEDULES, accessRows, answerOf, data, deleteUser, discard, doorName, doors, loadLive, loadRead, NEW_USER,
  scheduleIds, scheduleName, scheduleTexts, value,
} from '../store.js';
import { choice, confirmAction, field, formatTime, input, scheduleOptions, segments, toast, whenRead } from '../ui.js';

let search = '';
let tab = 'access';

// [{schedule: 'Work hours', doors: ['Front', 'Office']}], one line per schedule
function accessSummary(pin) {
  if (!answerOf(ACCESS) || !answerOf(SCHEDULES)) return '';
  const lines = scheduleIds().map((id) => {
    const rows = accessRows(pin).filter((row) => Number(row.timezone_id) === id);
    const names = doors().filter(({ door_id: door }) => rows.some((row) => row.doors & (1 << (door - 1))));
    if (!names.length) return '';
    const text = names.length === doors().length && names.length > 1 ? 'All doors'
      : names.map(({ door_id: door }) => doorName(door)).join(', ');
    return html`<div>${text}<span class="sub">${scheduleName(id)}</span></div>`;
  }).filter(Boolean);
  return lines.length ? lines : html`<span class="help">No doors</span>`;
}

const personRow = (selected) => (user) => html`<tr class="${user.pin === selected ? 'sel' : ''}">
  <th scope="row"><a href="/people/${user.pin}">${user.name || `Person ${user.pin}`}</a></th>
  <td class="num opt">${user.pin}</td><td class="num opt">${user.card || 'No card'}</td>
  <td>${accessSummary(user.pin)}</td><td class="opt">${formatTime(user.last_used)}</td></tr>`;

function doorField(pin, door) {
  const key = `user/${pin}/access.${door}`;
  const schedule = value(key);
  const hours = schedule === NO_ACCESS ? 'This person cannot open this door'
    : schedule === SEVERAL ? 'Uses several schedules at once. Pick one to replace them'
      : `Can enter: ${summarize(scheduleTexts(schedule))}`;
  return field(doorName(door), hours, choice(key, `Schedule for ${doorName(door)}`, scheduleOptions('No access')), key);
}

const accessTab = (pin) => whenRead(ACCESS, () => whenRead(SCHEDULES, () => html`
  <div class="tip"><b>Pick a schedule for each door</b>
    <p>A schedule is a weekly timetable, such as work hours. The door opens for this person only during its hours.
    One schedule can be used by many people, and changing it changes the hours for all of them.</p>
    ${scheduleIds().length < 2 && html`<p>You have one schedule so far. Add another to limit when people can enter.</p>`}
    <a href="/schedules">See and edit schedules</a></div>
  <div class="fields">${doors().map(({ door_id: door }) => doorField(pin, door))}</div>
  ${value(`user/${pin}/super_authorize`) === 'true'
    && html`<p class="help">This person can open doors at any time, so the schedules above do not limit them.</p>`}`));

function detailsTab(pin) {
  const key = (name) => `user/${pin}/${name}`;
  const lastCard = data.events.find((event) => event.card_id && !data.users.some((user) => user.card === event.card_id));
  const text = (name, label, help, options) => field(label, help, input(key(name), label, options), key(name));
  return html`<div class="fields">
    ${text('name', 'Name', 'Kept on the gateway, the controller has no names')}
    ${pin === NEW_USER && text('pin', 'Person number', 'Unique, 1 to 65534. It cannot be changed later')}
    ${text('card', 'Card number', '', { placeholder: 'No card' })}
    ${lastCard && html`<button class="link" type="button" data-key="${key('card')}" data-value="${lastCard.card_id}">
      Use the last unknown card, ${lastCard.card_id}</button>`}
    ${text('password', 'Keypad password', 'Up to 8 digits', { type: 'password', placeholder: 'Not set' })}
    ${text('group', 'Group number', 'Only used when several people must swipe together')}</div>`;
}

function limitsTab(pin) {
  const key = (name) => `user/${pin}/${name}`;
  return html`<div class="fields">
    ${field('Valid from', '', input(key('start_time'), 'Valid from', { type: 'date' }), key('start_time'))}
    ${field('Valid until', 'Empty means no end date', input(key('end_time'), 'Valid until', { type: 'date' }), key('end_time'))}
    ${field('Can open doors at any time', 'Ignores schedules and door rules',
    choice(key('super_authorize'), 'Can open doors at any time', [['false', 'No'], ['true', 'Yes']]), key('super_authorize'))}</div>`;
}

const TABS = { access: ['Door access', accessTab], details: ['Details', detailsTab], limits: ['Limits', limitsTab] };

function panel(pin) {
  const user = data.users.find((item) => item.pin === pin);
  if (!user && pin !== NEW_USER) {
    return html`<h2>Nobody selected</h2><p class="help">Choose a name to change their doors, card or dates.</p>`;
  }
  const name = value(`user/${pin}/name`) || (user ? `Person ${pin}` : 'New person');
  return html`<a class="back" href="/people">Back to the list</a>
    <div><h2>${name}</h2><p class="help">${user ? `Number ${pin}, last seen ${user.last_used ? formatTime(user.last_used) : 'never'}` : 'Not saved yet'}</p></div>
    <div>${segments('Part', 'tab', Object.entries(TABS).map(([id, [label]]) => [id, label]), tab)}</div>
    ${TABS[tab][1](pin)}
    <div>${user ? html`<button class="btn danger" data-act="remove-person" data-arg="${pin}">Remove person</button>`
    : html`<button class="btn" data-act="cancel-new">Cancel</button>`}</div>`;
}

export default {
  title: 'People',
  reads: [ACCESS, SCHEDULES],
  render(selected) {
    const needle = search.toLowerCase();
    const users = data.users
      .filter((user) => `${user.name} ${user.pin} ${user.card}`.toLowerCase().includes(needle))
      .sort((a, b) => (a.name || '\uffff').localeCompare(b.name || '\uffff') || a.pin - b.pin);
    const pin = selected ?? (matchMedia('(min-width: 1100px)').matches ? users[0]?.pin : null);
    return html`<div class="bar"><h1 class="grow">People</h1>
        <button class="btn go" data-act="add-person">Add person</button></div>
      <div class="split ${selected && 'open'}"><div class="list">
        <input class="in" type="search" data-filter="q" value="${search}" aria-label="Search people"
          placeholder="Search a name, number or card">
        <table class="t"><thead><tr><th scope="col">Name</th><th scope="col" class="opt">Number</th>
          <th scope="col" class="opt">Card</th><th scope="col">Doors and schedule</th><th scope="col" class="opt">Last seen</th></tr></thead>
          <tbody>${users.map(personRow(pin))}</tbody></table>
        <p class="help pad">${users.length === data.users.length ? `${users.length} people`
    : `${users.length} of ${data.users.length} people`}</p></div>
      <aside class="insp" aria-label="Person">${panel(pin)}</aside></div>`;
  },
  showTab(name) { tab = name; },
  onFilter(_, text, rerender) { search = text; rerender(); },
  actions: {
    tab: (name, { rerender }) => { tab = name; rerender(); },
    'cancel-new': (_, { go }) => { discard(`user/${NEW_USER}/`); go('/people'); },
    async 'remove-person'(pin, { go }) {
      const name = value(`user/${pin}/name`) || `person ${pin}`;
      const sure = await confirmAction(`Remove ${name}?`,
        'Their card and password stop working on every door right away. Past activity stays in the log. This cannot be undone.',
        `Remove ${name}`, 'Keep');
      if (!sure) return;
      await deleteUser(pin);
      discard(`user/${pin}/`);
      await loadLive();
      go('/people');
      toast(`${name} removed`);
      await loadRead(ACCESS);
    },
  },
};

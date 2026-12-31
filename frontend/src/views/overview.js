import { get } from '../api.js';
import { html } from '../html.js';
import { activityPerDay, localDay, peopleToCheck, shiftDays } from '../model.js';
import { data, doorName, doors } from '../store.js';
import { addCardButton, eventRow, formatTime, tone } from '../ui.js';

const CHART_DAYS = 7;
let dailyCounts = [];

const STATES = { open: ['warn', 'Open'], closed: ['ok', 'Closed'] };

export function doorState(id) {
  const [toneName, text] = STATES[data.status.door_contacts?.[id]] ?? ['dim', 'No sensor data'];
  return html`<span class="st">${tone(toneName)}${text}</span>`;
}

export const unlockButton = (id) => html`<button class="btn sm" data-act="unlock" data-arg="${id}"
  aria-label="Unlock ${doorName(id)}">Unlock</button>`;

function doorRow({ door_id: id }) {
  const last = data.events.find((event) => event.door_id === id);
  const row = last && eventRow(last);
  return html`<tr><th scope="row"><a href="/doors/${id}">${doorName(id)}</a></th>
    <td>${doorState(id)}<span class="sub">${row ? `${row.who || row.text}, ${formatTime(last.timestamp)}` : 'Nothing yet'}</span></td>
    <td>${unlockButton(id)}</td></tr>`;
}

const doorsPane = () => html`<section class="pane"><h2>${doors().length === 1 ? 'Door' : 'Doors'}</h2>
  <table class="t plain"><tbody>${doors().map(doorRow)}</tbody></table></section>`;

function chartPane() {
  const days = activityPerDay(dailyCounts, new Date(), CHART_DAYS);
  const most = Math.max(1, ...days.map((day) => day.openings));
  const refused = days.reduce((sum, day) => sum + day.refused, 0);
  const label = (day, i) => (i === days.length - 1 ? 'Today' : day.date.toLocaleDateString('en', { weekday: 'short' }));
  return html`<section class="pane"><h2>Door openings, last ${CHART_DAYS} days</h2>
    <ul class="chart">${days.map((day, i) => html`<li title="${day.day}"><span class="help">${label(day, i)}</span>
      <b>${day.openings}</b><i style="height:${(day.openings / most) * 100}px"></i></li>`)}</ul>
    <p class="help">${refused ? `${refused} refused ${refused === 1 ? 'try' : 'tries'} in these days` : 'Nobody was refused in these days'}</p></section>`;
}

const PEOPLE_SHOWN = 5;

const checkItem = (title, help, users) => users.length > 0 && html`<li><b>${title}</b><p class="help">${help}</p>
  <p>${users.slice(0, PEOPLE_SHOWN).map((user, i) => html`${i > 0 && ', '}<a href="/people/${user.pin}">${user.name || `Person ${user.pin}`}</a>`)}
  ${users.length > PEOPLE_SHOWN && html`<a href="/people">and ${users.length - PEOPLE_SHOWN} more</a>`}</p></li>`;

function checksPane() {
  const { unused, ending, unnamed } = peopleToCheck(data.users, new Date());
  const items = [
    checkItem('Not seen for 6 months', 'Their cards may still work. Remove people who no longer need to come in', unused),
    checkItem('Access ends within 30 days or has ended', 'Set a new date under Limits, or remove them', ending),
    checkItem('No name yet', 'With a name, the activity log says who came in', unnamed),
  ].filter(Boolean);
  return html`<section class="pane"><h2>Worth checking</h2>
    ${items.length ? html`<ul class="checks">${items}</ul>` : html`<p class="help">Nothing right now.</p>`}</section>`;
}

// The latest refused card, until somebody gets it
function unknownCard() {
  const row = data.events.map(eventRow).find((item) => item.unknownCard);
  if (!row || data.users.some((user) => user.card === row.event.card_id)) return '';
  return html`<div class="notice"><div><b>An unknown card was refused at ${row.where}, ${formatTime(row.event.timestamp)}</b>
    <div class="help">Card ${row.event.card_id}</div></div>
    <button class="btn" data-act="add-person" data-arg="${row.event.card_id}">Add person with this card</button></div>`;
}

const activityItem = (row) => html`<li class="ev"><time>${formatTime(row.event.timestamp)}</time>${tone(row.toneName)}
  <div class="et">${row.who && html`<b>${row.who}</b>`}<span>${row.text}</span></div>
  <span class="ed">${row.where}</span>${addCardButton(row)}</li>`;

export default {
  title: 'Overview',
  reads: [],
  async load() {
    const firstDay = localDay(shiftDays(new Date(), 1 - CHART_DAYS));
    dailyCounts = (await get(`/events/daily?first_day=${firstDay}`)).counts;
  },
  render() {
    if (!data.hardware.hw.ip) {
      return html`<h1>Overview</h1><div class="notice"><b>Waiting for the first answer from the controller</b>
        <span class="help">This page updates by itself. If nothing happens, check ZKT_CONNSTR and the network.</span></div>`;
    }
    return html`<h1>Overview</h1>${unknownCard()}
      <div class="cols"><div class="stack">${doorsPane()}${checksPane()}</div>
      <div class="stack">${chartPane()}
      <section class="pane"><div class="bar"><h2 class="grow">Latest activity</h2><a href="/activity">Open the log</a></div>
        <ul>${data.events.slice(0, 8).map(eventRow).map(activityItem)}</ul>
        ${!data.events.length && html`<p class="help">Nobody has used a door yet.</p>`}</section></div></div>`;
  },
};

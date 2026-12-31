import { get } from '../api.js';
import { html } from '../html.js';
import { EVENT_KINDS } from '../model.js';
import { data, doorName, doors } from '../store.js';
import { addCardButton, eventRow, formatTime, segments, tone } from '../ui.js';

const PAGE = 200;
const LIMIT_MAX = 1000;  // the most the gateway returns
const NO_FILTERS = { kind: 'Everything', door: '', type: '', from: '', to: '', q: '', limit: PAGE };

let filters = { ...NO_FILTERS };
let events = [];

function query() {
  const params = new URLSearchParams({ limit: filters.limit });
  const types = filters.type ? [filters.type] : EVENT_KINDS[filters.kind];
  types.forEach((type) => params.append('event_type', type));
  if (filters.door) params.set('door_id', filters.door);
  if (filters.q) params.set('q', filters.q);
  if (filters.from) params.set('dt_from', `${filters.from}T00:00:00`);
  if (filters.to) params.set('dt_to', `${filters.to}T23:59:59`);
  return params;
}

const eventTableRow = (row) => html`<tr><td class="num">${formatTime(row.event.timestamp)}</td><td>${row.where}</td>
  <th scope="row">${row.who}${row.event.user_name && row.event.card_id
    && html`<span class="sub">Card ${row.event.card_id}</span>`}</th>
  <td><span class="st">${tone(row.toneName)}${row.text}</span>${addCardButton(row)}</td>
  <td class="opt">${row.event.entry_exit === 'exit' ? 'Out' : row.event.entry_exit === 'entry' ? 'In' : ''}</td></tr>`;

const isFiltered = () => Object.keys(NO_FILTERS).some((name) => name !== 'limit' && filters[name] !== NO_FILTERS[name]);

async function apply(changes, rerender) {
  filters = { ...filters, limit: PAGE, ...changes };
  await view.load();
  rerender();
}

const view = {
  title: 'Activity',
  reads: [],
  async load() { events = (await get(`/events?${query()}`)).events; },
  render() {
    const types = Object.entries(data.schemas.event_types).sort((a, b) => a[1].localeCompare(b[1]));
    const doorOptions = [['', 'All doors'], ...doors().map(({ door_id: id }) => [String(id), doorName(id)])];
    return html`<h1>Activity</h1>
      <div class="bar"><input class="in grow" type="search" data-filter="q" value="${filters.q}"
        aria-label="Search activity" placeholder="Search a name, card or number">
        ${segments('Kind of event', 'kind', Object.keys(EVENT_KINDS).map((kind) => [kind, kind]), filters.kind)}</div>
      ${doorOptions.length > 2 && html`<div>${segments('Door', 'door', doorOptions, filters.door)}</div>`}
      <details ${(filters.type || filters.from || filters.to) && html`open`}><summary>Dates and exact event</summary><div class="bar">
        <label class="lab">From<input class="in" type="date" data-filter="from" value="${filters.from}"></label>
        <label class="lab">To<input class="in" type="date" data-filter="to" value="${filters.to}"></label>
        <label class="lab grow">Exact event<select class="in" data-filter="type"><option value="">Any</option>
          ${types.map(([code, text]) => html`<option value="${code}" ${code === filters.type && html`selected`}>${text}</option>`)}
        </select></label></div></details>
      ${events.length ? html`<div class="scroll"><table class="t"><thead><tr><th scope="col">Time</th><th scope="col">Door</th>
          <th scope="col">Who</th><th scope="col">What happened</th><th scope="col" class="opt">Direction</th></tr></thead>
          <tbody>${events.map(eventRow).map(eventTableRow)}</tbody></table></div>`
    : html`<div class="notice"><b>${isFiltered() ? 'Nothing matches these filters' : 'Nobody has used a door yet'}</b></div>`}
      <div class="bar">${isFiltered() && html`<button class="btn" data-act="clear">Clear filters</button>`}
        ${events.length === filters.limit && filters.limit < LIMIT_MAX
          && html`<button class="btn" data-act="more">Show more</button>`}</div>`;
  },
  actions: {
    kind: (kind, { rerender }) => apply({ kind, type: '' }, rerender),
    door: (door, { rerender }) => apply({ door }, rerender),
    clear: (_, { rerender }) => apply(NO_FILTERS, rerender),
    more: (_, { rerender }) => apply({ limit: LIMIT_MAX }, rerender),
  },
  onFilter: (name, text, rerender) => apply({ [name]: text }, rerender),
};

export default view;

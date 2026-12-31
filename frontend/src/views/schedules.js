import { html } from '../html.js';
import { bars, DAYS, summarize } from '../model.js';
import { rowActions, rowsPane } from '../rows.js';
import {
  ACCESS, deleteSchedule, DOOR_PARAMS, FIRST_CARD, isScheduleUsageKnown, loadLive, loadRead, scheduleIds, scheduleName, SCHEDULES,
  scheduleTexts, scheduleUsers, startNewSchedule, value,
} from '../store.js';
import { askForm, confirmAction, field, input, reloadButton, toast, whenRead } from '../ui.js';

function dayRow(id, [day, label]) {
  const key = `schedule/${id}/${day}`;
  return html`<div class="day"><span>${label}</span><div class="track" aria-hidden="true">${bars(value(key)).map(({ left, width }) =>
    html`<i style="left:${left}%;width:${width}%"></i>`)}</div>${input(key, `${label} hours`, { placeholder: 'Closed' })}</div>`;
}

function usage(id) {
  if (!isScheduleUsageKnown()) return 'Not known yet who uses it';
  const parts = scheduleUsers(id);
  return parts.length ? `Used by ${parts.join(', ')}` : 'Not used yet';
}

const editor = (id) => {
  const nameKey = `schedule/${id}/name`;
  return html`<section class="pane"><div class="bar"><h2 class="grow">${scheduleName(id)}</h2>
      <button class="btn sm danger" data-act="delete-schedule" data-arg="${id}">Delete schedule</button></div>
    <p class="help">${usage(id)}. ${summarize(scheduleTexts(id))}.</p>
    ${field('Name', 'Kept on the gateway', input(nameKey, 'Schedule name', { placeholder: `Schedule ${id}` }), nameKey)}
    <div class="week"><div class="day axis" aria-hidden="true"><span></span><div class="hours">
      <span>00</span><span>06</span><span>12</span><span>18</span><span>24</span></div><span></span></div>
    ${DAYS.map((day) => dayRow(id, day))}</div>
    <p class="help">Write hours like 07:00-12:00, 13:00-18:00, up to three periods a day. Leave a day empty to keep it closed.</p></section>`;
};

export default {
  title: 'Schedules',
  reads: [SCHEDULES, ACCESS, DOOR_PARAMS, FIRST_CARD, '/tables/Holiday'],
  render(param) {
    const ids = scheduleIds();
    const id = ids.includes(Number(param)) ? Number(param) : ids[0];
    return html`<div class="bar"><h1 class="grow">Schedules</h1>${reloadButton(SCHEDULES)}
        <button class="btn go" data-act="add-schedule">Add schedule</button></div>
      <p class="help lead">A schedule is a weekly timetable. Pick one for a person under People, Door access, or for a door under Doors.</p>
      ${whenRead(SCHEDULES, () => html`<nav class="seg" aria-label="Schedules">${ids.map((item) => html`
        <a href="/schedules/${item}" ${item === id && html`aria-current="page"`}>${scheduleName(item)}</a>`)}</nav>
        ${id ? editor(id) : html`<div class="notice"><b>There are no schedules yet</b></div>`}`)}
      ${rowsPane('Holiday', 'On these dates the schedules use their holiday hours instead of the weekday.')}`;
  },
  actions: {
    ...rowActions,
    async 'add-schedule'(_, { go }) {
      const form = await askForm('Add a schedule', html`<label class="lab">Name
        <input class="in" name="name" required maxlength="60" placeholder="Work hours"></label>
        <p class="help">It starts with Monday to Friday, 08:00 to 18:00. Change the hours, then save.</p>`, 'Add');
      if (form) go(`/schedules/${startNewSchedule(form.name)}`);
    },
    async 'delete-schedule'(id, { go }) {
      const name = scheduleName(id);
      if (!isScheduleUsageKnown()) throw new Error('Not known yet who uses this schedule. Press Read again, then try once more');
      const users = scheduleUsers(id);
      if (users.length) {
        toast(`${name} is used by ${users.join(', ')}. Give them another schedule first`, true);
        return;
      }
      if (!await confirmAction(`Delete ${name}?`, 'Nobody uses this schedule. This cannot be undone.', `Delete ${name}`, 'Keep')) return;
      await deleteSchedule(id);
      await Promise.all([loadLive(), loadRead(SCHEDULES)]);
      go('/schedules');
      toast(`${name} deleted`);
    },
  },
};

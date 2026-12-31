// Pure rules for schedules, door access and events. No DOM, no network.

export const DAYS = [
  ['mon', 'Monday'], ['tue', 'Tuesday'], ['wed', 'Wednesday'], ['thu', 'Thursday'],
  ['fri', 'Friday'], ['sat', 'Saturday'], ['sun', 'Sunday'],
  ['hol1', 'Holiday type 1'], ['hol2', 'Holiday type 2'], ['hol3', 'Holiday type 3'],
];
const WEEK = DAYS.slice(0, 7).map(([day]) => day);
const PERIODS = [1, 2, 3];
const ALL_DAY = '00:00-23:59';

// ---------- Schedules ----------

// Timezone row -> "07:00-12:00, 13:00-18:00"; a closed day is ''
export function dayText(row, day) {
  return PERIODS
    .map((n) => row[`${day}_time${n}`])
    .filter((period) => period && period[0] !== period[1])
    .map(([start, end]) => `${start.slice(0, 5)}-${end.slice(0, 5)}`)
    .join(', ');
}

// "7:00-12:00, 13:00-18:00" -> [['07:00','12:00'], ...], or null when it is not valid
export function parseDay(text) {
  const parts = text.split(',').map((part) => part.trim()).filter(Boolean);
  const periods = [];
  for (const part of parts) {
    const match = part.match(/^(\d{1,2}):(\d{2})\s*[-–]\s*(\d{1,2}):(\d{2})$/);
    if (!match) return null;
    const start = `${match[1].padStart(2, '0')}:${match[2]}`;
    let end = `${match[3].padStart(2, '0')}:${match[4]}`;
    if (end === '24:00') end = '23:59';  // the controller has no 24:00
    if (match[2] > '59' || match[4] > '59' || end > '23:59' || start >= end) return null;
    periods.push([start, end]);
  }
  periods.sort();
  const overlap = periods.some(([start], i) => i > 0 && start <= periods[i - 1][1]);
  return overlap || periods.length > PERIODS.length ? null : periods;
}

// Every period is sent, because the controller keeps the ones that are left out
export function scheduleRow(id, texts) {
  const row = { timezone_id: String(id) };
  for (const [day] of DAYS) {
    const periods = parseDay(texts[day]);
    for (const n of PERIODS) row[`${day}_time${n}`] = periods[n - 1] ?? ['00:00', '00:00'];
  }
  return row;
}

// {mon: '07:00-18:00', ...} -> "Mon–Fri 07:00–18:00, Sat 09:00–14:00"
export function summarize(texts) {
  if (WEEK.every((day) => texts[day] === ALL_DAY)) return 'All day, every day';
  const runs = [];
  WEEK.forEach((day, i) => {
    const last = runs.at(-1);
    if (last?.text === texts[day]) last.end = i;
    else runs.push({ start: i, end: i, text: texts[day] });
  });
  const short = (i) => DAYS[i][1].slice(0, 3);
  const open = runs.filter((run) => run.text).map(({ start, end, text }) => {
    const days = start === end ? short(start) : `${short(start)}–${short(end)}`;
    return `${days} ${text === ALL_DAY ? 'all day' : text.replaceAll('-', '–').replaceAll(',', ' and')}`;
  });
  return open.join(', ') || 'Never on normal weekdays';
}

export function bars(text) {
  const minutes = (time) => Number(time.slice(0, 2)) * 60 + Number(time.slice(3));
  return (parseDay(text) ?? []).map(([start, end]) => ({
    left: minutes(start) / 14.4, width: (minutes(end) - minutes(start)) / 14.4,
  }));
}

// ---------- Door access ----------

export const NO_ACCESS = '0';
export const SEVERAL = 'several';
const bit = (door) => 1 << (door - 1);

// UserAuthorize rows of one user -> schedule ID, NO_ACCESS or SEVERAL for a door
export function doorSchedule(rows, door) {
  const hits = rows.filter((row) => row.doors & bit(door));
  if (hits.length > 1) return SEVERAL;
  return hits.length ? String(hits[0].timezone_id) : NO_ACCESS;
}

// Apply {door: schedule ID} on top of the current rows. Doors that are not
// mentioned keep their access, also the ones this page does not show.
export function changeAccess(rows, changes) {
  const masks = new Map(rows.map((row) => [Number(row.timezone_id), row.doors]));
  for (const [door, schedule] of Object.entries(changes)) {
    for (const [id, mask] of masks) masks.set(id, mask & ~bit(door));
    const id = Number(schedule);
    if (id) masks.set(id, (masks.get(id) ?? 0) | bit(door));
  }
  return [...masks].filter(([, mask]) => mask).map(([timezone_id, doors]) => ({ timezone_id, doors }));
}

// ---------- Events ----------

const UNKNOWN_CARD = 27;
const range = (from, to) => Array.from({ length: to - from + 1 }, (_, i) => from + i);
const DURESS = [101, 103];
const REFUSED = range(20, 36);  // 28 is a door alert, see below
const ALERTS = [28, 37, ...DURESS, 102, 220, 221];
const ENTRIES = [...range(0, 5), 8, ...range(14, 19), 202, 203];

export const EVENT_KINDS = {
  Everything: [],
  Entries: ENTRIES,
  Refused: REFUSED.filter((code) => !ALERTS.includes(code)),
  Alerts: ALERTS,
};

// Everyday events in plain words; the rest use the gateway's own description
const PLAIN = {
  8: 'Unlocked remotely',
  12: 'Extra output turned on',
  13: 'Extra output turned off',
  22: 'Refused, outside the schedule',
  23: 'Refused, no access to this door',
  [UNKNOWN_CARD]: 'Refused, unknown card',
  28: 'Door left open too long',
  29: 'Refused, card expired',
  102: 'Door forced open',
  200: 'Door opened',
  201: 'Door closed',
  202: 'Opened with the exit button',
  206: 'Controller started',
};

export function describeEvent(event) {
  const code = event.event_type;
  const text = code === 0 ? (event.entry_exit === 'exit' ? 'Left' : 'Entered') : PLAIN[code] ?? event.description;
  const tone = EVENT_KINDS.Refused.includes(code) || DURESS.includes(code) || code === 102 ? 'bad'
    : ALERTS.includes(code) ? 'warn' : ENTRIES.includes(code) ? 'ok' : 'dim';
  return { text, tone, unknownCard: code === UNKNOWN_CARD && Boolean(event.card_id) };
}

// ---------- Overview ----------

const pad = (number) => String(number).padStart(2, '0');
export const localDay = (date) => `${date.getFullYear()}-${pad(date.getMonth() + 1)}-${pad(date.getDate())}`;
export const shiftDays = (date, days) => new Date(date.getFullYear(), date.getMonth(), date.getDate() + days);

// The last days up to today, also the ones without events: [{day, date, openings, refused}]
export function activityPerDay(counts, now, days) {
  const total = (day, codes) => counts.filter((item) => item.day === day && codes.includes(item.event_type))
    .reduce((sum, item) => sum + item.count, 0);
  return Array.from({ length: days }, (_, i) => {
    const date = shiftDays(now, i + 1 - days);
    const day = localDay(date);
    return { day, date, openings: total(day, EVENT_KINDS.Entries), refused: total(day, EVENT_KINDS.Refused) };
  });
}

const UNUSED_DAYS = 180;
const ENDING_DAYS = 30;

// People the owner should look at. Someone never seen is left out: they may be
// new, or their last visit is older than the log.
export function peopleToCheck(users, now) {
  const unusedBefore = localDay(shiftDays(now, -UNUSED_DAYS));
  const endingUntil = localDay(shiftDays(now, ENDING_DAYS));
  return {
    unused: users.filter((user) => user.last_used && user.last_used.slice(0, 10) < unusedBefore),
    ending: users.filter((user) => user.end_time && user.end_time.slice(0, 10) <= endingUntil),
    unnamed: users.filter((user) => !user.name),
  };
}

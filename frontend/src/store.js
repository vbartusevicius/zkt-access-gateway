// What the gateway knows (data) and what the person changed but did not save yet
// (drafts). A draft key names one value: "user/5/card", "door/1/lock_driver_time",
// "schedule/2/mon", "device/interlock".
import { get, readDevice, send, sendDevice } from './api.js';
import { DAYS, changeAccess, dayText, doorSchedule, NO_ACCESS, parseDay, scheduleRow } from './model.js';

export const NEW_USER = 'new';

export const data = {
  schemas: null, status: {}, hardware: { hw: {}, doors: [] }, users: [], events: [],
  names: { door: {}, schedule: {} },
  reads: {},  // controller reads by path: {answer, error, loading}
};

// ---------- Loading ----------

export async function loadLive() {
  const [status, hardware, users, events, names] = await Promise.all([
    get('/status'), get('/hardware'), get('/users'), get('/events?limit=50'), get('/names'),
  ]);
  Object.assign(data, { status, hardware, users: users.users, events: events.events, names });
}

export const ACCESS = '/tables/UserAuthorize';
export const SCHEDULES = '/tables/Timezone';
export const DOOR_PARAMS = '/doors/params';
export const DEVICE_PARAMS = '/device/params';
export const FIRST_CARD = '/tables/FirstCard';

export async function loadRead(path, refresh = false) {
  const read = (data.reads[path] ??= {});
  read.loading = true;
  try {
    read.answer = await readDevice(path, refresh);
    read.error = '';
  } catch (error) {
    read.error = error.message;
  }
  read.loading = false;
}

export const answerOf = (path) => data.reads[path]?.answer;

// ---------- Lookups ----------

export const doors = () => data.hardware.doors.filter((door) => door.active);
export const doorName = (id) => data.names.door[id] || `Door ${id}`;
export const accessRows = (pin) => (answerOf(ACCESS)?.rows ?? []).filter((row) => String(row.pin) === String(pin));

const savedSchedule = (id) => answerOf(SCHEDULES)?.rows.find((row) => String(row.timezone_id) === String(id));

export function scheduleIds() {
  const ids = new Set((answerOf(SCHEDULES)?.rows ?? []).map((row) => Number(row.timezone_id)));
  for (const key of drafts.keys()) if (key.startsWith('schedule/')) ids.add(Number(key.split('/')[1]));
  return [...ids].sort((a, b) => a - b);
}

export const scheduleTexts = (id) => Object.fromEntries(DAYS.map(([day]) => [day, value(`schedule/${id}/${day}`)]));

export function scheduleName(id) {
  const name = value(`schedule/${id}/name`);
  if (name) return name;
  const always = DAYS.every(([day]) => value(`schedule/${id}/${day}`) === '00:00-23:59');
  return always ? 'Always' : `Schedule ${id}`;
}

// ---------- Drafts ----------

const drafts = new Map();

const NEW_USER_VALUES = { group: '1', super_authorize: false };
const DATE_FIELDS = ['start_time', 'end_time'];
// The controller reports "0" for a password that is not set
const password = (text) => (text === '0' ? '' : text);
const isPassword = (specs, name) => specs.find((spec) => spec.name === name)?.type === 'password';

function saved(key) {
  const [kind, id, name] = key.split('/');
  if (kind === 'user') {
    if (name.startsWith('access.')) return doorSchedule(accessRows(id), Number(name.slice(7)));
    if (id === NEW_USER) return NEW_USER_VALUES[name];
    const user = data.users.find((item) => item.pin === id) ?? {};
    if (name === 'group') return user.group_id;
    if (name === 'super_authorize') return Boolean(user.super_authorize);
    return DATE_FIELDS.includes(name) ? user[name]?.slice(0, 10) : user[name];
  }
  if (kind === 'door') {
    if (name === 'name') return data.names.door[id];
    const params = answerOf(DOOR_PARAMS)?.doors.find((door) => String(door.door_id) === id)?.params ?? {};
    return isPassword(data.schemas.door_params, name) ? password(params[name]) : params[name];
  }
  if (kind === 'schedule') {
    if (name === 'name') return data.names.schedule[id];
    const row = savedSchedule(id);
    return row && dayText(row, name);
  }
  const param = answerOf(DEVICE_PARAMS)?.params[id];
  return isPassword(data.schemas.device_params, id) ? password(param) : param;
}

export const value = (key) => String(drafts.get(key) ?? saved(key) ?? '');
export const isChanged = (key) => drafts.has(key);
export const changeCount = () => drafts.size;
export const draftKeys = () => [...drafts.keys()];

export function change(key, next) {
  // A new schedule has no saved row, so its closed days must stay drafts
  const isNew = key.startsWith(`user/${NEW_USER}/`)
    || (key.startsWith('schedule/') && !savedSchedule(key.split('/')[1]));
  if (!isNew && String(saved(key) ?? '') === String(next)) drafts.delete(key);
  else drafts.set(key, String(next));
}

export function discard(prefix = '') {
  for (const key of draftKeys()) if (key.startsWith(prefix)) drafts.delete(key);
}

export function startNewUser(card = '') {
  discard(`user/${NEW_USER}/`);
  const used = data.users.map((user) => Number(user.pin));
  change(`user/${NEW_USER}/pin`, Math.max(0, ...used) + 1);
  change(`user/${NEW_USER}/card`, card);
}

export function startNewSchedule(name) {
  const used = scheduleIds();
  const id = Array.from({ length: 50 }, (_, i) => i + 1).find((n) => !used.includes(n));
  if (!id) throw new Error('The controller holds 50 schedules at most');
  DAYS.forEach(([day], i) => change(`schedule/${id}/${day}`, i < 5 ? '08:00-18:00' : ''));
  change(`schedule/${id}/name`, name);
  return id;
}

// ---------- Saving ----------

function userJob(id, keys) {
  const user = (name) => value(`user/${id}/${name}`);
  const pin = id === NEW_USER ? user('pin') : id;
  const body = { pin };
  for (const name of ['name', 'card', 'password', 'group', 'start_time', 'end_time']) body[name] = user(name);
  body.super_authorize = user('super_authorize') === 'true';
  const accessKeys = keys.filter((key) => key.includes('/access.'));
  if (accessKeys.length || id === NEW_USER) {
    const changes = Object.fromEntries(accessKeys.map((key) => [key.split('.')[1], value(key)]));
    // A new person starts from nothing, even if an old rule for this number is left over
    body.access = changeAccess(id === NEW_USER ? [] : accessRows(id), changes);
  }
  return { label: body.name || `person ${pin}`, reads: [ACCESS], run: () => sendDevice('/users', body) };
}

function nameJob(kind, id) {
  const name = value(`${kind}/${id}/name`);
  return { label: `name of ${kind} ${id}`, reads: [], run: () => send('/names', { kind, id: Number(id), name }) };
}

function scheduleJob(id) {
  const row = scheduleRow(id, scheduleTexts(id));
  return { label: scheduleName(id), reads: [SCHEDULES], run: () => sendDevice(SCHEDULES, { data: row }) };
}

function jobs() {
  const groups = new Map();
  for (const key of draftKeys()) {
    const [kind, id, name] = key.split('/');
    const oneCall = kind === 'user' || (kind === 'schedule' && name !== 'name');
    const group = oneCall ? `${kind}/${id}` : key;
    groups.set(group, [...(groups.get(group) ?? []), key]);
  }
  const list = [...groups.values()].map((keys) => {
    const [kind, id, name] = keys[0].split('/');
    let job;
    if (kind === 'user') job = userJob(id, keys);
    else if (name === 'name') job = nameJob(kind, id);
    else if (kind === 'schedule') job = scheduleJob(id);
    else if (kind === 'door') {
      const body = { name, value: value(keys[0]) };
      job = { label: doorName(id), reads: [DOOR_PARAMS], run: () => sendDevice(`/doors/${id}/param`, body) };
    } else {
      const body = { name: id, value: value(keys[0]) };
      job = { label: id, reads: [DEVICE_PARAMS], run: () => sendDevice('/device/param', body) };
    }
    return { ...job, kind, id, keys };
  });
  // People and doors may use a new schedule, so schedules go first. The
  // connection settings go last, because the controller can disappear after them.
  const order = ['schedule', 'user', 'door', 'device'];
  const isNetwork = (job) => job.kind === 'device' && NETWORK_PARAMS.includes(job.id);
  return list.sort((a, b) => isNetwork(a) - isNetwork(b) || order.indexOf(a.kind) - order.indexOf(b.kind));
}

export const NETWORK_PARAMS = ['ip_address', 'netmask', 'gateway_ip_address', 'communication_password'];

export function findProblem() {
  for (const key of draftKeys()) {
    const [kind, id, name] = key.split('/');
    if (kind === 'schedule' && name !== 'name' && parseDay(value(key)) === null) {
      const day = DAYS.find(([code]) => code === name)[1];
      return `${scheduleName(id)}, ${day}: write hours like 07:00-12:00, 13:00-18:00`;
    }
    const isNumber = kind === 'door' && data.schemas.door_params.find((spec) => spec.name === name)?.type === 'int';
    if (isNumber && !/^\d+$/.test(value(key))) return `${doorName(id)}: enter a whole number`;
  }
  const pinKey = `user/${NEW_USER}/pin`;
  if (drafts.has(pinKey)) {
    const pin = value(pinKey);
    if (!/^[1-9]\d{0,4}$/.test(pin) || Number(pin) > 65534) return 'The person number must be between 1 and 65534';
    if (data.users.some((user) => user.pin === pin)) return `Number ${pin} already belongs to another person`;
  }
  return '';
}

// Returns {savedCount, failures}. Failed changes stay as drafts.
export async function saveAll(onProgress) {
  const list = jobs();
  const failures = [];
  const done = [];
  for (const [i, job] of list.entries()) {
    onProgress(i + 1, list.length);
    try {
      await job.run();
      done.push(job);
    } catch (error) {
      failures.push(`${job.label}: ${error.message}`);
    }
  }
  onProgress(0, 0);
  await loadLive();
  for (const path of new Set(done.flatMap((job) => job.reads))) await loadRead(path);
  const savedKeys = done.flatMap((job) => job.keys);
  savedKeys.forEach((key) => drafts.delete(key));
  return { savedCount: savedKeys.length, failures };
}

export const deleteUser = (pin) => sendDevice(`/users/${encodeURIComponent(pin)}`, null, 'DELETE');

export async function deleteSchedule(id) {
  if (savedSchedule(id)) await sendDevice(`${SCHEDULES}/row`, { key: { timezone_id: String(id) } }, 'DELETE');
  if (data.names.schedule[id]) await send('/names', { kind: 'schedule', id: Number(id), name: '' });
  discard(`schedule/${id}/`);
  // Unsaved edits must not point at a schedule that is gone
  const scheduleParams = scheduleParamNames();
  for (const key of draftKeys()) {
    const [kind, , name] = key.split('/');
    const picksSchedule = (kind === 'user' && name.startsWith('access.')) || (kind === 'door' && scheduleParams.includes(name));
    if (picksSchedule && value(key) === String(id)) drafts.delete(key);
  }
}

const scheduleParamNames = () => data.schemas.door_params.filter((spec) => spec.schedule).map((spec) => spec.name);

export const isScheduleUsageKnown = () => [ACCESS, DOOR_PARAMS, FIRST_CARD].every(answerOf);

// Everything that would lose its hours without this schedule
export function scheduleUsers(id) {
  const people = data.users.filter((user) =>
    accessRows(user.pin).some((row) => String(row.timezone_id) === String(id)));
  const scheduleParams = scheduleParamNames();
  const usedByDoors = (answerOf(DOOR_PARAMS)?.doors ?? []).filter((door) =>
    scheduleParams.some((name) => String(door.params[name]) === String(id)));
  const inFirstCard = (answerOf(FIRST_CARD)?.rows ?? []).some((row) => String(row.timezone_id) === String(id));
  return [people.length && `${people.length} ${people.length === 1 ? 'person' : 'people'}`,
    ...usedByDoors.map((door) => doorName(door.door_id)), inFirstCard && 'first-card rules'].filter(Boolean);
}

export { NO_ACCESS };

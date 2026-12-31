import assert from 'node:assert/strict';
import { test } from 'node:test';
import {
  activityPerDay, changeAccess, dayText, describeEvent, doorSchedule, EVENT_KINDS, NO_ACCESS, parseDay, peopleToCheck, scheduleRow, SEVERAL, summarize,
} from '../src/model.js';
import { html } from '../src/html.js';

const week = (weekday, saturday = '', sunday = '') => ({
  mon: weekday, tue: weekday, wed: weekday, thu: weekday, fri: weekday, sat: saturday, sun: sunday,
  hol1: '', hol2: '', hol3: '',
});

test('hours are parsed, sorted and normalized', () => {
  assert.deepEqual(parseDay('13:00 - 18:00, 7:00-12:00'), [['07:00', '12:00'], ['13:00', '18:00']]);
  assert.deepEqual(parseDay('00:00-24:00'), [['00:00', '23:59']]);
  assert.deepEqual(parseDay(''), []);
});

test('bad hours are refused', () => {
  for (const text of ['7-18', '18:00-07:00', '10:00-10:00', '07:60-08:00', '08:00-25:00', '08:00-12:00, 11:00-13:00',
    '01:00-02:00, 03:00-04:00, 05:00-06:00, 07:00-08:00']) assert.equal(parseDay(text), null, text);
});

test('a schedule row sends every period and reads back the same', () => {
  const texts = week('07:00-12:00, 13:00-18:00', '09:00-14:00');
  const row = scheduleRow(2, texts);
  assert.equal(Object.keys(row).length, 31);
  assert.deepEqual(row.sun_time1, ['00:00', '00:00']);
  for (const day of Object.keys(texts)) assert.equal(dayText(row, day), texts[day]);
  assert.equal(dayText({ mon_time1: ['00:00:00', '23:59:00'], mon_time2: ['00:00:00', '00:00:00'] }, 'mon'), '00:00-23:59');
});

test('schedules are summarized by runs of equal days', () => {
  assert.equal(summarize(week('07:00-18:00', '09:00-14:00')), 'Mon–Fri 07:00–18:00, Sat 09:00–14:00');
  assert.equal(summarize(week('00:00-23:59', '00:00-23:59', '00:00-23:59')), 'All day, every day');
  assert.equal(summarize(week('')), 'Never on normal weekdays');
});

test('door access finds the schedule of one door', () => {
  const rows = [{ timezone_id: 1, doors: 0b0101 }, { timezone_id: 2, doors: 0b0110 }];
  assert.equal(doorSchedule(rows, 1), '1');
  assert.equal(doorSchedule(rows, 2), '2');
  assert.equal(doorSchedule(rows, 3), SEVERAL);
  assert.equal(doorSchedule(rows, 4), NO_ACCESS);
});

test('changing one door keeps the access of all others', () => {
  const rows = [{ timezone_id: 1, doors: 0b1001 }, { timezone_id: 2, doors: 0b1010 }];
  assert.deepEqual(changeAccess(rows, { 1: '2' }), [{ timezone_id: 1, doors: 0b1000 }, { timezone_id: 2, doors: 0b1011 }]);
  assert.deepEqual(changeAccess(rows, { 4: '3' }),
    [{ timezone_id: 1, doors: 1 }, { timezone_id: 2, doors: 2 }, { timezone_id: 3, doors: 8 }]);
  assert.deepEqual(changeAccess([{ timezone_id: 1, doors: 1 }], { 1: NO_ACCESS }), []);
});

test('events get plain words and one kind each', () => {
  assert.deepEqual(describeEvent({ event_type: 0, entry_exit: 'exit' }), { text: 'Left', tone: 'ok', unknownCard: false });
  assert.equal(describeEvent({ event_type: 27, card_id: '5' }).unknownCard, true);
  assert.equal(describeEvent({ event_type: 24, description: 'Anti-Passback' }).text, 'Anti-Passback');
  const codes = Object.values(EVENT_KINDS).flat();
  assert.equal(new Set(codes).size, codes.length);
});

test('html escapes values but keeps nested markup', () => {
  assert.equal(String(html`<b title="${'"><i>'}">${[html`<i>${'<x>'}</i>`]}${false}${0}</b>`),
    '<b title="&quot;&gt;&lt;i&gt;"><i>&lt;x&gt;</i>0</b>');
});

test('openings and refusals are counted per day, quiet days included', () => {
  const counts = [
    { day: '2026-02-28', event_type: 0, count: 3 }, { day: '2026-02-28', event_type: 202, count: 1 },
    { day: '2026-02-28', event_type: 27, count: 2 }, { day: '2026-03-02', event_type: 200, count: 9 },
  ];
  const days = activityPerDay(counts, new Date(2026, 2, 2, 0, 5), 3);
  assert.deepEqual(days.map(({ day, openings, refused }) => [day, openings, refused]),
    [['2026-02-28', 4, 2], ['2026-03-01', 0, 0], ['2026-03-02', 0, 0]]);
});

test('people to check: long unused, ending soon, without a name', () => {
  const now = new Date(2026, 11, 31);
  const pins = (users) => users.map((user) => user.pin);
  const { unused, ending, unnamed } = peopleToCheck([
    { pin: '1', name: 'A', last_used: '2026-12-30T08:00:00', end_time: '' },
    { pin: '2', name: 'B', last_used: '2023-09-03T00:36:00', end_time: '2027-01-15T00:00:00' },
    { pin: '3', name: '', last_used: null, end_time: '2027-06-01T00:00:00' },
  ], now);
  assert.deepEqual([pins(unused), pins(ending), pins(unnamed)], [['2'], ['2'], ['3']]);
});

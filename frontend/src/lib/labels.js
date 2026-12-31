import { wordForms } from './words';

/** Names and badge tones for the fixed values in the API. `value` is what the server expects. */
export const EVENT_KINDS = [
  { value: 'journal_club', label: 'Journal club', tone: 'accent' },
  { value: 'mm', label: 'M&M', tone: 'danger' },
  { value: 'didactic', label: 'Didactic', tone: 'info' },
  { value: 'board_review', label: 'Board review', tone: 'info' },
  { value: 'meeting', label: 'Meeting', tone: 'neutral' },
  { value: 'deadline', label: 'Deadline', tone: 'warning' },
  { value: 'other', label: 'Other', tone: 'neutral' },
];

export const TIME_OFF_KINDS = [
  { value: 'vacation', label: 'Vacation' },
  { value: 'sick', label: 'Sick' },
  { value: 'conference', label: 'Conference' },
  { value: 'interview', label: 'Interview' },
  { value: 'other', label: 'Other' },
];

export const REQUEST_STATUSES = [
  { value: 'pending', label: 'Pending', tone: 'warning' },
  { value: 'approved', label: 'Approved', tone: 'success' },
  { value: 'denied', label: 'Denied', tone: 'danger' },
  { value: 'cancelled', label: 'Cancelled', tone: 'neutral' },
];

/**
 * The roles on the people list, in the program's words. Only the first one takes
 * call and presents. In a residency that is a "Resident", so the other kind of
 * resident must not carry the same name: whoever picked it would vanish from call.
 */
export function personRoles() {
  const { one, One } = wordForms();
  return [
    { value: 'fellow', label: One, tone: 'accent' },
    { value: 'resident', label: one === 'resident' ? 'Visiting resident' : 'Resident', tone: 'info' },
    { value: 'attending', label: 'Attending', tone: 'neutral' },
    { value: 'other', label: 'Other', tone: 'neutral' },
  ];
}

export const roleHint = () => `Only the role “${wordForms().One}” takes call and gets a turn to present.`;

/** labelFor(EVENT_KINDS, 'mm') -> { value, label, tone } */
export const labelFor = (list, value) =>
  list.find((item) => item.value === value) ?? { value, label: value, tone: 'neutral' };

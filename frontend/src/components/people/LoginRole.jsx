import { Select } from '../ui';
import { wordForms } from '../../lib/words';

/** What an own login may do: `fellow` is the server's word for a trainee's rights. */
export const loginRoles = () => [
  { value: 'fellow', label: `${wordForms().One}: sees everything, files own requests` },
  { value: 'chief', label: 'Chief: can change everything' },
];

export function LoginRoleSelect(props) {
  return <Select label="What this login may do" options={loginRoles()} {...props} />;
}

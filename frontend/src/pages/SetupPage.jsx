import { useEffect, useState } from 'react';
import SignedOutLayout from '../components/shell/SignedOutLayout';
import SpecialtyPicker, { DEFAULT_SPECIALTY } from '../components/SpecialtyPicker';
import { Button, Input, Select } from '../components/ui';
import { useAuth } from '../contexts/AuthContext';
import { browserZone, zoneOptions } from '../lib/timeZones';
import { wordForms } from '../lib/words';

const MIN_LENGTH = 12;

const EMPTY = { chief: '', chiefAgain: '', fellow: '', fellowAgain: '' };

const TRAINEE_WORDS = [
  { value: 'fellow', label: 'Fellow' },
  { value: 'resident', label: 'Resident' },
  { value: 'trainee', label: 'Trainee' },
];

/** What is still wrong with the form, per field. The server checks again. */
function problems(form) {
  const found = {};
  for (const name of ['chief', 'fellow']) {
    if (form[name] && form[name].trim().length < MIN_LENGTH) {
      found[name] = `Use at least ${MIN_LENGTH} characters.`;
    }
    if (form[`${name}Again`] && form[`${name}Again`] !== form[name]) {
      found[`${name}Again`] = 'This does not match.';
    }
  }
  if (form.fellow && form.fellow === form.chief) found.fellow = 'Use a different password from the chief.';
  return found;
}

/** Shown once, on a new install: whoever sets the app up chooses the passwords. */
export default function SetupPage() {
  const { setup } = useAuth();
  const [form, setForm] = useState(EMPTY);
  const [zone, setZone] = useState(browserZone);
  const [starterSet, setStarterSet] = useState(DEFAULT_SPECIALTY);
  const [word, setWord] = useState('fellow');
  const [visible, setVisible] = useState(false);
  const [error, setError] = useState('');
  const [saving, setSaving] = useState(false);

  const forms = wordForms(word);

  useEffect(() => {
    document.title = 'Set up · Housestaff Hub';
  }, []);

  const found = problems(form);
  const complete = Object.values(form).every(Boolean) && !Object.keys(found).length;

  const field = (name, label, hint) => (
    <Input
      label={label}
      name={name}
      type={visible ? 'text' : 'password'}
      autoComplete="new-password"
      value={form[name]}
      onChange={(e) => setForm({ ...form, [name]: e.target.value })}
      hint={hint}
      error={found[name]}
    />
  );

  const handleSubmit = async (event) => {
    event.preventDefault();
    setError('');
    setSaving(true);
    try {
      await setup({
        chief_password: form.chief,
        fellow_password: form.fellow,
        time_zone: zone,
        starter_set: starterSet,
        trainee_word: word,
      });
    } catch (err) {
      setError(err.message);
      setSaving(false);
    }
  };

  return (
    <SignedOutLayout subtitle="Welcome. Set up your program once.">
      <form onSubmit={handleSubmit} className="space-y-4 rounded-lg border border-line bg-surface p-5">
        {/* First, because the texts below use the word. */}
        <Select
          label="What are your trainees called?"
          hint="The word used across the app. You can change it later, in Settings."
          value={word}
          onChange={(e) => setWord(e.target.value)}
          options={TRAINEE_WORDS}
        />
        <p className="text-sm text-muted">
          Choose two passwords and write them down. The chief password can change everything. The{' '}
          {forms.one} password is the one you share with your {forms.many}.
        </p>
        {field('chief', 'Chief password', `At least ${MIN_LENGTH} characters, for example four random words.`)}
        {field('chiefAgain', 'Chief password again')}
        {field('fellow', `${forms.One} password`, `At least ${MIN_LENGTH} characters.`)}
        {field('fellowAgain', `${forms.One} password again`)}
        <label className="flex items-center gap-2 text-sm">
          <input type="checkbox" checked={visible} onChange={(e) => setVisible(e.target.checked)} />
          Show passwords
        </label>
        <Select
          label="Time zone"
          value={zone}
          onChange={(e) => setZone(e.target.value)}
          options={zoneOptions(zone)}
        />
        <SpecialtyPicker
          label="Your specialty"
          hint="Adds labels for sorting articles in the Library. You can add or remove labels later."
          value={starterSet}
          onChange={setStarterSet}
        />
        {error && (
          <p role="alert" className="text-sm text-red-700 dark:text-red-400">{error}</p>
        )}
        <Button type="submit" variant="primary" loading={saving} disabled={!complete} className="w-full">
          Finish setup
        </Button>
      </form>
    </SignedOutLayout>
  );
}

import { useState } from 'react';
import { useMutation } from '@tanstack/react-query';
import { api } from '../../api/client';
import { useAccounts, useFellows, useSettings } from '../../api/hooks';
import { useAuth } from '../../contexts/AuthContext';
import { Checkbox, ConfirmModal, QueryState, Select } from '../ui';
import { wordForms } from '../../lib/words';

const MONTHS = [
  'January',
  'February',
  'March',
  'April',
  'May',
  'June',
  'July',
  'August',
  'September',
  'October',
  'November',
  'December',
].map((label, index) => ({ value: String(index + 1), label }));

const LEVELS = [
  { value: '', label: 'Nobody is marked as finishing' },
  ...Array.from({ length: 10 }, (_, index) => ({
    value: String(index + 1),
    label: `Level ${index + 1}`,
  })),
];

const TRAINEE_WORDS = [
  { value: 'fellow', label: 'Fellow' },
  { value: 'resident', label: 'Resident' },
  { value: 'trainee', label: 'Trainee' },
];

/**
 * The "people" settings (api-people.md): what the trainees are called, the
 * shared trainee login with the warning beside it, the academic year and the
 * final training level. Turning the shared login off first lists the active
 * trainees without a ready login — they are shut out. The server ends every
 * shared session when the value becomes false.
 */
export function PeopleSettingsCard() {
  const settings = useSettings();
  const fellows = useFellows();
  const accounts = useAccounts();
  const { refreshSession } = useAuth();
  const [confirmOff, setConfirmOff] = useState(false);

  const save = useMutation({
    mutationFn: ({ key, value }) => api.settings.update(key, value),
    meta: { success: 'Setting saved' },
    // The word and the academic year come from the session; pick them up again.
    onSuccess: refreshSession,
  });

  const valueOf = (key, fallback) =>
    (settings.data ?? []).find((s) => s.key === key)?.value ?? fallback;
  const sharedOn = valueOf('shared_fellow_login', 'true') === 'true';
  const startMonth = valueOf('academic_year_start_month', '7');
  const finalLevel = valueOf('final_training_level', '');
  const traineeWord = valueOf('trainee_word', 'fellow');
  const forms = wordForms(traineeWord);

  // Active trainees without a ready own login: shut out when the shared one goes off.
  const shutOut = (fellows.data ?? []).filter(
    (person) =>
      person.active &&
      person.role === 'fellow' &&
      !(accounts.data ?? []).some(
        (account) => account.fellow_id === person.id && account.status === 'ready',
      ),
  );

  const toggleShared = (checked) => {
    if (checked) {
      save.mutate({ key: 'shared_fellow_login', value: 'true' });
      return;
    }
    setConfirmOff(true);
  };

  return (
    <QueryState query={settings}>
      {() => (
        <div className="space-y-5">
          <div className="border-b border-line pb-5">
            <Checkbox
              label={`Shared ${forms.one} login`}
              hint={`${forms.Many} may sign in with the one password they all share.`}
              checked={sharedOn}
              onChange={(e) => toggleShared(e.target.checked)}
            />
            {sharedOn && (
              <p className="mt-2 text-xs text-muted">
                While this is on, own logins do not protect much: anybody who knows the shared password can still
                act for every {forms.one}.
              </p>
            )}
          </div>

          <div className="border-b border-line pb-5 sm:max-w-xs">
            <Select
              label="What are your trainees called?"
              hint="The word used across the app: messages, labels and the sign-in page."
              value={traineeWord}
              options={TRAINEE_WORDS}
              onChange={(e) => save.mutate({ key: 'trainee_word', value: e.target.value })}
            />
          </div>

          <div className="border-b border-line pb-5 sm:max-w-xs">
            <Select
              label="Academic year starts"
              hint="The academic year starts on the first of this month: training levels, call equity, auto-fill history, holiday history and conference turns all follow it. Changing it changes nobody's level today."
              value={startMonth}
              options={MONTHS}
              onChange={(e) => save.mutate({ key: 'academic_year_start_month', value: e.target.value })}
            />
          </div>

          <div className="sm:max-w-xs">
            <Select
              label="Final training level"
              hint={`The program's last training level. Active ${forms.many} past it are marked as finishing; nothing is removed automatically.`}
              value={finalLevel}
              options={LEVELS}
              onChange={(e) => save.mutate({ key: 'final_training_level', value: e.target.value })}
            />
          </div>

          {confirmOff && (
            <ConfirmModal
              title={`Switch off the shared ${forms.one} login?`}
              confirmLabel="Switch off"
              loading={save.isPending}
              onConfirm={() => {
                setConfirmOff(false);
                save.mutate({ key: 'shared_fellow_login', value: 'false' });
              }}
              onClose={() => setConfirmOff(false)}
            >
              {shutOut.length ? (
                <>
                  These active {forms.many} have no own login ready and will be shut out:{' '}
                  {shutOut.map((person) => person.name).join(', ')}. Everybody signed in with the shared password
                  is signed out at once.
                </>
              ) : (
                `Everybody signed in with the shared password is signed out at once. Every active ${forms.one} has an own login ready.`
              )}
            </ConfirmModal>
          )}
        </div>
      )}
    </QueryState>
  );
}
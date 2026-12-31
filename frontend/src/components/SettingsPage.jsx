import { useState } from 'react';
import { useQuery, useMutation } from '@tanstack/react-query';
import { useSearchParams } from 'react-router-dom';
import { api } from '../api/client';
import { useAuth } from '../contexts/AuthContext';
import { CalendarFeedCard } from './CalendarFeedCard';
import { AiAssistCard } from './settings/AiAssistCard';
import { BackupDownloadCard } from './settings/BackupDownloadCard';
import { BackupToggle } from './settings/BackupToggle';
import { CallRulesCard } from './settings/CallRulesCard';
import { GroupsCard } from './settings/GroupsCard';
import { PeopleSettingsCard } from './settings/PeopleSettingsCard';
import { StorageCard } from './settings/StorageCard';
import { TraineeUploadsCard } from './settings/TraineeUploadsCard';
import { NotInDemo } from './shell/Demo';
import {
  Button,
  Card,
  Input,
  PageHeader,
  PhiNotice,
  QueryState,
  Select,
  Tabs,
} from './ui';
import { zoneOptions } from '../lib/timeZones';
import { wordForms } from '../lib/words';

const TABS = [
  { value: 'general', label: 'General' },
  { value: 'people', label: 'People' },
  { value: 'call-rules', label: 'Call rules' },
  { value: 'groups', label: 'Groups' },
  { value: 'backup', label: 'Weekly backup' },
  { value: 'documents', label: 'Documents' },
  { value: 'storage', label: 'Storage' },
  { value: 'download', label: 'Download backup' },
  { value: 'ai', label: 'AI Assist' },
  { value: 'passwords', label: 'Passwords' },
];

/** Tabs that change nothing in the demo; the server refuses them. */
const REAL_ONLY = ['storage', 'download', 'ai', 'passwords'];

const LABELS = { demo_mode_button: 'Show the Demo Mode button' };
const prettyKey = (key) =>
  LABELS[key] ??
  key
    .replace(/_/g, ' ')
    .replace(/\b\w/g, (c) => c.toUpperCase());

/** One editable setting: value control plus Save/Reset while dirty. */
function SettingRow({ setting, onSave, saving, error }) {
  const [value, setValue] = useState(setting.value ?? '');
  const [dirty, setDirty] = useState(false);

  const handleChange = (e) => {
    setValue(e.target.value);
    setDirty(true);
  };

  const handleSave = () => {
    // A refused value stays editable: only a saved one is no longer "dirty".
    onSave(setting.key, setting.value_type === 'boolean' ? value === 'true' : value, {
      onSuccess: () => setDirty(false),
    });
  };

  const handleReset = () => {
    setValue(setting.value ?? '');
    setDirty(false);
  };

  return (
    <div className="flex flex-col gap-3 border-b border-line pb-5 last:border-b-0 sm:flex-row sm:items-end">
      <div className="min-w-0 flex-1">
        {/* The control carries the same text as its aria-label. */}
        <p className="mb-1 text-sm font-medium">{prettyKey(setting.key)}</p>
        {setting.description && (
          <p className="mb-2 text-xs text-muted">{setting.description}</p>
        )}
        {setting.value_type === 'timezone' ? (
          <Select
            value={value}
            onChange={handleChange}
            aria-label={prettyKey(setting.key)}
            error={error}
            options={zoneOptions(value)}
          />
        ) : setting.value_type === 'boolean' ? (
          <Select
            value={String(value)}
            onChange={handleChange}
            aria-label={prettyKey(setting.key)}
            error={error}
            options={[
              { value: 'true', label: 'Enabled' },
              { value: 'false', label: 'Disabled' },
            ]}
          />
        ) : (
          <Input
            type="text"
            value={value}
            onChange={handleChange}
            aria-label={prettyKey(setting.key)}
            error={error}
          />
        )}
      </div>

      <div className="flex shrink-0 gap-2">
        {dirty && (
          <Button size="sm" onClick={handleReset}>
            Reset
          </Button>
        )}
        <Button
          size="sm"
          variant="primary"
          onClick={handleSave}
          disabled={!dirty || saving}
          loading={saving && dirty}
        >
          Save
        </Button>
      </div>
    </div>
  );
}

/** One settings category; rows refresh individually. */
function SettingsSubtab({ category, settings, onUpdate, saving, errorKey, errorMessage }) {
  const items = settings.filter((s) => s.category === category);
  if (!items.length) {
    return <p className="text-sm text-muted">No settings in this category.</p>;
  }
  return (
    <div className="space-y-5">
      {items.map((s) => (
        <SettingRow
          key={s.key}
          setting={s}
          onSave={onUpdate}
          saving={saving}
          error={errorKey === s.key ? errorMessage : undefined}
        />
      ))}
    </div>
  );
}

/** Change the fellow or chief password; everyone on the old one signs out. */
function PasswordForm() {
  const [form, setForm] = useState({
    role: 'fellow',
    current_password: '',
    new_password: '',
    repeat: '',
  });
  const [mismatch, setMismatch] = useState(false);

  const mutation = useMutation({
    mutationFn: ({ repeat, ...data }) => api.settings.changePassword(data),
    meta: { success: (d) => d.message },
    onSuccess: () => {
      setForm({ role: 'fellow', current_password: '', new_password: '', repeat: '' });
      setMismatch(false);
    },
  });

  const set = (name) => (e) => {
    setForm({ ...form, [name]: e.target.value });
    if (name === 'new_password' || name === 'repeat') setMismatch(false);
  };

  const handleSubmit = (e) => {
    e.preventDefault();
    if (form.new_password !== form.repeat) {
      setMismatch(true);
      return;
    }
    mutation.mutate(form);
  };

  const fields = mutation.error?.fields ?? {};
  const general = Object.keys(fields).length ? undefined : mutation.error?.message;
  const aboutNew = mutation.error?.status === 422; // the current one was right
  const mismatchMsg = 'The new passwords do not match';

  return (
    <form onSubmit={handleSubmit} className="max-w-md space-y-4">
      <Select
        label="Password to change"
        hint="Everyone signed in with the old password is signed out."
        value={form.role}
        onChange={set('role')}
        options={[
          { value: 'fellow', label: wordForms().One },
          { value: 'chief', label: 'Chief' },
        ]}
      />
      <Input
        label="Current password"
        type="password"
        autoComplete="current-password"
        required
        hint="The password you signed in with — your own if you have one, the shared one otherwise."
        value={form.current_password}
        onChange={set('current_password')}
        error={fields.current_password || (aboutNew ? undefined : general)}
      />
      <Input
        label="New password"
        type="password"
        autoComplete="new-password"
        required
        hint="At least 12 characters, for example four random words."
        value={form.new_password}
        onChange={set('new_password')}
        error={fields.new_password || (mismatch ? mismatchMsg : aboutNew ? general : undefined)}
      />
      <Input
        label="Repeat new password"
        type="password"
        autoComplete="new-password"
        required
        value={form.repeat}
        onChange={set('repeat')}
        error={mismatch ? mismatchMsg : undefined}
      />
      <Button type="submit" variant="primary" loading={mutation.isPending}>
        Change password
      </Button>
    </form>
  );
}

export default function SettingsPage() {
  const { refreshSession } = useAuth();
  // /settings?tab=ai opens that tab, for links from other pages.
  const [params] = useSearchParams();
  const [activeTab, setActiveTab] = useState(
    TABS.some((tab) => tab.value === params.get('tab')) ? params.get('tab') : 'general',
  );

  const settings = useQuery({
    queryKey: ['settings'],
    queryFn: () => api.settings.list(),
    select: (d) => d.settings,
    meta: { inlineError: true },
  });

  const update = useMutation({
    mutationFn: ({ key, value }) => api.settings.update(key, value),
    meta: { success: 'Setting saved' },
    onSuccess: refreshSession, // the program name and the demo button are in the sidebar
  });

  // Show the server's message under the setting that failed to save.
  const errorKey = update.error && update.variables ? update.variables.key : null;
  const errorMessage = update.error?.message;

  return (
    <>
      <PageHeader
        title="Settings"
        description="Program name, call rules, weekly backup, documents, storage, backup download, AI Assist and the shared passwords"
      />
      <Card flush>
        <Tabs label="Settings" items={TABS} value={activeTab} onChange={setActiveTab} />
        <div className="p-5">
          {REAL_ONLY.includes(activeTab) && <NotInDemo />}
          {activeTab === 'call-rules' ? (
            <CallRulesCard />
          ) : activeTab === 'groups' ? (
            <GroupsCard />
          ) : activeTab === 'backup' ? (
            <BackupToggle />
          ) : activeTab === 'documents' ? (
            <TraineeUploadsCard />
          ) : activeTab === 'storage' ? (
            <StorageCard />
          ) : activeTab === 'download' ? (
            <BackupDownloadCard />
          ) : activeTab === 'passwords' ? (
            <PasswordForm />
          ) : activeTab === 'people' ? (
            <PeopleSettingsCard />
          ) : activeTab === 'ai' ? (
            <AiAssistCard />
          ) : (
            <QueryState query={settings}>
              {(rows) => (
                <>
                  {activeTab === 'general' && <PhiNotice className="mb-4" />}
                  <SettingsSubtab
                    category={activeTab}
                    settings={rows}
                    onUpdate={(key, value, options) => update.mutate({ key, value }, options)}
                    saving={update.isPending}
                    errorKey={errorKey}
                    errorMessage={errorMessage}
                  />
                </>
              )}
            </QueryState>
          )}
        </div>
      </Card>
      <CalendarFeedCard />
    </>
  );
}
import { useState } from 'react';
import { CircleCheck, CircleX, ExternalLink, List, Sparkles, Zap } from 'lucide-react';
import {
  useAiModels,
  useAiSettings,
  useRemoveAiSettings,
  useSaveAiSettings,
  useSettings,
  useTestAiSettings,
  useUpdateSetting,
} from '../../api/hooks';
import { Badge, Button, Card, Checkbox, ConfirmModal, Input, PhiNotice, QueryState, Select, Textarea } from '../ui';
import { useForm } from '../../lib/useForm';
import { wordForms } from '../../lib/words';

const TYPE_A_NAME = ' type'; // no model name begins with a space
const hostOf = (address) => address.match(/^https?:\/\/(\[[^\]]*\]|[^/:]*)/i)?.[1]?.toLowerCase() ?? '';
const isOwnComputer = (host) => /^(localhost|127\.|\[::1\]|0\.0\.0\.0)/.test(host);
const isPrivate = (host) =>
  /^(10\.|192\.168\.|172\.(1[6-9]|2\d|3[01])\.|100\.|\[f[cd])/.test(host) || !host.includes('.') || /\.(local|lan|home|internal)$/.test(host);

/** Numbered steps for one provider, with the links they mention. */
function SetupSteps({ provider, open }) {
  return (
    <details open={open} className="rounded-md border border-line bg-canvas">
      <summary className="cursor-pointer px-3 py-2 text-sm font-medium touch:min-h-10 touch:py-2.5">
        How to set this up, step by step
      </summary>
      <div className="border-t border-line px-3 py-3">
        <ol className="list-decimal space-y-2 pl-5 text-sm">
          {provider.steps.map((step) => (
            <li key={step}>{step}</li>
          ))}
        </ol>
        <p className="mt-3 flex flex-wrap gap-x-5 gap-y-1 text-sm">
          {provider.key_url && <OutsideLink href={provider.key_url}>Get a key</OutsideLink>}
          <OutsideLink href={provider.docs}>Documentation</OutsideLink>
        </p>
      </div>
    </details>
  );
}

function OutsideLink({ href, children }) {
  return (
    <a
      href={href}
      target="_blank"
      rel="noopener noreferrer"
      className="inline-flex items-center gap-1 font-medium text-accent hover:underline touch:min-h-10"
    >
      {children} <ExternalLink className="h-3.5 w-3.5" aria-hidden="true" />
    </a>
  );
}

/** What leaves the server, and who gets it, for the provider in the form. */
function WhatIsSent({ provider, address }) {
  const receiver = provider.own_address ? hostOf(address) || 'the address below' : provider.label;
  return (
    <div className="rounded-md border border-line px-3 py-3 text-sm">
      <p className="font-medium">
        What is sent, and to whom: <span className="text-accent">{receiver}</span>
      </p>
      <ul className="mt-1.5 list-disc space-y-1 pl-5 text-muted">
        <li>For labels: the title and abstract of the article, and the names of your labels.</li>
        <li>For a summary: the title with the abstract, or with the text of the PDF, when somebody asks for one.</li>
        <li>Your extra instructions, if you write any.</li>
      </ul>
      <p className="mt-1.5 text-muted">
        Nothing else: no names of people, schedules, requests or projects.
        {provider.local && ' With a model on your own network, the text does not leave it.'}
      </p>
    </div>
  );
}

/** Free text, or a list once it was loaded. */
function ModelField({ form, models, provider, error }) {
  const chosen = form.values.model;
  if (!models) {
    return (
      <Input
        label="Model"
        placeholder={provider.default_model || 'Press “Load models”, or type a name'}
        hint={
          provider.default_model
            ? `“${provider.default_model}” is a good start.`
            : 'The name exactly as the provider writes it.'
        }
        autoComplete="off"
        autoCapitalize="none"
        spellCheck={false}
        error={error}
        className="min-w-0 flex-1"
        {...form.field('model')}
      />
    );
  }
  const options = models.map(({ id, free }) => ({ value: id, label: free ? `${id} (free)` : id }));
  if (chosen && !models.some(({ id }) => id === chosen)) options.unshift({ value: chosen, label: chosen });
  return (
    <Select
      label="Model"
      placeholder="Choose a model"
      hint={`${models.length} on offer. Small, fast models are good enough for summaries.`}
      options={[...options, { value: TYPE_A_NAME, label: 'Type a name instead…' }]}
      error={error}
      className="min-w-0 flex-1"
      {...form.field('model')}
    />
  );
}

function AddressWarning({ address }) {
  const host = hostOf(address);
  const text = isOwnComputer(host)
    ? '“localhost” means the container Housestaff Hub runs in, not this computer. Use the computer’s network address, such as 192.168.1.50.'
    : address.startsWith('http://') && host && !isPrivate(host)
      ? 'This address begins with http://, so the text and the key travel unencrypted. Use https:// outside your own network.'
      : null;
  return (
    text && (
      <p className="rounded-md bg-amber-100 px-3 py-2 text-xs text-amber-950 dark:bg-amber-500/10 dark:text-amber-200">
        {text}
      </p>
    )
  );
}

function TestResult({ result }) {
  const Icon = result.success ? CircleCheck : CircleX;
  return (
    <p
      role="status"
      className={`flex items-start gap-2 rounded-md p-3 text-sm ${
        result.success
          ? 'bg-emerald-50 text-emerald-800 dark:bg-emerald-500/10 dark:text-emerald-300'
          : 'bg-red-50 text-red-800 dark:bg-red-500/10 dark:text-red-300'
      }`}
    >
      <Icon className="mt-0.5 h-4 w-4 shrink-0" aria-hidden="true" />
      <span className="min-w-0">{result.message}.</span>
    </p>
  );
}

const NUMBERS = ['timeout_seconds', 'max_output_tokens', 'max_article_chars'];

function ProviderForm({ state, test }) {
  const form = useForm({
    provider: state.provider,
    base_url: state.base_url,
    model: state.model,
    api_key: '',
    timeout_seconds: String(state.timeout_seconds),
    max_output_tokens: String(state.max_output_tokens),
    temperature: state.temperature === null ? '' : String(state.temperature),
    max_article_chars: String(state.max_article_chars),
    extra_instructions: state.extra_instructions,
  });
  const [removing, setRemoving] = useState(false);
  const models = useAiModels();
  const remove = useRemoveAiSettings({ onSuccess: () => test.reset() });
  const turnOff = useSaveAiSettings({ onSuccess: () => test.reset() });
  // From here on the server uses the key it saved; the page forgets it.
  const save = useSaveAiSettings({
    onSuccess: () => {
      test.mutate({ ...payload(), api_key: null });
      form.set('api_key', '');
    },
  });

  const { values } = form;
  const provider = state.providers.find((p) => p.id === values.provider);
  const sameTarget =
    values.provider === state.provider && (!provider.own_address || values.base_url.trim() === state.base_url);
  const keySaved = state.key_saved && sameTarget;
  const listed = models.variables?.provider === values.provider && models.data?.models;
  const errors = save.error?.fields ?? test.error?.fields ?? models.error?.fields ?? {};

  const payload = () => {
    const data = form.payload();
    NUMBERS.forEach((name) => (data[name] = Number(data[name])));
    return {
      ...data,
      temperature: data.temperature === null ? null : Number(data.temperature),
      model: data.model ?? '',
      extra_instructions: data.extra_instructions ?? '',
      base_url: provider.own_address ? data.base_url : null,
    };
  };

  const chooseProvider = (event) => {
    const next = state.providers.find((p) => p.id === event.target.value);
    const saved = next.id === state.provider;
    form.set('provider', next.id);
    form.set('api_key', '');
    form.set('base_url', saved ? state.base_url : next.own_address ? '' : next.base_url);
    form.set('model', saved ? state.model : next.default_model);
    [models, test, save].forEach((mutation) => mutation.reset());
  };

  const modelForm = {
    ...form,
    field: (name) => ({
      ...form.field(name),
      onChange: (event) => {
        if (event.target.value === TYPE_A_NAME) {
          form.set('model', '');
          models.reset();
        } else form.set('model', event.target.value);
      },
    }),
  };

  const submit = (event) => {
    event.preventDefault();
    test.reset();
    save.mutate({ ...payload(), enabled: true });
  };

  const switchOff = () => {
    const { timeout_seconds, max_output_tokens, temperature, max_article_chars, extra_instructions } = state;
    turnOff.mutate({
      enabled: false,
      provider: state.provider,
      base_url: state.providers.find((p) => p.id === state.provider).own_address ? state.base_url : null,
      model: state.model,
      timeout_seconds,
      max_output_tokens,
      temperature,
      max_article_chars,
      extra_instructions,
    });
  };

  return (
    <form onSubmit={submit} className="space-y-4">
      <Select
        label="Provider"
        value={values.provider}
        onChange={chooseProvider}
        options={state.providers.map((p) => ({
          value: p.id,
          label: `${p.label}${p.free ? ' — free plan' : p.local ? ' — on your own computer' : ''}`,
        }))}
        hint={provider.summary}
      />
      {provider.free && (
        <p className="flex items-start gap-2 text-sm">
          <Badge tone="success">Free</Badge>
          <span className="min-w-0">{provider.free}</span>
        </p>
      )}

      <SetupSteps key={provider.id} provider={provider} open={!state.on} />

      {provider.own_address && (
        <>
          <Input
            label="Address (base URL)"
            type="url"
            inputMode="url"
            required
            placeholder={provider.base_url}
            hint={`For example ${provider.base_url}`}
            autoComplete="off"
            error={errors.base_url}
            {...form.field('base_url')}
          />
          <AddressWarning address={values.base_url.trim()} />
        </>
      )}

      <Input
        label={provider.needs_key ? 'API key' : 'API key (only if the server asks for one)'}
        type="password"
        // Browsers must not offer to save it, or fill in the chief password.
        autoComplete="new-password"
        placeholder={keySaved ? '•••••••••••• saved' : ''}
        required={provider.needs_key && !keySaved}
        hint={
          keySaved
            ? 'A key is saved. It is never shown again; type a new one to replace it.'
            : state.key_saved
              ? 'The saved key belongs to another provider or address and is never sent here. Enter the key for this one.'
              : 'Kept on this server only, never shown again, and not part of backups.'
        }
        error={errors.api_key}
        {...form.field('api_key')}
      />

      <div className="flex flex-col gap-2 sm:flex-row sm:items-start">
        <ModelField form={modelForm} models={listed} provider={provider} error={errors.model} />
        <Button
          icon={List}
          className="sm:mt-6"
          loading={models.isPending}
          onClick={() => {
            test.reset();
            models.mutate({ ...payload(), model: '' });
          }}
        >
          Load models
        </Button>
      </div>

      <details className="rounded-md border border-line">
        <summary className="cursor-pointer px-3 py-2 text-sm font-medium touch:min-h-10 touch:py-2.5">
          Advanced <span className="font-normal text-muted">(fine as it is for most programs)</span>
        </summary>
        <div className="space-y-4 border-t border-line px-3 py-3">
          <div className="grid gap-4 sm:grid-cols-2">
            <Input
              label="Longest wait (seconds)"
              type="number"
              min={5}
              max={600}
              required
              hint="Raise it for a slow model on your own computer. Labels never wait longer than 30."
              error={errors.timeout_seconds}
              {...form.field('timeout_seconds')}
            />
            <Input
              label="Longest answer (tokens)"
              type="number"
              min={100}
              max={32000}
              required
              hint="Models that think first need room for that too."
              error={errors.max_output_tokens}
              {...form.field('max_output_tokens')}
            />
            <Input
              label="Temperature"
              type="number"
              min={0}
              max={2}
              step="any"
              disabled={!provider.takes_temperature}
              hint={
                provider.takes_temperature
                  ? 'Empty: the model’s own default. Some models refuse any other.'
                  : 'This provider has no such setting.'
              }
              error={errors.temperature}
              {...form.field('temperature')}
            />
            <Input
              label="Longest article text (characters)"
              type="number"
              min={2000}
              max={200000}
              required
              hint="Only the beginning of a longer PDF is sent. Lower it for models that read little at once."
              error={errors.max_article_chars}
              {...form.field('max_article_chars')}
            />
          </div>
          <Textarea
            label="Extra instructions for summaries"
            maxLength={1000}
            placeholder="For example: Write for first-year residents. Mention the number needed to treat."
            error={errors.extra_instructions}
            {...form.field('extra_instructions')}
          />
          <PhiNotice />
        </div>
      </details>

      <WhatIsSent provider={provider} address={values.base_url} />

      {(test.isPending || test.data) && (
        <div aria-live="polite">
          {test.isPending ? (
            <p className="text-sm text-muted">Asking the model a test question. This can take a minute.</p>
          ) : (
            <TestResult result={test.data} />
          )}
        </div>
      )}

      <div className="flex flex-wrap gap-2 border-t border-line pt-4">
        <Button type="submit" variant="primary" loading={save.isPending}>
          {state.on ? 'Save changes' : 'Save and turn on'}
        </Button>
        <Button icon={Zap} loading={test.isPending} onClick={() => test.mutate(payload())}>
          Test
        </Button>
        {state.on && (
          <Button loading={turnOff.isPending} onClick={switchOff}>
            Turn off
          </Button>
        )}
        {state.source === 'app' && (
          <Button variant="ghost" onClick={() => setRemoving(true)}>
            Remove setup and key
          </Button>
        )}
      </div>

      {removing && (
        <ConfirmModal
          title="Remove the setup and the key?"
          confirmLabel="Remove"
          loading={remove.isPending}
          onConfirm={() => remove.mutate(undefined, { onSettled: () => setRemoving(false) })}
          onClose={() => setRemoving(false)}
        >
          Existing summaries and labels stay.{' '}
          {state.environment_key
            ? 'The key set in the server’s environment applies again.'
            : 'New articles are labelled by keywords, and no new summaries can be written.'}{' '}
          To make the key useless everywhere, delete it at the provider too.
        </ConfirmModal>
      )}
    </form>
  );
}

/** The two switches for what AI Assist does; stored as ordinary settings. */
function Uses() {
  const settings = useSettings();
  const update = useUpdateSetting();
  const forms = wordForms();
  const field = (key) => ({
    checked:
      update.isPending && update.variables.key === key
        ? update.variables.value
        : settings.data?.find((s) => s.key === key)?.value === 'true',
    disabled: !settings.data || update.isPending,
    onChange: (event) => update.mutate({ key, value: event.target.checked }),
  });
  return (
    <div className="space-y-2">
      <Checkbox
        label="Label new articles automatically"
        hint="By the AI while it is on, otherwise by matching keywords."
        {...field('ai_labeling_enabled')}
      />
      <Checkbox
        label={`${forms.Many} may create summaries`}
        hint={`Up to 10 in ten minutes each, and 100 a day for all ${forms.many} together. Everybody can read existing ones.`}
        {...field('ai_trainee_summaries')}
      />
    </div>
  );
}

const STATUS = {
  app: ['success', 'On'],
  environment: ['success', 'On, set up on the server'],
};

/**
 * The AI Assist tab: which provider, its key, and what it is used for. The key
 * is only ever sent to the server, never back; see services/ai_config.py.
 */
export function AiAssistCard() {
  const settings = useAiSettings();
  // Kept here: saving starts the form afresh, and the result has to stay.
  const test = useTestAiSettings();
  return (
    <QueryState query={settings}>
      {(state) => {
        const [tone, label] = state.on ? STATUS[state.source] : ['neutral', 'Off'];
        const { providers, ...saved } = state;
        return (
          <div className="grid max-w-3xl grid-cols-1 gap-5">
            <div>
              <div className="flex flex-wrap items-center gap-2">
                <h2 className="font-semibold">AI Assist</h2>
                <Badge tone={tone}>{label}</Badge>
              </div>
              <p className="mt-1 text-sm text-muted">
                Optional. An AI model labels new articles and writes short summaries of abstracts and articles. You
                choose who provides the model: a free or paid service, or a computer of your own.
              </p>
              {state.source === 'environment' && (
                <p className="mt-2 text-sm text-muted">
                  This was set up with OPENROUTER_API_KEY on the server. What you save here is used instead.
                </p>
              )}
              {!state.allowed && <p className="mt-2 text-sm">AI Assist is switched off on this server.</p>}
            </div>
            <Card title="Provider" icon={Sparkles}>
              <ProviderForm key={JSON.stringify(saved)} state={{ ...saved, providers }} test={test} />
            </Card>
            <Card title="What it does">
              <Uses />
            </Card>
          </div>
        );
      }}
    </QueryState>
  );
}

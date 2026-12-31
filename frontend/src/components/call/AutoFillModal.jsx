import { useState } from 'react';
import { useApplyAutofill, useAutofillPreview } from '../../api/hooks';
import { Button, Checkbox, Input, Modal, ShiftDot } from '../ui';
import { useViewer } from '../../contexts/ViewerContext';
import { PreviewStep } from './AutoFillPreview';
import { useForm } from '../../lib/useForm';
import { wordForms } from '../../lib/words';

/**
 * Two steps in one modal: pick the range/types/fellows, preview the proposal
 * (nothing is written), then Apply. The preview lives in AutoFillPreview.jsx.
 * `keep_as_draft` is suggested from the preview's months: on by default only
 * when no published month has shifts fellows can see (api-v2b.md). A 409 from
 * Apply is shown inline so the chief can fix the months and retry.
 */
export function AutoFillModal({ shiftTypes, holidays, start, end, onClose }) {
  const { fellows } = useViewer();
  const forms = wordForms();
  const [step, setStep] = useState('form');
  const [keepDraft, setKeepDraft] = useState(null); // null = follow the suggestion
  const [applyError, setApplyError] = useState('');
  const form = useForm({
    start,
    end,
    weekend_as_block: true, // DEFAULT ON per the contract note
    type_ids: shiftTypes.filter((t) => t.active).map((t) => t.id),
    fellow_ids: fellows.map((f) => f.id),
  });
  const preview = useAutofillPreview();
  const apply = useApplyAutofill({
    onSuccess: onClose,
    onError: (error) => setApplyError(error.message), // shown inline in the preview step
  });
  const data = preview.data;

  const { start: from, end: to, type_ids: typeIds, fellow_ids: fellowIds } = form.values;
  const reversed = Boolean(from && to && to < from);
  // The server reads an empty list as "everyone" / "every type", so ask for a choice instead.
  const ready = from && to && !reversed && typeIds.length > 0 && fellowIds.length > 0;
  const yearsWithoutHolidays = [...new Set([from, to].filter(Boolean).map((date) => date.slice(0, 4)))].filter(
    (year) => !holidays.some((h) => h.date.startsWith(year)),
  );

  const runPreview = () => {
    const values = form.values;
    setApplyError('');
    setKeepDraft(null);
    preview.mutate({
      start: values.start,
      end: values.end,
      shift_type_keys: shiftTypes
        .filter((t) => values.type_ids.includes(t.id))
        .map((t) => t.key),
      fellow_ids: values.fellow_ids,
      weekend_as_block: values.weekend_as_block,
    });
    setStep('preview');
  };

  return (
    <Modal
      title="Auto-fill shifts"
      size="lg"
      onClose={onClose}
      footer={
        step === 'form' ? (
          <>
            <Button onClick={onClose}>Cancel</Button>
            <Button variant="primary" onClick={runPreview} disabled={!ready} loading={preview.isPending}>
              Preview proposal
            </Button>
          </>
        ) : (
          <>
            <Button onClick={() => setStep('form')}>Back</Button>
            <Button
              variant="primary"
              loading={apply.isPending}
              disabled={preview.isPending || !data?.assignments.length}
              onClick={() =>
                apply.mutate({
                  assignments: data.assignments,
                  keep_as_draft: keepDraft ?? !(data.months ?? []).some((m) => m.status === 'published' && m.shift_count > 0),
                })
              }
            >
              Apply {data?.assignments?.length ?? 0} shifts
            </Button>
          </>
        )
      }
    >
      {step === 'form' ? (
        <div className="space-y-4">
          <div className="grid gap-4 sm:grid-cols-2">
            <Input label="From" type="date" required {...form.field('start')} />
            <Input
              label="To"
              type="date"
              required
              error={reversed ? 'This is before the start date.' : undefined}
              {...form.field('end')}
            />
          </div>
          {yearsWithoutHolidays.length > 0 && (
            <p className="rounded-md bg-amber-100 px-3 py-2 text-xs text-amber-950 dark:bg-amber-500/10 dark:text-amber-200">
              No holidays are listed for {yearsWithoutHolidays.join(' and ')}, so they would be filled like ordinary
              days. Add them first with the calendar button on this page.
            </p>
        )}
          <Checkbox
            label="Keep each weekend with one person"
            hint={`Saturday and Sunday of a type go to the same ${forms.one}. Recommended: everyone works fewer weekends.`}
            {...form.checkbox('weekend_as_block')}
          />
          <fieldset>
            <legend className="mb-1 text-sm font-medium">Shift types</legend>
            <div className="grid gap-1 sm:grid-cols-2">
              {shiftTypes.filter((t) => t.active).map((t) => (
                <Checkbox
                  key={t.id}
                  label={
                    <span className="flex items-center gap-1.5">
                      <ShiftDot color={t.color} /> {t.name}
                    </span>
                  }
                  name="type_ids"
                  checked={form.values.type_ids.includes(t.id)}
                  onChange={(e) =>
                    form.set(
                      'type_ids',
                      e.target.checked
                        ? [...form.values.type_ids, t.id]
                        : form.values.type_ids.filter((id) => id !== t.id),
                    )
                  }
                />
              ))}
            </div>
          </fieldset>
          <fieldset>
            <legend className="mb-1 text-sm font-medium">{forms.Many}</legend>
            <div className="grid gap-1 sm:grid-cols-2">
              {fellows.map((f) => (
                <Checkbox
                  key={f.id}
                  label={f.name}
                  name="fellow_ids"
                  checked={form.values.fellow_ids.includes(f.id)}
                  onChange={(e) =>
                    form.set(
                      'fellow_ids',
                      e.target.checked
                        ? [...form.values.fellow_ids, f.id]
                        : form.values.fellow_ids.filter((id) => id !== f.id),
                    )
                  }
                />
              ))}
            </div>
          </fieldset>
          <p className="text-xs text-muted">
            Nothing is written until you press Apply. A shift somebody already holds is kept, not proposed again.
          </p>
        </div>
      ) : (
        <PreviewStep
          data={data}
          loading={preview.isPending}
          error={preview.error}
          shiftTypes={shiftTypes}
          fellows={fellows}
          keepDraft={keepDraft}
          onKeepDraft={setKeepDraft}
          applyError={applyError}
        />
      )}
    </Modal>
  );
}
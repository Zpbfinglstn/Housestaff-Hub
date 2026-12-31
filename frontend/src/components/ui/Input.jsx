import { useId } from 'react';

const CONTROL = `w-full rounded-md border bg-surface px-3 text-base text-ink sm:text-sm
  disabled:cursor-not-allowed disabled:opacity-60`;
const HEIGHT = 'h-9 touch:h-10';

/** Label, hint and error around one control. */
function Field({ id, label, hint, error, required, className = '', children }) {
  return (
    <div className={className}>
      {label && (
        <label htmlFor={id} className="mb-1 block text-sm font-medium">
          {label}
          {required && <span className="text-red-700 dark:text-red-400"> *</span>}
        </label>
      )}
      {children}
      {(error || hint) && (
        <p id={`${id}-note`} className={`mt-1 text-xs ${error ? 'text-red-700 dark:text-red-400' : 'text-muted'}`}>
          {error || hint}
        </p>
      )}
    </div>
  );
}

function useControl({ id, error, hint }) {
  const generated = useId();
  const controlId = id ?? generated;
  return {
    id: controlId,
    'aria-invalid': error ? true : undefined,
    'aria-describedby': error || hint ? `${controlId}-note` : undefined,
    border: error ? 'border-red-600' : 'border-line',
  };
}

/** <Input label="Date" type="date" required {...form.field('date')} /> */
export function Input({ id, label, hint, error, required, className, ...props }) {
  const { border, ...control } = useControl({ id, error, hint });
  return (
    <Field {...{ id: control.id, label, hint, error, required, className }}>
      <input {...control} required={required} className={`${CONTROL} ${HEIGHT} ${border}`} {...props} />
    </Field>
  );
}

/**
 * <Select label="Kind" options={EVENT_KINDS} {...form.field('kind')} />
 * options: [{ value, label }]. `placeholder` adds an empty first choice.
 */
export function Select({ id, label, hint, error, required, className, options, placeholder, ...props }) {
  const { border, ...control } = useControl({ id, error, hint });
  return (
    <Field {...{ id: control.id, label, hint, error, required, className }}>
      <select {...control} required={required} className={`${CONTROL} ${HEIGHT} ${border}`} {...props}>
        {placeholder !== undefined && <option value="">{placeholder}</option>}
        {options.map((option) => (
          <option key={option.value} value={option.value}>
            {option.label}
          </option>
        ))}
      </select>
    </Field>
  );
}

/** Free text: put a <PhiNotice /> in the same form. */
export function Textarea({ id, label, hint, error, required, className, rows = 3, ...props }) {
  const { border, ...control } = useControl({ id, error, hint });
  return (
    <Field {...{ id: control.id, label, hint, error, required, className }}>
      <textarea {...control} rows={rows} required={required} className={`${CONTROL} resize-y py-2 ${border}`} {...props} />
    </Field>
  );
}

/** <FileInput label="CSV file" accept=".csv" file={file} onChange={setFile} /> */
export function FileInput({ id, label, hint, error, required, className, file, onChange, ...props }) {
  const { border, ...control } = useControl({ id, error, hint });
  return (
    <Field {...{ id: control.id, label, hint, error, required, className }}>
      <input
        {...control}
        type="file"
        // Otherwise a corrected file of the same name could not be chosen again.
        onClick={(e) => {
          e.currentTarget.value = '';
        }}
        onChange={(e) => e.target.files?.[0] && onChange(e.target.files[0])}
        className="block w-full text-sm text-muted file:mr-3 file:rounded-md file:border file:border-solid file:border-line file:bg-surface file:px-3 file:py-1.5 file:text-sm file:text-ink"
        {...props}
      />
      {file && <p className="mt-1 text-xs text-ink">Selected: {file.name}</p>}
    </Field>
  );
}

/** <Checkbox label="Pinned" {...form.checkbox('pinned')} /> */
export function Checkbox({ label, hint, className = '', ...props }) {
  return (
    <label className={`flex cursor-pointer items-start gap-2.5 py-1 text-sm touch:min-h-10 touch:py-2.5 ${className}`}>
      <input type="checkbox" className="mt-0.5 h-4 w-4 shrink-0" {...props} />
      <span>
        <span className="font-medium">{label}</span>
        {hint && <span className="block text-xs text-muted">{hint}</span>}
      </span>
    </label>
  );
}

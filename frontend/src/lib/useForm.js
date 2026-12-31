import { useState } from 'react';

/**
 * Form state for the ui inputs.
 *
 *   const form = useForm({ title: '', pinned: false });
 *   <Input label="Title" {...form.field('title')} />
 *   <Checkbox label="Pinned" {...form.checkbox('pinned')} />
 *   save.mutate(form.payload());
 */
export function useForm(initial) {
  const [values, setValues] = useState(initial);
  const set = (name, value) => setValues((current) => ({ ...current, [name]: value }));

  return {
    values,
    set,
    field: (name) => ({ name, value: values[name] ?? '', onChange: (e) => set(name, e.target.value) }),
    checkbox: (name) => ({ name, checked: Boolean(values[name]), onChange: (e) => set(name, e.target.checked) }),
    /** Trimmed values; an empty field becomes null, which is what the API expects. */
    payload: () =>
      Object.fromEntries(
        Object.entries(values).map(([name, value]) => [
          name,
          typeof value === 'string' ? value.trim() || null : value,
        ]),
      ),
  };
}

import { useEffect, useId, useMemo, useRef, useState } from 'react';
import { useQuery } from '@tanstack/react-query';
import { Check, ChevronDown, Search } from 'lucide-react';
import { api } from '../api/client';
import { Button } from './ui';

export const DEFAULT_SPECIALTY = 'Internal Medicine';
const NONE = { id: 'none', value: 'none', label: 'None (start without labels)' };

/** What people type when it is not ACGME's own wording. */
const ALSO = {
  'Allergy and Immunology': 'allergist',
  'Anesthesiology': 'anaesthesia anesthesia',
  'Cardiovascular Disease': 'cardiology heart',
  'Clinical Cardiac Electrophysiology': 'ep cardiology',
  'Colon and Rectal Surgery': 'colorectal',
  'Critical Care Medicine': 'icu intensive',
  'Diagnostic Radiology': 'imaging',
  'Emergency Medicine': 'er ed',
  'Emergency Medical Services': 'ems prehospital',
  'Endocrinology, Diabetes, and Metabolism': 'endocrine',
  'Family Medicine': 'fm primary care',
  'Gastroenterology': 'gi',
  'Hematology and Medical Oncology': 'heme onc cancer',
  'Hospice and Palliative Medicine': 'hpm',
  'Infectious Disease': 'id',
  'Internal Medicine': 'im general medicine',
  'Interventional Radiology': 'ir',
  'Maternal-Fetal Medicine': 'mfm perinatology',
  'Medical Oncology': 'cancer',
  'Neonatal-Perinatal Medicine': 'nicu neonatology',
  'Nephrology': 'kidney renal',
  'Neurological Surgery': 'neurosurgery',
  'Obstetrics and Gynecology': 'obgyn ob gyn ob/gyn',
  'Ophthalmology': 'eye',
  'Otolaryngology - Head and Neck Surgery': 'ent ear nose throat',
  'Pediatric Critical Care Medicine': 'picu icu',
  'Pediatric Gastroenterology': 'gi',
  'Pediatric Hematology-Oncology': 'heme onc cancer',
  'Pediatrics': 'peds children',
  'Physical Medicine and Rehabilitation': 'pmr pm&r physiatry',
  'Pulmonary Disease': 'pulmonology lung',
  'Pulmonary Disease and Critical Care Medicine': 'pulmonology pccm icu',
  'Reproductive Endocrinology and Infertility': 'rei ivf fertility',
  'Surgery': 'general surgery',
  'Thoracic Surgery': 'cardiothoracic ct cardiac',
  'Transitional Year': 'ty intern',
};

const simplify = (text) => text.toLowerCase().replace(/paed/g, 'ped').replace(/aes/g, 'es');

/** Every word typed has to begin a word of the name, in any order. */
function matches(name, query) {
  const words = simplify(`${name} ${ALSO[name] ?? ''}`).split(/[\s,()/-]+/);
  words.push(...(ALSO[name] ?? '').split(' '));
  return simplify(query).split(/[\s,-]+/).filter(Boolean).every((part) => words.some((w) => w.startsWith(part)));
}

/**
 * Chooses the specialty whose article labels to add. `value` is ACGME's name, or
 * 'none'. Closed, it is one button; open, a search box over a list with headings.
 * A subspecialty stands under each of its headings, but only once in a search.
 */
export default function SpecialtyPicker({ label, hint, value, onChange, allowNone = true }) {
  const id = useId();
  const [open, setOpen] = useState(false);
  const [query, setQuery] = useState('');
  const [active, setActive] = useState(0);
  const panel = useRef(null);
  const button = useRef(null);
  const list = useRef(null);

  const sets = useQuery({
    queryKey: ['starter-sets'],
    queryFn: () => api.labels.starterSets(),
    staleTime: Infinity,
    meta: { inlineError: true },
  });

  const groups = useMemo(() => {
    const seen = new Set();
    const searching = query.trim() !== '';
    const found = (sets.data?.groups ?? []).map(({ heading, specialties }) => ({
      heading,
      options: specialties
        .filter((name) => {
          if (!searching) return true;
          if (seen.has(name) || !matches(name, query)) return false;
          seen.add(name);
          return true;
        })
        .map((name) => ({ id: `${heading}/${name}`, value: name, label: name })),
    }));
    if (allowNone && (!searching || 'none'.startsWith(query.trim().toLowerCase()))) {
      found.unshift({ heading: '', options: [NONE] });
    }
    return found.filter((group) => group.options.length);
  }, [sets.data, query, allowNone]);

  const options = groups.flatMap((group) => group.options);
  const optionId = (option) => `${id}-${options.indexOf(option)}`;

  // On a phone the keyboard takes the lower half, so the list goes to the top.
  useEffect(() => {
    if (open) panel.current.scrollIntoView({ block: window.innerWidth < 640 ? 'start' : 'nearest' });
  }, [open]);

  const show = () => {
    setQuery('');
    setActive(0);
    setOpen(true);
  };
  const close = () => {
    setOpen(false);
    // After the search box is gone, or the focus would be lost with it.
    requestAnimationFrame(() => button.current?.focus());
  };
  const choose = (option) => {
    onChange(option.value);
    close();
  };
  const move = (to) => {
    const next = Math.max(0, Math.min(options.length - 1, to));
    setActive(next);
    list.current?.querySelector(`[id="${id}-${next}"]`)?.scrollIntoView({ block: 'nearest' });
  };
  const onKeyDown = (event) => {
    if (event.key === 'ArrowDown') move(active + 1);
    else if (event.key === 'ArrowUp') move(active - 1);
    else if (event.key === 'Escape') {
      event.stopPropagation(); // the dialog around it stays open
      close();
    } else if (event.key === 'Enter') {
      if (options[active]) choose(options[active]);
    } else return;
    event.preventDefault(); // Enter must not send the form
  };

  return (
    <div ref={panel} className="scroll-m-4">
      <span id={`${id}-label`} className="mb-1 block text-sm font-medium">
        {label}
      </span>
      {!open ? (
        <button
          ref={button}
          type="button"
          aria-haspopup="listbox"
          aria-expanded="false"
          aria-labelledby={`${id}-label ${id}-value`}
          onClick={show}
          className="flex min-h-9 w-full items-center gap-2 rounded-md border border-line bg-surface px-3 py-1.5 text-left text-base text-ink touch:min-h-10 sm:text-sm"
        >
          <span id={`${id}-value`} className="min-w-0 flex-1">
            {value === 'none' ? NONE.label : value}
          </span>
          <ChevronDown className="h-4 w-4 shrink-0 text-muted" aria-hidden="true" />
        </button>
      ) : (
        <div className="overflow-hidden rounded-md border border-accent bg-surface">
          <div className="relative border-b border-line">
            <Search
              className="pointer-events-none absolute left-3 top-1/2 h-4 w-4 -translate-y-1/2 text-muted"
              aria-hidden="true"
            />
            <input
              type="text"
              autoFocus
              role="combobox"
              aria-expanded="true"
              aria-controls={`${id}-list`}
              aria-activedescendant={options[active] ? `${id}-${active}` : undefined}
              aria-labelledby={`${id}-label`}
              autoComplete="off"
              placeholder="Search, e.g. cardiology"
              value={query}
              onChange={(e) => {
                setQuery(e.target.value);
                setActive(0);
              }}
              onKeyDown={onKeyDown}
              className="h-10 w-full bg-surface pl-9 pr-20 text-base text-ink placeholder:text-muted sm:text-sm"
            />
            <Button variant="ghost" size="sm" onClick={close} className="absolute right-1 top-1/2 -translate-y-1/2">
              Cancel
            </Button>
          </div>
          <div
            ref={list}
            id={`${id}-list`}
            role="listbox"
            aria-labelledby={`${id}-label`}
            className="max-h-64 overflow-y-auto overscroll-contain py-1"
          >
            {groups.map((group) => (
              <div key={group.heading} role="group" aria-label={group.heading || 'No specialty'}>
                {group.heading && (
                  <p aria-hidden="true" className="px-3 pb-1 pt-3 text-xs font-semibold text-muted">
                    {group.heading}
                  </p>
                )}
                {group.options.map((option) => (
                  <div
                    key={option.id}
                    id={optionId(option)}
                    role="option"
                    aria-selected={option.value === value}
                    onClick={() => choose(option)}
                    className={`flex cursor-pointer items-center gap-2 px-3 py-1.5 text-sm hover:bg-raised touch:min-h-11 ${
                      options[active] === option ? 'bg-raised' : ''
                    }`}
                  >
                    <span className="min-w-0 flex-1">{option.label}</span>
                    {option.value === value && <Check className="h-4 w-4 shrink-0 text-accent" aria-hidden="true" />}
                  </div>
                ))}
              </div>
            ))}
            {sets.isPending && <p className="px-3 py-3 text-sm text-muted">Loading the list…</p>}
            {sets.data && !options.length && (
              <p className="px-3 py-3 text-sm text-muted">Nothing found. Try a shorter word.</p>
            )}
            {sets.isError && (
              <div className="flex items-center justify-between gap-2 px-3 py-2 text-sm text-muted">
                The list could not be loaded.
                <Button size="sm" onClick={() => sets.refetch()}>
                  Try again
                </Button>
              </div>
            )}
          </div>
        </div>
      )}
      {hint && <p className="mt-1 text-xs text-muted">{hint}</p>}
    </div>
  );
}

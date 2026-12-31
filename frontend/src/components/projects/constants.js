// Shared label/color metadata for the Projects board.

export const STAGES = [
  { id: 'idea', label: 'Idea', dot: 'bg-slate-400' },
  { id: 'approvals', label: 'Approvals', dot: 'bg-amber-400' },
  { id: 'data_collection', label: 'Data Collection', dot: 'bg-blue-400' },
  { id: 'analysis', label: 'Analysis', dot: 'bg-cyan-400' },
  { id: 'writing', label: 'Writing', dot: 'bg-violet-400' },
  { id: 'submitted', label: 'Submitted', dot: 'bg-orange-400' },
  { id: 'complete', label: 'Complete', dot: 'bg-emerald-400' },
];

// Stages a new project can start in; the rest are reached by moving it along.
export const START_STAGES = STAGES.filter((s) => !['submitted', 'complete'].includes(s.id));

export const PROJECT_TYPES = [
  { id: 'qi', label: 'QI' },
  { id: 'case_report', label: 'Case Report' },
  { id: 'retrospective_study', label: 'Retrospective' },
  { id: 'prospective_study', label: 'Prospective' },
  { id: 'other', label: 'Other' },
];

export const IRB_STATUSES = [
  { id: 'not_required', label: 'No IRB needed', tone: 'neutral' },
  { id: 'not_submitted', label: 'IRB not submitted', tone: 'warning' },
  { id: 'pending', label: 'IRB pending', tone: 'warning' },
  { id: 'approved', label: 'IRB approved', tone: 'success' },
  { id: 'exempt', label: 'IRB exempt', tone: 'info' },
  { id: 'expired', label: 'IRB expired', tone: 'danger' },
];

export const TASK_STATUSES = [
  { id: 'todo', label: 'To do', tone: 'neutral' },
  { id: 'doing', label: 'In progress', tone: 'info' },
  { id: 'done', label: 'Done', tone: 'success' },
];

export const stageLabel = (id) => STAGES.find((s) => s.id === id)?.label || id;
export const typeLabel = (id) => PROJECT_TYPES.find((t) => t.id === id)?.label || id;
export const irbStatus = (id) => IRB_STATUSES.find((s) => s.id === id) || null;
export const taskStatus = (id) => TASK_STATUSES.find((s) => s.id === id) || null;
export const typeOptions = PROJECT_TYPES.map((t) => ({ value: t.id, label: t.label }));
export const irbOptions = IRB_STATUSES.map((s) => ({ value: s.id, label: s.label }));
export const stageOptions = STAGES.map((s) => ({ value: s.id, label: s.label }));

// Initials for a name ("Dr. Jane Smith" -> "JS").
export const initials = (name = '') =>
  name
    .split(/\s+/)
    .filter((w) => w[0] && !/^(dr\.?|prof\.?|mr\.?|ms\.?|mrs\.?)$/i.test(w))
    .map((w) => w[0])
    .join('')
    .toUpperCase()
    .slice(0, 2);
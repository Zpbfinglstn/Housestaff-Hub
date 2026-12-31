import { useState } from 'react';
import { useMutation } from '@tanstack/react-query';
import { Plus, X } from 'lucide-react';
import { api } from '../../api/client';
import { useFellows } from '../../api/hooks';
import { Button, IconButton, Input, Modal, PhiNotice, Select, Textarea } from '../ui';
import { PROJECT_TYPES, IRB_STATUSES, START_STAGES } from './constants';
import ContributorPicker from './ContributorPicker';
import { useForm } from '../../lib/useForm';

const EMPTY = {
  title: '',
  description: '',
  project_type: 'qi',
  stage: 'idea',
  target_date: '',
  irb_status: 'not_required',
  irb_reference: '',
  irb_expiry: '',
};

/** Creates a project with optional contributors and first tasks. */
export default function NewProjectModal({ onClose, onCreated }) {
  const [contributorIds, setContributorIds] = useState([]);
  const [initialTasks, setInitialTasks] = useState([]);
  const [task, setTask] = useState('');
  const form = useForm(EMPTY);
  const { data: people = [] } = useFellows();

  const create = useMutation({
    mutationFn: (body) => api.projects.create(body),
    meta: { success: 'Project created' },
    onSuccess: (project) => {
      onClose();
      onCreated?.(project.id);
    },
  });
  const errors = create.error?.fields ?? {};
  const showIrbFields = ['approved', 'pending'].includes(form.values.irb_status);

  const addTask = () => {
    const title = task.trim();
    if (!title) return;
    setInitialTasks((t) => [...t, { title }]);
    setTask('');
  };

  const submit = () => {
    const values = form.payload();
    create.mutate({
      ...values,
      description: values.description || null,
      target_date: values.target_date || null,
      irb_reference: values.irb_reference || null,
      irb_expiry: values.irb_expiry || null,
      fellow_ids: contributorIds,
      tasks: initialTasks,
    });
  };

  return (
    <Modal
      title="New project"
      description="Track a research project on the board"
      onClose={onClose}
      onSubmit={submit}
      footer={
        <>
          <Button onClick={onClose}>Cancel</Button>
          <Button type="submit" variant="primary" loading={create.isPending}>
            Create project
          </Button>
        </>
      }
    >
      <PhiNotice />
      <Input
        label="Title"
        required
        placeholder="e.g. Reduced Length of Stay After Enhanced Recovery"
        error={errors.title}
        {...form.field('title')}
      />
      <Textarea
        label="Description"
        hint="One or two sentences about the goal and scope."
        error={errors.description}
        {...form.field('description')}
      />
      <div className="grid gap-4 sm:grid-cols-2">
        <Select label="Project type" options={PROJECT_TYPES.map((t) => ({ value: t.id, label: t.label }))} {...form.field('project_type')} />
        <Select label="Starting stage" options={START_STAGES.map((s) => ({ value: s.id, label: s.label }))} {...form.field('stage')} />
        <Input label="Target / due date" type="date" {...form.field('target_date')} />
        <Select label="IRB status" options={IRB_STATUSES.map((s) => ({ value: s.id, label: s.label }))} {...form.field('irb_status')} />
      </div>
      {showIrbFields && (
        <div className="grid gap-4 sm:grid-cols-2">
          <Input label="IRB reference #" placeholder="e.g. 2024-0198" error={errors.irb_reference} {...form.field('irb_reference')} />
          <Input label="IRB expiry" type="date" error={errors.irb_expiry} {...form.field('irb_expiry')} />
        </div>
      )}

      <div>
        <p className="mb-1 block text-sm font-medium">Contributors</p>
        <ContributorPicker
          people={people}
          selected={people.filter((p) => contributorIds.includes(p.id))}
          onToggle={(id) =>
            setContributorIds((ids) => (ids.includes(id) ? ids.filter((x) => x !== id) : [...ids, id]))
          }
        />
      </div>

      <div>
        <p className="mb-1 block text-sm font-medium">Initial tasks</p>
        <div className="flex gap-2">
          <input
            value={task}
            onChange={(e) => setTask(e.target.value)}
            onKeyDown={(e) => {
              if (e.key === 'Enter') {
                e.preventDefault();
                addTask();
              }
            }}
            placeholder="e.g. Draft IRB protocol"
            aria-label="New task"
            className="w-full flex-1 rounded-md border border-line bg-surface px-3 py-2 text-sm text-ink placeholder:text-muted"
          />
          <Button icon={Plus} onClick={addTask} disabled={!task.trim()}>
            Add
          </Button>
        </div>
        {initialTasks.length > 0 && (
          <ul className="mt-2 space-y-1">
            {initialTasks.map((t, i) => (
              <li
                key={`${t.title}-${i}`}
                className="flex items-center justify-between gap-2 rounded-md bg-raised px-3 py-1.5 text-sm"
              >
                <span className="truncate">{t.title}</span>
                <IconButton
                  icon={X}
                  label={`Remove task ${t.title}`}
                  onClick={() => setInitialTasks((x) => x.filter((_, j) => j !== i))}
                />
              </li>
            ))}
          </ul>
        )}
      </div>

      {/* No field: general. Field "title" while the title is fine: one of the tasks. */}
      {create.error && !['title', 'description', 'irb_reference', 'irb_expiry'].some((name) => errors[name]) && (
        <p className="text-sm text-red-700 dark:text-red-400">{create.error.message}</p>
      )}
    </Modal>
  );
}
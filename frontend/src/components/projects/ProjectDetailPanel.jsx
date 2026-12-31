import { useState } from 'react';
import { useMutation, useQuery } from '@tanstack/react-query';
import { ArrowRight, Trash2 } from 'lucide-react';
import { api } from '../../api/client';
import {
  Badge,
  Button,
  ConfirmModal,
  Input,
  Modal,
  PhiNotice,
  QueryState,
  Select,
  Textarea,
} from '../ui';
import { IRB_STATUSES, PROJECT_TYPES, STAGES, irbStatus, stageLabel, typeLabel } from './constants';
import ProjectContributors from './ProjectContributors';
import ProjectTasks from './ProjectTasks';
import { useForm } from '../../lib/useForm';

const toForm = (d) => ({
  title: d.title,
  description: d.description || '',
  project_type: d.project_type,
  target_date: d.target_date || '',
  irb_status: d.irb_status || '',
  irb_reference: d.irb_reference || '',
  irb_expiry: d.irb_expiry || '',
});

/** The editable body; keyed by project id so its form state starts fresh. */
function DetailBody({ projectId, detail, onClose }) {
  const form = useForm(toForm(detail));
  const [confirmingDelete, setConfirmingDelete] = useState(false);

  const update = useMutation({
    mutationFn: (body) => api.projects.update(projectId, body),
    meta: { success: 'Changes saved' },
  });
  const move = useMutation({
    mutationFn: (stage) => api.projects.moveStage(projectId, stage),
    meta: { success: (p) => `Moved to ${stageLabel(p.stage)}` },
  });
  const remove = useMutation({
    mutationFn: () => api.projects.delete(projectId),
    meta: { success: 'Project deleted' },
    onSuccess: onClose,
  });

  const fieldErrors = update.error?.fields ?? {};
  const showIrbRef = ['approved', 'pending', 'exempt', 'expired', 'not_submitted'].includes(
    form.values.irb_status
  );
  const showIrbExpiry = ['approved', 'pending', 'expired'].includes(form.values.irb_status);
  const irb = irbStatus(detail.irb_status);
  const stageIndex = STAGES.findIndex((s) => s.id === detail.stage);

  const saveMeta = () => {
    const body = {};
    if (form.values.title !== detail.title) body.title = form.values.title.trim() || detail.title;
    if (form.values.description !== (detail.description || ''))
      body.description = form.values.description.trim() || null;
    if (form.values.project_type !== detail.project_type)
      body.project_type = form.values.project_type;
    if (form.values.target_date !== (detail.target_date || ''))
      body.target_date = form.values.target_date || null;
    if (form.values.irb_status !== (detail.irb_status || ''))
      body.irb_status = form.values.irb_status || null;
    if (form.values.irb_reference !== (detail.irb_reference || ''))
      body.irb_reference = form.values.irb_reference.trim() || null;
    if (form.values.irb_expiry !== (detail.irb_expiry || ''))
      body.irb_expiry = form.values.irb_expiry || null;
    if (Object.keys(body).length === 0) return;
    update.mutate(body);
  };

  return (
    <>
      <PhiNotice />
      <div className="flex flex-wrap items-center gap-1.5">
        <Badge tone="accent">{typeLabel(detail.project_type)}</Badge>
        <Badge tone="neutral">{stageLabel(detail.stage)}</Badge>
        {irb && detail.irb_status !== 'not_required' && <Badge tone={irb.tone}>{irb.label}</Badge>}
      </div>

      <Input
        label="Title"
        required
        error={fieldErrors.title}
        {...form.field('title')}
      />

      <div className="flex flex-wrap items-end gap-2">
        <Select
          label="Current stage"
          className="min-w-44 flex-1"
          options={STAGES.map((s) => ({ value: s.id, label: s.label }))}
          value={detail.stage}
          onChange={(e) => move.mutate(e.target.value)}
          disabled={move.isPending}
        />
        {stageIndex < STAGES.length - 1 && (
          <Button
            icon={ArrowRight}
            loading={move.isPending}
            onClick={() => move.mutate(STAGES[stageIndex + 1].id)}
            title="Advance to the next stage"
          >
            Advance
          </Button>
        )}
      </div>

      <div className="grid gap-4 sm:grid-cols-2">
        <Select
          label="Project type"
          options={PROJECT_TYPES.map((t) => ({ value: t.id, label: t.label }))}
          {...form.field('project_type')}
        />
        <Input label="Target / due date" type="date" {...form.field('target_date')} />
        <Select
          label="IRB status"
          placeholder="—"
          options={IRB_STATUSES.map((s) => ({ value: s.id, label: s.label }))}
          {...form.field('irb_status')}
        />
        {showIrbRef && (
          <Input
            label="IRB reference #"
            placeholder="e.g. 2024-0198"
            error={fieldErrors.irb_reference}
            {...form.field('irb_reference')}
          />
        )}
        {showIrbExpiry && (
          <Input label="IRB expiry" type="date" error={fieldErrors.irb_expiry} {...form.field('irb_expiry')} />
        )}
      </div>

      <Textarea
        label="Description"
        placeholder="What is this project about?"
        error={fieldErrors.description}
        {...form.field('description')}
      />

      <div className="flex flex-wrap items-center gap-2">
        <Button variant="primary" loading={update.isPending} onClick={saveMeta}>
          Save changes
        </Button>
        {update.error && !Object.keys(fieldErrors).length && (
          <p className="text-sm text-red-700 dark:text-red-400">{update.error.message}</p>
        )}
      </div>

      <ProjectContributors projectId={projectId} contributors={detail.contributors || []} />
      <ProjectTasks
        projectId={projectId}
        tasks={detail.tasks || []}
        done={detail.task_done}
        total={detail.task_total}
      />

      <div className="border-t border-line pt-4">
        <Button variant="danger" icon={Trash2} onClick={() => setConfirmingDelete(true)}>
          Delete project
        </Button>
      </div>

      {confirmingDelete && (
        <ConfirmModal
          title={`Delete “${detail.title}”?`}
          loading={remove.isPending}
          onConfirm={() => remove.mutate()}
          onClose={() => setConfirmingDelete(false)}
        >
          The project and all its tasks are removed. This cannot be undone.
        </ConfirmModal>
      )}
    </>
  );
}

/**
 * Project detail: metadata form, stage control, contributors and tasks.
 * Opens as a modal over the board; everything refreshes by itself after writes.
 */
export default function ProjectDetailPanel({ projectId, onClose }) {
  const detail = useQuery({
    queryKey: ['project-detail', projectId],
    queryFn: () => api.projects.get(projectId),
    enabled: !!projectId,
    meta: { inlineError: true },
  });

  return (
    <Modal
      title="Project"
      size="lg"
      onClose={onClose}
      footer={<Button onClick={onClose}>Close</Button>}
    >
      <QueryState query={detail}>
        {(d) => (
          <DetailBody key={d.id} projectId={projectId} detail={d} onClose={onClose} />
        )}
      </QueryState>
    </Modal>
  );
}
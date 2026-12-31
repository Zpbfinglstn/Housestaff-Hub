import { useState } from 'react';
import { useMutation } from '@tanstack/react-query';
import { GripVertical, Plus, X } from 'lucide-react';
import {
  DndContext,
  closestCenter,
  PointerSensor,
  useSensor,
  useSensors,
} from '@dnd-kit/core';
import {
  SortableContext,
  verticalListSortingStrategy,
  useSortable,
  arrayMove,
} from '@dnd-kit/sortable';
import { CSS } from '@dnd-kit/utilities';
import { api } from '../../api/client';
import { Badge, Button, ConfirmModal, IconButton } from '../ui';
import { taskStatus } from './constants';

const NEXT_STATUS = { todo: 'doing', doing: 'done', done: 'todo' };

/** One task row: drag to reorder, click the badge to cycle its status. */
function SortableTaskRow({ task, onCycleStatus, onDueChange, onDelete }) {
  const { attributes, listeners, setNodeRef, transform, transition } = useSortable({
    id: task.id,
    data: { type: 'TASK', task },
  });
  const style = { transform: CSS.Transform.toString(transform), transition };
  const st = taskStatus(task.status);

  return (
    <li
      ref={setNodeRef}
      style={style}
      {...attributes}
      {...listeners}
      className="flex cursor-grab flex-wrap items-center gap-2 rounded-md border border-line sm:flex-nowrap bg-surface px-2 py-1.5 active:cursor-grabbing"
    >
      <GripVertical className="h-4 w-4 shrink-0 text-muted" aria-hidden="true" />
      <button
        type="button"
        onClick={(e) => {
          e.stopPropagation();
          onCycleStatus(task);
        }}
        className="shrink-0 rounded transition-shadow hover:ring-2 hover:ring-accent-soft touch:min-h-10"
        title="Click to cycle status"
      >
        <Badge tone={st?.tone}>{st?.label || task.status}</Badge>
      </button>
      <span
        className={`min-w-0 flex-1 basis-28 text-sm ${
          task.status === 'done' ? 'text-muted line-through' : ''
        }`}
      >
        {task.title}
      </span>
      <input
        type="date"
        onClick={(e) => e.stopPropagation()}
        value={task.due_date || ''}
        onChange={(e) => onDueChange(task, e.target.value || null)}
        aria-label={`Due date for ${task.title}`}
        className="order-last w-32 shrink-0 rounded border border-line bg-surface px-1 py-0.5 text-xs text-muted touch:h-9 sm:order-none"
      />
      <IconButton
        icon={X}
        label={`Delete task ${task.title}`}
        danger
        onClick={(e) => {
          e.stopPropagation();
          onDelete(task);
        }}
      />
    </li>
  );
}

/**
 * The tasks section of the project detail: progress bar, sortable list,
 * quick add. Deletes go through a ConfirmModal, never window.confirm.
 */
export default function ProjectTasks({ projectId, tasks, done, total }) {
  const [newTask, setNewTask] = useState('');
  const [deleting, setDeleting] = useState(null);
  const sensors = useSensors(useSensor(PointerSensor, { activationConstraint: { distance: 4 } }));

  const create = useMutation({
    mutationFn: (data) => api.projects.tasks.create(projectId, data),
    meta: { success: 'Task added' },
  });
  const update = useMutation({
    mutationFn: ({ taskId, data }) => api.projects.tasks.update(projectId, taskId, data),
  });
  const remove = useMutation({
    mutationFn: (taskId) => api.projects.tasks.delete(projectId, taskId),
    meta: { success: 'Task deleted' },
    onSuccess: () => setDeleting(null),
  });
  const reorder = useMutation({
    mutationFn: (taskIds) => api.projects.tasks.reorder(projectId, taskIds),
  });

  const addTask = () => {
    const title = newTask.trim();
    if (!title) return;
    create.mutate({ title }, { onSuccess: () => setNewTask('') }); // a refused text stays to be corrected
  };

  const onDragEnd = (event) => {
    const { active, over } = event;
    if (!over || active.id === over.id) return;
    const oldIndex = tasks.findIndex((t) => t.id === active.id);
    const newIndex = tasks.findIndex((t) => t.id === over.id);
    reorder.mutate(arrayMove(tasks, oldIndex, newIndex).map((t) => t.id));
  };

  const taskError = create.error?.fields?.title;

  return (
    <div>
      <div className="mb-1.5 flex items-center justify-between">
        <span className="text-xs font-medium text-muted">
          Tasks ({done}/{total} done)
        </span>
      </div>
      {total > 0 && (
        <div
          className="mb-2 h-1.5 w-full overflow-hidden rounded-full bg-raised"
          role="progressbar"
          aria-valuenow={done}
          aria-valuemin={0}
          aria-valuemax={total}
          aria-label={`${done} of ${total} tasks done`}
        >
          <div
            className="h-full rounded-full bg-accent transition-all"
            style={{ width: `${total > 0 ? (done / total) * 100 : 0}%` }}
          />
        </div>
      )}

      {tasks.length > 0 && (
        <DndContext sensors={sensors} collisionDetection={closestCenter} onDragEnd={onDragEnd}>
          <SortableContext items={tasks.map((t) => t.id)} strategy={verticalListSortingStrategy}>
            <ul className="space-y-1">
              {tasks.map((t) => (
                <SortableTaskRow
                  key={t.id}
                  task={t}
                  onCycleStatus={(task) =>
                    update.mutate({ taskId: task.id, data: { status: NEXT_STATUS[task.status] } })
                  }
                  onDueChange={(task, due_date) =>
                    update.mutate({ taskId: task.id, data: { due_date } })
                  }
                  onDelete={setDeleting}
                />
              ))}
            </ul>
          </SortableContext>
        </DndContext>
      )}

      <div className="mt-2 flex gap-2">
        <input
          value={newTask}
          onChange={(e) => setNewTask(e.target.value)}
          onKeyDown={(e) => {
            if (e.key === 'Enter') {
              e.preventDefault();
              addTask();
            }
          }}
          placeholder="Add a task…"
          aria-label="New task"
          className={`w-full flex-1 rounded-md border bg-surface px-3 py-2 text-sm ${
            taskError ? 'border-red-600' : 'border-line'
          }`}
        />
        <Button icon={Plus} onClick={addTask} disabled={!newTask.trim() || create.isPending}>
          Add
        </Button>
      </div>
      {taskError && <p className="mt-1 text-xs text-red-700 dark:text-red-400">{taskError}</p>}
      {create.error && !taskError && (
        <p className="mt-1 text-xs text-red-700 dark:text-red-400">{create.error.message}</p>
      )}

      {deleting && (
        <ConfirmModal
          title={`Delete task “${deleting.title}”?`}
          loading={remove.isPending}
          onConfirm={() => remove.mutate(deleting.id)}
          onClose={() => setDeleting(null)}
        >
          This cannot be undone.
        </ConfirmModal>
      )}
    </div>
  );
}
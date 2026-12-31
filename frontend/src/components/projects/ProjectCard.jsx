import { useDraggable } from '@dnd-kit/core';
import { Badge } from '../ui';
import { irbStatus, typeLabel } from './constants';
import { formatDate, todayISO } from '../../lib/dates';
import AvatarStack from './AvatarStack';

const CARD = 'rounded-lg border border-line bg-surface p-3 text-left shadow-sm';

function CardContent({ project }) {
  const irb = irbStatus(project.irb_status);
  const showIrb = irb && project.irb_status !== 'not_required';
  const progress =
    project.task_total > 0 ? Math.round((project.task_done / project.task_total) * 100) : 0;
  const overdue =
    project.target_date && project.target_date < todayISO() && project.stage !== 'complete';

  return (
    <>
      <h4 className="text-sm leading-snug font-semibold break-words">{project.title}</h4>

      <div className="mt-1.5 flex flex-wrap items-center gap-1.5">
        <Badge tone="accent">{typeLabel(project.project_type)}</Badge>
        {showIrb && <Badge tone={irb.tone}>{irb.label}</Badge>}
      </div>

      {project.target_date && (
        <div className={`mt-1.5 text-xs ${overdue ? 'font-medium text-red-700 dark:text-red-400' : 'text-muted'}`}>
          {overdue ? 'Overdue: ' : 'Target: '}
          {formatDate(project.target_date, { month: 'short', day: 'numeric', year: 'numeric' })}
        </div>
      )}

      {project.description && (
        <p className="mt-1.5 line-clamp-2 text-xs text-muted">{project.description}</p>
      )}

      <div className="mt-2.5 flex items-center justify-between gap-2">
        <AvatarStack people={project.contributors || []} max={4} size="sm" />
        {project.task_total > 0 && (
          <div className="flex items-center gap-1.5">
            <div
              className="h-1.5 w-14 overflow-hidden rounded-full bg-raised"
              role="progressbar"
              aria-valuenow={progress}
              aria-valuemin={0}
              aria-valuemax={100}
              aria-label={`Tasks ${project.task_done} of ${project.task_total} done`}
            >
              <div className="h-full rounded-full bg-accent" style={{ width: `${progress}%` }} />
            </div>
            <span className="text-xs font-medium text-muted tabular-nums">
              {project.task_done}/{project.task_total}
            </span>
          </div>
        )}
      </div>
    </>
  );
}

/** The copy that follows the pointer while dragging. */
export function ProjectCardOverlay({ project }) {
  return (
    <div className={`${CARD} rotate-1 cursor-grabbing shadow-overlay`}>
      <CardContent project={project} />
    </div>
  );
}

/** One project on the kanban board. Drag to move stage, click or press Enter to open. */
export default function ProjectCard({ project, onOpen }) {
  const { attributes, listeners, setNodeRef, isDragging } = useDraggable({
    id: project.id,
    data: { project },
  });

  return (
    <div
      ref={setNodeRef}
      {...attributes}
      {...listeners}
      onClick={() => onOpen(project.id)}
      onKeyDown={(e) => {
        if (e.key === 'Enter' || e.key === ' ') {
          e.preventDefault();
          onOpen(project.id);
        }
      }}
      title="Drag to move stage · click to open"
      className={`${CARD} cursor-grab transition-colors hover:border-accent/50 ${isDragging ? 'opacity-40' : ''}`}
    >
      <CardContent project={project} />
    </div>
  );
}

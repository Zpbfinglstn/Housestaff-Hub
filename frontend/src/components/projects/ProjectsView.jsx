import { FlaskConical, Plus } from 'lucide-react';
import { useMemo, useState } from 'react';
import { useSearchParams } from 'react-router-dom';
import { useMutation, useQuery } from '@tanstack/react-query';
import {
  DndContext,
  pointerWithin,
  PointerSensor,
  useSensor,
  useSensors,
  useDroppable,
  DragOverlay,
} from '@dnd-kit/core';
import { api } from '../../api/client';
import { useFellows } from '../../api/hooks';
import { Button, EmptyState, Input, QueryState, Select } from '../ui';
import { PROJECT_TYPES, STAGES, stageLabel } from './constants';
import ProjectCard, { ProjectCardOverlay } from './ProjectCard';
import ProjectDetailPanel from './ProjectDetailPanel';
import NewProjectModal from './NewProjectModal';

// Scroll the board only at its very edge: with the default (20%) it slides away
// under a card that is being dropped on a column near the edge.
const AUTO_SCROLL = { threshold: { x: 0.04, y: 0.1 } };

/** One kanban column; the whole column is the drop target, its cards scroll inside it. */
function Column({ stage, projects, onOpen }) {
  const { setNodeRef, isOver } = useDroppable({ id: stage.id });
  return (
    <div ref={setNodeRef} className="flex h-full w-[272px] shrink-0 snap-start flex-col lg:w-60">
      <div className="flex shrink-0 items-center gap-2 rounded-t-lg border-b border-line bg-canvas px-3 py-2">
        <span className={`h-2.5 w-2.5 rounded-full ${stage.dot}`} aria-hidden="true" />
        <h3 className="text-sm font-semibold">{stage.label}</h3>
        <span className="ml-auto rounded-full bg-raised px-1.5 text-xs font-semibold text-muted">
          {projects.length}
        </span>
      </div>
      <div
        className={`min-h-0 flex-1 space-y-2 overflow-y-auto rounded-b-lg border-2 border-dashed p-2 transition-colors ${
          isOver ? 'border-accent bg-accent-soft' : 'border-transparent'
        }`}
      >
        {projects.map((p) => (
          <ProjectCard key={p.id} project={p} onOpen={onOpen} />
        ))}
        {projects.length === 0 && (
          <p className="px-2 py-4 text-center text-xs text-muted">
            {isOver ? 'Drop here' : 'No projects'}
          </p>
        )}
      </div>
    </div>
  );
}

export default function ProjectsView() {
  const [params, setParams] = useSearchParams();
  const [activeProject, setActiveProject] = useState(params.get('open')); // Home links to one project
  const [showNew, setShowNew] = useState(false);
  const [filterType, setFilterType] = useState('');
  const [filterContributor, setFilterContributor] = useState('');
  const [search, setSearch] = useState('');
  const { data: people = [] } = useFellows();

  const filters = useMemo(
    () => ({
      project_type: filterType || undefined,
      contributor_id: filterContributor || undefined,
      search: search || undefined,
    }),
    [filterType, filterContributor, search]
  );

  const projectsQuery = useQuery({
    queryKey: ['projects', filters],
    queryFn: () => api.projects.list(filters),
    placeholderData: (previous) => previous, // no flicker while typing a search
    meta: { inlineError: true },
  });
  // Writes refresh the board by themselves (queryClient); moves just toast.
  const moveStage = useMutation({
    mutationFn: ({ id, stage }) => api.projects.moveStage(id, stage),
    meta: { success: (p) => `Moved to ${stageLabel(p.stage)}` },
  });

  const sensors = useSensors(useSensor(PointerSensor, { activationConstraint: { distance: 6 } }));
  const [activeId, setActiveId] = useState(null);
  const projects = projectsQuery.data?.projects || [];
  const activeProjectCard = projects.find((p) => p.id === activeId);

  const onDragStart = (e) => setActiveId(e.active.id);
  const onDragEnd = (e) => {
    setActiveId(null);
    const project = e.active.data.current?.project;
    const stage = e.over?.id;
    if (project && stage && stage !== project.stage) moveStage.mutate({ id: project.id, stage });
  };

  const closeProject = () => {
    setActiveProject(null);
    if (params.has('open')) setParams({}, { replace: true });
  };

  const hasFilters = filterType || filterContributor || search;

  return (
    <div className="flex h-full flex-col">
      {/* Toolbar */}
      <div className="sticky top-0 z-20 flex flex-wrap items-center gap-2 border-b border-line bg-surface px-4 py-3">
        <div className="mr-auto flex items-center gap-2">
          <FlaskConical className="h-4 w-4 text-accent" aria-hidden="true" />
          <h1 className="text-xl font-semibold tracking-tight">Projects</h1>
          <span className="text-xs text-muted">
            {projects.length} project{projects.length === 1 ? '' : 's'}
          </span>
        </div>
        <div className="w-36 sm:w-44">
          <Input
            type="search"
            value={search}
            onChange={(e) => setSearch(e.target.value)}
            placeholder="Search…"
            aria-label="Search projects"
          />
        </div>
        <div className="w-36">
          <Select
            value={filterType}
            onChange={(e) => setFilterType(e.target.value)}
            aria-label="Filter by type"
            placeholder="All types"
            options={PROJECT_TYPES.map((t) => ({ value: t.id, label: t.label }))}
          />
        </div>
        <div className="w-40">
          <Select
            value={filterContributor}
            onChange={(e) => setFilterContributor(e.target.value)}
            aria-label="Filter by contributor"
            placeholder="Any contributor"
            options={people.map((p) => ({ value: p.id, label: p.name }))}
          />
        </div>
        <Button variant="primary" icon={Plus} onClick={() => setShowNew(true)}>
          New project
        </Button>
      </div>

      {/* Board: columns scroll sideways and snap on phones */}
      <div className="min-h-0 flex-1 snap-x snap-proximity scroll-pl-4 overflow-x-auto overflow-y-hidden p-4">
        <QueryState query={projectsQuery}>
          {(data) => {
            const rows = data.projects || [];
            if (!rows.length && !hasFilters) {
              return (
                <EmptyState
                  icon={FlaskConical}
                  title="No projects on the board yet"
                  action={
                    <Button variant="primary" icon={Plus} onClick={() => setShowNew(true)}>
                      Create your first project
                    </Button>
                  }
                >
                  Track QI work, case reports and studies from idea to completion.
                </EmptyState>
              );
            }
            const map = {};
            for (const s of STAGES) map[s.id] = [];
            for (const p of rows) (map[p.stage] || (map[p.stage] = [])).push(p);
            return (
              <DndContext
                sensors={sensors}
                collisionDetection={pointerWithin}
                autoScroll={AUTO_SCROLL}
                onDragStart={onDragStart}
                onDragEnd={onDragEnd}
                onDragCancel={() => setActiveId(null)}
              >
                <div className="flex h-full gap-3">
                  {STAGES.map((stage) => (
                    <Column
                      key={stage.id}
                      stage={stage}
                      projects={map[stage.id] || []}
                      onOpen={setActiveProject}
                    />
                  ))}
                </div>
                <DragOverlay>
                  {activeProjectCard && <ProjectCardOverlay project={activeProjectCard} />}
                </DragOverlay>
              </DndContext>
            );
          }}
        </QueryState>
      </div>

      {activeProject && (
        <ProjectDetailPanel projectId={activeProject} onClose={closeProject} />
      )}
      {showNew && (
        <NewProjectModal onClose={() => setShowNew(false)} onCreated={setActiveProject} />
      )}
    </div>
  );
}
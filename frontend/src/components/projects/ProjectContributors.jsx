import { useState } from 'react';
import { useMutation } from '@tanstack/react-query';
import { X } from 'lucide-react';
import { api } from '../../api/client';
import { useFellows } from '../../api/hooks';
import { Button, IconButton } from '../ui';
import AvatarStack from './AvatarStack';
import ContributorPicker from './ContributorPicker';

/**
 * Contributor chips for a project, with an inline manage mode: pick people,
 * then save. Removing a chip saves straight away, like the board used to.
 */
export default function ProjectContributors({ projectId, contributors }) {
  const { data: people = [] } = useFellows();
  const [contributorIds, setContributorIds] = useState(() =>
    contributors.map((c) => c.fellow_id)
  );
  const [managing, setManaging] = useState(false);

  const save = useMutation({
    mutationFn: (ids) => api.projects.setContributors(projectId, ids),
    meta: { success: 'Contributors updated' },
    onSuccess: () => setManaging(false),
  });

  const selected = people.filter((p) => contributorIds.includes(p.id));

  const removeOne = (id) => {
    const next = contributorIds.filter((x) => x !== id);
    setContributorIds(next);
    save.mutate(next);
  };

  return (
    <div>
      <div className="mb-1.5 flex items-center justify-between">
        <span className="text-xs font-medium text-muted">
          Contributors ({selected.length})
        </span>
        <button
          type="button"
          onClick={() => setManaging((v) => !v)}
          className="text-xs font-medium text-accent hover:underline touch:min-h-10 touch:px-2"
        >
          {managing ? 'Close' : '+ Manage'}
        </button>
      </div>

      {selected.length > 0 ? (
        <div className="flex flex-wrap items-center gap-1.5">
          {selected.map((p) => (
            <span
              key={p.id}
              className="inline-flex items-center gap-1.5 rounded-full bg-raised py-0.5 pl-1 pr-1.5 text-xs"
            >
              <AvatarStack people={[p]} size="sm" />
              {p.name}
              <IconButton
                icon={X}
                label={`Remove ${p.name}`}
                className="h-5 w-5"
                onClick={() => removeOne(p.id)}
              />
            </span>
          ))}
        </div>
      ) : (
        <p className="text-xs text-muted">No contributors yet.</p>
      )}

      {managing && (
        <div className="mt-2">
          <ContributorPicker
            people={people}
            selected={selected}
            onToggle={(id) =>
              setContributorIds((ids) =>
                ids.includes(id) ? ids.filter((x) => x !== id) : [...ids, id]
              )
            }
          />
          <Button
            variant="primary"
            className="mt-2 w-full"
            loading={save.isPending}
            onClick={() => save.mutate(contributorIds)}
          >
            Save contributors
          </Button>
        </div>
      )}
    </div>
  );
}
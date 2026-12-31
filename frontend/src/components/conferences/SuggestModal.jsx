import { useEffect, useState } from 'react';
import { Check, LoaderCircle } from 'lucide-react';
import { useApplySuggestions, useSuggest } from '../../api/hooks';
import { Badge, Button, Modal, Select, toast } from '../ui';
import { useViewer } from '../../contexts/ViewerContext';
import { formatDate } from '../../lib/dates';

const SHORT = { month: 'short', day: 'numeric', year: 'numeric' };

/**
 * Fair presenter suggestions for one series: preview first (nothing saved),
 * the chief keeps or changes each pick, then applies all at once. If the
 * server refuses the batch because something changed meanwhile (409), show
 * that and refresh the preview.
 */
export function SuggestModal({ seriesId, onClose }) {
  const { fellows } = useViewer();
  const suggest = useSuggest();
  const apply = useApplySuggestions();
  const [picks, setPicks] = useState(null); // [{ session_id, on, id, name }], in the order of the suggestions

  const run = () =>
    suggest.mutate(
      { id: seriesId },
      {
        onSuccess: (data) =>
          setPicks(
            // One per place, not per session: a session can need two presenters.
            data.suggestions.map((s) => ({ session_id: s.session_id, on: true, id: s.fellow_id, name: s.name })),
          ),
        onError: () => setPicks(null),
      },
    );

  // Run the preview once when the modal opens.
  useEffect(() => {
    run();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  const setPick = (index, patch) =>
    setPicks((current) => current.map((pick, i) => (i === index ? { ...pick, ...patch } : pick)));

  const chosen = (picks ?? []).filter((pick) => pick.on);
  const assignments = chosen.map((pick) => ({ session_id: pick.session_id, fellow_id: pick.id }));
  const twice = (pick) =>
    pick.on && chosen.filter((other) => other.session_id === pick.session_id && other.id === pick.id).length > 1;
  const anyTwice = chosen.some(twice);

  const applyAll = () =>
    apply.mutate(
      { id: seriesId, assignments },
      {
        onSuccess: onClose,
        onError: (error) => {
          toast.error(error.message);
          setPicks(null);
          run(); // the list is stale; show a fresh preview
        },
      },
    );

  const data = suggest.data;
  const showList = picks && data;

  return (
    <Modal
      title="Suggest presenters"
      description="Fewest turns this academic year first, then longest since the last one. Nobody is assigned until you press the button."
      onClose={onClose}
      size="lg"
      footer={
        <>
          <Button onClick={onClose}>Cancel</Button>
          <Button
            variant="primary"
            icon={Check}
            loading={apply.isPending}
            disabled={!assignments.length || anyTwice}
            onClick={applyAll}
          >
            Assign {assignments.length || ''} {assignments.length === 1 ? 'presenter' : 'presenters'}
          </Button>
        </>
      }
    >
      {suggest.isError && !showList && (
        <div className="py-4 text-center">
          <p className="text-sm text-muted">{suggest.error.message}</p>
          <Button className="mt-3" onClick={run}>
            Try again
          </Button>
        </div>
      )}
      {!showList && !suggest.isError && (
        <p role="status" className="flex items-center justify-center gap-2 py-10 text-sm text-muted">
          <LoaderCircle className="h-4 w-4 animate-spin" aria-hidden="true" />
          Working out who has had their turn…
        </p>
      )}
      {showList && (
        <>
          <p className="text-xs text-muted">
            Filling gaps from {formatDate(data.start)} to {formatDate(data.end)}.
          </p>
          {data.suggestions.length ? (
            <ul className="divide-y divide-line">
              {data.suggestions.map((s, index) => {
                const pick = picks[index];
                if (!pick) return null;
                return (
                  <li key={index} className="py-2.5">
                    <div className="flex flex-wrap items-center gap-x-3 gap-y-2">
                      <label className="flex cursor-pointer items-center gap-2 text-sm">
                        <input
                          type="checkbox"
                          className="h-4 w-4"
                          checked={pick.on}
                          onChange={(e) => setPick(index, { on: e.target.checked })}
                        />
                        <span className="font-medium">{formatDate(s.date)}</span>
                      </label>
                      {s.holiday && <Badge tone="warning">Holiday: {s.holiday}</Badge>}
                      <span className="text-xs text-muted">
                        {pick.id === s.fellow_id
                          ? [
                              s.turns_this_year
                                ? `${s.turns_this_year} other ${s.turns_this_year === 1 ? 'turn' : 'turns'} this year`
                                : 'First turn this year',
                              s.last_turn && `last ${formatDate(s.last_turn, SHORT)}`,
                            ]
                              .filter(Boolean)
                              .join(' · ')
                          : 'Your choice'}
                      </span>
                      <Select
                        className="sm:ml-auto sm:w-56"
                        aria-label={`Presenter for ${formatDate(s.date)}`}
                        value={pick.id}
                        disabled={!pick.on}
                        error={twice(pick) ? 'Chosen twice for this session' : undefined}
                        options={[
                          { value: pick.id, label: pick.name },
                          ...fellows
                            .filter((f) => f.id !== pick.id)
                            .map((f) => ({ value: f.id, label: f.name })),
                        ]}
                        onChange={(e) => {
                          const person = fellows.find((f) => f.id === e.target.value);
                          setPick(index, { id: e.target.value, name: person?.name ?? pick.name });
                        }}
                      />
                    </div>
                  </li>
                );
              })}
            </ul>
          ) : (
            <p className="text-sm text-muted">
              No open sessions to fill in this range — everyone with a gap is already covered, or nobody is
              eligible and available.
            </p>
          )}
          {data.still_open.length > 0 && (
            <p className="text-sm text-muted">
              Still open (nobody eligible and available):{' '}
              {data.still_open.map((s) => formatDate(s.date)).join(', ')}.
            </p>
          )}
        </>
      )}
    </Modal>
  );
}
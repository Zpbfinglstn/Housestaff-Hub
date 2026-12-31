/**
 * Rotations: the chief uploads a monthly CSV; everyone sees a Monday-first
 * month grid on desktop and a one-row-per-day list on phones. Per-fellow
 * filter with stable identity colours; AM/PM assignments shown per fellow.
 */
import { useEffect, useMemo, useRef, useState } from 'react';
import { useQuery } from '@tanstack/react-query';
import { ChevronLeft, ChevronRight, Repeat, SlidersHorizontal, Upload } from 'lucide-react';
import { api } from '../api/client';
import { useAuth } from '../contexts/AuthContext';
import { formatDate, parseDate, toISO, todayISO } from '../lib/dates';
import { wordForms } from '../lib/words';
import { Button, Card, EmptyState, IconButton, PageHeader, QueryState } from './ui';
import { MONTHS, RotationMonthGrid, getFellowColor } from './RotationMonthGrid';
import RotationUploadModal from './RotationUploadModal';

export default function RotationScheduleView() {
  const { isChief } = useAuth();
  const forms = wordForms();
  const scheduleQuery = useQuery({
    queryKey: ['rotations'],
    queryFn: () => api.rotations.list(),
    meta: { inlineError: true },
  });
  const [uploading, setUploading] = useState(false);
  const filterRef = useRef(null);
  const [selectedFellows, setSelectedFellows] = useState(() => new Set());
  const [filterOpen, setFilterOpen] = useState(false);
  const [viewYear, setViewYear] = useState(() => parseDate(todayISO()).getFullYear());
  const [viewMonth, setViewMonth] = useState(() => parseDate(todayISO()).getMonth());

  const today = todayISO();
  const schedule =
    scheduleQuery.data && scheduleQuery.data.has_schedule === false
      ? null
      : scheduleQuery.data;

  // Rebuild the fellow selection and jump to the right month when a new
  // schedule arrives, so stale names drop out.
  useEffect(() => {
    if (!schedule) return;
    setSelectedFellows(new Set(schedule.fellows));
    const start = parseDate(schedule.start_date);
    const todayIn = schedule.start_date <= today && today <= schedule.end_date;
    const base = todayIn ? parseDate(today) : start;
    setViewYear(base.getFullYear());
    setViewMonth(base.getMonth());
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [schedule?.uploaded_at]);

  useEffect(() => {
    const onClick = (e) => {
      if (filterRef.current && !filterRef.current.contains(e.target)) setFilterOpen(false);
    };
    document.addEventListener('mousedown', onClick);
    return () => document.removeEventListener('mousedown', onClick);
  }, []);

  const allFellows = schedule?.fellows || [];
  const visibleFellows = allFellows.filter((f) => selectedFellows.has(f));

  const byDate = useMemo(() => {
    const map = {};
    if (!schedule) return map;
    for (const entry of schedule.entries) {
      if (!selectedFellows.has(entry.fellow_name)) continue;
      if (!map[entry.date]) map[entry.date] = [];
      map[entry.date].push(entry);
    }
    return map;
  }, [schedule, selectedFellows]);

  const canPrev = schedule ? new Date(viewYear, viewMonth, 1) > parseDate(schedule.start_date) : false;
  const canNext = schedule
    ? new Date(viewYear, viewMonth + 1, 0) < parseDate(schedule.end_date)
    : false;

  const goToPrevMonth = () => {
    const d = new Date(viewYear, viewMonth - 1, 1);
    setViewYear(d.getFullYear());
    setViewMonth(d.getMonth());
  };
  const goToNextMonth = () => {
    const d = new Date(viewYear, viewMonth + 1, 1);
    setViewYear(d.getFullYear());
    setViewMonth(d.getMonth());
  };
  const toggleFellow = (name) => {
    setSelectedFellows((prev) => {
      const next = new Set(prev);
      if (next.has(name)) next.delete(name);
      else next.add(name);
      return next;
    });
  };

  const uploadButton = isChief && (
    <Button size="sm" variant="primary" icon={Upload} onClick={() => setUploading(true)}>
      Upload CSV
    </Button>
  );

  const filterDropdown = schedule && (
    <div className="relative" ref={filterRef}>
      <Button
        size="sm"
        icon={SlidersHorizontal}
        aria-expanded={filterOpen}
        onClick={() => setFilterOpen((o) => !o)}
      >
        Filter ({visibleFellows.length}/{allFellows.length})
      </Button>
      {filterOpen && (
        <div className="absolute right-0 z-30 mt-1 max-h-96 w-56 overflow-y-auto rounded-lg border border-line bg-surface p-3 shadow-overlay">
          <div className="mb-2 flex gap-2">
            <Button size="sm" onClick={() => setSelectedFellows(new Set(allFellows))}>
              All
            </Button>
            <Button size="sm" onClick={() => setSelectedFellows(new Set())}>
              None
            </Button>
          </div>
          {allFellows.map((name) => (
            <label
              key={name}
              className="flex cursor-pointer items-center gap-2 py-1 text-sm touch:min-h-10"
            >
              <input
                type="checkbox"
                checked={selectedFellows.has(name)}
                onChange={() => toggleFellow(name)}
                className="h-4 w-4 shrink-0"
              />
              <span
                className={`inline-block h-3 w-3 shrink-0 rounded-full ${getFellowColor(name)}`}
                aria-hidden="true"
              />
              <span className="truncate">{name}</span>
            </label>
          ))}
        </div>
      )}
    </div>
  );

  return (
    <>
      <PageHeader
        title="Rotations"
        description={
          schedule
            ? `Uploaded schedule: ${schedule.month_label}`
            : 'Daily clinical rotation schedules'
        }
        actions={
          <>
            {filterDropdown}
            {uploadButton}
          </>
        }
      />
      {uploading && <RotationUploadModal replaces={schedule?.month_label} onClose={() => setUploading(false)} />}

      <QueryState query={scheduleQuery}>
        {(data) => {
          if (data.has_schedule === false) {
            return (
              <Card>
                <EmptyState
                  icon={Repeat}
                  title="No rotation schedule uploaded yet"
                  action={
                    isChief ? (
                      <Button variant="primary" icon={Upload} onClick={() => setUploading(true)}>
                        Upload schedule CSV
                      </Button>
                    ) : undefined
                  }
                >
                  {isChief
                    ? `Upload your schedule and each day shows what every ${forms.one} does in the morning and the afternoon. The next screen explains the format and has an example to fill in.`
                    : 'The chief uploads it.'}
                </EmptyState>
              </Card>
            );
          }

          const monthPrefix = toISO(new Date(viewYear, viewMonth, 1)).slice(0, 7);
          const monthDates = Object.keys(byDate)
            .filter((date) => date.startsWith(monthPrefix))
            .sort();

          return (
            <>
              {visibleFellows.length > 0 && (
                <div className="mb-4 flex flex-wrap gap-x-4 gap-y-1.5">
                  {visibleFellows.map((name) => (
                    <span key={name} className="flex items-center gap-1.5 text-xs text-muted">
                      <span
                        className={`h-2.5 w-2.5 rounded-full ${getFellowColor(name)}`}
                        aria-hidden="true"
                      />
                      {name}
                    </span>
                  ))}
                </div>
              )}

              <div className="mb-3 flex items-center justify-between">
                <IconButton
                  icon={ChevronLeft}
                  label="Previous month"
                  onClick={goToPrevMonth}
                  disabled={!canPrev}
                />
                <span className="text-sm font-semibold">
                  {MONTHS[viewMonth]} {viewYear}
                </span>
                <IconButton
                  icon={ChevronRight}
                  label="Next month"
                  onClick={goToNextMonth}
                  disabled={!canNext}
                />
              </div>

              {/* Phones: one row per day; seven columns would be unreadable. */}
              <Card flush className="mb-4 sm:hidden">
                {monthDates.length ? (
                  <ul className="divide-y divide-line">
                    {monthDates.map((date) => (
                      <li
                        key={date}
                        className={`flex gap-3 px-4 py-2.5 text-sm ${
                          date === today ? 'bg-accent-soft' : ''
                        }`}
                      >
                        <span className="w-24 shrink-0 font-medium tabular-nums">
                          {formatDate(date)}
                        </span>
                        <div className="min-w-0 flex-1 space-y-1.5">
                          {byDate[date].map((entry, i) => (
                            <div key={i}>
                              <p className="font-medium">{entry.fellow_name}</p>
                              <p className="text-xs text-muted">
                                {[
                                  entry.rotation,
                                  entry.am && `AM: ${entry.am}`,
                                  entry.pm && `PM: ${entry.pm}`,
                                ]
                                  .filter(Boolean)
                                  .join(' · ')}
                              </p>
                            </div>
                          ))}
                        </div>
                      </li>
                    ))}
                  </ul>
                ) : (
                  <p className="px-4 py-6 text-center text-sm text-muted">
                    No rotations in {MONTHS[viewMonth]} {viewYear}.
                  </p>
                )}
              </Card>

              <RotationMonthGrid
                viewYear={viewYear}
                viewMonth={viewMonth}
                byDate={byDate}
                startDate={data.start_date}
                endDate={data.end_date}
                today={today}
              />
            </>
          );
        }}
      </QueryState>
    </>
  );
}
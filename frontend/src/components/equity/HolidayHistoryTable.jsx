/**
 * Holiday history: who worked each named holiday, per academic year
 * (contract: api-v2.md). Fellows never see draft entries; the chief gets a
 * marker. Only holidays in the holiday list appear, so earlier years need
 * their holidays added on the Call & Weekends page.
 */
import { useState } from 'react';
import { TreePalm } from 'lucide-react';
import { useHolidayHistory } from '../../api/hooks';
import { Card, EmptyState, QueryState, Select, Table } from '../ui';
import { useAuth } from '../../contexts/AuthContext';
import { academicYear } from '../../lib/dates';

const YEAR_OPTIONS = [1, 2, 3, 5, 10].map((n) => ({ value: String(n), label: `${n} year${n > 1 ? 's' : ''}` }));
const yearLabel = (y) => `${y}–${String((y + 1) % 100).padStart(2, '0')}`;

export function HolidayHistoryTable() {
  const { isChief } = useAuth();
  const through = Number(academicYear().start.slice(0, 4)); // the year the current academic year starts in
  const [years, setYears] = useState('3');
  const history = useHolidayHistory({ through, years: Number(years) });

  return (
    <Card
      flush
      title="Holiday history"
      icon={TreePalm}
      actions={
        <div className="w-32">
          <Select
            aria-label="Number of academic years"
            options={YEAR_OPTIONS}
            value={years}
            onChange={(e) => setYears(e.target.value)}
          />
        </div>
      }
    >
      <QueryState query={history}>
        {(data) =>
          data.holidays.length ? (
            <Table
              caption="Who worked each holiday, by academic year"
              rows={data.holidays}
              rowKey={(h) => h.name}
              columns={[
                { key: 'name', header: 'Holiday', render: (h) => <span className="font-medium">{h.name}</span> },
                ...data.years.map((y) => ({
                  key: String(y),
                  header: yearLabel(y),
                  render: (h) => {
                    const entry = h.entries.find((e) => e.year === y);
                    if (!entry) return <span className="text-muted">–</span>;
                    const names = entry.fellows.map((f) => f.name).join(', ');
                    return (
                      <span>
                        {names || <span className="text-muted">Nobody yet</span>}
                        {entry.draft && isChief && <span className="ml-1 text-xs text-muted">· draft</span>}
                      </span>
                    );
                  },
                })),
              ]}
            />
          ) : (
            <EmptyState icon={TreePalm} title="No holidays in these years">
              Add the US holidays for a year with the calendar button on the Call & Weekends page.
            </EmptyState>
          )
        }
      </QueryState>
    </Card>
  );
}
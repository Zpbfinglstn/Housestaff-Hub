import { useState } from 'react';
import { useAddUsHolidays } from '../../api/hooks';
import { Button, Input, Modal } from '../ui';
import { todayISO } from '../../lib/dates';

/** Adds the observed US federal holidays for one year. Safe to repeat: existing dates are skipped. */
export function UsHolidaysModal({ onClose }) {
  const [year, setYear] = useState(todayISO().slice(0, 4));
  const add = useAddUsHolidays({ onSuccess: onClose });

  return (
    <Modal
      title="Add US holidays"
      size="sm"
      onClose={onClose}
      onSubmit={() => add.mutate(Number(year))}
      footer={
        <>
          <Button onClick={onClose}>Cancel</Button>
          <Button type="submit" variant="primary" loading={add.isPending} disabled={!year}>
            Add holidays
          </Button>
        </>
      }
    >
      <p className="text-sm text-muted">
        Observed federal days for one calendar year. An academic year spans two: add both before you auto-fill. Dates
        already on the list are skipped.
      </p>
      <Input label="Year" type="number" min={2000} max={2099} required value={year} onChange={(e) => setYear(e.target.value)} />
    </Modal>
  );
}
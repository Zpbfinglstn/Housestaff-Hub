import { Plus, X } from 'lucide-react';
import { Button, IconButton, Input } from '../ui';

const MAX = 200; // the server's limit

/**
 * Hand-picked dates, one per line of input. Used for a series without a rule
 * and for extra dates beside one.
 */
export function DatesEditor({ dates, onChange, label = 'Dates' }) {
  const set = (index, value) => onChange(dates.map((d, i) => (i === index ? value : d)));
  return (
    <div>
      <span className="mb-1 block text-sm font-medium">{label}</span>
      <div className="space-y-2">
        {dates.map((date, index) => (
          <div key={index} className="flex items-center gap-2">
            <Input
              type="date"
              aria-label={`${label} ${index + 1}`}
              value={date}
              onChange={(e) => set(index, e.target.value)}
            />
            <IconButton
              icon={X}
              label={`Remove ${label.toLowerCase()} ${index + 1}`}
              className="touch:h-10"
              onClick={() => onChange(dates.filter((_, i) => i !== index))}
            />
          </div>
        ))}
      </div>
      <Button
        icon={Plus}
        size="sm"
        className="mt-2"
        disabled={dates.length >= MAX}
        onClick={() => onChange([...dates, ''])}
      >
        Add a date
      </Button>
    </div>
  );
}
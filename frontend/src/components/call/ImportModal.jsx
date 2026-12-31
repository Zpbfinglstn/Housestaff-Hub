import { useState } from 'react';
import { Upload } from 'lucide-react';
import { useImportShifts } from '../../api/hooks';
import { Button, FileInput, Modal } from '../ui';
import { wordForms } from '../../lib/words';

/** CSV upload with the exact expected format shown; row errors come back in the refusal. */
export function ImportModal({ shiftTypes, onClose }) {
  const { one } = wordForms();
  const active = shiftTypes.filter((t) => t.active);
  const [first, second] = active;
  const [file, setFile] = useState(null);
  const importShifts = useImportShifts({ onSuccess: onClose });
  // 422 detail is one string listing every bad row: "row 2: ...; row 3: ..."
  const rowErrors = importShifts.error?.message?.split(/;\s*(?=row \d+)/) ?? [];
  // Eligibility refusals (api-pools.md) may be resent with override_eligibility.
  const eligRefusal = importShifts.error?.status === 422 && /level or group/i.test(importShifts.error?.message ?? '');

  return (
    <Modal
      title="Import shifts from CSV"
      onClose={onClose}
      footer={
        <>
          <Button onClick={onClose}>Cancel</Button>
          {eligRefusal ? (
            <Button
              variant="primary"
              icon={Upload}
              loading={importShifts.isPending}
              onClick={() => importShifts.mutate({ file, override: true })}
            >
              Import anyway
            </Button>
          ) : (
            <Button
              variant="primary"
              icon={Upload}
              loading={importShifts.isPending}
              disabled={!file}
              onClick={() => importShifts.mutate({ file })}
            >
              Import
            </Button>
          )}
        </>
      }
    >
      <p className="text-sm text-muted">
        One row per shift, with these three columns: the date, the short name of the shift type, and the {one}&rsquo;s
        name as on the People page. Several people can share a shift: give each their own row. If one row is wrong,
        nothing is imported, and you see which rows to fix. Max 2 MB.
      </p>
      <pre className="overflow-x-auto rounded-md border border-line bg-raised/60 p-3 text-xs">
        {`date,shift_type,${one}\n2026-09-10,${first?.key ?? 'weeknight'},Ada Quill\n2026-09-10,${first?.key ?? 'weeknight'},Bo Wren\n2026-09-12,${second?.key ?? 'weekend_call'},Cy Tern`}
      </pre>
      {active.length > 0 && (
        <p className="text-xs text-muted [overflow-wrap:anywhere]">
          Short names: {active.map((t) => `${t.key} (${t.name})`).join(', ')}.
        </p>
      )}
      <FileInput
        label="CSV file"
        accept=".csv,text/csv"
        file={file}
        onChange={(chosen) => {
          setFile(chosen);
          importShifts.reset();
        }}
      />
      {rowErrors.length > 0 && (
        <div className="rounded-md border border-line bg-raised/60 p-3">
          <p className="mb-1 text-sm font-medium">
            {eligRefusal ? 'These rows are outside a level or group:' : 'The file was not imported:'}
          </p>
          <ul className="space-y-0.5 text-xs text-muted">
            {rowErrors.map((line, i) => (
              <li key={i}>{line.replace(/^;\s*/, '')}</li>
            ))}
          </ul>
          {eligRefusal && (
            <p className="mt-2 text-xs text-muted">
              Importing anyway keeps those shifts and marks them; the fair share then counts them for the people
              named. Other bad rows still refuse the file.
            </p>
          )}
        </div>
      )}
    </Modal>
  );
}
import { useState } from 'react';
import { useMutation, useQuery } from '@tanstack/react-query';
import { Download, Upload } from 'lucide-react';
import { api } from '../api/client';
import { wordForms } from '../lib/words';
import { Button, FileInput, Modal, PhiNotice } from './ui';

/** What services/rotation_parser.py accepts, in words, and the file itself. */
export default function RotationUploadModal({ replaces, onClose }) {
  const { one } = wordForms();
  const [file, setFile] = useState(null);
  const sample = useQuery({
    queryKey: ['rotations', 'sample'],
    queryFn: () => api.rotations.sample(),
    meta: { inlineError: true },
  });
  const upload = useMutation({
    mutationFn: () => api.rotations.upload(file),
    meta: { success: (d) => d.message },
    onSuccess: onClose,
    onError: () => {}, // shown below, not as a toast
  });

  return (
    <Modal
      title="Upload a rotation schedule"
      size="lg"
      onClose={onClose}
      footer={
        <>
          <Button onClick={onClose}>Cancel</Button>
          <Button
            variant="primary"
            icon={Upload}
            loading={upload.isPending}
            disabled={!file}
            onClick={() => upload.mutate()}
          >
            Upload
          </Button>
        </>
      }
    >
      <p className="text-sm text-muted">
        Make the schedule in Excel or Google Sheets, laid out like this, and save it as a CSV file:
      </p>
      <ol className="list-decimal space-y-1 pl-5 text-sm text-muted">
        <li>
          Each week starts with a row of days: weekday, month and day, like <Example>Mon Aug 31</Example>. Write the
          month as a word and leave out the year.
        </li>
        <li>
          Below it, one row per {one}: the name as on the People page, then the rotation in parentheses, like{' '}
          <Example>Ada Quill (GI Consults)</Example>. Several people can be on the same rotation; give each their own
          row.
        </li>
        <li>
          Under each day, write what they do. Put a slash between morning and afternoon:{' '}
          <Example>Consults / Clinic</Example>. Leave the box empty if there is nothing.
        </li>
        <li>Put the next week below, starting with its own row of days.</li>
      </ol>

      {sample.data && <SampleTable text={sample.data} />}
      <a
        href={api.rotations.sampleUrl}
        download
        className="inline-flex items-center gap-2 text-sm font-medium text-accent hover:underline touch:min-h-10"
      >
        <Download className="h-4 w-4" aria-hidden="true" />
        Download this example to fill in
      </a>

      <PhiNotice />
      <FileInput
        label="CSV file"
        hint="At most 2 MB."
        accept=".csv,text/csv"
        file={file}
        onChange={(chosen) => {
          setFile(chosen);
          upload.reset();
        }}
      />
      {replaces && (
        <p className="text-sm text-muted">
          This replaces the schedule shown now ({replaces}). Put every week you want to see in one file.
        </p>
      )}
      {upload.isError && (
        <div role="alert" className="rounded-md border border-line bg-raised/60 p-3 text-sm">
          <p className="font-medium">The file was not uploaded:</p>
          <p className="mt-1 text-muted">{upload.error.message}</p>
        </div>
      )}
    </Modal>
  );
}

function Example({ children }) {
  return <span className="whitespace-nowrap rounded bg-raised px-1 font-medium text-ink">{children}</span>;
}

/** The example as it looks in a spreadsheet. Its cells hold no commas or quotes. */
function SampleTable({ text }) {
  const rows = text.trim().split(/\r?\n/).map((line) => line.split(','));
  return (
    <div className="overflow-x-auto rounded-md border border-line" tabIndex={0} role="group" aria-label="Example">
      <table className="w-full whitespace-nowrap text-xs">
        <tbody>
          {rows.map((cells, r) => (
            <tr key={r} className={`h-7 ${cells[0] === 'Name' ? 'bg-raised font-medium' : ''}`}>
              {cells.map((cell, c) => (
                <td key={c} className="border-b border-r border-line px-2 py-1">
                  {cell}
                </td>
              ))}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

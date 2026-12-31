import { useState } from 'react';
import { useMutation } from '@tanstack/react-query';
import { api } from '../../api/client';
import { Button, Card, Input, PhiNotice } from '../ui';
import { Segmented } from './shared';
import DraftEditor from './DraftEditor';

const MODES = [
  { value: 'pdf', label: 'Upload PDF' },
  { value: 'doi', label: 'By DOI' },
  { value: 'manual', label: 'By hand' },
];

/** The Add tab: pick a source, fill a draft, then edit and save it. */
export default function AddTab() {
  const [mode, setMode] = useState('pdf');
  const [draft, setDraft] = useState(null);

  if (draft) {
    return (
      <DraftEditor
        draft={draft}
        onDone={() => {
          setDraft(null);
          setMode('pdf');
        }}
      />
    );
  }

  return (
    <div className="space-y-4">
      <PhiNotice />
      <p className="text-xs text-muted">
        Add published articles only — no unpublished work, and no patient information.
      </p>
      <Segmented label="Source" value={mode} onChange={setMode} items={MODES} />
      {mode === 'pdf' && <PdfSource onExtracted={setDraft} />}
      {mode === 'doi' && <DoiSource onResolved={setDraft} />}
      {mode === 'manual' && <ManualSource onAdded={setDraft} />}
    </div>
  );
}

/** Upload a PDF; the server extracts title, abstract and DOI. */
function PdfSource({ onExtracted }) {
  const [file, setFile] = useState(null);
  const [dragging, setDragging] = useState(false);
  const [error, setError] = useState('');

  const extract = useMutation({
    mutationFn: (f) => api.articles.upload(f),
    meta: { readOnly: true },
    onSuccess: (data) =>
      onExtracted({
        title: data.title || '',
        abstract: data.abstract || '',
        doi: data.doi || '',
        pdf_url: data.pdf_url || '',
        source: 'pdf',
      }),
  });

  const takeFile = (dropped) => {
    if (dropped && dropped.type === 'application/pdf') {
      setFile(dropped);
      setError('');
    } else if (dropped) {
      setError('Please choose a PDF file.');
    }
  };

  return (
    <Card>
      <div
        onDragEnter={(e) => {
          e.preventDefault();
          setDragging(true);
        }}
        onDragOver={(e) => e.preventDefault()}
        onDragLeave={() => setDragging(false)}
        onDrop={(e) => {
          e.preventDefault();
          setDragging(false);
          takeFile(e.dataTransfer?.files?.[0]);
        }}
        className={`flex flex-col items-center rounded-lg border-2 border-dashed px-6 py-10 text-center transition-colors ${
          dragging ? 'border-accent bg-accent-soft' : 'border-line'
        }`}
      >
        <p className="text-sm font-medium">Drop a PDF here, or choose a file</p>
        <p className="mt-1 text-xs text-muted">PDF files only.</p>
        <label className="mt-4 inline-flex h-9 cursor-pointer items-center rounded-md border border-line bg-surface px-4 text-sm font-medium transition-colors hover:bg-raised touch:h-10">
          Select file
          <input
            type="file"
            accept=".pdf,application/pdf"
            className="sr-only"
            onChange={(e) => takeFile(e.target.files?.[0])}
          />
        </label>
        {file && (
          <div className="mt-4 flex flex-wrap items-center justify-center gap-3">
            <span className="text-xs text-muted">
              {file.name} ({(file.size / 1024 / 1024).toFixed(1)} MB)
            </span>
            <Button variant="primary" loading={extract.isPending} onClick={() => extract.mutate(file)}>
              Extract metadata
            </Button>
          </div>
        )}
      </div>
      {error && <p className="mt-3 text-xs text-red-700 dark:text-red-400">{error}</p>}
    </Card>
  );
}

/** Look a DOI up with Crossref and fill the draft from the result. */
function DoiSource({ onResolved }) {
  const [doi, setDoi] = useState('');
  const lookup = useMutation({
    mutationFn: (value) => api.articles.fromDoi(value),
    meta: { readOnly: true },
    onSuccess: (data) =>
      onResolved({
        title: data.title || '',
        abstract: data.abstract || '',
        doi: data.doi || doi.trim(),
        pdf_url: '',
        source: 'doi',
      }),
  });

  return (
    <Card bodyClassName="flex flex-col gap-3 sm:flex-row sm:items-end">
      <div className="flex-1">
        <Input
          label="DOI"
          placeholder="10.1056/NEJMoa2108551"
          value={doi}
          onChange={(e) => setDoi(e.target.value)}
          onKeyDown={(e) => {
            if (e.key === 'Enter' && doi.trim()) lookup.mutate(doi.trim());
          }}
        />
      </div>
      <Button
        variant="primary"
        loading={lookup.isPending}
        disabled={!doi.trim()}
        onClick={() => lookup.mutate(doi.trim())}
      >
        Look up
      </Button>
    </Card>
  );
}

/** Type the title, with an optional link to the published article. */
function ManualSource({ onAdded }) {
  const [url, setUrl] = useState('');
  const [title, setTitle] = useState('');
  const badUrl = Boolean(url.trim()) && !/^https?:\/\/\S+\.\S+/i.test(url.trim());

  return (
    <Card>
      <div className="space-y-4">
        <Input label="Title" required value={title} onChange={(e) => setTitle(e.target.value)} />
        <Input
          label="Link"
          type="url"
          placeholder="https://..."
          hint="Optional: where the article can be read."
          error={badUrl ? 'Must start with http:// or https://' : undefined}
          value={url}
          onChange={(e) => setUrl(e.target.value)}
        />
      </div>
      <Button
        variant="primary"
        className="mt-4"
        disabled={!title.trim() || badUrl}
        onClick={() =>
          onAdded({ title: title.trim(), abstract: '', doi: '', pdf_url: url.trim(), source: 'manual' })
        }
      >
        Continue
      </Button>
    </Card>
  );
}
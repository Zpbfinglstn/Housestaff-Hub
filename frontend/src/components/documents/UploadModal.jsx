import { useEffect, useRef, useState } from 'react';
import { useQueryClient } from '@tanstack/react-query';
import { CircleAlert, CircleCheck, CircleHelp, LoaderCircle, TriangleAlert, Upload, X } from 'lucide-react';
import { api } from '../../api/client';
import { formatSize, plural } from '../../lib/files';
import { Button, Checkbox, IconButton, Modal, PhiNotice } from '../ui';
import DropZone from './DropZone';
import HeldQuestion from './HeldQuestion';

let nextKey = 1;

/** "file 2 (.docx)", for a file whose name must not be repeated. */
const withoutName = (item) => `file ${item.number}${item.held.extension ? ` (.${item.held.extension})` : ''}`;

/** What happened to a stored file. Says "not checked" plainly. */
function outcome({ name, check }, wanted) {
  const saved = name === wanted ? 'Uploaded.' : `Uploaded as “${name}”, because the name was taken.`;
  if (check.status === 'unchecked') {
    return { icon: CircleHelp, text: `${saved} It could not be checked: ${check.notes.join('; ')}. Look through it yourself for patient information.` };
  }
  if (check.status === 'partial') {
    return { icon: CircleHelp, text: `${saved} Only partly checked: ${check.notes.join('; ')}. Nothing was found in the rest.` };
  }
  if (check.status === 'flagged') return { icon: CircleAlert, text: `${saved} You confirmed the warning.` };
  return { icon: CircleCheck, text: `${saved} No patient identifiers were found in its text.` };
}

/**
 * Choose files, confirm, upload one after the other, decide about flagged ones.
 * Closing it with a decision open is fine: the page keeps asking. A trainee does
 * not decide: a flagged file goes to the chief.
 */
export default function UploadModal({ folderId, place, maxFileMb, isChief, initialFiles = [], onClose }) {
  const queryClient = useQueryClient();
  const [items, setItems] = useState([]);
  const [acknowledged, setAcknowledged] = useState(false);
  const [phase, setPhase] = useState('choosing'); // then 'uploading', 'done'
  const [folderDropped, setFolderDropped] = useState(false);
  const stop = useRef(null);

  const change = (key, values) =>
    setItems((current) => current.map((item) => (item.key === key ? { ...item, ...values } : item)));

  const add = (files, droppedFolder = false) => {
    setFolderDropped(droppedFolder);
    if (!files.length) return;
    setAcknowledged(false); // it was about the files listed until now
    setItems((current) => {
      const known = new Set(current.map(({ file }) => `${file.name}/${file.size}/${file.lastModified}`));
      const added = files.filter((file) => !known.has(`${file.name}/${file.size}/${file.lastModified}`));
      return [
        ...current,
        ...added.map((file) => {
          const error =
            file.size > maxFileMb * 1024 * 1024
              ? `Larger than ${maxFileMb} MB. ${isChief ? 'You' : 'A chief'} can change the limit in Settings, Storage.`
              : file.size === 0
                ? 'This file is empty.'
                : null;
          return { key: nextKey++, file, state: error ? 'failed' : 'waiting', error };
        }),
      ];
    });
  };

  // Files dropped on the page itself, once.
  const first = useRef(true);
  useEffect(() => {
    if (first.current) add(initialFiles);
    first.current = false;
    return () => stop.current?.abort();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  const waiting = items.filter((item) => item.state === 'waiting');

  const start = async () => {
    const controller = new AbortController();
    stop.current = controller;
    setPhase('uploading');
    for (const item of waiting) {
      if (controller.signal.aborted) {
        change(item.key, { state: 'failed', error: 'Not uploaded.' });
        continue;
      }
      change(item.key, { state: 'sending', progress: 0 });
      try {
        const { file, held } = await api.documents.upload(item.file, folderId, {
          signal: controller.signal,
          onProgress: (progress) => change(item.key, progress < 1 ? { progress } : { state: 'checking' }),
        });
        change(item.key, held ? { state: 'held', held } : { state: 'done', result: file });
      } catch (error) {
        change(item.key, { state: 'failed', error: error.message });
        if (error.status === 401) controller.abort();
      }
      queryClient.invalidateQueries({ queryKey: ['documents'] });
    }
    queryClient.invalidateQueries({ queryKey: ['storage'] });
    queryClient.invalidateQueries({ queryKey: ['dashboard'] }); // counts files on hold
    setPhase('done');
  };

  const numbered = items.map((item, index) => ({ ...item, number: index + 1 }));
  const undecided = items.filter((item) => item.state === 'held').length;
  const several = waiting.length > 1;

  return (
    <Modal
      title="Upload files"
      description={`To ${place}`}
      // While files are on their way only "Stop" ends it, not a stray Escape.
      onClose={() => phase !== 'uploading' && onClose()}
      footer={
        phase === 'choosing' ? (
          <>
            <Button onClick={onClose}>Cancel</Button>
            <Button variant="primary" icon={Upload} disabled={!waiting.length || !acknowledged} onClick={start}>
              {several ? `Upload ${waiting.length} files` : 'Upload'}
            </Button>
          </>
        ) : phase === 'uploading' ? (
          <Button onClick={() => stop.current.abort()}>Stop</Button>
        ) : (
          <Button variant="primary" onClick={onClose}>
            {undecided && isChief ? 'Decide later' : 'Close'}
          </Button>
        )
      }
    >
      {phase === 'choosing' && (
        <>
          <PhiNotice />
          <DropZone onFiles={add} hint={`Any type of file, up to ${maxFileMb} MB each.`} />
          {folderDropped && (
            <p role="alert" className="text-xs text-red-700 dark:text-red-400">
              A folder cannot be uploaded. Open it, select the files in it and drop those here.
            </p>
          )}
        </>
      )}

      {numbered.length > 0 && (
        <ul className="divide-y divide-line rounded-md border border-line" aria-label="Files to upload" aria-live="polite">
          {numbered.map((item) => (
            <UploadRow
              key={item.key}
              item={item}
              isChief={isChief}
              onRemove={phase === 'choosing' ? () => setItems(items.filter(({ key }) => key !== item.key)) : null}
              onDecided={(state, file) =>
                change(item.key, state === 'released' ? { state: 'done', result: file } : { state: 'cancelled' })
              }
            />
          ))}
        </ul>
      )}

      {phase === 'choosing' && (
        <>
          <Checkbox
            label={
              several
                ? 'I confirm these files contain no protected patient information'
                : 'I confirm this file contains no protected patient information'
            }
            hint="Your confirmation is kept in the change log."
            checked={acknowledged}
            disabled={!waiting.length}
            onChange={(e) => setAcknowledged(e.target.checked)}
          />
          <p className="text-xs text-muted">
            The app then searches the name and text of each file for patient identifiers and warns you. It cannot read
            pictures or scans, and it can miss things. Files are not checked for viruses: upload only files you trust.
          </p>
          {!isChief && (
            <p className="text-xs text-muted">
              Everyone in the program can open what you upload, and only a chief can rename, move or delete it. When the
              app finds something in a file, the chief decides about it.
            </p>
          )}
        </>
      )}
      {phase === 'done' && isChief && undecided > 0 && (
        <p className="text-xs text-muted">
          {plural(undecided, 'file')} on hold. Without a decision they are deleted after 24 hours.
        </p>
      )}
    </Modal>
  );
}

/** What a trainee is told about a flagged file: it is with the chief now. */
function SentToChief({ held, name }) {
  return (
    <div role="alert" className="flex items-start gap-2 rounded-md bg-amber-100 p-3 text-sm text-amber-950 dark:bg-amber-500/10 dark:text-amber-200">
      <TriangleAlert className="mt-0.5 h-4 w-4 shrink-0" aria-hidden="true" />
      <div className="min-w-0 space-y-1">
        <p className="font-medium [overflow-wrap:anywhere]">Sent to the chief: {name}</p>
        <p className="text-xs">
          The app found what looks like protected patient information ({held.check.found.join(', ')}). The file is hidden
          until the chief allows it or deletes it. If the warning is right, tell the chief to cancel it, and upload a copy
          without that information.
        </p>
      </div>
    </div>
  );
}

function UploadRow({ item, isChief, onRemove, onDecided }) {
  const { state, file, result, held } = item;
  if (state === 'held' && !isChief) {
    return (
      <li className="p-2">
        <SentToChief held={held} name={held.name ?? withoutName(item)} />
      </li>
    );
  }
  if (state === 'held') {
    return (
      <li className="p-2">
        <HeldQuestion held={held} fallback={withoutName(item)} onDecided={onDecided} />
      </li>
    );
  }
  const done = state === 'done' ? outcome(result, file.name) : null;
  const Icon = done?.icon ?? (state === 'failed' ? CircleAlert : null);
  // Once the name was found to hold an identifier it is not shown again.
  const name = held && !held.name ? withoutName(item) : file.name;
  return (
    <li className="flex items-start gap-2 px-3 py-2">
      <div className="min-w-0 flex-1">
        <p className="text-sm font-medium [overflow-wrap:anywhere]">
          {name} <span className="whitespace-nowrap text-xs font-normal text-muted">{formatSize(file.size)}</span>
        </p>
        {state === 'sending' && (
          <progress className="mt-1 h-1.5 w-full" value={item.progress} max={1} aria-label={`Uploading ${name}`} />
        )}
        {state === 'checking' && (
          <p className="mt-0.5 flex items-center gap-1.5 text-xs text-muted">
            <LoaderCircle className="h-3.5 w-3.5 animate-spin" aria-hidden="true" />
            Checking for patient information…
          </p>
        )}
        {state === 'cancelled' && <p className="mt-0.5 text-xs text-muted">Cancelled. The file was deleted.</p>}
        {(done || state === 'failed') && (
          <p
            className={`mt-0.5 flex items-start gap-1.5 text-xs [overflow-wrap:anywhere] ${
              state === 'failed' ? 'text-red-700 dark:text-red-400' : 'text-muted'
            }`}
          >
            <Icon className="mt-px h-3.5 w-3.5 shrink-0" aria-hidden="true" />
            {held && !held.name ? 'Uploaded. You confirmed the warning.' : (done?.text ?? item.error)}
          </p>
        )}
      </div>
      {onRemove && <IconButton icon={X} label={`Remove ${file.name}`} onClick={onRemove} />}
      {!onRemove && state === 'waiting' && <span className="text-xs text-muted">Waiting</span>}
    </li>
  );
}

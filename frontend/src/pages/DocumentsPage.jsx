/**
 * The shared drive: the chief fills it, everyone else browses, looks at PDFs and
 * downloads, and uploads too while the chief allows it (`can_upload`). The API sends
 * all folders and files at once, so walking, searching and sorting happen here, and
 * what is typed into the search never leaves the page.
 */
import { useMemo, useState } from 'react';
import { Link, useSearchParams } from 'react-router-dom';
import { ChevronRight, Download, Folder, FolderOpen, FolderPlus, Pencil, Search, Trash2, TriangleAlert, Upload } from 'lucide-react';
import { api } from '../api/client';
import { useDocuments } from '../api/hooks';
import { droppedFiles, hasFiles } from '../components/documents/DropZone';
import { DeleteModal, FileModal, FolderModal, describeCheck } from '../components/documents/EditModals';
import HeldQuestion from '../components/documents/HeldQuestion';
import UploadModal from '../components/documents/UploadModal';
import { Badge, Button, Card, EmptyState, IconButton, Input, PageHeader, QueryState, Select, toast } from '../components/ui';
import { useAuth } from '../contexts/AuthContext';
import { formatTimestamp } from '../lib/dates';
import { byName, fileIcon, folderTree, formatSize, plural } from '../lib/files';
import { uploaderName, wordForms } from '../lib/words';

const SORTS = [
  { value: 'name', label: 'Name' },
  { value: 'newest', label: 'Newest first' },
  { value: 'largest', label: 'Largest first' },
];
const SORTERS = {
  name: byName,
  newest: (a, b) => b.created_at.localeCompare(a.created_at) || byName(a, b),
  largest: (a, b) => b.size_bytes - a.size_bytes || byName(a, b),
};
const CHECK_BADGES = {
  partial: { tone: 'neutral', label: 'Partly checked' },
  unchecked: { tone: 'neutral', label: 'Not checked' },
  flagged: { tone: 'warning', label: 'Uploaded despite a warning' },
};

export default function DocumentsPage() {
  const { isChief } = useAuth();
  const documents = useDocuments();
  return (
    <QueryState query={documents}>
      {(data) => <Browser data={data} isChief={isChief} />}
    </QueryState>
  );
}

function Browser({ data, isChief }) {
  const [params] = useSearchParams();
  const [search, setSearch] = useState('');
  const [sort, setSort] = useState('name');
  const [dialog, setDialog] = useState(null); // { type: 'upload' | 'folder' | 'file' | 'delete', ... }
  const [dragging, setDragging] = useState(false);

  const tree = useMemo(() => folderTree(data), [data]);
  const wanted = params.get('folder');
  const folderId = tree.has(wanted) ? wanted : null;
  const path = tree.pathOf(folderId);
  const words = search.trim().toLowerCase().split(/\s+/).filter(Boolean);
  const searching = words.length > 0;
  const matches = (row) => words.every((word) => row.name.toLowerCase().includes(word));

  const folders = data.folders
    .filter((row) => (searching ? matches(row) : row.parent_id === folderId))
    .sort(byName);
  const files = data.files
    .filter((row) => (searching ? matches(row) : row.folder_id === folderId))
    .sort(SORTERS[sort]);
  const nothingAtAll = !data.folders.length && !data.files.length;

  const openUpload = (initialFiles = []) => setDialog({ type: 'upload', initialFiles });
  const close = () => setDialog(null);

  // Files may be dropped anywhere on the page, not only in the dialog.
  const canUpload = data.can_upload;
  const drop = canUpload && {
    onDragOver: (e) => {
      if (!hasFiles(e)) return;
      e.preventDefault();
      if (!dialog) setDragging(true);
    },
    onDragLeave: (e) => !e.currentTarget.contains(e.relatedTarget) && setDragging(false),
    onDrop: (e) => {
      if (!hasFiles(e)) return;
      e.preventDefault(); // otherwise the browser would open the file
      setDragging(false);
      if (dialog) return;
      const { files: dropped, folder } = droppedFiles(e);
      if (folder) toast.error('A folder cannot be uploaded. Open it and drop the files in it.');
      if (dropped.length) openUpload(dropped);
    },
  };

  return (
    <div {...drop} className="min-h-[70dvh]">
      <PageHeader
        title="Documents"
        description={
          canUpload ? 'Schedules, policies and other files for the whole program' : 'Files shared by the chief'
        }
        actions={
          canUpload && (
            <>
              {isChief && (
                <Button icon={FolderPlus} onClick={() => setDialog({ type: 'folder' })}>
                  New folder
                </Button>
              )}
              <Button variant="primary" icon={Upload} onClick={() => openUpload()}>
                Upload files
              </Button>
            </>
          )
        }
      />

      {data.held.length > 0 && (
        <Card
          title={`Waiting for your decision (${data.held.length})`}
          icon={TriangleAlert}
          className="mb-4"
          bodyClassName="space-y-3"
        >
          {data.held.map((row) => (
            <HeldQuestion
              key={row.id}
              held={row}
              place={tree.placeOf(row.folder_id)}
              fallback={`a file${row.extension ? ` (.${row.extension})` : ''}`}
            />
          ))}
        </Card>
      )}

      <Card flush className={dragging ? 'outline outline-2 outline-accent' : ''}>
        <div className="flex flex-col gap-3 border-b border-line px-4 py-3 sm:flex-row">
          <div className="relative flex-1">
            <Search className="pointer-events-none absolute left-3 top-1/2 h-4 w-4 -translate-y-1/2 text-muted" aria-hidden="true" />
            <Input
              type="search"
              aria-label="Search all folders by name"
              placeholder="Search all folders by name"
              value={search}
              onChange={(e) => setSearch(e.target.value)}
              style={{ paddingLeft: '2.25rem' }}
            />
          </div>
          <Select aria-label="Sort files by" options={SORTS} value={sort} onChange={(e) => setSort(e.target.value)} className="sm:w-44" />
        </div>

        {searching ? (
          <p className="border-b border-line px-4 py-2.5 text-sm text-muted" role="status">
            Found in all folders: {folders.length + files.length}
          </p>
        ) : (
          <Breadcrumbs path={path} />
        )}
        {wanted && !folderId && !searching && (
          <p className="border-b border-line px-4 py-2.5 text-sm text-muted">
            The folder you were looking for no longer exists. This is the top level.
          </p>
        )}

        {folders.length + files.length > 0 ? (
          <ul className="divide-y divide-line">
            {folders.map((row) => (
              <FolderRow
                key={row.id}
                folder={row}
                contents={tree.contentsOf(row.id)}
                place={searching ? tree.placeOf(row.parent_id) : null}
                onOpen={() => setSearch('')}
                actions={isChief && setDialog}
              />
            ))}
            {files.map((row) => (
              <FileRow key={row.id} file={row} place={searching ? tree.placeOf(row.folder_id) : null} actions={isChief && setDialog} />
            ))}
          </ul>
        ) : searching ? (
          <EmptyState icon={Search} title="Nothing found">
            Only the names of files and folders are searched, not what is in them.
          </EmptyState>
        ) : (
          <EmptyState
            icon={FolderOpen}
            title={nothingAtAll ? 'No documents yet' : 'This folder is empty'}
            action={
              canUpload && (
                <Button icon={Upload} onClick={() => openUpload()}>
                  Upload files
                </Button>
              )
            }
          >
            {canUpload
              ? 'Drop files here, or use the button. Everyone in the program can read them; only a chief can change them.'
              : 'Nothing has been shared here yet.'}
          </EmptyState>
        )}
      </Card>

      {isChief && (
        <p className="mt-3 text-xs text-muted">
          {data.trainees_can_upload
            ? `Chiefs and ${wordForms().many} can upload files.`
            : `Only chiefs can upload files; ${wordForms().many} can read them.`}{' '}
          <Link to="/settings?tab=documents" className="inline-flex items-center font-medium text-accent hover:underline touch:min-h-10">
            Change this in Settings
          </Link>
        </p>
      )}

      {dialog?.type === 'upload' && (
        <UploadModal
          folderId={folderId}
          place={path.length ? tree.placeOf(folderId) : 'Documents'}
          maxFileMb={data.max_file_mb}
          isChief={isChief}
          initialFiles={dialog.initialFiles}
          onClose={close}
        />
      )}
      {dialog?.type === 'folder' && <FolderModal folder={dialog.folder} parentId={folderId} tree={tree} onClose={close} />}
      {dialog?.type === 'file' && <FileModal file={dialog.file} tree={tree} onClose={close} />}
      {dialog?.type === 'delete' && (
        <DeleteModal file={dialog.file} folder={dialog.folder} tree={tree} held={data.held} onClose={close} />
      )}
    </div>
  );
}

function Breadcrumbs({ path }) {
  const crumb = 'inline-flex max-w-full items-center rounded px-1 hover:bg-raised hover:text-ink touch:min-h-9';
  return (
    <nav aria-label="Folder" className="border-b border-line px-3 py-2 text-sm">
      <ol className="flex flex-wrap items-center gap-x-0.5 text-muted">
        {[{ id: null, name: 'Documents' }, ...path].map((folder, index) => (
          <li key={folder.id ?? 'top'} className="flex min-w-0 max-w-full items-center gap-0.5">
            {index > 0 && <ChevronRight className="h-4 w-4 shrink-0" aria-hidden="true" />}
            {index === path.length ? (
              <span aria-current="page" className="px-1 font-medium text-ink [overflow-wrap:anywhere]">
                {folder.name}
              </span>
            ) : (
              <Link to={folder.id ? `/documents?folder=${folder.id}` : '/documents'} className={crumb}>
                <span className="truncate">{folder.name}</span>
              </Link>
            )}
          </li>
        ))}
      </ol>
    </nav>
  );
}

/** Icon, name with details below on phones, columns beside it on wider screens, buttons. */
function Row({ icon: Icon, iconClass, name, place, size, date, by, badge, children }) {
  return (
    <li className="flex items-center gap-3 px-4 py-2 hover:bg-raised/50">
      <Icon className={`h-5 w-5 shrink-0 ${iconClass}`} aria-hidden="true" />
      <div className="min-w-0 flex-1">
        {name}
        {place && <p className="text-xs text-muted [overflow-wrap:anywhere]">in {place}</p>}
        <p className="text-xs text-muted sm:hidden">{[size, date].filter(Boolean).join(' · ')}</p>
        {by && <p className="text-xs text-muted [overflow-wrap:anywhere]">Uploaded by {by}</p>}
        {badge}
      </div>
      <span className="hidden w-32 shrink-0 text-right text-xs tabular-nums text-muted sm:block">{size}</span>
      <span className="hidden w-28 shrink-0 text-right text-xs tabular-nums text-muted sm:block">{date}</span>
      <span className="flex shrink-0 justify-end">{children}</span>
    </li>
  );
}

const NAME = 'inline-flex max-w-full items-center text-left text-sm font-medium [overflow-wrap:anywhere] hover:text-accent hover:underline touch:min-h-10';
const ICON_LINK = `inline-flex h-8 w-8 shrink-0 items-center justify-center rounded-md text-muted transition-colors
  hover:bg-raised hover:text-ink touch:h-10 touch:w-10`;

const dateOf = (row) => formatTimestamp(row.created_at, { year: 'numeric', month: 'short', day: 'numeric' });

function FolderRow({ folder, contents, place, onOpen, actions }) {
  return (
    <Row
      icon={Folder}
      iconClass="text-accent"
      name={
        <Link to={`/documents?folder=${folder.id}`} onClick={onOpen} className={NAME}>
          {folder.name}
        </Link>
      }
      place={place}
      size={
        contents.files
          ? `${plural(contents.files, 'file')}, ${formatSize(contents.bytes)}`
          : contents.folders
            ? plural(contents.folders, 'folder')
            : 'Empty'
      }
    >
      {actions && (
        <>
          <IconButton icon={Pencil} label={`Rename or move ${folder.name}`} onClick={() => actions({ type: 'folder', folder })} />
          <IconButton icon={Trash2} danger label={`Delete ${folder.name}`} onClick={() => actions({ type: 'delete', folder })} />
        </>
      )}
    </Row>
  );
}

function FileRow({ file, place, actions }) {
  const badge = file.check && CHECK_BADGES[file.check.status];
  return (
    <Row
      icon={fileIcon(file.name)}
      iconClass="text-muted"
      name={
        file.is_pdf ? (
          <a href={api.documents.previewUrl(file.id)} target="_blank" rel="noopener noreferrer" className={NAME}>
            {file.name}
            <span className="sr-only"> (opens in a new tab)</span>
          </a>
        ) : (
          <a href={api.documents.downloadUrl(file.id)} download={file.name} className={NAME}>
            {file.name}
          </a>
        )
      }
      place={place}
      size={formatSize(file.size_bytes)}
      date={dateOf(file)}
      // The API tells only chiefs. That a chief uploaded it is the normal case.
      by={file.uploader && file.uploader.role !== 'chief' && uploaderName(file.uploader)}
      badge={
        badge && (
          <span title={describeCheck(file.check)}>
            <Badge tone={badge.tone}>{badge.label}</Badge>
          </span>
        )
      }
    >
      <a
        href={api.documents.downloadUrl(file.id)}
        download={file.name}
        title={`Download ${file.name}`}
        aria-label={`Download ${file.name}`}
        className={ICON_LINK}
      >
        <Download className="h-4 w-4" aria-hidden="true" />
      </a>
      {actions && (
        <>
          <IconButton icon={Pencil} label={`Rename or move ${file.name}`} onClick={() => actions({ type: 'file', file })} />
          <IconButton icon={Trash2} danger label={`Delete ${file.name}`} onClick={() => actions({ type: 'delete', file })} />
        </>
      )}
    </Row>
  );
}

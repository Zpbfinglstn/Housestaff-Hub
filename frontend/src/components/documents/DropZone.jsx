import { useState } from 'react';
import { CloudUpload } from 'lucide-react';

/** The files of a drop. A folder arrives as an unreadable file, so it is left out and reported. */
export function droppedFiles(event) {
  const items = [...(event.dataTransfer?.items ?? [])].filter((item) => item.kind === 'file');
  const isFolder = (item) => Boolean(item.webkitGetAsEntry?.()?.isDirectory);
  return {
    files: items.filter((item) => !isFolder(item)).map((item) => item.getAsFile()).filter(Boolean),
    folder: items.some(isFolder),
  };
}

export const hasFiles = (event) => [...(event.dataTransfer?.types ?? [])].includes('Files');

/** Drop files here or choose them. `onFiles(files, folderDropped)` */
export default function DropZone({ onFiles, hint }) {
  const [over, setOver] = useState(false);
  return (
    <div
      onDragOver={(e) => {
        e.preventDefault();
        setOver(true);
      }}
      onDragLeave={() => setOver(false)}
      onDrop={(e) => {
        e.preventDefault();
        e.stopPropagation(); // the page below takes drops as well
        setOver(false);
        const { files, folder } = droppedFiles(e);
        onFiles(files, folder);
      }}
      className={`flex flex-col items-center rounded-lg border-2 border-dashed px-4 py-6 text-center transition-colors ${
        over ? 'border-accent bg-accent-soft' : 'border-line'
      }`}
    >
      <CloudUpload className="mb-2 h-6 w-6 text-muted" aria-hidden="true" />
      <p className="text-sm font-medium">Drop files here, or choose them</p>
      <p className="mt-1 text-xs text-muted">{hint}</p>
      <label className="mt-3 inline-flex h-9 cursor-pointer items-center rounded-md border border-line bg-surface px-4 text-sm font-medium transition-colors focus-within:outline focus-within:outline-2 focus-within:outline-offset-2 focus-within:outline-accent hover:bg-raised touch:h-10">
        Choose files
        <input
          type="file"
          multiple
          className="sr-only"
          onChange={(e) => {
            onFiles([...e.target.files]);
            e.target.value = ''; // so that the same file can be chosen again
          }}
        />
      </label>
    </div>
  );
}

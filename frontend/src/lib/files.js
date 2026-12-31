import {
  File,
  FileArchive,
  FileChartPie,
  FileImage,
  FilePlay,
  FileSpreadsheet,
  FileText,
} from 'lucide-react';

/** 1536 -> '1.5 KB' */
export function formatSize(bytes) {
  const units = ['bytes', 'KB', 'MB', 'GB', 'TB'];
  let value = bytes;
  let unit = 0;
  while (value >= 1024 && unit < units.length - 1) {
    value /= 1024;
    unit += 1;
  }
  return `${unit === 0 || value >= 10 ? Math.round(value) : value.toFixed(1)} ${units[unit]}`;
}

const ICONS = [
  [FileText, 'pdf doc docx odt rtf txt md pages'],
  [FileSpreadsheet, 'xls xlsx xlsm ods csv tsv numbers'],
  [FileChartPie, 'ppt pptx odp key'],
  [FileImage, 'jpg jpeg png gif webp heic svg bmp tif tiff'],
  [FilePlay, 'mp4 mov avi mkv webm mp3 m4a wav'],
  [FileArchive, 'zip 7z rar gz tar'],
];

export function fileIcon(name) {
  const extension = name.split('.').pop().toLowerCase();
  return ICONS.find(([, extensions]) => extensions.split(' ').includes(extension))?.[0] ?? File;
}

export const plural = (count, noun) => `${count} ${noun}${count === 1 ? '' : 's'}`;

/** "10. x" after "9. x", upper and lower case together. */
export const byName = (a, b) => a.name.localeCompare(b.name, undefined, { numeric: true, sensitivity: 'base' });

/** Lookups over the flat lists of the API. `null` is the top level. */
export function folderTree({ folders, files }) {
  const byId = new Map(folders.map((folder) => [folder.id, folder]));

  const pathOf = (id) => {
    const path = [];
    for (let folder = byId.get(id); folder && !path.includes(folder); folder = byId.get(folder.parent_id)) {
      path.unshift(folder);
    }
    return path;
  };
  const isInside = (id, ancestorId) => pathOf(id).some((folder) => folder.id === ancestorId);

  // Everything counts for each folder above it.
  const contents = new Map(folders.map((folder) => [folder.id, { folders: 0, files: 0, bytes: 0 }]));
  for (const folder of folders) {
    for (const above of pathOf(folder.parent_id)) contents.get(above.id).folders += 1;
  }
  for (const file of files) {
    for (const above of pathOf(file.folder_id)) {
      contents.get(above.id).files += 1;
      contents.get(above.id).bytes += file.size_bytes;
    }
  }

  return {
    has: (id) => byId.has(id),
    pathOf,
    isInside,
    /** 'Policies / 2026' */
    placeOf: (id) => pathOf(id).map((folder) => folder.name).join(' / ') || 'Documents',
    /** Everything in the folder and in the folders below it. */
    contentsOf: (id) => contents.get(id),
    /** For a <Select>; `without` leaves out a folder and what is in it. */
    options: (without) => [
      { value: '', label: 'Documents (top level)' },
      ...folders
        .filter((folder) => !without || !isInside(folder.id, without))
        .map((folder) => ({ value: folder.id, label: pathOf(folder.id).map((f) => f.name).join(' / ') }))
        .sort((a, b) => a.label.localeCompare(b.label, undefined, { numeric: true, sensitivity: 'base' })),
    ],
  };
}

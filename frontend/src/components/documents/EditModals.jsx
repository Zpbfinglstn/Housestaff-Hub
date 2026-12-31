import {
  useCreateDocumentFolder,
  useDeleteDocument,
  useDeleteDocumentFolder,
  useUpdateDocument,
  useUpdateDocumentFolder,
} from '../../api/hooks';
import { formatSize, plural } from '../../lib/files';
import { useForm } from '../../lib/useForm';
import { Button, ConfirmModal, Input, Modal, PhiNotice, Select } from '../ui';

function Footer({ onClose, saving, label }) {
  return (
    <>
      <Button onClick={onClose}>Cancel</Button>
      <Button type="submit" variant="primary" loading={saving}>
        {label}
      </Button>
    </>
  );
}

/** A new folder in `parentId`, or name and place of an existing one. */
export function FolderModal({ folder, parentId, tree, onClose }) {
  const form = useForm({ name: folder?.name ?? '', parent_id: (folder ? folder.parent_id : parentId) ?? '' });
  const quiet = { onSuccess: onClose, onError: () => {} }; // the reason is shown in the form
  const create = useCreateDocumentFolder(quiet);
  const update = useUpdateDocumentFolder(quiet);
  const save = folder ? update : create;
  return (
    <Modal
      title={folder ? 'Rename or move folder' : 'New folder'}
      onClose={onClose}
      onSubmit={() => save.mutate(folder ? { id: folder.id, ...form.payload() } : form.payload())}
      footer={<Footer onClose={onClose} saving={save.isPending} label={folder ? 'Save changes' : 'Create folder'} />}
    >
      <PhiNotice />
      <Input
        label="Name"
        required
        maxLength={100}
        error={save.error?.fields.name ?? save.error?.message}
        {...form.field('name')}
      />
      <Select label="In" options={tree.options(folder?.id)} {...form.field('parent_id')} />
    </Modal>
  );
}

const CHECKS = {
  clear: 'No patient identifiers were found in its text.',
  partial: 'Only partly checked for patient information',
  unchecked: 'Could not be checked for patient information',
  flagged: 'Uploaded although the check found something',
};

/** What the chief sees about the check of a stored file. */
export function describeCheck({ status, found, notes }) {
  const details = [...(status === 'flagged' ? found : []), ...notes];
  return details.length ? `${CHECKS[status]}: ${details.join('; ')}.` : CHECKS[status];
}

export function FileModal({ file, tree, onClose }) {
  const form = useForm({ name: file.name, folder_id: file.folder_id ?? '' });
  const save = useUpdateDocument({ onSuccess: onClose, onError: () => {} });
  return (
    <Modal
      title="Rename or move file"
      onClose={onClose}
      onSubmit={() => {
        const { name, folder_id } = form.payload();
        // An unchanged name is not sent: one uploaded despite a warning would be refused.
        save.mutate({ id: file.id, folder_id, ...(name === file.name ? {} : { name }) });
      }}
      footer={<Footer onClose={onClose} saving={save.isPending} label="Save changes" />}
    >
      <PhiNotice />
      <Input
        label="Name"
        required
        maxLength={200}
        error={save.error?.fields.name ?? save.error?.message}
        {...form.field('name')}
      />
      <Select label="In" options={tree.options()} {...form.field('folder_id')} />
      {file.check && <p className="text-xs text-muted">{describeCheck(file.check)}</p>}
    </Modal>
  );
}

export function DeleteModal({ file, folder, tree, held, onClose }) {
  const options = { onSuccess: onClose };
  const deleteFile = useDeleteDocument(options);
  const deleteFolder = useDeleteDocumentFolder(options);
  const remove = file ? deleteFile : deleteFolder;
  const inside = folder && tree.contentsOf(folder.id);
  const waiting = folder ? held.filter((row) => tree.isInside(row.folder_id, folder.id)).length : 0;
  const parts = inside && [
    inside.folders > 0 && plural(inside.folders, 'folder'),
    inside.files > 0 && `${plural(inside.files, 'file')} (${formatSize(inside.bytes)})`,
    waiting > 0 && `${plural(waiting, 'file')} waiting for your decision`,
  ].filter(Boolean);

  return (
    <ConfirmModal
      title={file ? 'Delete this file?' : 'Delete this folder?'}
      confirmLabel={parts?.length ? 'Delete everything' : 'Delete'}
      loading={remove.isPending}
      onConfirm={() => remove.mutate((file ?? folder).id)}
      onClose={onClose}
    >
      <p className="[overflow-wrap:anywhere]">
        <strong className="font-medium text-ink">{(file ?? folder).name}</strong> disappears for everyone right away.
      </p>
      {parts?.length > 0 && (
        <p className="mt-2 font-medium text-ink">Everything in it is deleted too: {parts.join(' and ')}.</p>
      )}
      {parts?.length === 0 && <p className="mt-2">The folder is empty.</p>}
      <p className="mt-2">This cannot be undone.</p>
    </ConfirmModal>
  );
}

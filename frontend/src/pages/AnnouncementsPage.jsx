/**
 * Announcements and links: everyone reads, only the chief writes
 * (contract: api-home.md). Fellows get a read-only view with expired
 * announcements hidden; the chief sees everything and can manage both.
 */
import { useState } from 'react';
import { ExternalLink, Link2, Megaphone, Pencil, Pin, Plus, Trash2 } from 'lucide-react';
import {
  useAnnouncements,
  useCreateAnnouncement,
  useCreateResource,
  useDeleteAnnouncement,
  useDeleteResource,
  useResources,
  useUpdateAnnouncement,
  useUpdateResource,
} from '../api/hooks';
import {
  Badge,
  Button,
  Card,
  Checkbox,
  ConfirmModal,
  EmptyState,
  IconButton,
  Input,
  Modal,
  PageHeader,
  PhiNotice,
  QueryState,
  Tabs,
  Textarea,
} from '../components/ui';
import { useAuth } from '../contexts/AuthContext';
import { formatDate, todayISO } from '../lib/dates';
import { useForm } from '../lib/useForm';

function AnnouncementModal({ announcement, onClose }) {
  const form = useForm({
    title: announcement?.title ?? '',
    body: announcement?.body ?? '',
    pinned: announcement?.pinned ?? false,
    expires_on: announcement?.expires_on ?? '',
  });
  // Both hooks always run; only one is used (the modal remounts per edit).
  const create = useCreateAnnouncement({ onSuccess: onClose });
  const update = useUpdateAnnouncement({ onSuccess: onClose });
  const save = announcement ? update : create;
  const errors = save.error?.fields ?? {};

  return (
    <Modal
      title={announcement ? 'Edit announcement' : 'New announcement'}
      onClose={onClose}
      onSubmit={() =>
        save.mutate(announcement ? { id: announcement.id, ...form.payload() } : form.payload())
      }
      footer={
        <>
          <Button onClick={onClose}>Cancel</Button>
          <Button type="submit" variant="primary" loading={save.isPending}>
            {announcement ? 'Save changes' : 'Post announcement'}
          </Button>
        </>
      }
    >
      <PhiNotice />
      <Input label="Title" required error={errors.title} {...form.field('title')} />
      <Textarea label="Body" required rows={4} error={errors.body} {...form.field('body')} />
      <div className="grid gap-4 sm:grid-cols-2">
        <Checkbox label="Pinned" hint="Sticks to the top of Home." {...form.checkbox('pinned')} />
        <Input
          label="Expires on"
          type="date"
          hint="Empty means it never expires."
          error={errors.expires_on}
          {...form.field('expires_on')}
        />
      </div>
    </Modal>
  );
}

function ResourceModal({ resource, onClose }) {
  const form = useForm({
    title: resource?.title ?? '',
    url: resource?.url ?? '',
    category: resource?.category ?? '',
  });
  const create = useCreateResource({ onSuccess: onClose });
  const update = useUpdateResource({ onSuccess: onClose });
  const save = resource ? update : create;
  const errors = save.error?.fields ?? {};

  return (
    <Modal
      title={resource ? 'Edit link' : 'New link'}
      onClose={onClose}
      onSubmit={() => save.mutate(resource ? { id: resource.id, ...form.payload() } : form.payload())}
      footer={
        <>
          <Button onClick={onClose}>Cancel</Button>
          <Button type="submit" variant="primary" loading={save.isPending}>
            {resource ? 'Save changes' : 'Add link'}
          </Button>
        </>
      }
    >
      <PhiNotice />
      <Input label="Title" required error={errors.title} {...form.field('title')} />
      <Input
        label="URL"
        type="url"
        required
        placeholder="https://…"
        hint="Must start with http:// or https://."
        error={errors.url}
        {...form.field('url')}
      />
      <Input
        label="Category"
        hint="Groups links on this page; empty means Uncategorized."
        error={errors.category}
        {...form.field('category')}
      />
    </Modal>
  );
}

/** Links grouped by category, in the order the server sent them. */
function groupByCategory(rows) {
  const groups = new Map();
  for (const row of rows) {
    const key = row.category?.trim() || 'Uncategorized';
    if (!groups.has(key)) groups.set(key, []);
    groups.get(key).push(row);
  }
  return [...groups.entries()];
}

export default function AnnouncementsPage() {
  const { isChief } = useAuth();
  const [tab, setTab] = useState('announcements');
  const [editing, setEditing] = useState(null); // announcement | 'new'
  const [editingLink, setEditingLink] = useState(null); // resource | 'new'
  const [deleting, setDeleting] = useState(null); // { kind, row }

  const announcements = useAnnouncements();
  const resources = useResources();
  const deleteAnnouncement = useDeleteAnnouncement({ onSuccess: () => setDeleting(null) });
  const deleteResource = useDeleteResource({ onSuccess: () => setDeleting(null) });

  const today = todayISO();
  const visible = (rows) =>
    isChief ? rows : rows.filter((a) => !a.expires_on || a.expires_on >= today);
  const sorted = (rows) =>
    [...rows].sort((a, b) => Number(b.pinned) - Number(a.pinned) || b.created_at.localeCompare(a.created_at));

  return (
    <>
      <PageHeader
        title="Announcements & Links"
        description={isChief ? 'Post news and collect useful links' : 'What everyone sees on Home'}
        actions={
          isChief &&
          (tab === 'announcements' ? (
            <Button icon={Plus} onClick={() => setEditing('new')}>
              New announcement
            </Button>
          ) : (
            <Button icon={Plus} onClick={() => setEditingLink('new')}>
              New link
            </Button>
          ))
        }
      />

      <Card flush>
        <Tabs
          label="Announcements and links"
          value={tab}
          onChange={setTab}
          items={[
            { value: 'announcements', label: 'Announcements' },
            { value: 'links', label: 'Links' },
          ]}
        />
      </Card>

      {tab === 'announcements' ? (
        <Card flush title="Announcements" icon={Megaphone} className="mt-4">
          <QueryState query={announcements}>
            {(rows) => {
              const shown = sorted(visible(rows));
              return shown.length ? (
                <ul className="divide-y divide-line">
                  {shown.map((a) => {
                    const expired = a.expires_on && a.expires_on < today;
                    return (
                      <li key={a.id} className="px-4 py-3">
                        <div className="flex items-start gap-2">
                          <div className="min-w-0 flex-1">
                            <p className="flex flex-wrap items-center gap-2 text-sm font-medium">
                              {a.pinned && <Pin className="h-3.5 w-3.5 text-accent" aria-label="Pinned" />}
                              {a.title}
                              {expired && <Badge tone="neutral">Expired</Badge>}
                            </p>
                            <p className="mt-1 whitespace-pre-line break-words text-sm text-muted">{a.body}</p>
                            {a.expires_on && (
                              <p className="mt-1 text-xs text-muted">
                                {expired ? 'Expired on' : 'Expires on'} {formatDate(a.expires_on)}
                              </p>
                            )}
                          </div>
                          {isChief && (
                            <span className="whitespace-nowrap">
                              <IconButton icon={Pencil} label={`Edit ${a.title}`} onClick={() => setEditing(a)} />
                              <IconButton
                                icon={Trash2}
                                label={`Delete ${a.title}`}
                                danger
                                onClick={() => setDeleting({ kind: 'announcement', row: a })}
                              />
                            </span>
                          )}
                        </div>
                      </li>
                    );
                  })}
                </ul>
              ) : (
                <EmptyState icon={Megaphone} title="No announcements">
                  {isChief ? 'Post the first one with the button above.' : 'Nothing posted yet.'}
                </EmptyState>
              );
            }}
          </QueryState>
        </Card>
      ) : (
        <Card flush title="Links" icon={Link2} className="mt-4">
          <QueryState query={resources}>
            {(rows) =>
              rows.length ? (
                <div className="divide-y divide-line">
                  {groupByCategory(rows).map(([category, links]) => (
                    <section key={category} className="px-4 py-3">
                      <h3 className="mb-1.5 text-xs font-semibold uppercase tracking-wide text-muted">
                        {category}
                      </h3>
                      <ul className="space-y-1">
                        {links.map((link) => (
                          <li key={link.id} className="flex items-center gap-1">
                            <a
                              href={link.url}
                              target="_blank"
                              rel="noopener noreferrer"
                              className="flex min-w-0 flex-1 items-center gap-2 rounded-md px-2 py-1.5 text-sm
                                text-accent hover:bg-raised hover:underline touch:min-h-10"
                            >
                              <span className="min-w-0 flex-1 truncate font-medium">{link.title}</span>
                              <ExternalLink className="h-3.5 w-3.5 shrink-0" aria-hidden="true" />
                            </a>
                            {isChief && (
                              <span className="whitespace-nowrap">
                                <IconButton icon={Pencil} label={`Edit ${link.title}`} onClick={() => setEditingLink(link)} />
                                <IconButton
                                  icon={Trash2}
                                  label={`Delete ${link.title}`}
                                  danger
                                  onClick={() => setDeleting({ kind: 'link', row: link })}
                                />
                              </span>
                            )}
                          </li>
                        ))}
                      </ul>
                    </section>
                  ))}
                </div>
              ) : (
                <EmptyState icon={Link2} title="No links yet">
                  {isChief ? 'Add the first one with the button above.' : 'Nothing collected yet.'}
                </EmptyState>
              )
            }
          </QueryState>
        </Card>
      )}

      {editing && <AnnouncementModal announcement={editing === 'new' ? null : editing} onClose={() => setEditing(null)} />}
      {editingLink && <ResourceModal resource={editingLink === 'new' ? null : editingLink} onClose={() => setEditingLink(null)} />}

      {deleting && (
        <ConfirmModal
          title={`Delete this ${deleting.kind === 'announcement' ? 'announcement' : 'link'}?`}
          confirmLabel="Delete"
          loading={deleting.kind === 'announcement' ? deleteAnnouncement.isPending : deleteResource.isPending}
          onConfirm={() =>
            (deleting.kind === 'announcement' ? deleteAnnouncement : deleteResource).mutate(deleting.row.id)
          }
          onClose={() => setDeleting(null)}
        >
          It disappears for everyone right away. This cannot be undone.
        </ConfirmModal>
      )}
    </>
  );
}

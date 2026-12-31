import { useState } from 'react';
import { useQuery } from '@tanstack/react-query';
import { CalendarCog, Plus, Trash2, UserPlus, X } from 'lucide-react';
import { api } from '../../api/client';
import { useDeleteConferenceSession, useFellows, useUpdateConferenceSession } from '../../api/hooks';
import { Button, ConfirmModal, IconButton, Input, Modal, PhiNotice, Select, Textarea } from '../ui';
import { useAuth } from '../../contexts/AuthContext';
import { formatDate } from '../../lib/dates';
import { useForm } from '../../lib/useForm';

const errText = 'mt-1 text-xs text-red-700 dark:text-red-400';

/**
 * Edit one session. The server says what this caller may change (`can_edit`);
 * every field below appears only when it is listed, and the payload sends only
 * those fields, so a trainee is never refused for sending too much.
 * Lists replace the whole list: send back what should stay.
 * `onManage` (chief): opens the cancel, move and push-back controls instead.
 */
export function SessionEditorModal({ session, onManage, onClose }) {
  const { isChief } = useAuth();
  const can = (field) => session.can_edit.includes(field);
  const form = useForm({
    title: session.title ?? '',
    note: session.note ?? '',
    date: session.date,
    start_time: (session.start_time ?? '').slice(0, 5),
    location: session.location ?? '',
  });
  const [linkError, setLinkError] = useState('');
  const [links, setLinks] = useState(session.links.map((l) => ({ ...l })));
  const [articleIds, setArticleIds] = useState(session.articles.map((a) => a.id));
  const [presenters, setPresenters] = useState(
    session.presenters.map((p) => ({ fellow_id: p.fellow_id, name: p.name })),
  );
  const [guestName, setGuestName] = useState('');
  const [confirmingDelete, setConfirmingDelete] = useState(false);

  const articles = useQuery({
    queryKey: ['articles', 'picker'],
    queryFn: () => api.articles.list({ limit: 200 }),
    select: (data) => data.articles,
  });
  const { data: people = [] } = useFellows();
  const update = useUpdateConferenceSession({ onSuccess: onClose });
  const remove = useDeleteConferenceSession({ onSuccess: onClose });
  const errors = update.error?.fields ?? {};

  const activePeople = people.filter((p) => p.active);
  const chosenIds = new Set(presenters.map((p) => p.fellow_id).filter(Boolean));
  const personOptions = activePeople
    .filter((p) => !chosenIds.has(p.id))
    .map((p) => ({ value: p.id, label: p.name }));
  const articleOptions = (articles.data ?? [])
    .filter((a) => !articleIds.includes(a.id))
    .map((a) => ({ value: a.id, label: a.title }));
  const chosenArticles = (articles.data ?? []).filter((a) => articleIds.includes(a.id));
  // Keep an article visible when it is not among the first 200.
  session.articles.forEach((a) => {
    if (articleIds.includes(a.id) && !chosenArticles.some((x) => x.id === a.id)) chosenArticles.push(a);
  });

  const submit = () => {
    const payload = { id: session.id };
    if (can('title')) payload.title = form.values.title.trim() || null;
    if (can('note')) payload.note = form.values.note.trim() || null;
    if (can('date')) payload.date = form.values.date;
    if (can('start_time')) payload.start_time = form.values.start_time || null;
    if (can('location')) payload.location = form.values.location.trim() || null;
    if (can('links')) {
      // A row left empty is no link; half a row would be lost without a word.
      const used = links.filter((l) => l.title.trim() || l.url.trim());
      if (used.some((l) => !l.url.trim())) {
        setLinkError('Give every link an address, or remove it.');
        return;
      }
      setLinkError('');
      payload.links = used.map((l) => {
        const url = /^[a-z][a-z0-9+.-]*:/i.test(l.url.trim()) ? l.url.trim() : `https://${l.url.trim()}`;
        return { title: l.title.trim() || 'Link', url };
      });
    }
    if (can('article_ids')) payload.article_ids = articleIds;
    if (can('presenters')) {
      // A name still in the field counts: people forget to press Add.
      const all = guestName.trim() ? [...presenters, { name: guestName.trim() }] : presenters;
      payload.presenters = all.map((p) => (p.fellow_id ? { fellow_id: p.fellow_id } : { name: p.name }));
    }
    update.mutate(payload);
  };

  const addGuest = () => {
    const name = guestName.trim();
    if (!name) return;
    setPresenters([...presenters, { name }]);
    setGuestName('');
  };

  return (
    <>
      <Modal
        title={`Edit session · ${formatDate(session.date, { weekday: 'long', month: 'long', day: 'numeric', year: 'numeric' })}`}
        description={session.series_name ?? undefined}
        onClose={onClose}
        onSubmit={submit}
        footer={
          <>
            {isChief && (
              <Button variant="danger" icon={Trash2} className="mr-auto" onClick={() => setConfirmingDelete(true)}>
                Delete
              </Button>
            )}
            <Button onClick={onClose}>Close</Button>
            <Button type="submit" variant="primary" loading={update.isPending}>
              Save changes
            </Button>
          </>
        }
      >
        <PhiNotice />
        {onManage && (
          <button
            type="button"
            onClick={() => onManage(session)}
            className="flex w-full items-center gap-2 rounded-md border border-line px-3 py-2 text-left text-sm font-medium
              text-accent transition-colors hover:bg-raised touch:min-h-10"
          >
            <CalendarCog className="h-4 w-4 shrink-0" aria-hidden="true" />
            {session.status === 'cancelled' ? 'Move or restore this session' : 'Cancel it, or move it and everyone after'}
          </button>
        )}

        {can('title') && (
          <Input label="Topic" error={errors.title} hint="Shown as the session's title" {...form.field('title')} />
        )}
        {can('date') && (
          <div className="grid gap-4 sm:grid-cols-2">
            <Input label="Date" type="date" required error={errors.date} {...form.field('date')} />
            {can('start_time') && (
              <Input
                label="Start time"
                type="time"
                hint="Empty means all day"
                error={errors.start_time}
                {...form.field('start_time')}
              />
            )}
          </div>
        )}
        {can('location') && <Input label="Location" error={errors.location} {...form.field('location')} />}

        {can('presenters') && (
          <div>
            <span className="mb-1 block text-sm font-medium">Presenters</span>
            <div className="mb-2 flex flex-wrap gap-1.5">
              {presenters.map((p, index) => (
                <span
                  key={`${p.fellow_id ?? p.name}-${index}`}
                  className="inline-flex items-center gap-1 rounded border border-line bg-raised px-2 py-1 text-xs"
                >
                  {p.name}
                  {!p.fellow_id && <span className="text-muted">(guest)</span>}
                  <IconButton
                    icon={X}
                    label={`Remove ${p.name}`}
                    className="h-5 w-5 touch:h-7 touch:w-7"
                    onClick={() => setPresenters(presenters.filter((_, i) => i !== index))}
                  />
                </span>
              ))}
              {!presenters.length && <span className="text-xs text-muted">Nobody yet</span>}
            </div>
            <div className="grid gap-2 sm:grid-cols-2">
              <Select
                placeholder="Add from people"
                aria-label="Add a presenter from the people list"
                value=""
                options={personOptions}
                onChange={(e) => {
                  const person = activePeople.find((p) => p.id === e.target.value);
                  if (person) setPresenters([...presenters, { fellow_id: person.id, name: person.name }]);
                }}
              />
              <div className="flex gap-2">
                <Input
                  placeholder="Guest or faculty name"
                  aria-label="Guest or faculty name"
                  value={guestName}
                  onChange={(e) => setGuestName(e.target.value)}
                  onKeyDown={(e) => {
                    if (e.key === 'Enter') {
                      e.preventDefault();
                      addGuest();
                    }
                  }}
                />
                <Button icon={UserPlus} onClick={addGuest} disabled={!guestName.trim()}>
                  Add
                </Button>
              </div>
            </div>
            {(errors.presenters || errors.name) && <p className={errText}>{errors.presenters || errors.name}</p>}
          </div>
        )}

        {can('links') && (
          <div>
            <span className="mb-1 block text-sm font-medium">Links</span>
            <div className="space-y-2">
              {links.map((link, index) => (
                <div key={index} className="flex items-start gap-2">
                  <Input
                    aria-label={`Link ${index + 1} title`}
                    placeholder="Title"
                    className="sm:w-1/3"
                    value={link.title}
                    onChange={(e) =>
                      setLinks(links.map((l, i) => (i === index ? { ...l, title: e.target.value } : l)))
                    }
                  />
                  <Input
                    aria-label={`Link ${index + 1} URL`}
                    placeholder="https://…"
                    value={link.url}
                    onChange={(e) =>
                      setLinks(links.map((l, i) => (i === index ? { ...l, url: e.target.value } : l)))
                    }
                  />
                  <IconButton
                    icon={X}
                    label={`Remove link ${index + 1}`}
                    className="touch:h-10"
                    onClick={() => setLinks(links.filter((_, i) => i !== index))}
                  />
                </div>
              ))}
            </div>
            <Button
              icon={Plus}
              size="sm"
              className="mt-2"
              disabled={links.length >= 20}
              onClick={() => setLinks([...links, { title: '', url: '' }])}
            >
              Add link
            </Button>
            {(linkError || errors.links || errors.url) && (
              <p className={errText}>{linkError || errors.links || errors.url}</p>
            )}
          </div>
        )}

        {can('article_ids') && (
          <div>
            <span className="mb-1 block text-sm font-medium">Library articles</span>
            <div className="mb-2 flex flex-wrap gap-1.5">
              {chosenArticles.map((a) => (
                <span
                  key={a.id}
                  className="inline-flex items-center gap-1 rounded border border-line bg-raised px-2 py-1 text-xs"
                >
                  {a.title}
                  <IconButton
                    icon={X}
                    label={`Remove ${a.title}`}
                    className="h-5 w-5 touch:h-7 touch:w-7"
                    onClick={() => setArticleIds(articleIds.filter((id) => id !== a.id))}
                  />
                </span>
              ))}
              {!chosenArticles.length && <span className="text-xs text-muted">None chosen</span>}
            </div>
            <Select
              placeholder={articles.isPending ? 'Loading articles' : 'Add an article'}
              aria-label="Add an article from the library"
              value=""
              options={articleOptions}
              onChange={(e) => e.target.value && setArticleIds([...articleIds, e.target.value])}
            />
            {errors.article_ids && <p className={errText}>{errors.article_ids}</p>}
          </div>
        )}
        {can('note') && <Textarea label="Note" error={errors.note} {...form.field('note')} />}
      </Modal>
      {confirmingDelete && (
        <ConfirmModal
          title="Delete this session?"
          confirmLabel="Delete"
          loading={remove.isPending}
          onConfirm={() => remove.mutate(session.id)}
          onClose={() => setConfirmingDelete(false)}
        >
          {formatDate(session.date)}. It is gone for good and the conference rule will not make
          that date again. Cancel it instead to keep it visible.
        </ConfirmModal>
      )}
    </>
  );
}
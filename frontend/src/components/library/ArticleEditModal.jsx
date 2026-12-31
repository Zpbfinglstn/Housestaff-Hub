import { useState } from 'react';
import { useMutation } from '@tanstack/react-query';
import { api } from '../../api/client';
import { Button, Checkbox, Input, Modal, PhiNotice, Select, Textarea } from '../ui';
import { useForm } from '../../lib/useForm';
import { LabelPicker } from './DraftEditor';
import { ARTICLE_STATUSES } from './shared';

const sameIds = (a, b) => a.length === b.length && a.every((id) => b.includes(id));

/** Edit a saved article: text, status, reading-list marks and labels. Both roles may. */
export function ArticleEditModal({ article, onClose }) {
  const currentLabels = article.labels.map((label) => label.id);
  const [labelIds, setLabelIds] = useState(currentLabels);
  // An uploaded PDF is a file on this server, not a link to type over.
  const uploaded = article.pdf_url?.startsWith('/api/files/');
  const initial = {
    title: article.title,
    abstract: article.abstract ?? '',
    doi: article.doi ?? '',
    status: article.status,
    is_recommended: article.is_recommended,
    is_required: article.is_required,
    ...(uploaded ? {} : { pdf_url: article.pdf_url ?? '' }),
  };
  const form = useForm(initial);
  const save = useMutation({
    mutationFn: (changes) => api.articles.update(article.id, changes),
    meta: { success: 'Article saved' },
    onSuccess: onClose,
  });
  const errors = save.error?.fields ?? {};

  const submit = () => {
    // Only what changed: a new title or abstract makes the server index the article again.
    const changes = Object.fromEntries(
      Object.entries(form.payload()).filter(([name, value]) => value !== (initial[name] === '' ? null : initial[name])),
    );
    if (!sameIds(labelIds, currentLabels)) changes.label_ids = labelIds;
    if (Object.keys(changes).length) save.mutate(changes);
    else onClose();
  };

  return (
    <Modal
      title="Edit article"
      size="lg"
      onClose={onClose}
      onSubmit={submit}
      footer={
        <>
          <Button onClick={onClose}>Cancel</Button>
          <Button type="submit" variant="primary" loading={save.isPending}>
            Save changes
          </Button>
        </>
      }
    >
      <PhiNotice />
      <Input label="Title" required error={errors.title} {...form.field('title')} />
      <Textarea label="Abstract" required rows={5} error={errors.abstract} {...form.field('abstract')} />
      <div className="grid gap-4 sm:grid-cols-2">
        <Input label="DOI" placeholder="10.xxxx/xxxxx" error={errors.doi} {...form.field('doi')} />
        <Select label="Status" options={ARTICLE_STATUSES} {...form.field('status')} />
        {!uploaded && (
          <Input label="Link" type="url" placeholder="https://..." error={errors.pdf_url} {...form.field('pdf_url')} />
        )}
      </div>
      <div className="grid gap-x-4 sm:grid-cols-2">
        <Checkbox label="Recommended" hint="Listed under Recommended." {...form.checkbox('is_recommended')} />
        <Checkbox label="Required" hint="Listed under Required." {...form.checkbox('is_required')} />
      </div>
      <LabelPicker selected={labelIds} onChange={setLabelIds} />
    </Modal>
  );
}

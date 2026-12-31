import { FolderOpen } from 'lucide-react';
import { useSettings, useStorage, useUpdateSetting } from '../../api/hooks';
import { formatSize } from '../../lib/files';
import { wordForms } from '../../lib/words';
import { Button, Card, Checkbox, QueryState } from '../ui';

const KEY = 'trainee_document_uploads';

/**
 * Whether trainees may upload to Documents, and what limits them. The numbers are
 * those of api/crud/documents.py and of `fellow_uploads` in access_policy.py.
 */
export function TraineeUploadsCard() {
  const settings = useSettings();
  const { data: storage } = useStorage();
  const update = useUpdateSetting();
  const { one, many, Many } = wordForms();
  return (
    <Card
      title="Documents"
      icon={FolderOpen}
      actions={
        <Button size="sm" variant="ghost" to="/documents" className="-mr-2">
          Open
        </Button>
      }
    >
      <QueryState query={settings}>
        {(rows) => (
          <div className="max-w-2xl space-y-3">
            <Checkbox
              label={`Let ${many} upload documents`}
              hint="They can add files to the folders that exist. Only you can make folders, and rename, move or delete."
              checked={update.isPending ? update.variables.value : rows.find((s) => s.key === KEY)?.value === 'true'}
              disabled={update.isPending}
              onChange={(e) => update.mutate({ key: KEY, value: e.target.checked })}
            />
            <ul className="list-disc space-y-1.5 pl-5 text-xs text-muted">
              <li>
                {Many} confirm, as you do, that a file has no protected patient information. When the check finds some
                anyway, only you can decide: the file waits on the Documents page, hidden from all {many}, and is deleted
                after 14 days without a decision.
              </li>
              <li>
                All {many} together can use half of the total storage
                {storage &&
                  `: ${formatSize(storage.trainee_max_bytes)}, of which ${formatSize(storage.trainee_bytes)} are in use`}
                . They can have 5,000 files, and 20 waiting for your decision.
              </li>
              <li>
                In 10 minutes, a person with their own login can upload 30 files. Behind the shared login that counts for
                each network address.
              </li>
              <li>
                You see the name of whoever uploaded a file with their own login. With the shared login you only see that
                a {one} did. Files are not checked for viruses.
              </li>
            </ul>
          </div>
        )}
      </QueryState>
    </Card>
  );
}

import { useSearchParams } from 'react-router-dom';
import { BookOpen } from 'lucide-react';
import { PageHeader, Tabs } from '../components/ui';
import ArticlesTab from '../components/library/ArticlesTab';
import ReadingListTab from '../components/library/ReadingListTab';
import AddTab from '../components/library/AddTab';
import LabelsTab from '../components/library/LabelsTab';

const TABS = [
  { value: 'articles', label: 'Articles' },
  { value: 'reading', label: 'Reading list' },
  { value: 'add', label: 'Add' },
  { value: 'labels', label: 'Labels' },
];

/** The Library: one page, four tabs, the tab kept in the URL (?tab=). */
export default function LibraryPage() {
  const [params, setParams] = useSearchParams();
  const tab = TABS.some((t) => t.value === params.get('tab')) ? params.get('tab') : 'articles';

  return (
    <div className="animate-slide-up">
      <PageHeader
        title="Library"
        description="Journal club articles: browse, search, add and label."
        actions={
          <span className="inline-flex items-center gap-1.5 rounded-md bg-raised px-2.5 py-1 text-xs text-muted">
            <BookOpen className="h-3.5 w-3.5" aria-hidden="true" />
            No patient information
          </span>
        }
      />
      <Tabs
        label="Library sections"
        value={tab}
        onChange={(value) => setParams(value === 'articles' ? {} : { tab: value })}
        items={TABS}
      />
      <div className="mt-4">
        {tab === 'articles' && <ArticlesTab />}
        {tab === 'reading' && <ReadingListTab />}
        {tab === 'add' && <AddTab />}
        {tab === 'labels' && <LabelsTab />}
      </div>
    </div>
  );
}
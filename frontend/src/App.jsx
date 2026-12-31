import { Link, Navigate, Outlet, Route, Routes, useLocation } from 'react-router-dom';
import { Compass, Lock } from 'lucide-react';
import ArticleDetail from './components/ArticleDetail';
import ProjectsView from './components/projects/ProjectsView';
import RotationScheduleView from './components/RotationScheduleView';
import SettingsPage from './components/SettingsPage';
import AppShell from './components/shell/AppShell';
import { EmptyState, Loading } from './components/ui';
import { useAuth } from './contexts/AuthContext';
import { ViewerProvider } from './contexts/ViewerContext';
import AnnouncementsPage from './pages/AnnouncementsPage';
import CallPage from './pages/CallPage';
import ChangeLogPage from './pages/ChangeLogPage';
import ConferenceSeriesPage from './pages/ConferenceSeriesPage';
import ConferencesPage from './pages/ConferencesPage';
import DocumentsPage from './pages/DocumentsPage';
import EquityPage from './pages/EquityPage';
import HomePage from './pages/HomePage';
import LibraryPage from './pages/LibraryPage';
import PaybacksPage from './pages/PaybacksPage';
import PeoplePage from './pages/PeoplePage';
import RequestsPage from './pages/RequestsPage';
import SignedOut from './pages/SignedOut';

/** Hides chief pages from fellows; the server refuses the requests anyway. */
function ChiefOnly() {
  const { isChief } = useAuth();
  if (isChief) return <Outlet />;
  return (
    <EmptyState icon={Lock} title="Only the chief can open this page">
      Sign out and use the chief password if that is you.
    </EmptyState>
  );
}

const homeLink = (
  <Link to="/" className="text-sm font-medium text-accent hover:underline">
    Go to Home
  </Link>
);

export default function App() {
  const { isAuthenticated, loading } = useAuth();
  const { pathname } = useLocation();

  if (loading) return <Loading />;
  // An invite link works signed in too: most people have the shared login open already.
  if (!isAuthenticated || pathname === '/join') return <SignedOut />;

  return (
    <ViewerProvider>
      <Routes>
        <Route element={<AppShell />}>
          <Route path="/" element={<HomePage />} />

          <Route path="/call" element={<CallPage />} />
          <Route path="/equity" element={<EquityPage />} />
          <Route path="/rotations" element={<RotationScheduleView />} />
          <Route path="/requests" element={<RequestsPage />} />
          <Route path="/paybacks" element={<PaybacksPage />} />

          <Route path="/conferences" element={<ConferencesPage />} />
          <Route path="/conferences/:seriesId" element={<ConferenceSeriesPage />} />
          <Route path="/calendar" element={<Navigate to="/conferences" replace />} />

          <Route path="/library" element={<LibraryPage />} />
          {/* The old Library pages live on as tabs of /library now. */}
          <Route path="/articles" element={<Navigate to="/library?tab=articles" replace />} />
          <Route path="/articles/:id" element={<ArticleDetail />} />
          <Route path="/repository" element={<Navigate to="/library?tab=articles" replace />} />
          <Route path="/search" element={<Navigate to="/library?tab=articles" replace />} />
          <Route path="/pool" element={<Navigate to="/library?tab=reading" replace />} />
          <Route path="/upload" element={<Navigate to="/library?tab=add" replace />} />
          <Route path="/labels" element={<Navigate to="/library?tab=labels" replace />} />

          <Route path="/documents" element={<DocumentsPage />} />
          <Route path="/projects" element={<ProjectsView />} />
          <Route path="/announcements" element={<AnnouncementsPage />} />

          <Route element={<ChiefOnly />}>
            <Route path="/people" element={<PeoplePage />} />
            <Route path="/change-log" element={<ChangeLogPage />} />
            <Route path="/settings" element={<SettingsPage />} />
          </Route>

          <Route path="/fellows" element={<Navigate to="/people" replace />} />
          <Route path="*" element={<EmptyState icon={Compass} title="Page not found" action={homeLink} />} />
        </Route>
      </Routes>
    </ViewerProvider>
  );
}

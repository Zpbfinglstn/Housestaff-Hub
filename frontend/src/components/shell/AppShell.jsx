import { useEffect, useState } from 'react';
import { Outlet, useLocation } from 'react-router-dom';
import { Menu } from 'lucide-react';
import { useAuth } from '../../contexts/AuthContext';
import { IconButton } from '../ui';
import { useDialog } from '../ui/useDialog';
import { DemoBanner } from './Demo';
import { Logo } from './Logo';
import { Sidebar } from './Sidebar';
import { activeItem } from './nav';

function MobileDrawer({ onClose }) {
  const ref = useDialog(onClose);
  return (
    <div
      className="fixed inset-0 z-40 animate-fade-in bg-black/50 lg:hidden"
      onMouseDown={(e) => e.target === e.currentTarget && onClose()}
    >
      <div
        ref={ref}
        role="dialog"
        aria-modal="true"
        aria-label="Menu"
        tabIndex={-1}
        data-autofocus
        className="h-full w-72 max-w-[85vw] border-r border-line shadow-overlay outline-none"
      >
        <Sidebar onClose={onClose} />
      </div>
    </div>
  );
}

/** Sidebar plus page area; the current route renders in <Outlet />. */
export default function AppShell() {
  const { programName } = useAuth();
  const { pathname } = useLocation();
  const [menuOpen, setMenuOpen] = useState(false);
  const title = activeItem(pathname)?.label;
  // The project board scrolls inside itself and uses the full width.
  const isBoard = pathname === '/projects';

  useEffect(() => {
    document.title = title ? `${title} · ${programName}` : programName;
    window.scrollTo(0, 0);
  }, [title, programName, pathname]);

  return (
    <div className={`lg:flex ${isBoard ? 'flex h-dvh flex-col lg:flex-row' : 'min-h-dvh'}`}>
      <a
        href="#main"
        className="sr-only z-50 rounded-md bg-primary-600 px-4 py-2 text-sm font-medium text-white focus:not-sr-only focus:fixed focus:left-4 focus:top-4"
      >
        Skip to content
      </a>

      <aside className="sticky top-0 hidden h-dvh w-60 shrink-0 border-r border-line lg:block">
        <Sidebar />
      </aside>

      <header className="sticky top-0 z-30 flex h-14 shrink-0 items-center gap-2.5 border-b border-line bg-surface px-3 lg:hidden">
        <IconButton icon={Menu} label="Open menu" aria-expanded={menuOpen} onClick={() => setMenuOpen(true)} />
        <Logo className="h-6 w-6" />
        <span className="truncate text-sm font-semibold">{programName}</span>
      </header>
      {menuOpen && <MobileDrawer onClose={() => setMenuOpen(false)} />}

      <div className={`flex min-w-0 flex-1 flex-col ${isBoard ? 'min-h-0' : ''}`}>
        <DemoBanner />
        <main
          id="main"
          tabIndex={-1}
          className={`min-w-0 flex-1 outline-none ${isBoard ? 'min-h-0' : 'mx-auto w-full max-w-7xl px-4 py-5 sm:px-6 lg:px-8 lg:py-7'}`}
        >
          <Outlet />
        </main>
      </div>
    </div>
  );
}

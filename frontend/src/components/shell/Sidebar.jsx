import { useState } from 'react';
import { Link, useLocation } from 'react-router-dom';
import { KeyRound, LogOut, Moon, Sun, X } from 'lucide-react';
import { useConferenceSeries, useDashboard } from '../../api/hooks';
import { useAuth } from '../../contexts/AuthContext';
import { useTheme } from '../../contexts/ThemeContext';
import { useViewer } from '../../contexts/ViewerContext';
import { Badge, IconButton, Select } from '../ui';
import ChangePasswordModal from '../ChangePasswordModal';
import { wordForms } from '../../lib/words';
import { DemoButton } from './Demo';
import { Logo } from './Logo';
import { NAV, isActive } from './nav';

function NavItem({ item, count, onNavigate }) {
  const { pathname } = useLocation();
  const active = isActive(item, pathname);
  return (
    <Link
      to={item.to}
      onClick={onNavigate}
      aria-current={active ? 'page' : undefined}
      className={`flex h-8 items-center gap-2.5 rounded-md px-2.5 text-sm font-medium transition-colors touch:h-10 ${
        active ? 'bg-accent-soft text-accent' : 'text-muted hover:bg-raised hover:text-ink'
      }`}
    >
      {item.color ? (
        <span
          aria-hidden="true"
          className="ml-0.5 h-2.5 w-2.5 shrink-0 rounded-full"
          style={{ backgroundColor: item.color }}
        />
      ) : (
        <item.icon className="h-4 w-4 shrink-0" aria-hidden="true" />
      )}
      <span className="flex-1 truncate">{item.label}</span>
      {count > 0 && (
        <Badge tone="warning">
          {count}
          <span className="sr-only"> pending</span>
        </Badge>
      )}
    </Link>
  );
}

export function ViewerPicker({ label = 'Viewing as' }) {
  const { fellows, viewerId, setViewerId } = useViewer();
  return (
    <Select
      label={label}
      placeholder="Choose a name"
      value={viewerId ?? ''}
      onChange={(e) => setViewerId(e.target.value)}
      options={fellows.map((f) => ({ value: f.id, label: f.name }))}
    />
  );
}

/** Content of the desktop sidebar and of the mobile drawer (which passes `onClose`). */
export function Sidebar({ onClose }) {
  const { isChief, programName, personName, version, logout } = useAuth();
  const { dark, toggle } = useTheme();
  const { viewerId, locked } = useViewer();
  const { data: dashboard } = useDashboard(viewerId);
  // Active series only; while this loads (or fails) the group shows just Calendar.
  const { data: series } = useConferenceSeries();
  const [changingPassword, setChangingPassword] = useState(false);
  // What waits for the chief's decision, by page.
  const pending =
    isChief && dashboard
      ? { '/requests': dashboard.pending_time_off + dashboard.pending_swaps, '/documents': dashboard.pending_documents }
      : {};

  return (
    <div className="flex h-full flex-col bg-surface">
      <div className="flex h-14 shrink-0 items-center gap-2.5 px-4">
        <Logo className="h-7 w-7" />
        <span className="min-w-0 flex-1 truncate font-semibold tracking-tight" title={programName}>
          {programName}
        </span>
        {onClose && <IconButton icon={X} label="Close menu" onClick={onClose} />}
      </div>

      <nav aria-label="Main" className="min-h-0 flex-1 overflow-y-auto px-2.5 pb-4 [scrollbar-width:thin]">
        {NAV.filter((group) => isChief || !group.chiefOnly).map((group) => (
          <div key={group.title ?? 'home'} className="mt-3 first:mt-1">
            {group.title && <h2 className="mb-1 px-2.5 text-xs font-medium text-muted">{group.title}</h2>}
            <div className="space-y-0.5">
              {group.items.map((item) => (
                <NavItem
                  key={item.to}
                  item={item}
                  count={pending[item.to] ?? 0}
                  onNavigate={onClose}
                />
              ))}
              {group.series &&
                (series ?? []).map((s) => (
                  <NavItem
                    key={s.id}
                    item={{ to: `/conferences/${s.id}`, label: s.name, color: s.color }}
                    onNavigate={onClose}
                  />
                ))}
            </div>
          </div>
        ))}
      </nav>

      <div className="shrink-0 space-y-2 border-t border-line px-4 py-3">
        <DemoButton />
        {/* An own login knows who it is: no picker, just the name. */}
        {locked ? (
          <p className="truncate text-sm font-medium" title={personName ?? ''}>
            {personName}
          </p>
        ) : (
          <ViewerPicker />
        )}
        <div className="flex items-center gap-1">
          <span className="flex min-w-0 flex-1 items-center gap-2 text-xs text-muted">
            Signed in as
            <Badge tone={isChief ? 'accent' : 'neutral'}>{isChief ? 'Chief' : wordForms().One}</Badge>
          </span>
          {personName && (
            <IconButton icon={KeyRound} label="Change your password" onClick={() => setChangingPassword(true)} />
          )}
          <IconButton
            icon={dark ? Sun : Moon}
            label={dark ? 'Switch to light theme' : 'Switch to dark theme'}
            onClick={toggle}
          />
          <IconButton icon={LogOut} label="Sign out" onClick={logout} />
        </div>
        <p className="text-xs text-muted">Housestaff Hub {version}</p>
      </div>
      {changingPassword && <ChangePasswordModal onClose={() => setChangingPassword(false)} />}
    </div>
  );
}
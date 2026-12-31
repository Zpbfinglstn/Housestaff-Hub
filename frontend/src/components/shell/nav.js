import {
  BookOpen,
  CalendarClock,
  CalendarDays,
  FlaskConical,
  FolderOpen,
  Handshake,
  House,
  Inbox,
  Megaphone,
  Repeat,
  Scale,
  ScrollText,
  Settings,
  Users,
} from 'lucide-react';

/** `also`: older pages that belong to the item and highlight it. */
export const NAV = [
  { items: [{ to: '/', label: 'Home', icon: House }] },
  {
    title: 'Schedule',
    items: [
      { to: '/call', label: 'Call & Weekends', icon: CalendarClock },
      { to: '/equity', label: 'Equity', icon: Scale },
      { to: '/rotations', label: 'Rotations', icon: Repeat },
      { to: '/requests', label: 'Requests', icon: Inbox },
      { to: '/paybacks', label: 'Paybacks', icon: Handshake },
    ],
  },
  {
    title: 'Conferences',
    /** `series`: the Sidebar appends one entry per active conference series. */
    series: true,
    items: [{ to: '/conferences', label: 'Calendar', icon: CalendarDays, exact: true }],
  },
  {
    title: 'Education',
    items: [
      {
        to: '/library',
        label: 'Library',
        icon: BookOpen,
        also: ['/articles', '/repository', '/search', '/pool', '/upload', '/labels'],
      },
      { to: '/documents', label: 'Documents', icon: FolderOpen },
      { to: '/announcements', label: 'Announcements & Links', icon: Megaphone },
    ],
  },
  { title: 'Research', items: [{ to: '/projects', label: 'Projects', icon: FlaskConical }] },
  {
    title: 'Admin',
    chiefOnly: true,
    items: [
      { to: '/people', label: 'People', icon: Users },
      { to: '/change-log', label: 'Change log', icon: ScrollText },
      { to: '/settings', label: 'Settings', icon: Settings },
    ],
  },
];

const under = (pathname, base) => pathname === base || (base !== '/' && pathname.startsWith(`${base}/`));

export const isActive = (item, pathname) =>
  [item.to, ...(item.also ?? [])].some((base) => (item.exact ? pathname === base : under(pathname, base)));

export const activeItem = (pathname) => NAV.flatMap((group) => group.items).find((item) => isActive(item, pathname));

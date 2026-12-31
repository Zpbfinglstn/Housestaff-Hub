import { createContext, useContext, useState } from 'react';
import { useFellows } from '../api/hooks';
import { useAuth } from './AuthContext';
import { readSetting, saveSetting } from '../lib/storage';

const ViewerContext = createContext(null);
const STORAGE_KEY = 'viewing-as';

/**
 * Behind a shared password everyone picks their own name once per browser
 * ("Viewing as"). It personalises Home and prefills requests; it is a
 * convenience, not a login.
 *
 * With an own login the server already knows who it is (`person_id`): that
 * person is the viewer, the picker is hidden, and the person may be faculty,
 * so they are not necessarily among the trainees in `fellows`.
 */
export function ViewerProvider({ children }) {
  const { personId, personName, isDemo } = useAuth();
  const { data: people = [] } = useFellows();
  // Entering or leaving the demo reloads the page, so this never changes while it is open.
  const storageKey = isDemo ? `${STORAGE_KEY}-demo` : STORAGE_KEY;
  const [storedId, setStoredId] = useState(() => readSetting(storageKey));

  const fellows = people.filter((p) => p.role === 'fellow' && p.active);
  // An own login wins over whatever this browser remembered.
  const own = personId ? { id: personId, name: personName ?? '' } : null;
  // Forgotten once someone leaves. The demo starts with somebody, so that Home shows their shifts.
  const picked = fellows.find((f) => f.id === storedId) ?? (isDemo && fellows[0]) ?? null;
  const viewer = own ?? picked;

  const setViewerId = (id) => {
    setStoredId(id || null);
    saveSetting(storageKey, id || null);
  };

  return (
    <ViewerContext.Provider
      value={{ viewer, viewerId: viewer?.id ?? null, setViewerId, fellows, locked: Boolean(own) }}
    >
      {children}
    </ViewerContext.Provider>
  );
}

/**
 * viewer / viewerId: the person behind this browser — the own-login person,
 * the fellow chosen in the sidebar, or null. `locked`: an own login, no picker.
 * fellows: active trainees, e.g. options={fellows.map((f) => ({ value: f.id, label: f.name }))}
 */
export function useViewer() {
  return useContext(ViewerContext);
}
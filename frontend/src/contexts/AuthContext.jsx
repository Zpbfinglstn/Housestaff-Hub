import { createContext, useCallback, useContext, useEffect, useRef, useState } from 'react';
import { useQueryClient } from '@tanstack/react-query';
import { api, onSignedOut, setShownData } from '../api/client';
import { toast } from '../components/ui/toast';
import { setTimeZone, setAcademicStartMonth } from '../lib/dates';
import { setTraineeWord } from '../lib/words';

const AuthContext = createContext(null);

export function AuthProvider({ children }) {
  const queryClient = useQueryClient();
  // { role, program_name, fellow_options, time_zone, academic_year_start_month,
  //   trainee_word, person_id, person_name, demo, demo_available, version } while signed in
  const [session, setSession] = useState(null);
  const [loading, setLoading] = useState(true);
  const signedIn = useRef(false);

  // The time zone and the academic year must be known before any page asks
  // what day it is or which year it counts by.
  const startSession = useCallback((data) => {
    setTimeZone(data.time_zone);
    setAcademicStartMonth(data.academic_year_start_month);
    setTraineeWord(data.trainee_word);
    setShownData(data.demo);
    signedIn.current = true;
    setSession(data);
  }, []);

  // Re-reads names and settings shown around the app (also restores the session on mount).
  const refreshSession = useCallback(async () => {
    try {
      const data = await api.auth.verify();
      if (data) startSession(data);
    } catch {
      // Network trouble: keep what we have
    }
  }, [startSession]);

  useEffect(() => {
    refreshSession().finally(() => setLoading(false));
  }, [refreshSession]);

  // App shows the login page whenever there is no session, whatever the URL,
  // so signing in again returns to the same page.
  const endSession = useCallback(() => {
    signedIn.current = false;
    setSession(null);
    queryClient.clear(); // the next person may have another role
  }, [queryClient]);

  // A page has several requests under way, and each learns on its own that the
  // session is over. Only the first may act: a second clear() would take away
  // what the sign-in page has just asked for, and it would load forever.
  useEffect(() => {
    onSignedOut(() => {
      if (!signedIn.current) return;
      endSession();
      toast.error('Your session has ended. Sign in again.');
    });
  }, [endSession]);

  // `data` is { password } for a shared login, { name, password } for an own one.
  const login = useCallback(async (data) => {
    startSession(await api.auth.login(data));
  }, [startSession]);

  // Exchanging a one-time code signs the person in and replaces whoever was here.
  const acceptInvite = useCallback(async (data) => {
    const session = await api.auth.inviteAccept(data);
    queryClient.clear(); // what the person before could see or change
    startSession(session);
  }, [queryClient, startSession]);

  // Their own password; their other devices are signed out, this one stays.
  const changeOwnPassword = useCallback(async (data) => {
    startSession(await api.auth.changeOwnPassword(data));
  }, [startSession]);

  const setup = useCallback(async (data) => {
    startSession(await api.auth.setup(data));
  }, [startSession]);

  const logout = useCallback(async () => {
    try {
      await api.auth.logout();
      endSession();
    } catch (error) {
      toast.error(error.message); // still signed in: the cookie was not cleared
    }
  }, [endSession]);

  const value = {
    isAuthenticated: session !== null,
    isChief: session?.role === 'chief',
    programName: session?.program_name || 'Housestaff Hub',
    fellowOptions: session?.fellow_options || [],
    personId: session?.person_id ?? null,
    personName: session?.person_name ?? null,
    isDemo: Boolean(session?.demo),
    demoAvailable: Boolean(session?.demo_available),
    version: session?.version ?? null,
    loading,
    login,
    acceptInvite,
    changeOwnPassword,
    setup,
    logout,
    refreshSession,
  };

  return <AuthContext.Provider value={value}>{children}</AuthContext.Provider>;
}

/** { isChief, programName, personId, login, logout, refreshSession, ... } */
export function useAuth() {
  return useContext(AuthContext);
}
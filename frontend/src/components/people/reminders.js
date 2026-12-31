import { toast } from '../ui';

/**
 * The contract's two reminders for somebody leaving the program — made inactive
 * or their own login removed. The shared passwords keep working for whoever
 * still knows them, so the chief is pointed at Settings.
 */
export function leavingReminders(account) {
  // The chief role belongs to the login, not to the entry on the people list.
  toast.success(
    account?.role === 'chief'
      ? 'They may still know the shared passwords, also the chief one. Change them in Settings, under Passwords.'
      : 'They may still know the shared password. Change it in Settings, under Passwords.',
  );
}
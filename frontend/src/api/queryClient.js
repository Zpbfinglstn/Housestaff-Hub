import { MutationCache, QueryCache, QueryClient } from '@tanstack/react-query';
import { toast } from '../components/ui/toast';

export const queryClient = new QueryClient({
  queryCache: new QueryCache({
    onError: (error, query) => {
      if (error.status === 401 || error.status === 404) return; // login screen / the page says so
      // Hooks from api/hooks.js show a failed first load on the page itself.
      if (query.meta?.inlineError && query.state.data === undefined) return;
      toast.error(error.message);
    },
  }),
  mutationCache: new MutationCache({
    onSuccess: (data, variables, _context, mutation) => {
      const { success, readOnly, deletesPage } = mutation.meta ?? {};
      const message = typeof success === 'function' ? success(data) : success;
      if (message) toast.success(message);
      // Every write refreshes whatever is on screen; pages never invalidate by hand.
      // `deletesPage`: the page on screen shows the record that was just deleted
      // (its id is the variable). Asking for it once more would only give a 404.
      const gone = deletesPage ? variables : null;
      if (!readOnly) {
        queryClient.invalidateQueries({ predicate: (query) => !gone || !JSON.stringify(query.queryKey).includes(gone) });
      }
    },
    // Show the server's reason (e.g. "Only a chief can do this") for any
    // write whose component does not display errors itself.
    onError: (error, _variables, _context, mutation) => {
      if (error.status !== 401 && !mutation.options.onError) toast.error(error.message);
    },
  }),
  defaultOptions: {
    queries: {
      staleTime: 60_000,
      // Repeating a request the server refused changes nothing.
      retry: (count, error) => count < 2 && !(error.status >= 400 && error.status < 500),
    },
  },
});

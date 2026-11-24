import { useEffect, useState } from "react";

export type Loaded<T> = { data: T | undefined; error: unknown; loading: boolean };

/**
 * Load once per `key`: `{ data, error, loading }`. A newer key's answer wins; an older one that
 * lands late is dropped. The loader is the screen's typed API function (`src/api/`).
 */
export function useLoad<T>(load: () => Promise<T>, key: string): Loaded<T> {
  const [state, setState] = useState<Loaded<T> & { key: string | null }>({ data: undefined, error: undefined, loading: true, key: null });
  useEffect(() => {
    let live = true;
    load().then(
      (data) => live && setState({ data, error: undefined, loading: false, key }),
      (error: unknown) => live && setState({ data: undefined, error, loading: false, key }),
    );
    return () => {
      live = false;
    };
    // `load` is a fresh closure every render; `key` says when it asks for something else.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [key]);
  return state.key === key ? state : { data: undefined, error: undefined, loading: true };
}

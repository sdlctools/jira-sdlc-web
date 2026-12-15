import { useEffect, useState } from "react";

/** The time now (ms), read again every `every` ms: for what changes with the clock alone (a countdown, "quiet for"). */
export function useNow(every: number) {
  const [now, setNow] = useState(() => Date.now());
  useEffect(() => {
    const timer = setInterval(() => setNow(Date.now()), every);
    return () => clearInterval(timer);
  }, [every]);
  return now;
}

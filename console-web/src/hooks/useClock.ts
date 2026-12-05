import { useEffect, useState } from 'react';

export function useClock(): string {
  const [timeStr, setTimeStr] = useState<string>(() => formatClock(new Date()));

  useEffect(() => {
    const id = window.setInterval(() => {
      setTimeStr(formatClock(new Date()));
    }, 1000);
    return () => window.clearInterval(id);
  }, []);

  return timeStr;
}

function formatClock(d: Date): string {
  const pad = (n: number) => String(n).padStart(2, '0');
  return `${pad(d.getHours())}:${pad(d.getMinutes())}:${pad(d.getSeconds())}`;
}

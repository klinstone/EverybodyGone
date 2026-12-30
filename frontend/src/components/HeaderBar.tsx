import type { ReactNode } from 'react';
import { BookOpen, Wifi, WifiOff } from 'lucide-react';

interface HeaderBarProps {
  title?: string;
  roomCode?: string | null;
  connected?: boolean;
  showConnection?: boolean;
  rightSlot?: ReactNode;
}

export function HeaderBar({
  title = 'ПУСТОЙ МИР',
  roomCode,
  connected = false,
  showConnection = false,
  rightSlot,
}: HeaderBarProps) {
  return (
    <header className="sticky top-0 z-30 border-b border-edge bg-void/90 backdrop-blur">
      <div className="mx-auto flex max-w-7xl items-center justify-between gap-3 px-4 py-3">
        <div className="flex items-center gap-3 min-w-0">
          <a
            href="/"
            className="flex items-center gap-2 font-semibold tracking-wider text-slate-100 hover:text-amberlamp transition shrink-0"
          >
            <span className="h-2.5 w-2.5 rounded-full bg-amberlamp shadow-[0_0_12px_rgba(229,154,56,0.7)]" />
            <span className="truncate text-sm sm:text-base">{title}</span>
          </a>
          {roomCode && (
            <span className="badge border-amberlamp/40 bg-amberlamp/10 font-mono text-amber-200 tracking-widest">
              {roomCode}
            </span>
          )}
          {showConnection && (
            <span
              className={`badge ${
                connected
                  ? 'border-signal/40 bg-signal/10 text-emerald-200'
                  : 'border-rose-500/40 bg-rose-500/10 text-rose-200'
              }`}
              title={connected ? 'Соединение активно' : 'Переподключение...'}
            >
              {connected ? <Wifi className="h-3.5 w-3.5" /> : <WifiOff className="h-3.5 w-3.5" />}
              <span className="hidden sm:inline">{connected ? 'Онлайн' : 'Офлайн'}</span>
            </span>
          )}
        </div>

        <div className="flex items-center gap-2 shrink-0">
          {rightSlot}
          <a
            href="/info"
            target="_blank"
            rel="noreferrer"
            className="inline-flex items-center gap-1.5 rounded-xl border border-edge bg-panel px-3 py-1.5 text-xs font-medium text-mist hover:text-slate-100 hover:border-slate-500 transition"
          >
            <BookOpen className="h-3.5 w-3.5" />
            <span className="hidden sm:inline">Справка</span>
          </a>
        </div>
      </div>
    </header>
  );
}

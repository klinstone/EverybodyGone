import { Monitor, Smartphone } from 'lucide-react';
import { HeaderBar } from './components/HeaderBar';
import { HostPage } from './pages/HostPage';
import { PlayPage } from './pages/PlayPage';

function LandingPage() {
  return (
    <div className="min-h-screen bg-void flex flex-col">
      <HeaderBar />
      <main className="mx-auto flex-1 max-w-4xl px-4 py-14 flex flex-col justify-center space-y-10">
        <div className="space-y-4">
          <h1 className="text-4xl sm:text-6xl font-extrabold tracking-tight text-slate-50">
            Пустой мир
          </h1>
          <p className="text-lg text-mist max-w-2xl leading-relaxed">
            В один миг исчезли все люди на Земле, кроме вашей компании. Откройте общий экран и
            подключитесь со смартфонов.
          </p>
        </div>

        <div className="grid grid-cols-1 sm:grid-cols-2 gap-4">
          <a
            href="/host"
            className="card p-6 hover:border-amberlamp/60 transition group space-y-2"
          >
            <Monitor className="h-7 w-7 text-amberlamp" />
            <div className="text-xl font-bold text-slate-50 group-hover:text-amber-200 transition">
              Общий экран (/host)
            </div>
            <p className="text-sm text-mist">
              Создание комнаты, QR-код для стола, состояние города, публичные броски d100 и итоги
              ходов.
            </p>
          </a>

          <a
            href="/play"
            className="card p-6 hover:border-signal/60 transition group space-y-2"
          >
            <Smartphone className="h-7 w-7 text-signal" />
            <div className="text-xl font-bold text-slate-50 group-hover:text-emerald-200 transition">
              Смартфон игрока (/play)
            </div>
            <p className="text-sm text-mist">
              Анкета, отряды, секретные действия и броски, итоги хода и карточка персонажа.
            </p>
          </a>
        </div>
      </main>
    </div>
  );
}

export function App() {
  const path = window.location.pathname.replace(/\/+$/, '') || '/';
  if (path === '/host') return <HostPage />;
  if (path === '/play') return <PlayPage />;
  return <LandingPage />;
}

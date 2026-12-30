import { BookOpen, Monitor, Smartphone, Wrench } from 'lucide-react';
import { HeaderBar } from './components/HeaderBar';
import { AdminPage } from './pages/AdminPage';
import { HostPage } from './pages/HostPage';
import { InfoPage } from './pages/InfoPage';
import { PlayPage } from './pages/PlayPage';

function LandingPage() {
  return (
    <div className="min-h-screen bg-void flex flex-col">
      <HeaderBar />
      <main className="mx-auto flex-1 max-w-4xl px-4 py-14 flex flex-col justify-center space-y-10">
        <div className="space-y-4">
          <div className="badge border-amberlamp/40 bg-amberlamp/10 text-amber-200">
            Выживание для компании 1–10 человек
          </div>
          <h1 className="text-4xl sm:text-6xl font-extrabold tracking-tight text-slate-50">
            Пустой мир
          </h1>
          <p className="text-lg text-mist max-w-2xl leading-relaxed">
            В один миг исчезли все люди на Земле, кроме вашей компании. Откройте общий экран на ТВ
            и подключитесь со смартфонов.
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
              Анкета, отряды, секретные действия и броски, карточка персонажа и режим собаки.
            </p>
          </a>

          <a
            href="/info"
            className="card p-5 hover:border-slate-500 transition flex items-start gap-3"
          >
            <BookOpen className="h-5 w-5 text-mist mt-0.5 shrink-0" />
            <div>
              <div className="font-semibold text-slate-100">Справка (/info)</div>
              <div className="text-xs text-mist mt-0.5">
                Канон мира, шкала d100, собака, прокачка и 6 систем инфраструктуры.
              </div>
            </div>
          </a>

          <a
            href="/admin123"
            className="card p-5 hover:border-slate-500 transition flex items-start gap-3"
          >
            <Wrench className="h-5 w-5 text-mist mt-0.5 shrink-0" />
            <div>
              <div className="font-semibold text-slate-100">Отладка и соло-тест (/admin123)</div>
              <div className="text-xs text-mist mt-0.5">
                Сырой GameState, логи turns и боты для проверки сценариев.
              </div>
            </div>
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
  if (path === '/info') return <InfoPage />;
  if (path === '/admin123') return <AdminPage />;
  return <LandingPage />;
}

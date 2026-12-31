import { useCallback, useEffect, useMemo, useState, type FormEvent } from 'react';
import {
  AlertTriangle,
  Car,
  CheckCircle2,
  Clock,
  Eye,
  Flame,
  Loader2,
  MapPin,
  Play,
  RefreshCw,
  RotateCcw,
  ScrollText,
  ShieldAlert,
  Sparkles,
  Timer,
  Users,
  Zap,
} from 'lucide-react';
import { QRCodeSVG } from 'qrcode.react';
import { createRoom, getEpilogueSecrets, getPublicConfig, getRoomState, hostAction } from '../api';
import { DiceCard } from '../components/DiceCard';
import { HeaderBar } from '../components/HeaderBar';
import {
  CONDITION_LABEL,
  EPILOGUE_REASON_LABEL,
  EVENT_TONE_CLASS,
  EVENT_TONE_LABEL,
  formatDaysFromHours,
  formatInfraValue,
  formatTargetGoal,
  FUEL_LABEL,
  HAZARD_LABEL,
  INFRA_VALUE_LABEL,
  infraToneClass,
  PHASE_LABEL,
  RESOURCE_LEVEL_CLASS,
  RESOURCE_LEVEL_LABEL,
  SEASON_LABEL,
  SKILL_KEYS,
  SKILL_LABELS,
  SOURCE_LABEL,
  STEP_OPTIONS,
  stepHoursLabel,
  TIME_OF_DAY_LABEL,
} from '../labels';
import type {
  CountdownStartedEvent,
  EpilogueSecretsResponse,
  HostPublicRoll,
  HostStateView,
  RollsReadyEvent,
} from '../types';
import { useRoomSocket } from '../useRoomSocket';

const STORAGE_HOST_ROOM = 'ew_host_room';

function defaultLocalDatetimeInput(): string {
  const now = new Date();
  const pad = (n: number) => String(n).padStart(2, '0');
  return `${now.getFullYear()}-${pad(now.getMonth() + 1)}-${pad(now.getDate())}T${pad(now.getHours())}:${pad(now.getMinutes())}`;
}

export function HostPage() {
  const initialRoom = useMemo(() => {
    const params = new URLSearchParams(window.location.search);
    return (params.get('room') || localStorage.getItem(STORAGE_HOST_ROOM) || '').toUpperCase().trim() || null;
  }, []);

  const [roomCode, setRoomCode] = useState<string | null>(initialRoom);
  const [joinCodeInput, setJoinCodeInput] = useState(initialRoom || '');
  const [state, setState] = useState<HostStateView | null>(null);
  const [liveRolls, setLiveRolls] = useState<HostPublicRoll[]>([]);
  const [publicBaseUrl, setPublicBaseUrl] = useState('');
  const [selectedStep, setSelectedStep] = useState<number>(4);
  const [secrets, setSecrets] = useState<EpilogueSecretsResponse | null>(null);
  const [countdownEndsAt, setCountdownEndsAt] = useState<number | null>(null);
  const [countdownRemaining, setCountdownRemaining] = useState<number>(0);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  // Room creation form (concrete datetime, target survival duration)
  const [startDatetime, setStartDatetime] = useState<string>(defaultLocalDatetimeInput);
  const [region, setRegion] = useState('Томская область');
  const [targetYears, setTargetYears] = useState(0);
  const [targetMonths, setTargetMonths] = useState(0);
  const [targetDays, setTargetDays] = useState(10);
  const [pvpEnabled, setPvpEnabled] = useState(true);

  useEffect(() => {
    void getPublicConfig()
      .then((cfg) => setPublicBaseUrl(cfg.public_base_url || ''))
      .catch(() => {});
  }, []);

  useEffect(() => {
    if (!countdownEndsAt) {
      setCountdownRemaining(0);
      return;
    }
    const tick = () => {
      const leftMs = countdownEndsAt - Date.now();
      if (leftMs <= 0) {
        setCountdownRemaining(0);
        setCountdownEndsAt(null);
      } else {
        setCountdownRemaining(Math.ceil(leftMs / 1000));
      }
    };
    tick();
    const timer = window.setInterval(tick, 150);
    return () => window.clearInterval(timer);
  }, [countdownEndsAt]);

  useEffect(() => {
    if (!roomCode) return;
    localStorage.setItem(STORAGE_HOST_ROOM, roomCode);
    const url = new URL(window.location.href);
    url.searchParams.set('room', roomCode);
    window.history.replaceState({}, '', url.toString());
    void getRoomState<HostStateView>(roomCode, 'host')
      .then((data) => {
        setState(data);
        setSelectedStep(data.current_step_hours);
      })
      .catch((err) => {
        setError(err instanceof Error ? err.message : 'Комната не найдена');
        setRoomCode(null);
      });
  }, [roomCode]);

  const handleState = useCallback((next: HostStateView) => {
    setState(next);
    setSelectedStep(next.current_step_hours);
    if (next.phase !== 'PLANNING') {
      setCountdownEndsAt(null);
    }
    if (next.phase !== 'EPILOGUE') {
      setSecrets(null);
    }
    if (next.phase !== 'RESOLVING') {
      setLiveRolls([]);
    } else if (next.last_public_rolls.length > 0) {
      setLiveRolls(next.last_public_rolls);
    }
    setError(null);
  }, []);

  const handleRollsReady = useCallback((ev: RollsReadyEvent) => {
    setLiveRolls(ev.public_rolls);
  }, []);

  const handleCountdownStarted = useCallback((ev: CountdownStartedEvent) => {
    const parsed = Date.parse(ev.ends_at);
    setCountdownEndsAt(Number.isFinite(parsed) ? parsed : Date.now() + ev.seconds * 1000);
  }, []);

  const handleCountdownCancelled = useCallback(() => {
    setCountdownEndsAt(null);
  }, []);

  const handleSocketError = useCallback((msg: string) => {
    setError(msg);
  }, []);

  const { connected } = useRoomSocket<HostStateView>({
    roomCode,
    role: 'host',
    onState: handleState,
    onRollsReady: handleRollsReady,
    onCountdownStarted: handleCountdownStarted,
    onCountdownCancelled: handleCountdownCancelled,
    onError: handleSocketError,
  });

  const handleCreateRoom = async (e: FormEvent) => {
    e.preventDefault();
    setBusy(true);
    setError(null);
    try {
      const res = await createRoom({
        start_datetime: startDatetime || null,
        region: region.trim() || 'Томская область',
        target_years: Math.max(0, targetYears),
        target_months: Math.max(0, targetMonths),
        target_days: Math.max(0, targetDays),
        pvp_enabled: pvpEnabled,
      });
      setState(res.state);
      setSelectedStep(res.state.current_step_hours);
      setRoomCode(res.room_code);
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Не удалось создать комнату');
    } finally {
      setBusy(false);
    }
  };

  const runHostAction = async (payload: Parameters<typeof hostAction>[1]) => {
    if (!roomCode) return;
    setBusy(true);
    setError(null);
    try {
      const res = await hostAction(roomCode, payload);
      handleState(res.state);
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Ошибка действия хоста');
    } finally {
      setBusy(false);
    }
  };

  const handleRevealSecrets = async () => {
    if (!roomCode) return;
    setBusy(true);
    setError(null);
    try {
      const data = await getEpilogueSecrets(roomCode);
      setSecrets(data);
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Не удалось раскрыть тайны');
    } finally {
      setBusy(false);
    }
  };

  const playUrl = useMemo(() => {
    if (!roomCode) return '';
    const base = (publicBaseUrl || window.location.origin).replace(/\/+$/, '');
    return `${base}/play?room=${roomCode}`;
  }, [publicBaseUrl, roomCode]);

  const handleLeaveRoom = () => {
    localStorage.removeItem(STORAGE_HOST_ROOM);
    setRoomCode(null);
    setState(null);
    setSecrets(null);
    setCountdownEndsAt(null);
    setError(null);
    window.history.replaceState({}, '', '/host');
  };

  if (!roomCode || !state) {
    return (
      <div className="min-h-screen bg-void">
        <HeaderBar title="ПУСТОЙ МИР · ОБЩИЙ ЭКРАН" />
        <main className="mx-auto max-w-2xl px-4 py-10 space-y-6">
          <div>
            <h1 className="text-3xl font-bold tracking-tight text-slate-50">
              Создать комнату ведущего
            </h1>
            <p className="mt-2 text-mist">
              Откройте эту страницу на ТВ или мониторе. Игроки подключатся со смартфонов по QR-коду.
            </p>
          </div>

          {error && (
            <div className="rounded-xl border border-crimson/50 bg-crimson/10 px-4 py-3 text-sm text-rose-200">
              {error}
            </div>
          )}

          <form onSubmit={handleCreateRoom} className="card p-6 space-y-5">
            <div className="grid grid-cols-1 sm:grid-cols-2 gap-4">
              <label className="space-y-1.5 text-sm">
                <span className="text-mist">Регион старта</span>
                <input
                  value={region}
                  onChange={(e) => setRegion(e.target.value)}
                  className="w-full"
                  placeholder="Томская область"
                />
              </label>

              <label className="space-y-1.5 text-sm">
                <span className="text-mist">Дата и время старта</span>
                <input
                  type="datetime-local"
                  value={startDatetime}
                  onChange={(e) => setStartDatetime(e.target.value)}
                  className="w-full"
                />
              </label>

              <div className="sm:col-span-2 space-y-2 text-sm">
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <span className="text-mist">Целевой срок выживания</span>
                  <div className="flex items-center gap-1.5">
                    {[
                      { label: '10 дней', y: 0, m: 0, d: 10 },
                      { label: '3 месяца', y: 0, m: 3, d: 0 },
                      { label: '1 год', y: 1, m: 0, d: 0 },
                    ].map((preset) => {
                      const active =
                        targetYears === preset.y &&
                        targetMonths === preset.m &&
                        targetDays === preset.d;
                      return (
                        <button
                          key={preset.label}
                          type="button"
                          onClick={() => {
                            setTargetYears(preset.y);
                            setTargetMonths(preset.m);
                            setTargetDays(preset.d);
                          }}
                          className={`rounded-lg border px-2.5 py-1 text-xs transition ${
                            active
                              ? 'border-amberlamp bg-amberlamp/20 text-amber-100'
                              : 'border-edge bg-void text-mist hover:text-slate-100'
                          }`}
                        >
                          {preset.label}
                        </button>
                      );
                    })}
                  </div>
                </div>
                <div className="grid grid-cols-3 gap-3">
                  <label className="space-y-1 text-xs">
                    <span className="text-mist">Годы</span>
                    <input
                      type="number"
                      min={0}
                      max={50}
                      value={targetYears}
                      onChange={(e) => setTargetYears(Math.max(0, Number(e.target.value) || 0))}
                      className="w-full"
                    />
                  </label>
                  <label className="space-y-1 text-xs">
                    <span className="text-mist">Месяцы</span>
                    <input
                      type="number"
                      min={0}
                      max={120}
                      value={targetMonths}
                      onChange={(e) => setTargetMonths(Math.max(0, Number(e.target.value) || 0))}
                      className="w-full"
                    />
                  </label>
                  <label className="space-y-1 text-xs">
                    <span className="text-mist">Дни</span>
                    <input
                      type="number"
                      min={0}
                      max={3650}
                      value={targetDays}
                      onChange={(e) => setTargetDays(Math.max(0, Number(e.target.value) || 0))}
                      className="w-full"
                    />
                  </label>
                </div>
              </div>

              <label className="sm:col-span-2 flex items-center gap-3 pt-1 text-sm text-slate-200 cursor-pointer">
                <input
                  type="checkbox"
                  checked={pvpEnabled}
                  onChange={(e) => setPvpEnabled(e.target.checked)}
                  className="h-5 w-5 rounded border-edge bg-void accent-amberlamp"
                />
                <span>PvP между игроками</span>
              </label>
            </div>

            <button type="submit" disabled={busy} className="btn-primary w-full text-base">
              {busy ? <Loader2 className="h-5 w-5 animate-spin" /> : <Play className="h-5 w-5" />}
              Создать комнату
            </button>
          </form>

          <form
            onSubmit={(e) => {
              e.preventDefault();
              if (joinCodeInput.trim()) {
                setRoomCode(joinCodeInput.trim().toUpperCase());
              }
            }}
            className="card p-5 flex flex-col sm:flex-row gap-3 items-stretch sm:items-end"
          >
            <label className="flex-1 space-y-1.5 text-sm">
              <span className="text-mist">Открыть существующую комнату</span>
              <input
                value={joinCodeInput}
                onChange={(e) => setJoinCodeInput(e.target.value.toUpperCase())}
                placeholder="ABCDEF"
                className="w-full font-mono tracking-widest uppercase"
              />
            </label>
            <button type="submit" className="btn-secondary">
              Открыть
            </button>
          </form>
        </main>
      </div>
    );
  }

  const readinessMap = new Map(state.readiness.map((r) => [r.player_id, r]));
  const playersMap = new Map(state.players.map((p) => [p.id, p]));
  const shownRolls = liveRolls.length > 0 ? liveRolls : state.last_public_rolls;
  const infra = state.infrastructure;
  const reversedChronicle = [...state.chronicle_recent].reverse();

  return (
    <div className="min-h-screen bg-void pb-28">
      <HeaderBar
        title="ПУСТОЙ МИР · ТВ"
        roomCode={state.room_code}
        connected={connected}
        showConnection
        rightSlot={
          state.phase === 'LOBBY' ? (
            <button
              type="button"
              onClick={handleLeaveRoom}
              className="rounded-xl border border-edge bg-panel px-2.5 py-1.5 text-xs text-mist hover:text-slate-100"
            >
              Сменить
            </button>
          ) : undefined
        }
      />

      <main className="mx-auto max-w-7xl px-4 py-6 space-y-6">
        {error && (
          <div className="rounded-xl border border-crimson/50 bg-crimson/10 px-4 py-3 text-sm text-rose-200 flex items-center gap-2">
            <AlertTriangle className="h-4 w-4 shrink-0" />
            <span>{error}</span>
          </div>
        )}

        {/* 5-second countdown banner */}
        {state.phase === 'PLANNING' && countdownRemaining > 0 && (
          <section className="rounded-2xl border-2 border-amberlamp bg-amberlamp/20 px-5 py-4 flex items-center justify-center gap-3 text-amber-100 shadow-lg animate-pulse">
            <Timer className="h-6 w-6 text-amberlamp shrink-0" />
            <span className="text-lg sm:text-xl font-bold">
              Запуск хода через {countdownRemaining}… — можно успеть отменить на телефоне
            </span>
          </section>
        )}

        {/* LOBBY */}
        {state.phase === 'LOBBY' && (
          <div className="grid grid-cols-1 lg:grid-cols-12 gap-6">
            <section className="lg:col-span-4 card p-6 flex flex-col items-center text-center space-y-4">
              <span className="badge border-amberlamp/40 bg-amberlamp/10 text-amber-200">
                {PHASE_LABEL[state.phase]}
              </span>
              <div className="font-mono text-5xl font-extrabold tracking-[0.2em] text-amberlamp">
                {state.room_code}
              </div>
              <div className="rounded-2xl bg-white p-4 shadow-lg">
                <QRCodeSVG value={playUrl} size={200} />
              </div>
              <p className="text-xs text-mist break-all font-mono">{playUrl}</p>

              <div className="w-full grid grid-cols-2 gap-2 pt-2 text-left text-xs">
                <div className="panel p-2.5">
                  <div className="text-mist">Регион</div>
                  <div className="font-medium text-slate-100">{state.region}</div>
                </div>
                <div className="panel p-2.5">
                  <div className="text-mist">Старт</div>
                  <div className="font-medium text-slate-100">
                    {state.display_date} ({SEASON_LABEL[state.season]})
                  </div>
                </div>
                <div className="panel p-2.5">
                  <div className="text-mist">PvP</div>
                  <div className="font-medium text-slate-100">
                    {state.pvp_enabled ? 'Вкл' : 'Выкл'}
                  </div>
                </div>
                <div className="panel p-2.5">
                  <div className="text-mist">Цель</div>
                  <div className="font-medium text-slate-100">
                    {formatTargetGoal(state.target_years, state.target_months, state.target_days)}
                  </div>
                </div>
              </div>

              <button
                type="button"
                disabled={busy || state.players.length === 0}
                onClick={() => void runHostAction({ action: 'start_game' })}
                className="btn-primary w-full text-base"
              >
                {busy ? <Loader2 className="h-5 w-5 animate-spin" /> : <Play className="h-5 w-5" />}
                Начать партию ({state.players.length})
              </button>
            </section>

            <section className="lg:col-span-8 space-y-4">
              <div className="flex items-center justify-between">
                <h2 className="text-xl font-semibold text-slate-100 flex items-center gap-2">
                  <Users className="h-5 w-5 text-amberlamp" />
                  Подключённые игроки ({state.players.length}/10)
                </h2>
                <span className="text-xs text-mist">
                  Навыки и стартовые вещи видны всем для честной игры
                </span>
              </div>

              {state.players.length === 0 ? (
                <div className="card p-10 text-center text-mist">
                  Ожидаем игроков. Отсканируйте QR-код на смартфоне.
                </div>
              ) : (
                <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
                  {state.players.map((p) => (
                    <div key={p.id} className="card p-5 space-y-3">
                      <div className="flex items-start justify-between gap-2">
                        <div>
                          <div className="text-lg font-semibold text-slate-50 flex items-center gap-2">
                            {p.name}
                            {p.is_bot && (
                              <span className="badge border-slate-600 bg-slate-800 text-slate-300">
                                Бот
                              </span>
                            )}
                          </div>
                          <div className="text-xs text-mist">
                            {p.age ? `${p.age} лет` : 'Возраст не указан'} ·{' '}
                            {p.gender === 'M' ? 'М' : p.gender === 'F' ? 'Ж' : '—'}
                          </div>
                        </div>
                        <span className="badge border-signal/40 bg-signal/10 text-emerald-200">
                          Готов
                        </span>
                      </div>

                      <div className="grid grid-cols-3 gap-1.5 text-xs">
                        {SKILL_KEYS.map((sk) => (
                          <div key={sk} className="panel px-2 py-1.5 flex items-center justify-between">
                            <span className="text-mist truncate">{SKILL_LABELS[sk]}</span>
                            <span className="font-mono font-semibold text-amber-200">
                              {p.skills[sk]}
                            </span>
                          </div>
                        ))}
                      </div>

                      <div className="text-xs text-mist">
                        <span className="text-slate-300 font-medium">Вещи ({p.carried.length}/6): </span>
                        {p.carried.length > 0 ? p.carried.join(', ') : 'пусто'}
                      </div>
                    </div>
                  ))}
                </div>
              )}
            </section>
          </div>
        )}

        {/* IN-GAME WORLD STATUS HEADER */}
        {state.phase !== 'LOBBY' && state.phase !== 'EPILOGUE' && (
          <section className="card p-5 flex flex-wrap items-center justify-between gap-4">
            <div className="space-y-1">
              <div className="flex flex-wrap items-center gap-2">
                <span className="badge border-amberlamp/40 bg-amberlamp/15 text-amber-200 font-semibold">
                  {PHASE_LABEL[state.phase]}
                </span>
                <span className="font-mono text-sm text-slate-200">
                  Ход {state.phase === 'PLANNING' ? state.planning_turn : state.turn} · Шаг:{' '}
                  {stepHoursLabel(state.current_step_hours)}
                </span>
                {state.sandbox_mode ? (
                  <span className="badge border-sky-400/50 bg-sky-500/15 text-sky-100">
                    Песочница · {formatDaysFromHours(state.elapsed_hours)}
                  </span>
                ) : (
                  <span className="badge border-emerald-500/40 bg-emerald-500/10 text-emerald-100 font-mono">
                    Прожито: {formatDaysFromHours(state.elapsed_hours)} из{' '}
                    {formatDaysFromHours(state.target_hours)}
                  </span>
                )}
              </div>
              <div className="text-xl sm:text-2xl font-bold text-slate-50">
                {state.display_date} · {TIME_OF_DAY_LABEL[state.time_of_day]} ·{' '}
                {SEASON_LABEL[state.season]}
              </div>
            </div>

            <div className="flex flex-wrap items-center gap-3 text-sm">
              <div className="panel px-3.5 py-2 flex items-center gap-2">
                <MapPin className="h-4 w-4 text-amberlamp" />
                <span>{state.region}</span>
              </div>
              <div className="panel px-3.5 py-2 flex items-center gap-2">
                <Clock className="h-4 w-4 text-mist" />
                <span>
                  {state.weather},{' '}
                  <strong className="font-mono text-slate-50">{state.temperature_c}°C</strong>
                </span>
              </div>
            </div>
          </section>
        )}

        {/* Turn 1 Prologue banner */}
        {state.phase === 'PLANNING' && state.planning_turn <= 1 && state.prologue_text && (
          <section className="rounded-2xl border border-amberlamp/40 bg-amberlamp/10 p-5 space-y-1.5">
            <div className="flex items-center gap-2 text-xs font-semibold uppercase tracking-wider text-amber-200">
              <Sparkles className="h-4 w-4" />
              Пролог · 4 часа после исчезновения
            </div>
            <p className="text-base sm:text-lg leading-relaxed text-amber-50/95">
              {state.prologue_text}
            </p>
          </section>
        )}

        {/* RESOLVING */}
        {state.phase === 'RESOLVING' && (
          <section className="card p-6 space-y-5">
            <div className="flex items-center gap-4">
              <Loader2 className="h-8 w-8 animate-spin text-amberlamp shrink-0" />
              <div>
                <h2 className="text-2xl font-bold text-slate-50">
                  Разыгрывается ход…
                </h2>
                <p className="text-sm text-mist">
                  На ТВ показаны только итоговые публичные броски d100. Натуральный бросок и
                  модификаторы скрыты.
                </p>
              </div>
            </div>

            {shownRolls.length > 0 && (
              <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-3 gap-4">
                {shownRolls.map((roll, idx) => (
                  <DiceCard key={`${roll.label}-${idx}`} roll={roll} hostSanitized />
                ))}
              </div>
            )}
          </section>
        )}

        {/* REVIEW */}
        {state.phase === 'REVIEW' && state.last_narrative && (
          <section className="card p-6 sm:p-8 space-y-5 border-amberlamp/35">
            <div className="space-y-2">
              <div className="flex flex-wrap items-center gap-2">
                <span className="text-xs font-semibold uppercase tracking-wider text-amberlamp">
                  Итоги хода {state.turn}
                </span>
                {state.last_random_event_tone && (
                  <span className={`badge ${EVENT_TONE_CLASS[state.last_random_event_tone]}`}>
                    Случайное событие: {EVENT_TONE_LABEL[state.last_random_event_tone]}
                  </span>
                )}
              </div>
              <h2 className="text-2xl sm:text-4xl font-extrabold tracking-tight text-slate-50">
                {state.last_narrative.headline}
              </h2>
            </div>

            <p className="text-lg sm:text-xl leading-relaxed text-slate-200 max-w-4xl">
              {state.last_narrative.public_summary}
            </p>

            {state.last_infra_changes.length > 0 && (
              <div className="rounded-xl border border-edge bg-void/70 px-4 py-3 space-y-1.5">
                <div className="text-xs font-semibold uppercase tracking-wider text-mist">
                  Изменения мира
                </div>
                <ul className="space-y-1 text-sm text-slate-200">
                  {state.last_infra_changes.map((ch, idx) => (
                    <li key={`${ch.field}-${idx}`}>
                      <span className="text-mist">{ch.label}:</span>{' '}
                      {ch.before ? (
                        <>
                          {formatInfraValue(ch.field, ch.before)} →{' '}
                          <span className="text-amber-200 font-medium">
                            {formatInfraValue(ch.field, ch.after)}
                          </span>
                        </>
                      ) : (
                        <span className="text-amber-200 font-medium">
                          {formatInfraValue(ch.field, ch.after)}
                        </span>
                      )}
                    </li>
                  ))}
                </ul>
              </div>
            )}

            <div className="rounded-xl border border-amberlamp/30 bg-amberlamp/10 px-4 py-3 text-base text-amber-100">
              <span className="font-semibold text-amberlamp">Далее: </span>
              {state.last_narrative.next_turn_hook}
            </div>

            {state.last_public_rolls.length > 0 && (
              <div className="pt-2 space-y-2">
                <div className="text-xs uppercase tracking-wider text-mist font-semibold">
                  Публичные броски d100 (итог)
                </div>
                <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-3 gap-3">
                  {state.last_public_rolls.map((roll, idx) => (
                    <DiceCard key={`${roll.label}-${idx}`} roll={roll} hostSanitized compact />
                  ))}
                </div>
              </div>
            )}
          </section>
        )}

        {/* EPILOGUE */}
        {state.phase === 'EPILOGUE' && (
          <section className="space-y-6">
            <div className="card p-8 space-y-5 border-amberlamp/40">
              <div className="flex flex-wrap items-center gap-2">
                <span className="badge border-amberlamp/50 bg-amberlamp/15 text-amber-200">
                  Финал партии · Эпилог
                </span>
                {state.epilogue_reason && (
                  <span className="badge border-edge bg-panel text-slate-200">
                    {EPILOGUE_REASON_LABEL[state.epilogue_reason]}
                  </span>
                )}
              </div>
              <h1 className="text-3xl sm:text-5xl font-extrabold text-slate-50">
                {state.epilogue?.title || 'История завершена'}
              </h1>
              {state.epilogue ? (
                <>
                  <p className="text-lg sm:text-xl leading-relaxed text-slate-200 max-w-4xl">
                    {state.epilogue.group_fate}
                  </p>
                  <div className="grid grid-cols-1 md:grid-cols-2 gap-4 pt-2">
                    {state.epilogue.player_fates.map((pf) => (
                      <div key={pf.player_id} className="panel p-5 space-y-1.5">
                        <div className="text-lg font-bold text-amber-200">{pf.name}</div>
                        <p className="text-sm sm:text-base text-slate-200 leading-relaxed">
                          {pf.fate}
                        </p>
                      </div>
                    ))}
                  </div>
                </>
              ) : (
                <p className="text-mist">
                  Эпилог ещё не готов. Нажмите «Эпилог» на панели ведущего ниже.
                </p>
              )}

              <div className="pt-4 border-t border-edge space-y-4">
                <div className="flex flex-wrap items-center gap-3">
                  {!secrets && (
                    <button
                      type="button"
                      disabled={busy}
                      onClick={() => void handleRevealSecrets()}
                      className="btn-primary text-base"
                    >
                      <Eye className="h-5 w-5" />
                      Показать все тайны
                    </button>
                  )}

                  {state.can_continue_sandbox && (
                    <button
                      type="button"
                      disabled={busy}
                      onClick={() =>
                        void runHostAction({ action: 'continue_sandbox', step_hours: selectedStep })
                      }
                      className="btn-success text-base"
                    >
                      <Play className="h-5 w-5" />
                      Продолжить (Песочница)
                    </button>
                  )}

                  <button
                    type="button"
                    disabled={busy}
                    onClick={handleLeaveRoom}
                    className="btn-secondary text-base"
                  >
                    Новая игра
                  </button>
                </div>

                {secrets && (
                  <div className="rounded-2xl border border-amberlamp/40 bg-void p-5 space-y-3">
                    <div className="text-sm font-semibold uppercase tracking-wider text-amberlamp">
                      Раскрытые тайны партии
                    </div>
                    {secrets.secrets_revealed.length === 0 && secrets.secret_log.length === 0 ? (
                      <p className="text-sm text-mist">За всю партию не было ни одного тайного действия.</p>
                    ) : (
                      <ul className="space-y-2 text-sm sm:text-base text-slate-200 list-disc pl-5">
                        {(secrets.secret_log.length > 0
                          ? secrets.secret_log
                          : secrets.secrets_revealed
                        ).map((entry, idx) => (
                          <li key={idx}>{entry}</li>
                        ))}
                      </ul>
                    )}
                  </div>
                )}

                {state.last_narrative && (
                  <div className="rounded-xl border border-edge bg-void/70 p-4 space-y-1.5">
                    <div className="text-xs font-semibold uppercase tracking-wider text-mist">
                      Последний ход ({state.turn}): {state.last_narrative.headline}
                    </div>
                    <p className="text-sm text-slate-300 leading-relaxed">
                      {state.last_narrative.public_summary}
                    </p>
                  </div>
                )}
              </div>
            </div>
          </section>
        )}

        {/* PLANNING / REVIEW MAIN DASHBOARD */}
        {(state.phase === 'PLANNING' || state.phase === 'REVIEW') && (
          <div className="grid grid-cols-1 lg:grid-cols-12 gap-6">
            {/* Left: Readiness & Squads */}
            <div className="lg:col-span-5 space-y-5">
              <section className="card p-5 space-y-4">
                <h3 className="text-lg font-semibold flex items-center gap-2 text-slate-100">
                  <Users className="h-5 w-5 text-amberlamp" />
                  Участники и готовность
                </h3>

                <div className="space-y-2.5">
                  {state.players.map((p) => {
                    const rd = readinessMap.get(p.id);
                    const sq = rd?.squad_id
                      ? state.squads.find((s) => s.id === rd.squad_id)
                      : null;
                    return (
                      <div
                        key={p.id}
                        className={`panel p-3.5 space-y-2 ${
                          p.status === 'dead' ? 'opacity-60' : ''
                        }`}
                      >
                        <div className="flex items-center justify-between gap-3">
                          <div className="min-w-0 space-y-1">
                            <div className="flex items-center gap-2 flex-wrap">
                              <span className="font-semibold text-slate-100 truncate">
                                {p.name}
                              </span>
                              {p.status === 'dead' && (
                                <span className="badge border-rose-500/40 bg-rose-500/15 text-rose-200">
                                  Погиб
                                </span>
                              )}
                              {p.status === 'incapacitated' && (
                                <span className="badge border-amber-500/40 bg-amber-500/15 text-amber-200">
                                  Без сознания
                                </span>
                              )}
                              {p.is_afk && (
                                <span className="badge border-slate-500/50 bg-slate-700/40 text-slate-300">
                                  AFK
                                </span>
                              )}
                            </div>
                            <div className="text-xs text-mist flex flex-wrap items-center gap-x-3 gap-y-0.5">
                              <span>HP {p.hp}</span>
                              <span>Стресс {p.stress}</span>
                              {sq && (
                                <span className="text-amber-200">
                                  Отряд: {sq.goal_text}
                                </span>
                              )}
                            </div>
                          </div>

                          <div className="flex items-center gap-2 shrink-0">
                            {state.phase === 'PLANNING' && p.status === 'active' && !p.is_afk && (
                              <span
                                className={`badge ${
                                  rd?.is_ready
                                    ? 'border-signal/50 bg-signal/15 text-emerald-200'
                                    : 'border-edge bg-void text-mist'
                                }`}
                              >
                                {rd?.is_ready ? (
                                  <>
                                    <CheckCircle2 className="h-3.5 w-3.5" />
                                    Готов
                                  </>
                                ) : (
                                  'Думает'
                                )}
                              </span>
                            )}
                            {p.status === 'active' && (
                              <button
                                type="button"
                                onClick={() =>
                                  void runHostAction({
                                    action: 'toggle_afk',
                                    player_id: p.id,
                                    is_afk: !p.is_afk,
                                  })
                                }
                                className="rounded-lg border border-edge bg-void px-2 py-1 text-[11px] text-mist hover:text-slate-100"
                                title="Переключить статус AFK"
                              >
                                AFK
                              </button>
                            )}
                          </div>
                        </div>

                        {/* Show confirmed action_text ONLY when is_ready == True (no secrets!) */}
                        {state.phase === 'PLANNING' && rd?.is_ready && !p.is_afk && (
                          <div className="rounded-lg bg-void/80 border border-edge/80 px-2.5 py-1.5 text-xs text-slate-300">
                            {rd.action_text && rd.action_text.trim()
                              ? rd.action_text
                              : sq
                              ? 'Помогаю отряду с общей целью'
                              : '—'}
                          </div>
                        )}
                      </div>
                    );
                  })}
                </div>

                {state.squads.length > 0 && (
                  <div className="pt-2 border-t border-edge space-y-2">
                    <div className="text-xs uppercase tracking-wider text-mist font-semibold">
                      Активные отряды
                    </div>
                    {state.squads.map((sq) => {
                      const creator = playersMap.get(sq.creator_player_id);
                      const members = state.readiness
                        .filter((r) => r.squad_id === sq.id)
                        .map((r) => playersMap.get(r.player_id)?.name)
                        .filter(Boolean);
                      return (
                        <div key={sq.id} className="rounded-xl border border-amberlamp/30 bg-amberlamp/5 p-3 text-sm">
                          <div className="font-semibold text-amber-100">{sq.goal_text}</div>
                          <div className="text-xs text-mist mt-0.5">
                            Создатель: {creator?.name || sq.creator_player_id} · Состав:{' '}
                            {members.join(', ') || '—'}
                          </div>
                        </div>
                      );
                    })}
                  </div>
                )}
              </section>

              {/* Threats */}
              <section className="card p-5 space-y-3">
                <h3 className="text-lg font-semibold flex items-center gap-2 text-slate-100">
                  <ShieldAlert className="h-5 w-5 text-crimson" />
                  Активные угрозы
                </h3>
                {state.active_threats.length === 0 ? (
                  <p className="text-sm text-mist">Острых локальных угроз нет.</p>
                ) : (
                  <div className="space-y-2">
                    {state.active_threats.map((thr) => (
                      <div
                        key={thr.id}
                        className="rounded-xl border border-crimson/35 bg-crimson/10 p-3 flex items-start justify-between gap-3 text-sm"
                      >
                        <span className="text-rose-100">{thr.description}</span>
                        <span className="badge border-crimson/50 bg-void/60 text-rose-200 shrink-0">
                          {thr.urgency === 'high'
                            ? 'Высокая'
                            : thr.urgency === 'medium'
                            ? 'Средняя'
                            : 'Низкая'}
                        </span>
                      </div>
                    ))}
                  </div>
                )}
              </section>

              {/* Chronicle (newest FIRST!) */}
              <section className="card p-5 space-y-3">
                <h3 className="text-lg font-semibold flex items-center gap-2 text-slate-100">
                  <ScrollText className="h-5 w-5 text-amberlamp" />
                  Краткая хроника (новые сверху)
                </h3>
                {reversedChronicle.length === 0 ? (
                  <p className="text-sm text-mist">Хроника начнёт заполняться после первого хода.</p>
                ) : (
                  <ul className="space-y-2 text-sm text-slate-200">
                    {reversedChronicle.map((line, idx) => (
                      <li key={idx} className="panel px-3 py-2">
                        {line}
                      </li>
                    ))}
                  </ul>
                )}
              </section>
            </div>

            {/* Right: Infrastructure (6 branches) & Locations / Vehicles */}
            <div className="lg:col-span-7 space-y-5">
              <section className="card p-5 space-y-4">
                <h3 className="text-lg font-semibold flex items-center gap-2 text-slate-100">
                  <Zap className="h-5 w-5 text-amberlamp" />
                  6 систем инфраструктуры
                </h3>
                <div className="grid grid-cols-2 sm:grid-cols-3 gap-3 text-sm">
                  {[
                    { name: 'Электросеть', val: infra.grid_power },
                    { name: 'Связь и интернет', val: infra.internet_cell },
                    { name: 'Отопление', val: infra.heating },
                    { name: 'Водопровод', val: infra.tap_water },
                    { name: 'Свежесть еды', val: infra.food_status },
                    { name: 'Бензин', val: infra.fuel_gasoline },
                    { name: 'Дизель', val: infra.fuel_diesel },
                    { name: 'Газ (LPG)', val: infra.fuel_lpg },
                  ].map((item) => (
                    <div key={item.name} className="panel p-3 space-y-1.5">
                      <div className="text-xs text-mist">{item.name}</div>
                      <span className={`badge ${infraToneClass(item.val)}`}>
                        {INFRA_VALUE_LABEL[item.val] || item.val}
                      </span>
                    </div>
                  ))}
                </div>

                {infra.city_hazards.length > 0 && (
                  <div className="pt-2 flex flex-wrap items-center gap-2">
                    <Flame className="h-4 w-4 text-amberlamp shrink-0" />
                    {infra.city_hazards.map((hz) => (
                      <span
                        key={hz}
                        className="badge border-amber-400/40 bg-amber-500/10 text-amber-100"
                      >
                        {HAZARD_LABEL[hz] || hz}
                      </span>
                    ))}
                  </div>
                )}
              </section>

              <section className="card p-5 space-y-4">
                <h3 className="text-lg font-semibold flex items-center gap-2 text-slate-100">
                  <MapPin className="h-5 w-5 text-amberlamp" />
                  Локации (округлённые уровни ресурсов)
                </h3>
                <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
                  {state.locations.map((loc) => {
                    const occupants = state.players.filter((p) => p.location_id === loc.id);
                    return (
                      <div key={loc.id} className="panel p-4 space-y-3">
                        <div>
                          <div className="flex items-center gap-2 flex-wrap">
                            <span className="font-semibold text-slate-50">{loc.name}</span>
                            {loc.is_base && (
                              <span className="badge border-amberlamp/40 bg-amberlamp/15 text-amber-200">
                                База
                              </span>
                            )}
                          </div>
                          <div className="text-xs text-mist mt-0.5">
                            {loc.distance_note || loc.type}
                          </div>
                        </div>

                        {/* Player occupant badges */}
                        {occupants.length > 0 && (
                          <div className="flex flex-wrap gap-1.5">
                            {occupants.map((occ) => (
                              <span
                                key={occ.id}
                                className={`badge ${
                                  occ.status === 'dead'
                                    ? 'border-slate-700 bg-void/60 text-slate-500 line-through'
                                    : occ.is_afk
                                    ? 'border-slate-500/40 bg-slate-800/70 text-slate-300'
                                    : 'border-sky-400/35 bg-sky-500/10 text-sky-100'
                                }`}
                              >
                                {occ.name}
                                {occ.status === 'dead' ? ' (погиб)' : occ.is_afk ? ' (AFK)' : ''}
                              </span>
                            ))}
                          </div>
                        )}

                        <div className="flex flex-wrap gap-1.5">
                          <span className={`badge ${RESOURCE_LEVEL_CLASS[loc.food_level]}`}>
                            Еда: {RESOURCE_LEVEL_LABEL[loc.food_level]}
                          </span>
                          <span className={`badge ${RESOURCE_LEVEL_CLASS[loc.water_level]}`}>
                            Вода: {RESOURCE_LEVEL_LABEL[loc.water_level]}
                          </span>
                          <span className={`badge ${RESOURCE_LEVEL_CLASS[loc.meds_level]}`}>
                            Медикаменты: {RESOURCE_LEVEL_LABEL[loc.meds_level]}
                          </span>
                        </div>

                        <div className="text-xs text-mist space-y-0.5">
                          <div>
                            Тепло: {SOURCE_LABEL[loc.heat_source] || loc.heat_source} · Вода:{' '}
                            {SOURCE_LABEL[loc.water_source] || loc.water_source} · Свет:{' '}
                            {SOURCE_LABEL[loc.power_source] || loc.power_source}
                          </div>
                          {loc.stash.length > 0 && (
                            <div>На месте: {loc.stash.join(', ')}</div>
                          )}
                        </div>
                      </div>
                    );
                  })}
                </div>

                {state.vehicles.length > 0 && (
                  <div className="pt-3 border-t border-edge space-y-2">
                    <div className="text-xs uppercase tracking-wider text-mist font-semibold flex items-center gap-1.5">
                      <Car className="h-4 w-4" />
                      Транспорт
                    </div>
                    <div className="grid grid-cols-1 sm:grid-cols-2 gap-2.5">
                      {state.vehicles.map((v) => (
                        <div key={v.id} className="panel px-3.5 py-2.5 flex items-center justify-between text-sm">
                          <div>
                            <div className="font-medium text-slate-100">{v.name}</div>
                            <div className="text-xs text-mist">
                              {FUEL_LABEL[v.fuel_type] || v.fuel_type} ·{' '}
                              {CONDITION_LABEL[v.condition] || v.condition}
                            </div>
                          </div>
                          <span className="font-mono font-semibold text-amber-200">
                            {v.fuel_pct}%
                          </span>
                        </div>
                      ))}
                    </div>
                  </div>
                )}
              </section>
            </div>
          </div>
        )}
      </main>

      {/* Sticky Compact Host Control Bar */}
      {state.phase !== 'LOBBY' && (
        <footer className="fixed bottom-0 inset-x-0 z-30 border-t border-edge bg-surface/95 backdrop-blur">
          <div className="mx-auto flex max-w-7xl flex-wrap items-center justify-between gap-3 px-4 py-3">
            <div className="flex items-center gap-1.5 flex-wrap">
              <span className="text-xs text-mist mr-1 hidden sm:inline">Шаг хода:</span>
              {STEP_OPTIONS.map((opt) => (
                <button
                  key={opt.hours}
                  type="button"
                  disabled={busy || state.phase === 'RESOLVING'}
                  onClick={() => {
                    setSelectedStep(opt.hours);
                    if (state.phase === 'PLANNING') {
                      void runHostAction({ action: 'set_step_hours', step_hours: opt.hours });
                    }
                  }}
                  className={`rounded-lg border px-2.5 py-1.5 text-xs font-medium transition ${
                    selectedStep === opt.hours
                      ? 'border-amberlamp bg-amberlamp/20 text-amber-100'
                      : 'border-edge bg-void text-mist hover:text-slate-100'
                  }`}
                >
                  {opt.short}
                </button>
              ))}
            </div>

            <div className="flex items-center gap-2 flex-wrap">
              {state.phase === 'PLANNING' && state.has_pending_rolls && (
                <button
                  type="button"
                  disabled={busy}
                  onClick={() => void runHostAction({ action: 'retry_resolve' })}
                  className="btn-success py-2 text-xs sm:text-sm"
                >
                  <RefreshCw className="h-4 w-4" />
                  Повторить расчёт (с теми же кубиками)
                </button>
              )}

              {state.phase === 'PLANNING' && (
                <button
                  type="button"
                  disabled={busy}
                  onClick={() => void runHostAction({ action: 'force_resolve' })}
                  className="btn-primary py-2 text-xs sm:text-sm"
                >
                  <Play className="h-4 w-4" />
                  Форс-старт
                </button>
              )}

              {state.phase === 'REVIEW' && (
                <button
                  type="button"
                  disabled={busy}
                  onClick={() =>
                    void runHostAction({ action: 'next_turn', step_hours: selectedStep })
                  }
                  className="btn-primary py-2 text-xs sm:text-sm"
                >
                  <Play className="h-4 w-4" />
                  Следующий ход
                </button>
              )}

              {(state.phase === 'REVIEW' || state.phase === 'EPILOGUE') && (
                <button
                  type="button"
                  disabled={busy}
                  onClick={() => void runHostAction({ action: 'rollback_turn' })}
                  className="btn-secondary py-2 text-xs sm:text-sm"
                >
                  <RotateCcw className="h-4 w-4" />
                  Откатить ход
                </button>
              )}

              {state.phase !== 'RESOLVING' && (
                <button
                  type="button"
                  disabled={busy}
                  onClick={() => void runHostAction({ action: 'trigger_epilogue' })}
                  className="btn-danger py-2 text-xs sm:text-sm"
                >
                  Эпилог
                </button>
              )}
            </div>
          </div>
        </footer>
      )}
    </div>
  );
}

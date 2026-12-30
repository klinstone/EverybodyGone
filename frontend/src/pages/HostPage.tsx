import { useCallback, useEffect, useMemo, useState, type FormEvent } from 'react';
import {
  AlertTriangle,
  Car,
  CheckCircle2,
  Clock,
  Dog,
  Eye,
  Flame,
  Loader2,
  MapPin,
  Play,
  RotateCcw,
  ScrollText,
  ShieldAlert,
  Sparkles,
  Users,
  Zap,
} from 'lucide-react';
import { QRCodeSVG } from 'qrcode.react';
import { createRoom, getEpilogueSecrets, getPublicConfig, getRoomState, hostAction } from '../api';
import { DiceCard } from '../components/DiceCard';
import { HeaderBar } from '../components/HeaderBar';
import {
  CONDITION_LABEL,
  DIFFICULTY_LABEL,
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
  Difficulty,
  EpilogueSecretsResponse,
  HostStateView,
  RollResult,
  RollsReadyEvent,
  Season,
} from '../types';
import { useRoomSocket } from '../useRoomSocket';

const STORAGE_HOST_ROOM = 'ew_host_room';

export function HostPage() {
  const initialRoom = useMemo(() => {
    const params = new URLSearchParams(window.location.search);
    return (params.get('room') || localStorage.getItem(STORAGE_HOST_ROOM) || '').toUpperCase().trim() || null;
  }, []);

  const [roomCode, setRoomCode] = useState<string | null>(initialRoom);
  const [joinCodeInput, setJoinCodeInput] = useState(initialRoom || '');
  const [state, setState] = useState<HostStateView | null>(null);
  const [liveRolls, setLiveRolls] = useState<RollResult[]>([]);
  const [publicBaseUrl, setPublicBaseUrl] = useState('');
  const [selectedStep, setSelectedStep] = useState<number>(4);
  const [secrets, setSecrets] = useState<EpilogueSecretsResponse | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  // Room creation form
  const [startHour, setStartHour] = useState(17);
  const [season, setSeason] = useState<Season>('summer');
  const [region, setRegion] = useState('Томская область');
  const [difficulty, setDifficulty] = useState<Difficulty>('realistic');
  const [maxTurns, setMaxTurns] = useState(15);
  const [pvpEnabled, setPvpEnabled] = useState(true);

  useEffect(() => {
    void getPublicConfig()
      .then((cfg) => setPublicBaseUrl(cfg.public_base_url || ''))
      .catch(() => {});
  }, []);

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

  const handleSocketError = useCallback((msg: string) => {
    setError(msg);
  }, []);

  const { connected } = useRoomSocket<HostStateView>({
    roomCode,
    role: 'host',
    onState: handleState,
    onRollsReady: handleRollsReady,
    onError: handleSocketError,
  });

  const handleCreateRoom = async (e: FormEvent) => {
    e.preventDefault();
    setBusy(true);
    setError(null);
    try {
      const res = await createRoom({
        start_hour: startHour,
        season,
        region: region.trim() || 'Томская область',
        difficulty,
        max_turns: maxTurns,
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

  const runHostAction = async (
    payload: Parameters<typeof hostAction>[1],
  ) => {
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
                <span className="text-mist">Сезон</span>
                <select
                  value={season}
                  onChange={(e) => setSeason(e.target.value as Season)}
                  className="w-full"
                >
                  <option value="summer">Лето</option>
                  <option value="autumn">Осень</option>
                  <option value="winter">Зима</option>
                  <option value="spring">Весна</option>
                </select>
              </label>

              <label className="space-y-1.5 text-sm">
                <span className="text-mist">Стартовый час (0–23)</span>
                <input
                  type="number"
                  min={0}
                  max={23}
                  value={startHour}
                  onChange={(e) => setStartHour(Number(e.target.value))}
                  className="w-full"
                />
              </label>

              <label className="space-y-1.5 text-sm">
                <span className="text-mist">Сложность</span>
                <select
                  value={difficulty}
                  onChange={(e) => setDifficulty(e.target.value as Difficulty)}
                  className="w-full"
                >
                  <option value="easy">Лёгкая (+15)</option>
                  <option value="realistic">Реализм (0)</option>
                  <option value="hardcore">Хардкор (−15)</option>
                </select>
              </label>

              <label className="space-y-1.5 text-sm">
                <span className="text-mist">Лимит ходов</span>
                <input
                  type="number"
                  min={1}
                  max={100}
                  value={maxTurns}
                  onChange={(e) => setMaxTurns(Number(e.target.value))}
                  className="w-full"
                />
              </label>

              <label className="flex items-center gap-3 pt-6 text-sm text-slate-200 cursor-pointer">
                <input
                  type="checkbox"
                  checked={pvpEnabled}
                  onChange={(e) => setPvpEnabled(e.target.checked)}
                  className="h-5 w-5 rounded border-edge bg-void accent-amberlamp"
                />
                <span>PvP между игроками (скрытые броски защиты)</span>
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

  return (
    <div className="min-h-screen bg-void pb-28">
      <HeaderBar
        title="ПУСТОЙ МИР · ТВ"
        roomCode={state.room_code}
        connected={connected}
        showConnection
        rightSlot={
          <div className="flex items-center gap-2">
            <a
              href={`/admin123?room=${state.room_code}`}
              target="_blank"
              rel="noreferrer"
              className="hidden sm:inline-flex items-center rounded-xl border border-edge bg-panel px-2.5 py-1.5 text-xs text-mist hover:text-slate-100"
            >
              Admin
            </a>
            <button
              type="button"
              onClick={handleLeaveRoom}
              className="rounded-xl border border-edge bg-panel px-2.5 py-1.5 text-xs text-mist hover:text-slate-100"
            >
              Сменить
            </button>
          </div>
        }
      />

      <main className="mx-auto max-w-7xl px-4 py-6 space-y-6">
        {error && (
          <div className="rounded-xl border border-crimson/50 bg-crimson/10 px-4 py-3 text-sm text-rose-200 flex items-center gap-2">
            <AlertTriangle className="h-4 w-4 shrink-0" />
            <span>{error}</span>
          </div>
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
                    {SEASON_LABEL[state.season]}, {state.display_date}
                  </div>
                </div>
                <div className="panel p-2.5">
                  <div className="text-mist">Сложность</div>
                  <div className="font-medium text-slate-100">{DIFFICULTY_LABEL[state.difficulty]}</div>
                </div>
                <div className="panel p-2.5">
                  <div className="text-mist">PvP / Лимит</div>
                  <div className="font-medium text-slate-100">
                    {state.pvp_enabled ? 'Вкл' : 'Выкл'} · {state.max_turns} ходов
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
                  Ожидаем игроков. Отсканируйте QR-код на смартфоне или добавьте ботов через{' '}
                  <a href={`/admin123?room=${state.room_code}`} className="text-amberlamp underline">
                    /admin123
                  </a>
                  .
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

                      {p.traits.length > 0 && (
                        <div className="flex flex-wrap gap-1.5">
                          {p.traits.map((t) => (
                            <span key={t} className="badge border-edge bg-panel text-slate-200">
                              {t}
                            </span>
                          ))}
                        </div>
                      )}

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

        {/* IN-GAME WORLD STATUS HEADER (PLANNING / RESOLVING / REVIEW) */}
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
                  Арбитр и Рассказчик разыгрывают ход…
                </h2>
                <p className="text-sm text-mist">
                  Публичные броски d100 показаны ниже. Секретные броски видны только на телефонах владельцев.
                </p>
              </div>
            </div>

            {shownRolls.length > 0 && (
              <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-3 gap-4">
                {shownRolls.map((roll) => (
                  <DiceCard key={roll.roll_id} roll={roll} />
                ))}
              </div>
            )}
          </section>
        )}

        {/* REVIEW */}
        {state.phase === 'REVIEW' && state.last_narrative && (
          <section className="card p-6 sm:p-8 space-y-5 border-amberlamp/35">
            <div className="space-y-2">
              <div className="text-xs font-semibold uppercase tracking-wider text-amberlamp">
                Итоги хода {state.turn}
              </div>
              <h2 className="text-2xl sm:text-4xl font-extrabold tracking-tight text-slate-50">
                {state.last_narrative.headline}
              </h2>
            </div>

            <p className="text-lg sm:text-xl leading-relaxed text-slate-200 max-w-4xl">
              {state.last_narrative.public_summary}
            </p>

            <div className="rounded-xl border border-amberlamp/30 bg-amberlamp/10 px-4 py-3 text-base text-amber-100">
              <span className="font-semibold text-amberlamp">Далее: </span>
              {state.last_narrative.next_turn_hook}
            </div>

            {state.last_public_rolls.length > 0 && (
              <div className="pt-2 space-y-2">
                <div className="text-xs uppercase tracking-wider text-mist font-semibold">
                  Публичные броски d100
                </div>
                <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-3 gap-3">
                  {state.last_public_rolls.map((roll) => (
                    <DiceCard key={roll.roll_id} roll={roll} compact />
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
              <div className="badge border-amberlamp/50 bg-amberlamp/15 text-amber-200">
                Финал партии · Эпилог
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
                  Эпилог ещё не сгенерирован. Нажмите «Эпилог» на панели ведущего ниже.
                </p>
              )}

              <div className="pt-4 border-t border-edge space-y-4">
                {!secrets ? (
                  <button
                    type="button"
                    disabled={busy}
                    onClick={() => void handleRevealSecrets()}
                    className="btn-primary text-base"
                  >
                    <Eye className="h-5 w-5" />
                    Показать все тайны
                  </button>
                ) : (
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
                    const displayName = p.entity_type === 'dog' ? p.dog_name || 'Собака' : p.name;
                    return (
                      <div
                        key={p.id}
                        className={`panel p-3.5 flex items-center justify-between gap-3 ${
                          p.status === 'dead' ? 'opacity-60' : ''
                        }`}
                      >
                        <div className="min-w-0 space-y-1">
                          <div className="flex items-center gap-2 flex-wrap">
                            {p.entity_type === 'dog' && (
                              <Dog className="h-4 w-4 text-amberlamp shrink-0" />
                            )}
                            <span className="font-semibold text-slate-100 truncate">
                              {displayName}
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
                            {p.entity_type === 'human' && <span>Стресс {p.stress}</span>}
                            {sq && (
                              <span className="text-amber-200">
                                Отряд: {sq.goal_text}
                                {rd?.role_tag ? ` (${rd.role_tag})` : ''}
                              </span>
                            )}
                          </div>
                        </div>

                        <div className="flex items-center gap-2 shrink-0">
                          {state.phase === 'PLANNING' && p.status === 'active' && (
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
                            Лидер: {creator?.name || sq.creator_player_id} · Состав:{' '}
                            {members.join(', ') || '—'}
                          </div>
                        </div>
                      );
                    })}
                  </div>
                )}
              </section>

              {/* Threats & Chronicle */}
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

              <section className="card p-5 space-y-3">
                <h3 className="text-lg font-semibold flex items-center gap-2 text-slate-100">
                  <ScrollText className="h-5 w-5 text-amberlamp" />
                  Краткая хроника
                </h3>
                {state.chronicle_recent.length === 0 ? (
                  <p className="text-sm text-mist">Хроника начнёт заполняться после первого хода.</p>
                ) : (
                  <ul className="space-y-2 text-sm text-slate-200">
                    {state.chronicle_recent.map((line, idx) => (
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
                  {state.locations.map((loc) => (
                    <div key={loc.id} className="panel p-4 space-y-3">
                      <div>
                        <div className="flex items-center gap-2">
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
                  ))}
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

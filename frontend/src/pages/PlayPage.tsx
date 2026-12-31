import { useCallback, useEffect, useMemo, useRef, useState, type FormEvent } from 'react';
import {
  AlertTriangle,
  CheckCircle2,
  ChevronDown,
  ChevronUp,
  Edit3,
  Heart,
  Loader2,
  Lock,
  MapPin,
  Plus,
  Send,
  Shield,
  Timer,
  Trash2,
  Users,
  X,
} from 'lucide-react';
import {
  createSquad,
  deleteSquad,
  editSquad,
  getRoomState,
  joinRoom,
  joinSquad,
  kickFromSquad,
  leaveRoom,
  submitTurn,
  updateProfile,
} from '../api';
import { DiceCard } from '../components/DiceCard';
import { HeaderBar } from '../components/HeaderBar';
import {
  EVENT_TONE_CLASS,
  EVENT_TONE_LABEL,
  formatInfraValue,
  PHASE_LABEL,
  RESOURCE_LEVEL_CLASS,
  RESOURCE_LEVEL_LABEL,
  SKILL_KEYS,
  SKILL_LABELS,
  SOURCE_LABEL,
  stepHoursLabel,
} from '../labels';
import type {
  CountdownStartedEvent,
  Gender,
  PlayerSkills,
  PlayerStateView,
  PlayerTurnDelta,
  RollResult,
  RollsReadyEvent,
  SkillKey,
} from '../types';
import { useRoomSocket } from '../useRoomSocket';

const STORAGE_ROOM = 'ew_play_room';
const STORAGE_TOKEN = 'ew_play_token';
const REVEAL_BEAT_MS = 1200;

interface DraftData {
  action_text: string;
  secret_intent: string;
}

const DEFAULT_DRAFT: DraftData = {
  action_text: '',
  secret_intent: '',
};

const EMPTY_SKILLS: PlayerSkills = {
  driving: 0,
  medicine: 0,
  mechanics: 0,
  electronics: 0,
  crafting: 0,
  survival: 0,
};

function draftKey(room: string, token: string): string {
  return `ew_draft_${room}_${token}`;
}

function formatSigned(n: number): string {
  return n > 0 ? `+${n}` : `${n}`;
}

function TurnDeltaCard({ delta }: { delta: PlayerTurnDelta }) {
  const hasAny =
    delta.hp_delta !== 0 ||
    delta.stress_delta !== 0 ||
    delta.items_added.length > 0 ||
    delta.items_removed.length > 0 ||
    delta.items_dropped.length > 0 ||
    delta.items_overflowed.length > 0 ||
    delta.injuries_added.length > 0 ||
    delta.injuries_healed.length > 0 ||
    delta.skills_upgraded.length > 0 ||
    Boolean(delta.moved_to_name);

  if (!hasAny) return null;

  return (
    <div className="space-y-3">
      {delta.items_overflowed.length > 0 && (
        <div className="rounded-2xl border-2 border-amberlamp/70 bg-amberlamp/15 p-3.5 text-sm text-amber-100 flex items-start gap-2.5">
          <AlertTriangle className="h-5 w-5 text-amberlamp shrink-0 mt-0.5" />
          <div className="space-y-1">
            <div className="font-semibold">Сумка переполнена (8/8)</div>
            <ul className="list-disc pl-4 space-y-0.5 text-xs sm:text-sm">
              {delta.items_overflowed.map((item, idx) => (
                <li key={idx}>Предмет {item}</li>
              ))}
            </ul>
          </div>
        </div>
      )}

      <div className="card p-4 space-y-2 text-xs sm:text-sm">
        <div className="text-xs font-semibold uppercase tracking-wider text-mist">
          Что изменилось за ход
        </div>
        <div className="space-y-1.5 text-slate-200">
          {delta.hp_delta !== 0 && (
            <div>
              HP:{' '}
              <span className={delta.hp_delta > 0 ? 'text-emerald-300 font-mono' : 'text-rose-300 font-mono'}>
                {formatSigned(delta.hp_delta)}
              </span>{' '}
              (стало <span className="font-mono">{delta.hp_after}</span>)
            </div>
          )}
          {delta.stress_delta !== 0 && (
            <div>
              Стресс:{' '}
              <span className={delta.stress_delta > 0 ? 'text-amber-300 font-mono' : 'text-emerald-300 font-mono'}>
                {formatSigned(delta.stress_delta)}
              </span>{' '}
              (стало <span className="font-mono">{delta.stress_after}</span>)
            </div>
          )}
          {delta.moved_to_name && (
            <div>
              Переход: <span className="text-sky-200 font-medium">{delta.moved_to_name}</span>
            </div>
          )}
          {delta.items_added.length > 0 && (
            <div>
              Получено: <span className="text-emerald-200">{delta.items_added.join(', ')}</span>
            </div>
          )}
          {delta.items_removed.length > 0 && (
            <div>
              Потрачено/утеряно:{' '}
              <span className="text-rose-200">{delta.items_removed.join(', ')}</span>
            </div>
          )}
          {delta.items_dropped.length > 0 && (
            <div>
              Выложено в локацию:{' '}
              <span className="text-slate-300">{delta.items_dropped.join(', ')}</span>
            </div>
          )}
          {delta.injuries_added.length > 0 && (
            <div>
              Новые травмы:{' '}
              <span className="text-rose-300">{delta.injuries_added.join(', ')}</span>
            </div>
          )}
          {delta.injuries_healed.length > 0 && (
            <div>
              Зажили травмы:{' '}
              <span className="text-emerald-300">{delta.injuries_healed.join(', ')}</span>
            </div>
          )}
          {delta.skills_upgraded.length > 0 && (
            <div>
              Повышены навыки:{' '}
              <span className="text-amber-200 font-medium">
                {delta.skills_upgraded
                  .map((sk) => SKILL_LABELS[sk as SkillKey] || sk)
                  .join(', ')}
              </span>
            </div>
          )}
        </div>
      </div>
    </div>
  );
}

export function PlayPage() {
  const initialParams = useMemo(() => {
    const p = new URLSearchParams(window.location.search);
    const urlRoom = (p.get('room') || '').toUpperCase().trim();
    const urlToken = (p.get('token') || '').trim();
    const storedRoom = (localStorage.getItem(STORAGE_ROOM) || '').toUpperCase().trim();
    const storedToken = (localStorage.getItem(STORAGE_TOKEN) || '').trim();
    const room = urlRoom || storedRoom;
    const token = urlToken || (room === storedRoom ? storedToken : '');
    return { room, token };
  }, []);

  const [roomCode, setRoomCode] = useState(initialParams.room);
  const [token, setToken] = useState(initialParams.token);
  const [state, setState] = useState<PlayerStateView | null>(null);
  const [livePublicRoll, setLivePublicRoll] = useState<RollResult | null>(null);
  const [liveSecretRoll, setLiveSecretRoll] = useState<RollResult | null>(null);
  const [revealingPublicRoll, setRevealingPublicRoll] = useState<RollResult | null>(null);
  const [revealingSecretRoll, setRevealingSecretRoll] = useState<RollResult | null>(null);
  const [isRevealing, setIsRevealing] = useState(false);
  const [countdownEndsAt, setCountdownEndsAt] = useState<number | null>(null);
  const [countdownRemaining, setCountdownRemaining] = useState<number>(0);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  const wasResolvingRef = useRef(false);
  const revealTimerRef = useRef<number | null>(null);

  const clearRevealTimer = useCallback(() => {
    if (revealTimerRef.current !== null) {
      window.clearTimeout(revealTimerRef.current);
      revealTimerRef.current = null;
    }
  }, []);

  useEffect(() => {
    return () => clearRevealTimer();
  }, [clearRevealTimer]);

  // Join / profile fields (gender starts strictly null!)
  const [name, setName] = useState('');
  const [age, setAge] = useState('');
  const [gender, setGender] = useState<Gender | null>(null);
  const [skills, setSkills] = useState<PlayerSkills>({ ...EMPTY_SKILLS });
  const [carriedInput, setCarriedInput] = useState('');
  const [editingLobby, setEditingLobby] = useState(false);
  const [showLeaveConfirm, setShowLeaveConfirm] = useState(false);

  // Planning draft & UI state
  const [draft, setDraft] = useState<DraftData>(DEFAULT_DRAFT);
  const [secretOpen, setSecretOpen] = useState(false);
  const [newSquadGoal, setNewSquadGoal] = useState('');
  const [showSquadCreate, setShowSquadCreate] = useState(false);
  const [editingSquadId, setEditingSquadId] = useState<string | null>(null);
  const [editSquadGoal, setEditSquadGoal] = useState('');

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
    if (!roomCode || !token) return;
    localStorage.setItem(STORAGE_ROOM, roomCode);
    localStorage.setItem(STORAGE_TOKEN, token);
    try {
      const saved = localStorage.getItem(draftKey(roomCode, token));
      if (saved) {
        const parsed = JSON.parse(saved) as Partial<DraftData>;
        setDraft({
          action_text: parsed.action_text || '',
          secret_intent: parsed.secret_intent || '',
        });
        if (parsed.secret_intent) setSecretOpen(true);
      }
    } catch {
      // ignore corrupted draft
    }
    void getRoomState<PlayerStateView>(roomCode, 'player', token)
      .then((data) => {
        setState(data);
        hydrateFromState(data);
        if (data.phase === 'RESOLVING') {
          wasResolvingRef.current = true;
          setLivePublicRoll(data.my_public_roll);
          setLiveSecretRoll(data.my_secret_roll);
        }
      })
      .catch((err) => {
        setError(err instanceof Error ? err.message : 'Не удалось восстановить сессию');
        setToken('');
        localStorage.removeItem(STORAGE_TOKEN);
      });
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [roomCode, token]);

  useEffect(() => {
    if (!roomCode || !token) return;
    localStorage.setItem(draftKey(roomCode, token), JSON.stringify(draft));
  }, [roomCode, token, draft]);

  const hydrateFromState = (data: PlayerStateView) => {
    setName((prev) => prev || data.me.name);
    setAge((prev) => prev || (data.me.age ? String(data.me.age) : ''));
    if (data.me.gender) setGender(data.me.gender);
    setCarriedInput((prev) => prev || data.me.carried.join(', '));
    if (data.my_submission.action_text || data.my_submission.secret_intent) {
      setDraft((prev) => ({
        action_text: prev.action_text || data.my_submission.action_text,
        secret_intent: prev.secret_intent || data.my_submission.secret_intent,
      }));
      if (data.my_submission.secret_intent) setSecretOpen(true);
    }
  };

  const handleWsState = useCallback(
    (next: PlayerStateView) => {
      if (next.phase === 'RESOLVING') {
        wasResolvingRef.current = true;
        clearRevealTimer();
        setIsRevealing(false);
        setRevealingPublicRoll(null);
        setRevealingSecretRoll(null);
        if (next.my_public_roll) setLivePublicRoll(next.my_public_roll);
        if (next.my_secret_roll) setLiveSecretRoll(next.my_secret_roll);
      } else if (
        (next.phase === 'REVIEW' || next.phase === 'EPILOGUE') &&
        wasResolvingRef.current
      ) {
        wasResolvingRef.current = false;
        clearRevealTimer();
        const hasRoll = Boolean(next.my_public_roll || next.my_secret_roll);
        if (hasRoll) {
          setRevealingPublicRoll(next.my_public_roll);
          setRevealingSecretRoll(next.my_secret_roll);
          setIsRevealing(true);
          revealTimerRef.current = window.setTimeout(() => {
            setIsRevealing(false);
            setRevealingPublicRoll(null);
            setRevealingSecretRoll(null);
            revealTimerRef.current = null;
          }, REVEAL_BEAT_MS);
        }
        setLivePublicRoll(null);
        setLiveSecretRoll(null);
      } else {
        wasResolvingRef.current = false;
        clearRevealTimer();
        setIsRevealing(false);
        setRevealingPublicRoll(null);
        setRevealingSecretRoll(null);
        setLivePublicRoll(null);
        setLiveSecretRoll(null);
      }

      setState((prev) => {
        if (prev && prev.phase === 'REVIEW' && next.phase === 'PLANNING') {
          setDraft(DEFAULT_DRAFT);
          setSecretOpen(false);
          setEditingSquadId(null);
        }
        return next;
      });
      if (next.phase !== 'PLANNING') {
        setCountdownEndsAt(null);
      }
      setError(null);
    },
    [clearRevealTimer],
  );

  const handleRollsReady = useCallback((ev: RollsReadyEvent) => {
    setLivePublicRoll(ev.my_public_roll ?? null);
    setLiveSecretRoll(ev.secret_roll ?? null);
  }, []);

  const handleCountdownStarted = useCallback((ev: CountdownStartedEvent) => {
    const parsed = Date.parse(ev.ends_at);
    setCountdownEndsAt(Number.isFinite(parsed) ? parsed : Date.now() + ev.seconds * 1000);
  }, []);

  const handleCountdownCancelled = useCallback(() => {
    setCountdownEndsAt(null);
  }, []);

  const { connected } = useRoomSocket<PlayerStateView>({
    roomCode: token ? roomCode : null,
    role: 'player',
    token: token || null,
    onState: handleWsState,
    onRollsReady: handleRollsReady,
    onCountdownStarted: handleCountdownStarted,
    onCountdownCancelled: handleCountdownCancelled,
    onError: useCallback((msg: string) => setError(msg), []),
  });

  const parseList = (raw: string, max: number) =>
    raw
      .split(',')
      .map((s) => s.trim())
      .filter(Boolean)
      .slice(0, max);

  const handleJoin = async (e: FormEvent) => {
    e.preventDefault();
    const cleanCode = roomCode.trim().toUpperCase();
    if (!cleanCode) {
      setError('Введите код комнаты');
      return;
    }
    if (!gender) {
      setError('Пожалуйста, выберите пол (М или Ж)');
      return;
    }
    setBusy(true);
    setError(null);
    try {
      const res = await joinRoom(cleanCode, {
        name: name.trim(),
        age: age ? Number(age) : null,
        gender,
        skills,
        carried: parseList(carriedInput, 8),
      });
      setRoomCode(cleanCode);
      setToken(res.player_token);
      setState(res.state);
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Не удалось войти');
    } finally {
      setBusy(false);
    }
  };

  const handleSaveProfile = async (e: FormEvent) => {
    e.preventDefault();
    if (!roomCode || !token || !gender) {
      setError('Выберите пол (М или Ж)');
      return;
    }
    setBusy(true);
    setError(null);
    try {
      const res = await updateProfile(roomCode, {
        token,
        name: name.trim(),
        age: age ? Number(age) : null,
        gender,
        skills,
        carried: parseList(carriedInput, 8),
      });
      setState(res.state);
      setEditingLobby(false);
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Не удалось сохранить анкету');
    } finally {
      setBusy(false);
    }
  };

  const handleSubmitTurn = async (isReady: boolean) => {
    if (!roomCode || !token || !state) return;
    setBusy(true);
    setError(null);
    try {
      const res = await submitTurn(roomCode, {
        token,
        squad_id: state.my_submission.squad_id,
        action_text: draft.action_text,
        secret_intent: draft.secret_intent,
        is_ready: isReady,
      });
      setState(res.state);
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Ошибка отправки хода');
    } finally {
      setBusy(false);
    }
  };

  const handleConfirmLeave = async () => {
    if (!roomCode || !token) return;
    setBusy(true);
    setError(null);
    try {
      await leaveRoom(roomCode, token);
      localStorage.removeItem(draftKey(roomCode, token));
      localStorage.removeItem(STORAGE_TOKEN);
      setShowLeaveConfirm(false);
      setToken('');
      setState(null);
      setDraft(DEFAULT_DRAFT);
      window.history.replaceState({}, '', roomCode ? `/play?room=${roomCode}` : '/play');
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Не удалось выйти из комнаты');
      setShowLeaveConfirm(false);
    } finally {
      setBusy(false);
    }
  };

  // ------------------------------------------------------------------
  // JOIN FORM (unauthenticated)
  // ------------------------------------------------------------------
  if (!token || !state) {
    return (
      <div className="min-h-screen bg-void pb-10">
        <HeaderBar title="ПУСТОЙ МИР · ИГРОК" roomCode={roomCode || null} />
        <main className="mx-auto max-w-md px-4 py-6 space-y-5">
          <div>
            <h1 className="text-2xl font-bold text-slate-50">Вход в партию</h1>
            <p className="text-sm text-mist mt-1">
              Заполните анкету себя настоящего — данные сохранятся на этом телефоне.
            </p>
          </div>

          {error && (
            <div className="rounded-xl border border-crimson/50 bg-crimson/10 px-3.5 py-2.5 text-sm text-rose-200">
              {error}
            </div>
          )}

          <form onSubmit={handleJoin} className="card p-5 space-y-4">
            <label className="block space-y-1 text-sm">
              <span className="text-mist">Код комнаты</span>
              <input
                required
                value={roomCode}
                onChange={(e) => setRoomCode(e.target.value.toUpperCase())}
                placeholder="ABCDEF"
                className="w-full font-mono text-lg tracking-[0.18em] uppercase"
              />
            </label>

            <div className="grid grid-cols-3 gap-3">
              <label className="col-span-2 block space-y-1 text-sm">
                <span className="text-mist">Имя / ник</span>
                <input
                  required
                  value={name}
                  onChange={(e) => setName(e.target.value)}
                  placeholder="Алексей"
                  className="w-full"
                />
              </label>
              <label className="block space-y-1 text-sm">
                <span className="text-mist">Возраст</span>
                <input
                  type="number"
                  min={10}
                  max={99}
                  value={age}
                  onChange={(e) => setAge(e.target.value)}
                  placeholder="27"
                  className="w-full"
                />
              </label>
            </div>

            <div className="space-y-1.5">
              <div className="text-xs text-mist">Пол</div>
              <div className="grid grid-cols-2 gap-2">
                {(['M', 'F'] as Gender[]).map((g) => (
                  <button
                    key={g}
                    type="button"
                    onClick={() => setGender(g)}
                    className={`btn ${
                      gender === g
                        ? 'bg-amberlamp/20 border border-amberlamp text-amber-100'
                        : 'bg-panel border border-edge text-mist'
                    }`}
                  >
                    {g === 'M' ? 'Мужчина (М)' : 'Женщина (Ж)'}
                  </button>
                ))}
              </div>
              {!gender && (
                <p className="text-[11px] text-amber-300">Выберите М или Ж, чтобы продолжить.</p>
              )}
            </div>

            <div className="space-y-2">
              <div className="text-sm text-mist">Навыки (0–3)</div>
              <div className="grid grid-cols-2 gap-2">
                {SKILL_KEYS.map((sk) => (
                  <div key={sk} className="panel px-3 py-2 flex items-center justify-between gap-2">
                    <span className="text-xs text-slate-200 truncate">{SKILL_LABELS[sk]}</span>
                    <div className="flex items-center gap-1.5">
                      <button
                        type="button"
                        onClick={() =>
                          setSkills((prev) => ({
                            ...prev,
                            [sk]: Math.max(0, prev[sk] - 1),
                          }))
                        }
                        className="h-7 w-7 rounded-lg border border-edge bg-void text-slate-200 font-bold"
                      >
                        −
                      </button>
                      <span className="w-4 text-center font-mono text-sm font-bold text-amber-200">
                        {skills[sk]}
                      </span>
                      <button
                        type="button"
                        onClick={() =>
                          setSkills((prev) => ({
                            ...prev,
                            [sk]: Math.min(3, prev[sk] + 1),
                          }))
                        }
                        className="h-7 w-7 rounded-lg border border-edge bg-void text-slate-200 font-bold"
                      >
                        +
                      </button>
                    </div>
                  </div>
                ))}
              </div>
            </div>

            <label className="block space-y-1 text-sm">
              <span className="text-mist">Вещи в сумке (до 8 через запятую)</span>
              <input
                value={carriedInput}
                onChange={(e) => setCarriedInput(e.target.value)}
                placeholder="Телефон, ключи, нож, фонарик"
                className="w-full"
              />
            </label>

            <button
              type="submit"
              disabled={busy || !gender}
              className="btn-primary w-full text-base"
            >
              {busy ? <Loader2 className="h-5 w-5 animate-spin" /> : 'Войти в комнату'}
            </button>
          </form>
        </main>
      </div>
    );
  }

  // ------------------------------------------------------------------
  // AUTHENTICATED VIEW
  // ------------------------------------------------------------------
  const mySquad = state.my_submission.squad_id
    ? state.squads.find((s) => s.id === state.my_submission.squad_id) || null
    : null;
  const playersMap = new Map(state.players.map((p) => [p.id, p]));
  const myLocation = state.locations.find((loc) => loc.id === state.me.location_id) || null;
  const myLocationOccupants = myLocation
    ? state.players.filter((p) => p.location_id === myLocation.id)
    : [];
  const hasSubmittedText = Boolean(
    state.my_submission.action_text.trim() || state.my_submission.secret_intent.trim(),
  );

  return (
    <div className="min-h-screen bg-void pb-10">
      <HeaderBar
        title={state.me.name}
        roomCode={state.room_code}
        connected={connected}
        showConnection
        rightSlot={
          <button
            type="button"
            onClick={() => setShowLeaveConfirm(true)}
            className="rounded-xl border border-edge bg-panel px-2.5 py-1.5 text-xs text-mist hover:text-slate-100"
          >
            Выйти
          </button>
        }
      />

      {showLeaveConfirm && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/70 px-4">
          <div className="card w-full max-w-sm p-5 space-y-4">
            <h3 className="text-lg font-bold text-slate-50">Выход из игры</h3>
            <p className="text-sm text-slate-200 leading-relaxed">
              {state.phase === 'LOBBY'
                ? 'Вы уверены, что хотите выйти из комнаты?'
                : 'Вы уверены, что хотите выйти? Персонаж будет помечен как AFK.'}
            </p>
            <div className="grid grid-cols-2 gap-2.5">
              <button
                type="button"
                disabled={busy}
                onClick={() => setShowLeaveConfirm(false)}
                className="btn-secondary"
              >
                Отмена
              </button>
              <button
                type="button"
                disabled={busy}
                onClick={() => void handleConfirmLeave()}
                className="btn-danger"
              >
                {busy ? <Loader2 className="h-4 w-4 animate-spin" /> : 'Выйти'}
              </button>
            </div>
          </div>
        </div>
      )}

      <main className="mx-auto max-w-md px-4 py-5 space-y-4">
        <div className="flex items-center justify-between gap-2 text-xs">
          <span className="badge border-amberlamp/40 bg-amberlamp/15 text-amber-200">
            {PHASE_LABEL[state.phase]} · Ход{' '}
            {state.phase === 'PLANNING' ? state.planning_turn : state.turn}
          </span>
          <span className="text-mist font-mono">
            {stepHoursLabel(state.current_step_hours)} · {state.temperature_c}°C
          </span>
        </div>

        {error && (
          <div className="rounded-xl border border-crimson/50 bg-crimson/10 px-3.5 py-2.5 text-sm text-rose-200">
            {error}
          </div>
        )}

        {/* Prominent 5-second countdown alert with instant Cancel button */}
        {state.phase === 'PLANNING' && countdownRemaining > 0 && (
          <div className="rounded-2xl border-2 border-amberlamp bg-amberlamp/20 p-4 space-y-3 text-center">
            <div className="flex items-center justify-center gap-2 text-amber-100 font-bold text-base">
              <Timer className="h-5 w-5 text-amberlamp" />
              Запуск хода через {countdownRemaining}…
            </div>
            {state.my_submission.is_ready && (
              <button
                type="button"
                disabled={busy}
                onClick={() => void handleSubmitTurn(false)}
                className="btn-danger w-full font-semibold"
              >
                <X className="h-4 w-4" />
                Отменить готовность
              </button>
            )}
          </div>
        )}

        {/* LOBBY */}
        {state.phase === 'LOBBY' && (
          <div className="card p-5 space-y-4">
            <div className="flex items-center justify-between">
              <h2 className="text-lg font-bold text-slate-50">Ожидаем старт на общем экране</h2>
              <button
                type="button"
                onClick={() => {
                  setSkills(state.me.skills);
                  setEditingLobby((v) => !v);
                }}
                className="text-xs text-amberlamp underline"
              >
                {editingLobby ? 'Скрыть' : 'Изменить анкету'}
              </button>
            </div>

            {!editingLobby ? (
              <div className="space-y-3 text-sm">
                <div className="panel p-3.5 space-y-1">
                  <div className="font-semibold text-slate-100">
                    {state.me.name} ({state.me.gender === 'M' ? 'М' : state.me.gender === 'F' ? 'Ж' : '—'})
                  </div>
                  <div className="text-xs text-slate-300">
                    В сумке ({state.me.carried.length}/8):{' '}
                    {state.me.carried.join(', ') || 'пусто'}
                  </div>
                </div>
                <div className="text-xs text-mist text-center">
                  В комнате игроков: {state.players.length}
                </div>
              </div>
            ) : (
              <form onSubmit={handleSaveProfile} className="space-y-3">
                <input
                  value={name}
                  onChange={(e) => setName(e.target.value)}
                  placeholder="Имя"
                  className="w-full"
                />
                <div className="grid grid-cols-2 gap-2">
                  {(['M', 'F'] as Gender[]).map((g) => (
                    <button
                      key={g}
                      type="button"
                      onClick={() => setGender(g)}
                      className={`btn py-2 text-xs ${
                        gender === g
                          ? 'bg-amberlamp/20 border border-amberlamp text-amber-100'
                          : 'bg-panel border border-edge text-mist'
                      }`}
                    >
                      {g === 'M' ? 'Мужчина (М)' : 'Женщина (Ж)'}
                    </button>
                  ))}
                </div>
                <input
                  value={carriedInput}
                  onChange={(e) => setCarriedInput(e.target.value)}
                  placeholder="Вещи в сумке (до 8)"
                  className="w-full"
                />
                <div className="grid grid-cols-2 gap-2">
                  {SKILL_KEYS.map((sk) => (
                    <div key={sk} className="panel px-2.5 py-1.5 flex items-center justify-between">
                      <span className="text-xs text-mist">{SKILL_LABELS[sk]}</span>
                      <div className="flex items-center gap-1">
                        <button
                          type="button"
                          onClick={() =>
                            setSkills((s) => ({ ...s, [sk]: Math.max(0, s[sk] - 1) }))
                          }
                          className="h-6 w-6 rounded border border-edge bg-void"
                        >
                          −
                        </button>
                        <span className="w-4 text-center font-mono text-xs">{skills[sk]}</span>
                        <button
                          type="button"
                          onClick={() =>
                            setSkills((s) => ({ ...s, [sk]: Math.min(3, s[sk] + 1) }))
                          }
                          className="h-6 w-6 rounded border border-edge bg-void"
                        >
                          +
                        </button>
                      </div>
                    </div>
                  ))}
                </div>
                <button type="submit" disabled={busy || !gender} className="btn-primary w-full">
                  Сохранить
                </button>
              </form>
            )}
          </div>
        )}

        {/* PLANNING — ACTIVE PLAYER */}
        {state.phase === 'PLANNING' && state.me.status === 'active' && (
          <div className="space-y-4">
            {/* Squad selector */}
            <div className="card p-4 space-y-3">
              <div className="flex items-center justify-between">
                <span className="text-sm font-semibold text-slate-100 flex items-center gap-1.5">
                  <Users className="h-4 w-4 text-amberlamp" />
                  Отряд (+3 за помощника)
                </span>
                {!mySquad && (
                  <button
                    type="button"
                    onClick={() => setShowSquadCreate((v) => !v)}
                    className="inline-flex items-center gap-1 text-xs text-amberlamp"
                  >
                    <Plus className="h-3.5 w-3.5" />
                    Создать отряд
                  </button>
                )}
              </div>

              {showSquadCreate && !mySquad && (
                <div className="flex gap-2">
                  <input
                    maxLength={200}
                    value={newSquadGoal}
                    onChange={(e) => setNewSquadGoal(e.target.value)}
                    placeholder="Цель отряда (до 200 симв.)"
                    className="flex-1 text-sm"
                  />
                  <button
                    type="button"
                    disabled={busy || !newSquadGoal.trim()}
                    onClick={async () => {
                      setBusy(true);
                      setError(null);
                      try {
                        const res = await createSquad(roomCode, token, newSquadGoal.trim());
                        setState(res.state);
                        setNewSquadGoal('');
                        setShowSquadCreate(false);
                      } catch (err) {
                        setError(err instanceof Error ? err.message : 'Ошибка создания отряда');
                      } finally {
                        setBusy(false);
                      }
                    }}
                    className="btn-primary px-3"
                  >
                    Ок
                  </button>
                </div>
              )}

              <div className="space-y-2">
                <button
                  type="button"
                  disabled={busy}
                  onClick={async () => {
                    if (!mySquad) return;
                    setBusy(true);
                    try {
                      const res = await joinSquad(roomCode, token, null);
                      setState(res.state);
                    } finally {
                      setBusy(false);
                    }
                  }}
                  className={`w-full rounded-xl border px-3 py-2 text-left text-sm flex items-center justify-between ${
                    !mySquad
                      ? 'border-amberlamp bg-amberlamp/15 text-amber-100'
                      : 'border-edge bg-panel text-mist'
                  }`}
                >
                  <span>Соло (свой бросок d100)</span>
                  {!mySquad && <CheckCircle2 className="h-4 w-4 text-amberlamp" />}
                </button>

                {state.squads.map((sq) => {
                  const isMine = mySquad?.id === sq.id;
                  const isCreator = sq.creator_player_id === state.me.id;
                  const members = state.readiness.filter((r) => r.squad_id === sq.id);
                  const isEditingThis = editingSquadId === sq.id;

                  return (
                    <div
                      key={sq.id}
                      className={`rounded-xl border px-3 py-2.5 space-y-2 ${
                        isMine
                          ? 'border-amberlamp bg-amberlamp/15 text-amber-100'
                          : 'border-edge bg-panel text-slate-200'
                      }`}
                    >
                      <div className="flex items-start justify-between gap-2">
                        {isEditingThis ? (
                          <div className="flex-1 flex gap-1.5">
                            <input
                              maxLength={200}
                              value={editSquadGoal}
                              onChange={(e) => setEditSquadGoal(e.target.value)}
                              className="flex-1 py-1.5 px-2.5 text-xs"
                              placeholder="Новая цель отряда (до 200 симв.)"
                            />
                            <button
                              type="button"
                              disabled={busy || !editSquadGoal.trim()}
                              onClick={async () => {
                                setBusy(true);
                                setError(null);
                                try {
                                  const res = await editSquad(
                                    roomCode,
                                    sq.id,
                                    token,
                                    editSquadGoal.trim(),
                                  );
                                  setState(res.state);
                                  setEditingSquadId(null);
                                } catch (err) {
                                  setError(
                                    err instanceof Error ? err.message : 'Ошибка редактирования',
                                  );
                                } finally {
                                  setBusy(false);
                                }
                              }}
                              className="btn-primary py-1 px-2.5 text-xs min-h-[32px]"
                            >
                              Ок
                            </button>
                            <button
                              type="button"
                              onClick={() => setEditingSquadId(null)}
                              className="btn-secondary py-1 px-2 text-xs min-h-[32px]"
                            >
                              <X className="h-3.5 w-3.5" />
                            </button>
                          </div>
                        ) : (
                          <button
                            type="button"
                            disabled={busy || isMine}
                            onClick={async () => {
                              setBusy(true);
                              try {
                                const res = await joinSquad(roomCode, token, sq.id);
                                setState(res.state);
                              } finally {
                                setBusy(false);
                              }
                            }}
                            className="flex-1 text-left text-sm"
                          >
                            <div className="font-medium">{sq.goal_text}</div>
                            <div className="text-[11px] opacity-75">
                              {isMine ? 'Вы в этом отряде' : 'Нажмите, чтобы присоединиться'}
                            </div>
                          </button>
                        )}

                        {isCreator && !isEditingThis && (
                          <div className="flex items-center gap-1 shrink-0">
                            <button
                              type="button"
                              disabled={busy}
                              onClick={() => {
                                setEditingSquadId(sq.id);
                                setEditSquadGoal(sq.goal_text);
                              }}
                              className="p-1.5 text-amber-200 hover:bg-amberlamp/20 rounded-lg"
                              title="Изменить цель отряда"
                            >
                              <Edit3 className="h-4 w-4" />
                            </button>
                            <button
                              type="button"
                              disabled={busy}
                              onClick={async () => {
                                setBusy(true);
                                try {
                                  const res = await deleteSquad(roomCode, sq.id, token);
                                  setState(res.state);
                                } finally {
                                  setBusy(false);
                                }
                              }}
                              className="p-1.5 text-rose-300 hover:bg-crimson/20 rounded-lg"
                              title="Распустить отряд"
                            >
                              <Trash2 className="h-4 w-4" />
                            </button>
                          </div>
                        )}
                      </div>

                      {members.length > 0 && (
                        <div className="flex flex-wrap gap-1.5 pt-1 border-t border-edge/60">
                          {members.map((m) => {
                            const mp = playersMap.get(m.player_id);
                            const canKick = isCreator && m.player_id !== state.me.id;
                            return (
                              <span
                                key={m.player_id}
                                className="inline-flex items-center gap-1 rounded-full border border-edge bg-void/80 px-2 py-0.5 text-[11px] text-slate-200"
                              >
                                <span>{mp?.name || m.player_id}</span>
                                {canKick && (
                                  <button
                                    type="button"
                                    disabled={busy}
                                    onClick={async () => {
                                      setBusy(true);
                                      setError(null);
                                      try {
                                        const res = await kickFromSquad(
                                          roomCode,
                                          sq.id,
                                          token,
                                          m.player_id,
                                        );
                                        setState(res.state);
                                      } catch (err) {
                                        setError(
                                          err instanceof Error
                                            ? err.message
                                            : 'Ошибка исключения',
                                        );
                                      } finally {
                                        setBusy(false);
                                      }
                                    }}
                                    className="text-rose-300 hover:text-rose-100 font-bold leading-none ml-0.5"
                                    title="Исключить из отряда"
                                  >
                                    ×
                                  </button>
                                )}
                              </span>
                            );
                          })}
                        </div>
                      )}
                    </div>
                  );
                })}
              </div>
            </div>

            {/* Action & collapsible secret_intent */}
            <div className="card p-4 space-y-4">
              <label className="block space-y-1.5 text-sm">
                <span className="text-slate-200 font-medium">
                  {mySquad ? 'Уточнение роли (необязательно)' : 'Ваше действие (обязательно)'}
                </span>
                <textarea
                  rows={3}
                  maxLength={mySquad ? 300 : 400}
                  value={draft.action_text}
                  onChange={(e) => setDraft((d) => ({ ...d, action_text: e.target.value }))}
                  placeholder={
                    mySquad
                      ? 'Уточни свою роль или оставь пустым, чтобы просто помогать отряду'
                      : 'Описываю, что делаю на этом ходу...'
                  }
                  className="w-full"
                />
                <div className="text-right text-[11px] font-mono text-mist">
                  {draft.action_text.length}/{mySquad ? 300 : 400}
                </div>
              </label>

              {/* Collapsible secret_intent */}
              <div className="rounded-xl border border-amberlamp/35 bg-void overflow-hidden">
                <button
                  type="button"
                  onClick={() => setSecretOpen((v) => !v)}
                  className="w-full flex items-center justify-between px-3.5 py-3 text-sm text-amber-200"
                >
                  <span className="flex items-center gap-2 font-medium">
                    <Lock className="h-4 w-4" />
                    Секретное действие
                    <span className="text-[11px] font-mono text-rose-300">
                      ({mySquad ? '−3 отряду' : '−10 соло'})
                    </span>
                  </span>
                  {secretOpen ? (
                    <ChevronUp className="h-4 w-4" />
                  ) : (
                    <ChevronDown className="h-4 w-4" />
                  )}
                </button>
                {secretOpen && (
                  <div className="px-3.5 pb-3.5 space-y-1.5">
                    <p className="text-[11px] text-mist">
                      Видно только вам. Даёт{' '}
                      <strong className="text-rose-300">
                        {mySquad ? '−3 к общему броску отряда' : '−10 к броску основного хода'}
                      </strong>
                      .
                    </p>
                    <textarea
                      rows={2}
                      maxLength={300}
                      value={draft.secret_intent}
                      onChange={(e) => setDraft((d) => ({ ...d, secret_intent: e.target.value }))}
                      placeholder="Тайное намерение..."
                      className="w-full text-sm border-amberlamp/40"
                    />
                    <div className="text-right text-[11px] font-mono text-mist">
                      {draft.secret_intent.length}/300
                    </div>
                  </div>
                )}
              </div>

              {state.my_submission.is_ready ? (
                <button
                  type="button"
                  disabled={busy}
                  onClick={() => void handleSubmitTurn(false)}
                  className={`w-full ${countdownRemaining > 0 ? 'btn-danger' : 'btn-secondary'}`}
                >
                  <X className="h-4 w-4" />
                  Отменить готовность
                </button>
              ) : (
                <button
                  type="button"
                  disabled={busy || (!mySquad && !draft.action_text.trim())}
                  onClick={() => void handleSubmitTurn(true)}
                  className="btn-primary w-full text-base"
                >
                  <Send className="h-4 w-4" />
                  Подтвердить ход
                </button>
              )}
            </div>
          </div>
        )}

        {/* PLANNING — DEAD OR INCAPACITATED */}
        {state.phase === 'PLANNING' && state.me.status !== 'active' && (
          <div className="card p-6 text-center space-y-2">
            <div className="text-lg font-bold text-rose-200">
              {state.me.status === 'dead' ? 'Персонаж погиб' : 'Вы без сознания'}
            </div>
            <p className="text-sm text-mist">
              {state.me.status === 'dead'
                ? 'Смерть окончательна — вы можете наблюдать за общей сводкой каждого хода на этом и на общем экране.'
                : 'Нужна помощь союзников или время на восстановление.'}
            </p>
          </div>
        )}

        {/* RESOLVING or REVEAL BEAT */}
        {(state.phase === 'RESOLVING' || isRevealing) && (
          <div className={`card p-5 space-y-4 ${isRevealing ? 'border-amberlamp/50' : ''}`}>
            <div className="flex items-center gap-3">
              {isRevealing ? (
                <CheckCircle2 className="h-6 w-6 text-amberlamp shrink-0" />
              ) : (
                <Loader2 className="h-6 w-6 animate-spin text-amberlamp shrink-0" />
              )}
              <div>
                <div className="font-semibold text-slate-50">
                  {isRevealing ? 'Кубики остановились!' : 'ИИ думает...'}
                </div>
                <div className="text-xs text-mist">
                  {isRevealing ? 'Открываем итоги хода…' : 'А кубик пока кидается...'}
                </div>
              </div>
            </div>

            {((isRevealing ? revealingPublicRoll : livePublicRoll) || state.my_public_roll) && (
              <DiceCard
                roll={(isRevealing ? revealingPublicRoll : livePublicRoll || state.my_public_roll)!}
                rolling={!isRevealing}
                justRevealed={isRevealing}
              />
            )}

            {((isRevealing ? revealingSecretRoll : liveSecretRoll) || state.my_secret_roll) && (
              <DiceCard
                roll={(isRevealing ? revealingSecretRoll : liveSecretRoll || state.my_secret_roll)!}
                privateBadge
                rolling={!isRevealing}
                justRevealed={isRevealing}
              />
            )}
          </div>
        )}

        {/* REVIEW */}
        {state.phase === 'REVIEW' && !isRevealing && (
          <div className="space-y-4">
            {state.me.status === 'dead' && (
              <div className="rounded-xl border border-rose-500/40 bg-rose-500/10 px-4 py-2.5 text-center text-sm text-rose-200 font-medium">
                Персонаж погиб · режим наблюдателя
              </div>
            )}

            {/* Muted block: own submitted action & secret_intent */}
            {hasSubmittedText && (
              <div className="rounded-xl border border-edge bg-surface/60 p-3.5 space-y-1.5 text-xs text-mist">
                <div className="font-semibold uppercase tracking-wider text-slate-400">
                  Твоя заявка в этом ходу
                </div>
                {state.my_submission.action_text.trim() && (
                  <p className="text-slate-300 leading-relaxed">
                    {state.my_submission.action_text}
                  </p>
                )}
                {state.my_submission.secret_intent.trim() && (
                  <p className="text-amber-200/80 flex items-start gap-1.5">
                    <Lock className="h-3.5 w-3.5 shrink-0 mt-0.5" />
                    <span>{state.my_submission.secret_intent}</span>
                  </p>
                )}
              </div>
            )}

            {state.my_private_note && (
              <div className="rounded-2xl border border-amberlamp/40 bg-amberlamp/10 p-4 space-y-1">
                <div className="text-xs font-semibold uppercase tracking-wider text-amberlamp flex items-center gap-1.5">
                  <Lock className="h-3.5 w-3.5" />
                  Личная заметка
                </div>
                <p className="text-sm text-slate-100 leading-relaxed">{state.my_private_note}</p>
              </div>
            )}

            {/* Structured delta card incl. items_overflowed warning */}
            {state.my_turn_delta && <TurnDeltaCard delta={state.my_turn_delta} />}

            {/* Full personal rolls (nat + modifiers breakdown) */}
            {state.my_public_roll && <DiceCard roll={state.my_public_roll} />}
            {state.my_secret_roll && (
              <DiceCard roll={state.my_secret_roll} privateBadge />
            )}

            {state.last_narrative && (
              <div className="card p-4 space-y-2.5">
                {state.last_random_event_tone && (
                  <span className={`badge ${EVENT_TONE_CLASS[state.last_random_event_tone]}`}>
                    Случайное событие: {EVENT_TONE_LABEL[state.last_random_event_tone]}
                  </span>
                )}
                <h3 className="font-bold text-slate-50">{state.last_narrative.headline}</h3>
                <p className="text-sm text-slate-300 leading-relaxed">
                  {state.last_narrative.public_summary}
                </p>
                {state.last_infra_changes.length > 0 && (
                  <div className="rounded-xl border border-edge bg-void/70 px-3 py-2 text-xs space-y-1">
                    <div className="font-semibold text-mist">Изменения мира</div>
                    <ul className="space-y-0.5 text-slate-200">
                      {state.last_infra_changes.map((ch, idx) => (
                        <li key={`${ch.field}-${idx}`}>
                          <span className="text-mist">{ch.label}:</span>{' '}
                          {ch.before
                            ? `${formatInfraValue(ch.field, ch.before)} → ${formatInfraValue(ch.field, ch.after)}`
                            : formatInfraValue(ch.field, ch.after)}
                        </li>
                      ))}
                    </ul>
                  </div>
                )}
              </div>
            )}
          </div>
        )}

        {/* EPILOGUE */}
        {state.phase === 'EPILOGUE' && !isRevealing && state.epilogue && (
          <div className="card p-5 space-y-3 border-amberlamp/40">
            <div className="text-xs uppercase tracking-wider text-amberlamp font-semibold">
              Эпилог
            </div>
            <h2 className="text-xl font-bold text-slate-50">{state.epilogue.title}</h2>
            <p className="text-sm text-slate-200 leading-relaxed">{state.epilogue.group_fate}</p>
            {state.epilogue.player_fates
              .filter((pf) => pf.player_id === state.me.id)
              .map((mine) => (
                <div key={mine.player_id} className="panel p-3.5 space-y-1">
                  <div className="font-semibold text-amber-200">{mine.name}</div>
                  <p className="text-sm text-slate-200">{mine.fate}</p>
                </div>
              ))}
          </div>
        )}

        {/* Character Card */}
        <div className="card p-4 space-y-3">
          <div className="flex items-center justify-between text-sm">
            <span className="font-semibold text-slate-100">{state.me.name}</span>
            <div className="flex items-center gap-3 font-mono text-xs">
              <span className="flex items-center gap-1 text-emerald-300">
                <Heart className="h-3.5 w-3.5" />
                {state.me.hp}
              </span>
              <span className="flex items-center gap-1 text-amber-200">
                <Shield className="h-3.5 w-3.5" />
                Стресс {state.me.stress}
              </span>
            </div>
          </div>

          {state.me.injuries.length > 0 && (
            <div className="flex flex-wrap gap-1.5">
              {state.me.injuries.map((inj) => (
                <span
                  key={inj.id}
                  className="badge border-crimson/50 bg-crimson/15 text-rose-200"
                >
                  {inj.name} ({inj.hours_remaining}ч)
                </span>
              ))}
            </div>
          )}

          <div className="grid grid-cols-3 gap-1.5 text-xs">
            {SKILL_KEYS.map((sk) => (
              <div key={sk} className="panel px-2 py-1.5 flex items-center justify-between">
                <span className="text-mist truncate">{SKILL_LABELS[sk]}</span>
                <span className="font-mono font-semibold text-amber-200">
                  {state.me.skills[sk]}
                </span>
              </div>
            ))}
          </div>

          <div className="text-xs text-mist">
            <span className="text-slate-300 font-medium">
              В сумке ({state.me.carried.length}/8):{' '}
            </span>
            {state.me.carried.length > 0 ? state.me.carried.join(', ') : 'пусто'}
          </div>
        </div>

        {/* Current Location Card (only this player's location + who is there) */}
        {myLocation && (
          <div className="card p-4 space-y-2.5">
            <div className="flex items-start justify-between gap-2">
              <div className="min-w-0">
                <div className="text-[11px] font-semibold uppercase tracking-wider text-mist flex items-center gap-1">
                  <MapPin className="h-3.5 w-3.5 text-amberlamp shrink-0" />
                  Твоя локация
                </div>
                <div className="flex items-center gap-1.5 flex-wrap mt-0.5">
                  <span className="text-sm font-semibold text-slate-50">{myLocation.name}</span>
                  {myLocation.is_base && (
                    <span className="badge border-amberlamp/40 bg-amberlamp/15 text-amber-200">
                      База
                    </span>
                  )}
                </div>
                {myLocation.distance_note && (
                  <div className="text-xs text-mist">{myLocation.distance_note}</div>
                )}
              </div>
            </div>

            {myLocationOccupants.length > 0 && (
              <div className="space-y-1">
                <div className="text-[11px] text-mist">Сейчас здесь:</div>
                <div className="flex flex-wrap gap-1.5">
                  {myLocationOccupants.map((occ) => (
                    <span
                      key={occ.id}
                      className={`badge ${
                        occ.status === 'dead'
                          ? 'border-slate-700 bg-void/60 text-slate-500 line-through'
                          : occ.is_afk
                          ? 'border-slate-500/40 bg-slate-800/70 text-slate-300'
                          : occ.id === state.me.id
                          ? 'border-amberlamp/50 bg-amberlamp/15 text-amber-100'
                          : 'border-sky-400/35 bg-sky-500/10 text-sky-100'
                      }`}
                    >
                      {occ.name}
                      {occ.status === 'dead'
                        ? ' (погиб)'
                        : occ.is_afk
                        ? ' (AFK)'
                        : ''}
                    </span>
                  ))}
                </div>
              </div>
            )}

            <div className="flex flex-wrap gap-1.5">
              <span className={`badge ${RESOURCE_LEVEL_CLASS[myLocation.food_level]}`}>
                Еда: {RESOURCE_LEVEL_LABEL[myLocation.food_level]}
              </span>
              <span className={`badge ${RESOURCE_LEVEL_CLASS[myLocation.water_level]}`}>
                Вода: {RESOURCE_LEVEL_LABEL[myLocation.water_level]}
              </span>
              <span className={`badge ${RESOURCE_LEVEL_CLASS[myLocation.meds_level]}`}>
                Мед.: {RESOURCE_LEVEL_LABEL[myLocation.meds_level]}
              </span>
            </div>

            <div className="text-xs text-mist space-y-0.5">
              <div>
                Тепло: {SOURCE_LABEL[myLocation.heat_source] || myLocation.heat_source} · Вода:{' '}
                {SOURCE_LABEL[myLocation.water_source] || myLocation.water_source} · Свет:{' '}
                {SOURCE_LABEL[myLocation.power_source] || myLocation.power_source}
              </div>
              {myLocation.stash.length > 0 && (
                <div className="text-slate-300">
                  На месте: {myLocation.stash.join(', ')}
                </div>
              )}
            </div>
          </div>
        )}
      </main>
    </div>
  );
}

import { useCallback, useEffect, useMemo, useState, type FormEvent } from 'react';
import {
  CheckCircle2,
  ChevronDown,
  ChevronUp,
  Dog,
  Heart,
  Loader2,
  Lock,
  Plus,
  Send,
  Shield,
  Sparkles,
  Trash2,
  Users,
  X,
} from 'lucide-react';
import {
  createSquad,
  deleteSquad,
  getRoomState,
  joinRoom,
  joinSquad,
  submitTurn,
  updateProfile,
} from '../api';
import { DiceCard } from '../components/DiceCard';
import { HeaderBar } from '../components/HeaderBar';
import {
  PHASE_LABEL,
  ROLE_TAGS,
  SKILL_KEYS,
  SKILL_LABELS,
  stepHoursLabel,
} from '../labels';
import type {
  DogStateView,
  Gender,
  PlayerSkills,
  PlayerStateView,
  PlayStateView,
  RollResult,
  RollsReadyEvent,
} from '../types';
import { useRoomSocket } from '../useRoomSocket';

const STORAGE_ROOM = 'ew_play_room';
const STORAGE_TOKEN = 'ew_play_token';

interface DraftData {
  action_text: string;
  secret_intent: string;
  role_tag: string;
  dog_sense_mode: 'hint' | 'buff';
  dog_sense_target_id: string;
}

const DEFAULT_DRAFT: DraftData = {
  action_text: '',
  secret_intent: '',
  role_tag: 'Помогаю',
  dog_sense_mode: 'hint',
  dog_sense_target_id: '',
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

export function PlayPage() {
  const initialParams = useMemo(() => {
    const p = new URLSearchParams(window.location.search);
    const urlRoom = (p.get('room') || '').toUpperCase().trim();
    const urlToken = (p.get('token') || '').trim();
    const room = urlRoom || (localStorage.getItem(STORAGE_ROOM) || '').toUpperCase().trim();
    const token = urlToken || (localStorage.getItem(STORAGE_TOKEN) || '').trim();
    return { room, token, hasUrlToken: Boolean(urlToken) };
  }, []);

  const [roomCode, setRoomCode] = useState(initialParams.room);
  const [token, setToken] = useState(initialParams.hasUrlToken ? initialParams.token : (initialParams.room === (localStorage.getItem(STORAGE_ROOM) || '').toUpperCase().trim() ? initialParams.token : ''));
  const [state, setState] = useState<PlayStateView | null>(null);
  const [livePublicRoll, setLivePublicRoll] = useState<RollResult | null>(null);
  const [liveSecretRoll, setLiveSecretRoll] = useState<RollResult | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  // Join / profile fields
  const [name, setName] = useState('');
  const [age, setAge] = useState('');
  const [gender, setGender] = useState<Gender>('M');
  const [traitsInput, setTraitsInput] = useState('');
  const [personalGoal, setPersonalGoal] = useState('');
  const [skills, setSkills] = useState<PlayerSkills>({ ...EMPTY_SKILLS });
  const [carriedInput, setCarriedInput] = useState('');
  const [editingLobby, setEditingLobby] = useState(false);

  // Dog profile fields
  const [dogNameInput, setDogNameInput] = useState('');
  const [dogDescInput, setDogDescInput] = useState('');

  // Planning draft & UI state
  const [draft, setDraft] = useState<DraftData>(DEFAULT_DRAFT);
  const [secretOpen, setSecretOpen] = useState(false);
  const [newSquadGoal, setNewSquadGoal] = useState('');
  const [showSquadCreate, setShowSquadCreate] = useState(false);

  // Load draft from localStorage when session ready
  useEffect(() => {
    if (!roomCode || !token) return;
    localStorage.setItem(STORAGE_ROOM, roomCode);
    localStorage.setItem(STORAGE_TOKEN, token);
    try {
      const saved = localStorage.getItem(draftKey(roomCode, token));
      if (saved) {
        const parsed = JSON.parse(saved) as Partial<DraftData>;
        setDraft({ ...DEFAULT_DRAFT, ...parsed });
        if (parsed.secret_intent) setSecretOpen(true);
      }
    } catch {
      // ignore corrupted draft
    }
    void getRoomState<PlayStateView>(roomCode, 'player', token)
      .then((data) => {
        setState(data);
        hydrateFromState(data);
      })
      .catch((err) => {
        setError(err instanceof Error ? err.message : 'Не удалось восстановить сессию');
        setToken('');
        localStorage.removeItem(STORAGE_TOKEN);
      });
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [roomCode, token]);

  // Persist draft on change
  useEffect(() => {
    if (!roomCode || !token) return;
    localStorage.setItem(draftKey(roomCode, token), JSON.stringify(draft));
  }, [roomCode, token, draft]);

  const hydrateFromState = (data: PlayStateView) => {
    if (data.role_view === 'dog') {
      setDogNameInput((prev) => prev || data.me.dog_name || '');
      setDogDescInput((prev) => prev || data.me.dog_description || '');
      if (data.my_submission.action_text || data.my_submission.dog_sense_mode) {
        setDraft((prev) => ({
          ...prev,
          action_text: prev.action_text || data.my_submission.action_text,
          dog_sense_mode: data.my_submission.dog_sense_mode || prev.dog_sense_mode,
          dog_sense_target_id:
            data.my_submission.dog_sense_target_id || prev.dog_sense_target_id,
        }));
      }
    } else {
      setName((prev) => prev || data.me.name);
      setAge((prev) => prev || (data.me.age ? String(data.me.age) : ''));
      if (data.me.gender) setGender(data.me.gender);
      setTraitsInput((prev) => prev || data.me.traits.join(', '));
      setPersonalGoal((prev) => prev || data.me.personal_goal || '');
      setCarriedInput((prev) => prev || data.me.carried.join(', '));
      if (data.my_submission.action_text || data.my_submission.secret_intent) {
        setDraft((prev) => ({
          ...prev,
          action_text: prev.action_text || data.my_submission.action_text,
          secret_intent: prev.secret_intent || data.my_submission.secret_intent,
          role_tag: data.my_submission.role_tag || prev.role_tag,
        }));
        if (data.my_submission.secret_intent) setSecretOpen(true);
      }
    }
  };

  const handleWsState = useCallback((next: PlayStateView) => {
    setState((prev) => {
      // Clear local draft on transition into a fresh PLANNING turn
      if (prev && prev.phase === 'REVIEW' && next.phase === 'PLANNING') {
        setDraft(DEFAULT_DRAFT);
        setSecretOpen(false);
        setLivePublicRoll(null);
        setLiveSecretRoll(null);
      }
      return next;
    });
    if (next.phase !== 'RESOLVING') {
      setLivePublicRoll(null);
      setLiveSecretRoll(null);
    }
    if (next.role_view === 'dog') {
      setDogNameInput((prev) => prev || next.me.dog_name || '');
      setDogDescInput((prev) => prev || next.me.dog_description || '');
    }
    setError(null);
  }, []);

  const handleRollsReady = useCallback(
    (ev: RollsReadyEvent) => {
      if (!state || state.role_view === 'dog') return;
      const mine = ev.public_rolls.find((r) => r.participant_ids.includes(state.me.id)) || null;
      setLivePublicRoll(mine);
      setLiveSecretRoll(ev.secret_roll ?? null);
    },
    [state],
  );

  const { connected } = useRoomSocket<PlayStateView>({
    roomCode: token ? roomCode : null,
    role: 'player',
    token: token || null,
    onState: handleWsState,
    onRollsReady: handleRollsReady,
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
    setBusy(true);
    setError(null);
    try {
      const res = await joinRoom(cleanCode, {
        name: name.trim(),
        age: age ? Number(age) : null,
        gender,
        traits: parseList(traitsInput, 3),
        personal_goal: personalGoal.trim() || null,
        skills,
        carried: parseList(carriedInput, 6),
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

  const handleSaveHumanProfile = async (e: FormEvent) => {
    e.preventDefault();
    if (!roomCode || !token) return;
    setBusy(true);
    setError(null);
    try {
      const res = await updateProfile(roomCode, {
        token,
        name: name.trim(),
        age: age ? Number(age) : null,
        gender,
        traits: parseList(traitsInput, 3),
        personal_goal: personalGoal.trim() || null,
        skills,
        carried: parseList(carriedInput, 6),
      });
      setState(res.state);
      setEditingLobby(false);
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Не удалось сохранить анкету');
    } finally {
      setBusy(false);
    }
  };

  const handleSaveDogProfile = async (e: FormEvent) => {
    e.preventDefault();
    if (!roomCode || !token) return;
    setBusy(true);
    setError(null);
    try {
      const res = await updateProfile(roomCode, {
        token,
        dog_name: dogNameInput.trim(),
        dog_description: dogDescInput.trim(),
      });
      setState(res.state);
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Не удалось сохранить кличку');
    } finally {
      setBusy(false);
    }
  };

  const handleSubmitTurn = async (isReady: boolean) => {
    if (!roomCode || !token || !state) return;
    setBusy(true);
    setError(null);
    try {
      if (state.role_view === 'dog') {
        const res = await submitTurn(roomCode, {
          token,
          action_text: draft.action_text,
          dog_sense_mode: draft.dog_sense_mode,
          dog_sense_target_id:
            draft.dog_sense_mode === 'buff' ? draft.dog_sense_target_id || null : null,
          is_ready: isReady,
        });
        setState(res.state);
      } else {
        const res = await submitTurn(roomCode, {
          token,
          squad_id: state.my_submission.squad_id,
          role_tag: state.my_submission.squad_id ? draft.role_tag : null,
          action_text: draft.action_text,
          secret_intent: draft.secret_intent,
          is_ready: isReady,
        });
        setState(res.state);
      }
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Ошибка отправки хода');
    } finally {
      setBusy(false);
    }
  };

  const handleLogout = () => {
    if (roomCode && token) {
      localStorage.removeItem(draftKey(roomCode, token));
    }
    localStorage.removeItem(STORAGE_TOKEN);
    setToken('');
    setState(null);
    window.history.replaceState({}, '', roomCode ? `/play?room=${roomCode}` : '/play');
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

            <label className="block space-y-1 text-sm">
              <span className="text-mist">Черты (1–3 через запятую)</span>
              <input
                value={traitsInput}
                onChange={(e) => setTraitsInput(e.target.value)}
                placeholder="Спокойный, упрямый"
                className="w-full"
              />
            </label>

            <label className="block space-y-1 text-sm">
              <span className="text-mist">Личная цель (необязательно, скрыта от ТВ)</span>
              <input
                value={personalGoal}
                onChange={(e) => setPersonalGoal(e.target.value)}
                placeholder="Добраться до дачи"
                className="w-full"
              />
            </label>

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
              <span className="text-mist">Вещи на руках (до 6 через запятую)</span>
              <input
                value={carriedInput}
                onChange={(e) => setCarriedInput(e.target.value)}
                placeholder="Телефон, ключи, нож, фонарик"
                className="w-full"
              />
            </label>

            <button type="submit" disabled={busy} className="btn-primary w-full text-base">
              {busy ? <Loader2 className="h-5 w-5 animate-spin" /> : 'Войти в комнату'}
            </button>
          </form>
        </main>
      </div>
    );
  }

  // ------------------------------------------------------------------
  // AUTHENTICATED VIEW (human or dog)
  // ------------------------------------------------------------------
  const isDog = state.role_view === 'dog';
  const dogState = isDog ? (state as DogStateView) : null;
  const humanState = !isDog ? (state as PlayerStateView) : null;
  const mySquad =
    humanState?.my_submission.squad_id
      ? state.squads.find((s) => s.id === humanState.my_submission.squad_id) || null
      : null;

  return (
    <div className="min-h-screen bg-void pb-10">
      <HeaderBar
        title={isDog ? dogState?.me.dog_name || 'СОБАКА' : humanState?.me.name || 'ИГРОК'}
        roomCode={state.room_code}
        connected={connected}
        showConnection
        rightSlot={
          <button
            type="button"
            onClick={handleLogout}
            className="rounded-xl border border-edge bg-panel px-2.5 py-1.5 text-xs text-mist hover:text-slate-100"
          >
            Выйти
          </button>
        }
      />

      <main className="mx-auto max-w-md px-4 py-5 space-y-4">
        {/* Compact status bar */}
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

        {/* LOBBY (human only) */}
        {state.phase === 'LOBBY' && humanState && (
          <div className="card p-5 space-y-4">
            <div className="flex items-center justify-between">
              <h2 className="text-lg font-bold text-slate-50">Ожидаем старт на ТВ</h2>
              <button
                type="button"
                onClick={() => {
                  setSkills(humanState.me.skills);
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
                  <div className="font-semibold text-slate-100">{humanState.me.name}</div>
                  <div className="text-xs text-mist">
                    Черты: {humanState.me.traits.join(', ') || 'нет'}
                  </div>
                  {humanState.me.personal_goal && (
                    <div className="text-xs text-amber-200">
                      Личная цель: {humanState.me.personal_goal}
                    </div>
                  )}
                  <div className="text-xs text-slate-300">
                    Вещи ({humanState.me.carried.length}/6):{' '}
                    {humanState.me.carried.join(', ') || 'пусто'}
                  </div>
                </div>
                <div className="text-xs text-mist text-center">
                  В комнате игроков: {state.players.length}
                </div>
              </div>
            ) : (
              <form onSubmit={handleSaveHumanProfile} className="space-y-3">
                <input
                  value={name}
                  onChange={(e) => setName(e.target.value)}
                  placeholder="Имя"
                  className="w-full"
                />
                <input
                  value={traitsInput}
                  onChange={(e) => setTraitsInput(e.target.value)}
                  placeholder="Черты (до 3)"
                  className="w-full"
                />
                <input
                  value={personalGoal}
                  onChange={(e) => setPersonalGoal(e.target.value)}
                  placeholder="Личная цель"
                  className="w-full"
                />
                <input
                  value={carriedInput}
                  onChange={(e) => setCarriedInput(e.target.value)}
                  placeholder="Вещи (до 6)"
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
                <button type="submit" disabled={busy} className="btn-primary w-full">
                  Сохранить
                </button>
              </form>
            )}
          </div>
        )}

        {/* PLANNING — DOG MODE */}
        {state.phase === 'PLANNING' && dogState && (
          <div className="space-y-4">
            <div className="card p-4 space-y-3 border-amberlamp/40 bg-amberlamp/5">
              <div className="flex items-center gap-2 text-amber-200 font-semibold">
                <Dog className="h-5 w-5" />
                <span>Режим собаки · бессмертный спутник</span>
              </div>
              <p className="text-xs text-mist">
                Собака не кидает кубик, не получает травм и не может умереть. Действуй в рамках
                физики животного: запахи, разведка, охрана, отвлечение.
              </p>

              <form onSubmit={handleSaveDogProfile} className="space-y-2.5">
                <input
                  value={dogNameInput}
                  onChange={(e) => setDogNameInput(e.target.value)}
                  placeholder="Кличка собаки (например, Рекс)"
                  className="w-full"
                />
                <input
                  value={dogDescInput}
                  onChange={(e) => setDogDescInput(e.target.value)}
                  placeholder="Краткое описание (порода, окрас)"
                  className="w-full"
                />
                <button type="submit" disabled={busy} className="btn-secondary w-full text-xs">
                  Сохранить кличку и описание
                </button>
              </form>
            </div>

            <div className="card p-4 space-y-4">
              <div className="space-y-2">
                <div className="text-sm font-semibold text-slate-100 flex items-center gap-1.5">
                  <Sparkles className="h-4 w-4 text-amberlamp" />
                  Выбор «Чутья» на ход
                </div>
                <div className="grid grid-cols-1 gap-2">
                  <button
                    type="button"
                    onClick={() => setDraft((d) => ({ ...d, dog_sense_mode: 'hint' }))}
                    className={`rounded-xl border p-3 text-left text-sm transition ${
                      draft.dog_sense_mode === 'hint'
                        ? 'border-amberlamp bg-amberlamp/15 text-amber-100'
                        : 'border-edge bg-panel text-mist'
                    }`}
                  >
                    <div className="font-semibold">Подсказка о рисках</div>
                    <div className="text-xs opacity-80">
                      Скрытая подсказка о ближайшей угрозе или поломке (только на этот телефон)
                    </div>
                  </button>

                  <button
                    type="button"
                    onClick={() =>
                      setDraft((d) => ({
                        ...d,
                        dog_sense_mode: 'buff',
                        dog_sense_target_id:
                          d.dog_sense_target_id || dogState.same_location_allies[0]?.id || '',
                      }))
                    }
                    disabled={dogState.same_location_allies.length === 0}
                    className={`rounded-xl border p-3 text-left text-sm transition disabled:opacity-40 ${
                      draft.dog_sense_mode === 'buff'
                        ? 'border-signal bg-signal/15 text-emerald-100'
                        : 'border-edge bg-panel text-mist'
                    }`}
                  >
                    <div className="font-semibold">Дать +10 союзнику</div>
                    <div className="text-xs opacity-80">
                      Поддержка живого игрока в той же локации (не складывается с другими собаками)
                    </div>
                  </button>
                </div>

                {draft.dog_sense_mode === 'buff' && dogState.same_location_allies.length > 0 && (
                  <div className="flex flex-wrap gap-2 pt-1">
                    {dogState.same_location_allies.map((ally) => (
                      <button
                        key={ally.id}
                        type="button"
                        onClick={() =>
                          setDraft((d) => ({ ...d, dog_sense_target_id: ally.id }))
                        }
                        className={`btn py-1.5 px-3 text-xs min-h-[36px] ${
                          draft.dog_sense_target_id === ally.id
                            ? 'bg-signal/25 border border-signal text-emerald-100'
                            : 'bg-panel border border-edge text-mist'
                        }`}
                      >
                        {ally.name} (+10)
                      </button>
                    ))}
                  </div>
                )}
              </div>

              <label className="block space-y-1.5 text-sm">
                <span className="text-slate-200 font-medium">Действие животного</span>
                <textarea
                  rows={3}
                  maxLength={250}
                  value={draft.action_text}
                  onChange={(e) => setDraft((d) => ({ ...d, action_text: e.target.value }))}
                  placeholder="Обнюхиваю подъезд, настороженно лаю при запахе гари..."
                  className="w-full"
                />
              </label>

              {dogState.my_submission.is_ready ? (
                <button
                  type="button"
                  disabled={busy}
                  onClick={() => void handleSubmitTurn(false)}
                  className="btn-secondary w-full"
                >
                  <X className="h-4 w-4" />
                  Отменить готовность
                </button>
              ) : (
                <button
                  type="button"
                  disabled={busy}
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

        {/* PLANNING — HUMAN MODE */}
        {state.phase === 'PLANNING' && humanState && humanState.me.status === 'active' && (
          <div className="space-y-4">
            {/* Squad selector */}
            <div className="card p-4 space-y-3">
              <div className="flex items-center justify-between">
                <span className="text-sm font-semibold text-slate-100 flex items-center gap-1.5">
                  <Users className="h-4 w-4 text-amberlamp" />
                  Отряд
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
                    maxLength={120}
                    value={newSquadGoal}
                    onChange={(e) => setNewSquadGoal(e.target.value)}
                    placeholder="Цель отряда (до 120 симв.)"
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
                  const isCreator = sq.creator_player_id === humanState.me.id;
                  return (
                    <div
                      key={sq.id}
                      className={`rounded-xl border px-3 py-2 flex items-center justify-between gap-2 ${
                        isMine
                          ? 'border-amberlamp bg-amberlamp/15 text-amber-100'
                          : 'border-edge bg-panel text-slate-200'
                      }`}
                    >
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
                      {isCreator && (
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
                          className="p-2 text-rose-300 hover:bg-crimson/20 rounded-lg"
                          title="Распустить отряд"
                        >
                          <Trash2 className="h-4 w-4" />
                        </button>
                      )}
                    </div>
                  );
                })}
              </div>
            </div>

            {/* Action & collapsible secret_intent */}
            <div className="card p-4 space-y-4">
              {mySquad && (
                <div className="space-y-2">
                  <div className="text-xs text-mist">Роль в отряде</div>
                  <div className="grid grid-cols-2 gap-2">
                    {ROLE_TAGS.map((tag) => (
                      <button
                        key={tag}
                        type="button"
                        onClick={() => setDraft((d) => ({ ...d, role_tag: tag }))}
                        className={`rounded-xl border px-3 py-2 text-sm font-medium transition ${
                          draft.role_tag === tag
                            ? 'border-amberlamp bg-amberlamp/20 text-amber-100'
                            : 'border-edge bg-panel text-mist'
                        }`}
                      >
                        {tag}
                      </button>
                    ))}
                  </div>
                </div>
              )}

              <label className="block space-y-1.5 text-sm">
                <span className="text-slate-200 font-medium">
                  {mySquad ? 'Уточнение (необязательно)' : 'Ваше действие (обязательно)'}
                </span>
                <textarea
                  rows={3}
                  maxLength={mySquad ? 200 : 250}
                  value={draft.action_text}
                  onChange={(e) => setDraft((d) => ({ ...d, action_text: e.target.value }))}
                  placeholder={
                    mySquad
                      ? 'Прикрою фонарём и проверю багажник...'
                      : 'Описываю, что делаю на этом ходу...'
                  }
                  className="w-full"
                />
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
                    <span className="text-[11px] font-mono text-rose-300">(−10)</span>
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
                      Видно только вам и Арбитру. Даёт <strong className="text-rose-300">−10</strong> к
                      основному броску d100.
                    </p>
                    <textarea
                      rows={2}
                      maxLength={200}
                      value={draft.secret_intent}
                      onChange={(e) => setDraft((d) => ({ ...d, secret_intent: e.target.value }))}
                      placeholder="Тайное намерение..."
                      className="w-full text-sm border-amberlamp/40"
                    />
                  </div>
                )}
              </div>

              {humanState.my_submission.is_ready ? (
                <button
                  type="button"
                  disabled={busy}
                  onClick={() => void handleSubmitTurn(false)}
                  className="btn-secondary w-full"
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

        {/* PLANNING — dead/incapacitated human */}
        {state.phase === 'PLANNING' && humanState && humanState.me.status !== 'active' && (
          <div className="card p-6 text-center space-y-2">
            <div className="text-lg font-bold text-rose-200">
              {humanState.me.status === 'dead' ? 'Персонаж погиб' : 'Вы без сознания'}
            </div>
            <p className="text-sm text-mist">
              {humanState.me.status === 'dead'
                ? 'На следующем ходу вы вернётесь к группе в роли собаки с «Чутьём».'
                : 'Нужна помощь союзников или время на восстановление.'}
            </p>
          </div>
        )}

        {/* RESOLVING */}
        {state.phase === 'RESOLVING' && (
          <div className="card p-5 space-y-4">
            <div className="flex items-center gap-3">
              <Loader2 className="h-6 w-6 animate-spin text-amberlamp shrink-0" />
              <div>
                <div className="font-semibold text-slate-50">Генерация хода…</div>
                <div className="text-xs text-mist">
                  {isDog
                    ? 'Собака не кидает кубик — ждём итога.'
                    : 'Проверяем броски и последствия.'}
                </div>
              </div>
            </div>

            {humanState && (livePublicRoll || humanState.my_public_roll) && (
              <DiceCard roll={(livePublicRoll || humanState.my_public_roll)!} />
            )}

            {humanState && (liveSecretRoll || humanState.my_secret_roll) && (
              <DiceCard roll={(liveSecretRoll || humanState.my_secret_roll)!} privateBadge />
            )}
          </div>
        )}

        {/* REVIEW */}
        {state.phase === 'REVIEW' && (
          <div className="space-y-4">
            {isDog && dogState?.my_dog_hint && (
              <div className="rounded-2xl border border-amberlamp/50 bg-amberlamp/15 p-4 space-y-1">
                <div className="text-xs font-semibold uppercase tracking-wider text-amberlamp flex items-center gap-1.5">
                  <Sparkles className="h-3.5 w-3.5" />
                  Твоё чутьё (видно только тебе)
                </div>
                <p className="text-sm text-amber-50 leading-relaxed">{dogState.my_dog_hint}</p>
              </div>
            )}

            {(humanState?.my_private_note || dogState?.my_private_note) && (
              <div className="rounded-2xl border border-amberlamp/40 bg-amberlamp/10 p-4 space-y-1">
                <div className="text-xs font-semibold uppercase tracking-wider text-amberlamp flex items-center gap-1.5">
                  <Lock className="h-3.5 w-3.5" />
                  Личная заметка
                </div>
                <p className="text-sm text-slate-100 leading-relaxed">
                  {humanState?.my_private_note || dogState?.my_private_note}
                </p>
              </div>
            )}

            {humanState?.my_secret_roll && (
              <DiceCard roll={humanState.my_secret_roll} privateBadge compact />
            )}

            {state.last_narrative && (
              <div className="card p-4 space-y-2">
                <h3 className="font-bold text-slate-50">{state.last_narrative.headline}</h3>
                <p className="text-sm text-slate-300 leading-relaxed">
                  {state.last_narrative.public_summary}
                </p>
              </div>
            )}
          </div>
        )}

        {/* EPILOGUE */}
        {state.phase === 'EPILOGUE' && state.epilogue && (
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

        {/* Character Card (human) */}
        {humanState && (
          <div className="card p-4 space-y-3">
            <div className="flex items-center justify-between text-sm">
              <span className="font-semibold text-slate-100">{humanState.me.name}</span>
              <div className="flex items-center gap-3 font-mono text-xs">
                <span className="flex items-center gap-1 text-emerald-300">
                  <Heart className="h-3.5 w-3.5" />
                  {humanState.me.hp}
                </span>
                <span className="flex items-center gap-1 text-amber-200">
                  <Shield className="h-3.5 w-3.5" />
                  Стресс {humanState.me.stress}
                </span>
              </div>
            </div>

            {humanState.me.injuries.length > 0 && (
              <div className="flex flex-wrap gap-1.5">
                {humanState.me.injuries.map((inj) => (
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
                    {humanState.me.skills[sk]}
                  </span>
                </div>
              ))}
            </div>

            <div className="text-xs text-mist">
              <span className="text-slate-300 font-medium">
                На руках ({humanState.me.carried.length}/6):{' '}
              </span>
              {humanState.me.carried.length > 0 ? humanState.me.carried.join(', ') : 'пусто'}
            </div>
          </div>
        )}
      </main>
    </div>
  );
}
